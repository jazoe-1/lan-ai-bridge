#!/usr/bin/env python3
"""Small, dependency-free, read-only LAN file bridge.

The process deliberately exposes only roots supplied on the command line.  It
is intended to run next to the files and be consumed either by a browser/HTTP
client or by ``mcp_remote.py`` from an AI client.
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import mimetypes
import ntpath
import os
import re
import secrets
import stat as stat_mode
import sys
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


SENSITIVE_PATTERNS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "credentials*",
    "*password*",
    "*secret*",
    "*token*",
)


class BridgeError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class RootRegistry:
    def __init__(self, roots: dict[str, Path], max_read: int = 2 * 1024 * 1024):
        if not roots:
            raise ValueError("at least one --root NAME=PATH is required")
        self.roots = {name: path.expanduser().resolve() for name, path in roots.items()}
        self.max_read = max_read
        if max_read < 1:
            raise ValueError("max_read must be positive")
        for name, path in self.roots.items():
            if not path.exists() or not path.is_dir():
                raise ValueError(f"root {name!r} is not an existing directory: {path}")

    def _root(self, name: str) -> Path:
        try:
            return self.roots[name]
        except KeyError as exc:
            raise BridgeError(404, f"unknown root: {name}") from exc

    @staticmethod
    def _is_sensitive(relative: Path) -> bool:
        # Match each component so a sensitive file remains hidden even when it
        # is nested below an innocuous directory.
        return any(
            any(fnmatch.fnmatchcase(part.lower(), pattern) for pattern in SENSITIVE_PATTERNS)
            for part in relative.parts
        )

    def resolve(self, root_name: str, relative: str = "", *, must_exist: bool = True) -> tuple[Path, Path]:
        base = self._root(root_name)
        relative = relative.replace("\\", "/")
        if relative.startswith("/") or ntpath.splitdrive(relative)[0] or "\x00" in relative or ":" in relative:
            raise BridgeError(400, "use a relative path without drive, UNC or stream names")
        candidate_text = relative
        if candidate_text in ("", "."):
            relative_path = Path()
        else:
            relative_path = Path(candidate_text)
            if relative_path.is_absolute() or any(part == ".." for part in relative_path.parts):
                raise BridgeError(400, "path must stay inside the configured root")
        if self._is_sensitive(relative_path):
            raise BridgeError(403, "sensitive files are not exposed")
        candidate = (base / relative_path).resolve(strict=False)
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise BridgeError(403, "path escapes the configured root") from exc
        rel = candidate.relative_to(base)
        if self._is_sensitive(rel):
            raise BridgeError(403, "sensitive files are not exposed")
        if must_exist and not candidate.exists():
            raise BridgeError(404, f"path not found: {relative}")
        return candidate, rel

    def _walk(self, root: str, folder: Path, recursive: bool, include_hidden: bool = False):
        """Validate each entry before stat/read; never descend through a link/junction."""
        base = self._root(root)
        pending = [folder]
        while pending:
            current = pending.pop()
            try:
                with os.scandir(current) as scan:
                    entries = sorted(scan, key=lambda e: e.name.lower())
            except OSError:
                continue
            children = []
            for entry in entries:
                item = Path(entry.path)
                relative = item.relative_to(base)
                if not include_hidden and any(p.startswith(".") for p in relative.parts):
                    continue
                try:
                    resolved, _ = self.resolve(root, relative.as_posix())
                    metadata = resolved.stat()
                except (BridgeError, OSError, RuntimeError):
                    continue
                if not (stat_mode.S_ISDIR(metadata.st_mode) or stat_mode.S_ISREG(metadata.st_mode)):
                    continue
                yield item, relative, metadata
                junction = getattr(item, "is_junction", lambda: False)()
                if recursive and stat_mode.S_ISDIR(metadata.st_mode) and not item.is_symlink() and not junction:
                    children.append(item)
            pending.extend(reversed(children))

    def public_roots(self) -> list[dict[str, str]]:
        return [{"name": name, "path": str(path)} for name, path in sorted(self.roots.items())]

    def list_dir(self, root: str, relative: str, recursive: bool, include_hidden: bool) -> list[dict[str, Any]]:
        return self.list_page(root, relative, recursive, include_hidden)["entries"]

    def list_page(self, root: str, relative: str = "", recursive: bool = False, include_hidden: bool = False, offset: int = 0, limit: int = 2000) -> dict[str, Any]:
        if offset < 0 or limit < 1:
            raise BridgeError(400, "offset must be >= 0 and limit must be > 0")
        limit = min(limit, 2000)
        folder, base_rel = self.resolve(root, relative)
        if not folder.is_dir():
            raise BridgeError(400, "path is not a directory")
        result: list[dict[str, Any]] = []
        truncated = False
        for index, (item, rel, metadata) in enumerate(self._walk(root, folder, recursive, include_hidden)):
            if index < offset:
                continue
            if len(result) == limit:
                truncated = True
                break
            is_file = stat_mode.S_ISREG(metadata.st_mode)
            result.append({
                "path": rel.as_posix(),
                "name": item.name,
                "type": "file" if is_file else "directory",
                "size": metadata.st_size if is_file else None,
                "modified": metadata.st_mtime,
            })
        return {"entries": result, "offset": offset, "truncated": truncated, "next_offset": offset + len(result) if truncated else None}

    def info(self, root: str, relative: str) -> dict[str, Any]:
        item, rel = self.resolve(root, relative)
        stat = item.stat()
        return {
            "root": root,
            "path": rel.as_posix() if str(rel) else ".",
            "name": item.name,
            "type": "directory" if item.is_dir() else "file",
            "size": stat.st_size,
            "modified": stat.st_mtime,
            "mime": mimetypes.guess_type(item.name)[0] if item.is_file() else None,
        }

    def read(self, root: str, relative: str, offset: int, limit: int, encoding: str) -> dict[str, Any]:
        item, rel = self.resolve(root, relative)
        if not stat_mode.S_ISREG(item.stat().st_mode):
            raise BridgeError(400, "path is not a file")
        if offset < 0 or limit < 1:
            raise BridgeError(400, "offset must be >= 0 and limit must be > 0")
        limit = min(limit, self.max_read)
        with item.open("rb") as handle:
            handle.seek(offset)
            payload = handle.read(limit + 1)
        truncated = len(payload) > limit
        payload = payload[:limit]
        if encoding == "base64":
            content: Any = base64.b64encode(payload).decode("ascii")
        elif encoding in ("text", "utf-8", "utf8"):
            content = payload.decode("utf-8", errors="replace")
        else:
            raise BridgeError(400, "encoding must be text or base64")
        return {
            "root": root,
            "path": rel.as_posix(),
            "encoding": "base64" if encoding == "base64" else "utf-8",
            "offset": offset,
            "bytes": len(payload),
            "truncated": truncated,
            "content": content,
        }

    def search(self, root: str, relative: str, query: str, pattern: str) -> list[dict[str, Any]]:
        if not query:
            raise BridgeError(400, "query is required")
        folder, _ = self.resolve(root, relative)
        if not folder.is_dir():
            raise BridgeError(400, "path is not a directory")
        results: list[dict[str, Any]] = []
        for item, rel, metadata in self._walk(root, folder, True):
            if not stat_mode.S_ISREG(metadata.st_mode):
                continue
            if pattern and not fnmatch.fnmatch(item.name, pattern):
                continue
            try:
                resolved, _ = self.resolve(root, rel.as_posix())
                with resolved.open("rb") as handle:
                    data = handle.read(256 * 1024)
                text = data.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if query.lower() in line.lower():
                    results.append({"path": rel.as_posix(), "line": number, "text": line[:500]})
                    if len(results) >= 100:
                        return results
        return results


class BridgeHandler(BaseHTTPRequestHandler):
    registry: RootRegistry
    token: str | None = None

    server_version = "LANFileBridge/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep logs useful while never printing the Authorization header.
        sys.stderr.write(f"[{self.log_date_time_string()}] {self.address_string()} {fmt % args}\n")

    def _authorized(self) -> bool:
        if not self.token:
            return True
        header = self.headers.get("Authorization", "")
        presented = header.removeprefix("Bearer ").strip() or self.headers.get("X-LFB-Token", "")
        return secrets.compare_digest(presented.encode("utf-8"), self.token.encode("utf-8"))

    def _send_json(self, payload: Any, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, error: Exception) -> None:
        if isinstance(error, BridgeError):
            self._send_json({"error": error.message}, error.status)
        else:
            self._send_json({"error": "internal server error"}, 500)

    def _query(self) -> dict[str, str]:
        parsed = urllib.parse.urlsplit(self.path)
        return {key: values[-1] for key, values in urllib.parse.parse_qs(parsed.query).items() if values}

    def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
        if not self._authorized():
            self._send_json({"error": "unauthorized"}, 401)
            return
        parsed = urllib.parse.urlsplit(self.path)
        query = self._query()
        try:
            if parsed.path == "/health":
                self._send_json({"ok": True, "service": "lan-file-bridge"})
            elif parsed.path == "/api/v1/roots":
                self._send_json({"roots": self.registry.public_roots()})
            elif parsed.path == "/api/v1/list":
                self._send_json(self.registry.list_page(query.get("root", ""), query.get("path", ""), query.get("recursive", "0").lower() in {"1", "true", "yes"}, query.get("hidden", "0").lower() in {"1", "true", "yes"}, int(query.get("offset", "0")), int(query.get("limit", "2000"))))
            elif parsed.path == "/api/v1/info":
                self._send_json(self.registry.info(query.get("root", ""), query.get("path", "")))
            elif parsed.path == "/api/v1/read":
                self._send_json(self.registry.read(query.get("root", ""), query.get("path", ""), int(query.get("offset", "0")), int(query.get("limit", str(self.registry.max_read))), query.get("encoding", "text")))
            elif parsed.path == "/api/v1/search":
                self._send_json({"matches": self.registry.search(query.get("root", ""), query.get("path", ""), query.get("q", ""), query.get("pattern", ""))})
            elif parsed.path == "/api/v1/download":
                item, rel = self.registry.resolve(query.get("root", ""), query.get("path", ""))
                if not item.is_file():
                    raise BridgeError(400, "path is not a file")
                size = item.stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(item.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", "attachment; filename=download; filename*=UTF-8''" + urllib.parse.quote(item.name, safe=""))
                self.end_headers()
                with item.open("rb") as handle:
                    while chunk := handle.read(1024 * 1024):
                        self.wfile.write(chunk)
            else:
                self._send_json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            # A client can cancel or refuse an oversized inline download after
            # headers were sent. Never send a second HTTP response on that socket.
            self.close_connection = True
        except (BridgeError, ValueError, OSError, RuntimeError) as error:
            self._error(error if isinstance(error, BridgeError) else BridgeError(400, str(error)))

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, X-LFB-Token, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()


def parse_root(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("root must be NAME=PATH")
    name, raw = value.split("=", 1)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise argparse.ArgumentTypeError("root name may contain letters, numbers, _, ., -")
    return name, Path(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default=os.getenv("LFB_TOKEN"), help="Bearer token; required for LAN binds")
    parser.add_argument("--root", action="append", type=parse_root, required=True, metavar="NAME=PATH")
    parser.add_argument("--max-read", type=int, default=2 * 1024 * 1024)
    args = parser.parse_args(argv)
    roots = dict(args.root)
    if args.host not in {"127.0.0.1", "localhost", "::1"} and not args.token:
        parser.error("--token is required when --host is reachable from the LAN")
    registry = RootRegistry(roots, max_read=args.max_read)
    handler = type("ConfiguredBridgeHandler", (BridgeHandler,), {"registry": registry, "token": args.token})
    httpd = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"LAN File Bridge listening on http://{args.host}:{args.port}", flush=True)
    print("Roots:", ", ".join(f"{name}={path}" for name, path in registry.roots.items()), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
