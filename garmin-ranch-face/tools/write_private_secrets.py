#!/usr/bin/env python3
"""Write a gitignored AioSecrets.mc with the compiled-in AIO user and key.

Reads AIO_KEY from the environment. Never prints the key.
Usage: write_private_secrets.py DEST.mc
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

USER = "your_aio_username"


def mc_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\"", "\\\"")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: write_private_secrets.py DEST.mc", file=sys.stderr)
        return 2
    dest = Path(sys.argv[1])
    key = os.environ.get("AIO_KEY", "").strip()
    if not key:
        print("AIO_KEY is missing or empty in the environment", file=sys.stderr)
        return 1
    body = (
        "// Generated at build time. Do not commit.\n"
        "(:background)\n"
        "module AioSecrets {\n"
        f'    const USER = "{mc_escape(USER)}";\n'
        f'    const KEY = "{mc_escape(key)}";\n'
        "}\n"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(body)
    os.chmod(dest, 0o600)
    print("wrote compiled AioSecrets module for user", USER, "to a gitignored temp file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
