#!/usr/bin/env python3
"""Read a LAN bridge or stream a remote file into an explicitly chosen local path."""
from __future__ import annotations

import argparse
import json
import os
import sys

from mcp_remote import RemoteClient, RemoteError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("LFB_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--token", default=os.getenv("LFB_TOKEN"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    commands.add_parser("roots")
    listing = commands.add_parser("list")
    listing.add_argument("root")
    listing.add_argument("path", nargs="?", default="")
    listing.add_argument("--recursive", action="store_true")
    listing.add_argument("--offset", type=int, default=0)
    listing.add_argument("--limit", type=int, default=2000)
    read = commands.add_parser("read")
    read.add_argument("root")
    read.add_argument("path")
    read.add_argument("--offset", type=int, default=0)
    read.add_argument("--limit", type=int, default=200000)
    search = commands.add_parser("search")
    search.add_argument("root")
    search.add_argument("query")
    search.add_argument("--path", default="")
    search.add_argument("--pattern", default="")
    fetch = commands.add_parser("fetch")
    fetch.add_argument("root")
    fetch.add_argument("path")
    fetch.add_argument("--output", required=True, help="explicit local destination file")
    fetch.add_argument("--overwrite", action="store_true", help="replace an existing local destination")
    args = parser.parse_args(argv)
    try:
        client = RemoteClient(args.url, args.token)
        if args.command == "fetch":
            result = client.download_to(args.root, args.path, args.output, args.overwrite)
        elif args.command == "health":
            result = client.get("/health")
        elif args.command == "roots":
            result = client.get("/api/v1/roots")
        else:
            params = {"root": args.root, "path": args.path}
            if args.command == "list":
                params.update(recursive=args.recursive, offset=args.offset, limit=args.limit)
            elif args.command == "read":
                params.update(offset=args.offset, limit=args.limit)
            else:
                params.update(q=args.query, pattern=args.pattern)
            result = client.get(f"/api/v1/{args.command}", params)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (RemoteError, ValueError) as exc:
        print(f"LAN File Bridge: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
