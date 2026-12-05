#!/usr/bin/env python3
"""Listen on TCP and bridge one ESP client to a PTY. Standard library only.

A new connection replaces the previous one. Bytes are not parsed.
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import signal
import socket
import threading
import time
import tty
from pathlib import Path

BLOCKED = ("legacy-weather-tty", "FTDI_SERIAL", "usb-FTDI")


def refuse_link(path: Path) -> None:
    text = str(path)
    if path.name in BLOCKED or any(part in text for part in BLOCKED):
        raise SystemExit(f"refusing {path}: live XBee serial path stays untouched")


class Bridge:
    def __init__(self, link: Path) -> None:
        refuse_link(link)
        link.parent.mkdir(parents=True, exist_ok=True)
        self.master, self.slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(self.slave)
        os.set_blocking(self.master, False)
        name = os.ttyname(self.slave)
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(name)
        self.link = link
        self.slave_name = name
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._active: socket.socket | None = None
        self.replacements = 0

    def serve(self, bind: str, port: int) -> int:
        if bind == "":
            raise SystemExit("refusing an empty bind address")
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((bind, port))
        srv.listen(5)
        srv.settimeout(0.3)
        bound = srv.getsockname()[1]

        def accept_loop() -> None:
            while not self._stop.is_set():
                try:
                    conn, _addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    continue
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                conn.setblocking(False)
                with self._lock:
                    old = self._active
                    self._active = conn
                if old is not None:
                    self.replacements += 1
                    try:
                        old.close()
                    except OSError:
                        pass

        def pump_loop() -> None:
            while not self._stop.is_set():
                with self._lock:
                    sock = self._active
                if sock is None:
                    time.sleep(0.02)
                    continue
                try:
                    readable, _, _ = select.select([sock, self.master], [], [], 0.2)
                except (OSError, ValueError):
                    continue
                if sock in readable:
                    try:
                        data = sock.recv(4096)
                    except BlockingIOError:
                        data = None
                    except OSError:
                        data = b""
                    if data == b"":
                        with self._lock:
                            if self._active is sock:
                                self._active = None
                        try:
                            sock.close()
                        except OSError:
                            pass
                        continue
                    if data:
                        os.write(self.master, data)
                if self.master in readable:
                    try:
                        outbound = os.read(self.master, 4096)
                    except BlockingIOError:
                        outbound = b""
                    if outbound:
                        try:
                            sock.sendall(outbound)
                        except OSError:
                            pass

        self._srv = srv
        self._threads = [
            threading.Thread(target=accept_loop, daemon=True),
            threading.Thread(target=pump_loop, daemon=True),
        ]
        for thread in self._threads:
            thread.start()
        return bound

    def close(self) -> None:
        self._stop.set()
        srv = getattr(self, "_srv", None)
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        with self._lock:
            active = self._active
            self._active = None
        if active is not None:
            try:
                active.close()
            except OSError:
                pass
        for thread in getattr(self, "_threads", []):
            thread.join(2)
        os.close(self.master)
        os.close(self.slave)


def main() -> int:
    parser = argparse.ArgumentParser(description="Listen for the ranch-wx ESP and bridge it to a PTY")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=4210)
    parser.add_argument("--link", type=Path, required=True)
    args = parser.parse_args()
    bridge = Bridge(args.link)
    port = bridge.serve(args.bind, args.port)
    print(f"listening {args.bind} {port} -> {bridge.link}", flush=True)

    def stop(_signum: int, _frame: object) -> None:
        bridge.close()
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while True:
            time.sleep(3600)
    finally:
        bridge.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
