#!/usr/bin/env python3
"""Write a temporary properties.xml with aioUser and aioKey defaults.

Reads the key from AIO_KEY in the environment. Never prints the key.
Usage: write_private_properties.py DEST.xml
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

USER = "your_aio_username"


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: write_private_properties.py DEST.xml", file=sys.stderr)
        return 2
    dest = Path(sys.argv[1])
    key = os.environ.get("AIO_KEY", "").strip()
    if not key:
        print("AIO_KEY is missing or empty in the environment", file=sys.stderr)
        return 1
    xml = (
        '<?xml version="1.0"?>\n'
        "<properties>\n"
        f'    <property id="aioUser" type="string">{escape(USER)}</property>\n'
        f'    <property id="aioKey" type="string">{escape(key)}</property>\n'
        "</properties>\n"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(xml)
    os.chmod(dest, 0o600)
    print("wrote private properties for user", USER, "to a gitignored temp file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
