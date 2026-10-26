#!/usr/bin/env python3
"""stdio MCP adapter for a running LAN File Bridge HTTP server."""

from __future__ import annotations

import argparse
import base64
import json
import os
import hashlib
import tempfile
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
from pathlib import Path


TOOLS = [
    {"name": "list_roots", "description": "List the named roots exposed by the LAN bridge.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_directory", "description": "List files and directories below a named root.", "inputSchema": {"type": "object", "properties": {"root": {"type": "string"}, "path": {"type": "string", "default": ""}, "recursive": {"type": "boolean", "default": False}}, "required": ["root"]}},
    {"name": "get_file_info", "description": "Read metadata for a file or directory.", "inputSchema": {"type": "object", "properties": {"root": {"type": "string"}, "path": {"type": "string"}}, "required": ["root", "path"]}},
    {"name": "read_text_file", "description": "Read UTF-8 text from a file with a bounded byte range.", "inputSchema": {"type": "object", "properties": {"root": {"type": "string"}, "path": {"type": "string"}, "offset": {"type": "integer", "default": 0}, "limit": {"type": "integer", "default": 2097152}}, "required": ["root", "path"]}},
    {"name": "search_files", "description": "Search text files for a case-insensitive substring.", "inputSchema": {"type": "object", "properties": {"root": {"type": "string"}, "path": {"type": "string", "default": ""}, "query": {"type": "string"}, "pattern": {"type": "string", "default": ""}}, "required": ["root", "query"]}},
    {"name": "download_file", "description": "Download a file as a base64 resource for inspection or transfer.", "inputSchema": {"type": "object", "properties": {"root": {"type": "string"}, "path": {"type": "string"}}, "required": ["root", "path"]}},
]
for tool in TOOLS:
    tool["annotations"] = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
    if tool["name"] == "list_directory":
        tool["inputSchema"]["properties"].update(offset={"type": "integer", "default": 0}, limit={"type": "integer", "default": 2000})


class RemoteError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RemoteError("bridge redirects are refused; configure the destination URL explicitly")


class RemoteClient:
    def __init__(self, url: str, token: str | None):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("bridge URL must be an http(s) address without credentials, query or fragment")
        self.url = url.rstrip("/")
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = urllib.parse.urlencode({key: str(value).lower() if isinstance(value, bool) else str(value) for key, value in (params or {}).items() if value is not None})
        target = f"{self.url}{path}" + (f"?{query}" if query else "")
        request = urllib.request.Request(target, headers={"Authorization": f"Bearer {self.token}"} if self.token else {})
        try:
            with self.opener.open(request, timeout=30) as response:
                if path.endswith("/download"):
                    raw = response.read(8 * 1024 * 1024 + 1)
                    if len(raw) > 8 * 1024 * 1024:
                        raise RemoteError("MCP inline download is limited to 8 MiB; use client.py fetch for a full streamed transfer")
                    return raw
                payload = json.loads(response.read().decode("utf-8"))
                if response.status >= 400 or "error" in payload:
                    raise RemoteError(payload.get("error", "remote request failed"))
                return payload
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(detail).get("error", detail)
            except json.JSONDecodeError:
                pass
            raise RemoteError(str(detail)) from exc
        except urllib.error.URLError as exc:
            raise RemoteError(str(exc.reason)) from exc

    def download_to(self, root: str, remote_path: str, destination: str | Path, overwrite: bool = False) -> dict[str, Any]:
        """Stream into a temporary file and publish only a complete download."""
        destination = Path(destination).expanduser().absolute()
        if destination.exists() and not overwrite:
            raise RemoteError(f"destination already exists: {destination}")
        if not destination.parent.is_dir():
            raise RemoteError("destination parent directory does not exist")
        target = self.url + "/api/v1/download?" + urllib.parse.urlencode({"root": root, "path": remote_path})
        request = urllib.request.Request(target, headers={"Authorization": f"Bearer {self.token}"} if self.token else {})
        temporary = None
        try:
            count, digest = 0, hashlib.sha256()
            with self.opener.open(request, timeout=30) as response:
                expected = response.headers.get("Content-Length")
                with tempfile.NamedTemporaryFile(prefix=".lfb-", dir=destination.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    while chunk := response.read(1024 * 1024):
                        handle.write(chunk)
                        digest.update(chunk)
                        count += len(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                if expected is not None and count != int(expected):
                    raise RemoteError("incomplete download; destination was not changed")
            if overwrite:
                os.replace(temporary, destination)
            else:
                # A hard link publishes the completed file atomically without
                # overwriting a destination created during the download.
                os.link(temporary, destination)
            return {"path": str(destination), "bytes": count, "sha256": digest.hexdigest()}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise RemoteError(str(exc)) from exc
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

    def call(self, name: str, args: dict[str, Any]) -> list[dict[str, Any]]:
        if name == "list_roots":
            return [{"type": "text", "text": json.dumps(self.get("/api/v1/roots"), ensure_ascii=False, indent=2)}]
        if name == "list_directory":
            data = self.get("/api/v1/list", {"root": args["root"], "path": args.get("path", ""), "recursive": args.get("recursive", False), "offset": args.get("offset", 0), "limit": args.get("limit", 2000)})
            return [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}]
        if name == "get_file_info":
            data = self.get("/api/v1/info", {"root": args["root"], "path": args["path"]})
            return [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}]
        if name == "read_text_file":
            data = self.get("/api/v1/read", {"root": args["root"], "path": args["path"], "offset": args.get("offset", 0), "limit": args.get("limit", 2 * 1024 * 1024), "encoding": "text"})
            note = f"\n[继续阅读：offset={data['offset'] + data['bytes']}；本次按字节截断]" if data["truncated"] else ""
            return [{"type": "text", "text": data["content"] + note, "_meta": {"path": data["path"], "truncated": data["truncated"], "next_offset": data["offset"] + data["bytes"]}}]
        if name == "search_files":
            data = self.get("/api/v1/search", {"root": args["root"], "path": args.get("path", ""), "q": args["query"], "pattern": args.get("pattern", "")})
            return [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}]
        if name == "download_file":
            raw = self.get("/api/v1/download", {"root": args["root"], "path": args["path"]})
            return [{"type": "resource", "resource": {"uri": f"lan-file://{args['root']}/{args['path']}", "mimeType": "application/octet-stream", "blob": base64.b64encode(raw).decode("ascii")}}]
        raise RemoteError(f"unknown tool: {name}")


def reply(request_id: Any, result: Any = None, error: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
    if error is None:
        payload["result"] = result
    else:
        payload["error"] = error
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run(client: RemoteClient) -> int:
    for raw in sys.stdin:
        try:
            request = json.loads(raw)
            request_id = request.get("id")
            method = request.get("method")
            if method == "notifications/initialized":
                continue
            if method == "initialize":
                reply(request_id, {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "lan-file-bridge-remote", "version": "0.1.0"}})
            elif method == "tools/list":
                reply(request_id, {"tools": TOOLS})
            elif method == "tools/call":
                params = request.get("params", {})
                try:
                    content = client.call(params["name"], params.get("arguments", {}))
                    reply(request_id, {"content": content, "isError": False})
                except Exception as exc:  # return tool errors to the model, keep the adapter alive
                    reply(request_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
            else:
                reply(request_id, error={"code": -32601, "message": f"method not found: {method}"})
        except Exception as exc:
            reply(None, error={"code": -32700, "message": str(exc)})
    return 0


def main(argv: list[str] | None = None) -> int:
    # MCP stdio is UTF-8 even when Windows defaults redirected streams to a
    # local code page. Native console encoding must not corrupt remote paths.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("LFB_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--token", default=os.getenv("LFB_TOKEN"))
    args = parser.parse_args(argv)
    return run(RemoteClient(args.url, args.token))


if __name__ == "__main__":
    raise SystemExit(main())
