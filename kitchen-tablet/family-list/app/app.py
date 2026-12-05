#!/usr/bin/env python3
"""Family Walmart shopping list for the kitchen tablet.

Listens on a LAN port (default 8770) and only answers loopback and
clients on the configured LAN subnet. There is no login, no Walmart account access,
and no checkout.

Windows:

    py -3.12 app.py --data ..\\data\\list.json --port 8770 --host 0.0.0.0
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from walmartlist.server import make_server  # noqa: E402


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def default_data_path() -> Path:
    return ROOT.parent / "data" / "list.json"


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="app.py",
        description="Family Walmart list for the kitchen tablet. LAN only.",
    )
    parser.add_argument("--data", default=str(default_data_path()), help="JSON list file.")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--self-check", action="store_true", help="Run the test suite and exit.")
    args = parser.parse_args(argv)

    if args.self_check:
        import unittest

        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1

    if args.port < 1 or args.port > 65535:
        sys.stderr.write("Port must be from 1 to 65535.\n")
        return 2

    data_path = Path(args.data)
    try:
        server = make_server(args.host, args.port, data_path)
    except OSError as exc:
        sys.stderr.write(
            f"Could not listen on {args.host}:{args.port} ({exc.__class__.__name__}: {exc}).\n"
        )
        return 1

    bound_host, bound_port = server.server_address
    sys.stdout.write(f"Walmart List listening on {bound_host}:{bound_port}\n")
    sys.stdout.write(f"Data file: {data_path}\n")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stdout.write("\nStopping.\n")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
