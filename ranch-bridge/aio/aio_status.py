#!/usr/bin/env python3
"""Publish ranch mesh and gate status to Adafruit IO.

Reads config.env beside this script (same AIO_USERNAME / AIO_KEY / AIO_GROUP).
The AIO key is never logged.

Feeds in group ranch-weather (keys the Garmin face already parses):
  nodes  integer count of mesh nodes heard recently (not the local node)
  mesh   short last-heard text snippet, e.g. "RANCH: afternoon check" (<=24 chars)
  gate   "closed" or "open"  (from GET /api/status gate_state closed/not_closed)

Publishes a feed only when its value changes, or at least every 5 minutes as a
heartbeat. Mesh packets come from MQTT ranch/mesh/rx (same topic as mesh-popup).
Gate is read-only; this script never POSTs /api/trigger.
"""

from __future__ import annotations

import argparse
import re
import ast
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "config.env"
AIO_BASE = "https://io.adafruit.com/api/v2"

DEFAULT_GROUP = "ranch-weather"
DEFAULT_GATE_URL = "http://GATE_CONTROLLER_IP/api/status"
DEFAULT_MQTT_HOST = "127.0.0.1"
DEFAULT_MQTT_PORT = "1883"
DEFAULT_MQTT_TOPIC = "ranch/mesh/rx"
DEFAULT_MY_NODE_ID = "!00000000"
DEFAULT_RECENT_S = 1800
DEFAULT_LOOP_S = 15
DEFAULT_MIN_PUBLISH_S = 60
DEFAULT_HEARTBEAT_S = 300
DEFAULT_SNIPPET_MAX = 24
BACKFILL_LOG_SINCE = "168h"
BACKFILL_CONTAINER = "mesh-bridge"
NAMES_SHARED = Path("/opt/ranch-smart-home/var/mesh/node_names.json")
NAMES_CACHE = Path("/opt/ranch-smart-home/var/mesh/node-cache.json")

FEEDS = (
    ("nodes", "Nodes"),
    ("mesh", "Mesh"),
    ("gate", "Gate"),
)


def log(msg: str) -> None:
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"{stamp} {msg}", flush=True)


def load_config(path: Path) -> dict[str, str]:
    cfg: dict[str, str] = {}
    if not path.is_file():
        raise SystemExit(f"config file not found: {path}")
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        cfg[name.strip()] = value.strip().strip("'").strip('"')
    for name in (
        "AIO_USERNAME",
        "AIO_KEY",
        "AIO_GROUP",
        "GATE_URL",
        "MESH_MQTT_HOST",
        "MESH_MQTT_PORT",
        "MESH_MQTT_TOPIC",
        "MY_NODE_ID",
        "MESH_RECENT_S",
        "MESH_COUNT_OWN",
        "STATUS_INTERVAL_S",
        "STATUS_MIN_PUBLISH_S",
        "STATUS_HEARTBEAT_S",
        "MESH_SNIPPET_MAX",
        "MESH_BACKFILL_CONTAINER",
    ):
        if os.environ.get(name):
            cfg[name] = os.environ[name]
    if not cfg.get("AIO_USERNAME") or not cfg.get("AIO_KEY"):
        raise SystemExit("AIO_USERNAME and AIO_KEY must be set in config.env")
    return cfg


def node_id(num: Any) -> str:
    try:
        return "!%08x" % int(num)
    except (TypeError, ValueError):
        return str(num)


def to_num(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, int):
        return v
    s = str(v)
    try:
        return int(s.lstrip("!"), 16) if s.startswith("!") else int(s)
    except ValueError:
        return None


def parse_ts(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        epoch = float(raw)
        if epoch > 1e12:
            epoch /= 1000.0
        return datetime.fromtimestamp(epoch, tz=timezone.utc)
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class NameBook:
    def __init__(self) -> None:
        self.cache: dict[str, dict[str, str]] = {}
        self.shared: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(NAMES_CACHE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, dict):
                        self.cache[str(k)] = {
                            "long": str(v.get("long") or "").strip(),
                            "short": str(v.get("short") or "").strip(),
                        }
        except Exception:
            pass
        try:
            raw = json.loads(NAMES_SHARED.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.shared = {str(k): str(v).strip() for k, v in raw.items() if v}
        except Exception:
            pass

    def learn(self, pkt: dict[str, Any]) -> None:
        dec = pkt.get("decoded") or {}
        user = dec.get("user")
        if dec.get("portnum") != "NODEINFO_APP" or not isinstance(user, dict):
            return
        nid = user.get("id") or pkt.get("fromId") or node_id(pkt.get("from"))
        entry = {
            "long": str(user.get("longName") or "").strip(),
            "short": str(user.get("shortName") or "").strip(),
        }
        if entry["long"] or entry["short"]:
            self.cache[str(nid)] = entry

    def parts(self, nid: str) -> tuple[str, str]:
        c = self.cache.get(nid) or {}
        long_n = c.get("long") or self.shared.get(nid) or ""
        short_n = c.get("short") or ""
        return long_n, short_n


def payload_text(dec: dict[str, Any]) -> str:
    t = dec.get("text")
    if isinstance(t, str) and t.strip():
        return t
    p = dec.get("payload")
    if isinstance(p, (bytes, bytearray)):
        return p.decode("utf-8", errors="replace")
    if isinstance(p, str) and p[:2] in ("b'", 'b"'):
        try:
            val = ast.literal_eval(p)
            if isinstance(val, (bytes, bytearray)):
                text = val.decode("utf-8", errors="replace")
                if re.fullmatch(r"(?:\\x[0-9a-fA-F]{2})+", text):
                    text = bytes(text, "utf-8").decode("unicode_escape")
                return text
        except Exception:
            inner = p[2:-1] if len(p) >= 3 and p[-1] in ("'", '"') else p[2:]
            try:
                return bytes(inner, "utf-8").decode("unicode_escape")
            except Exception:
                return inner
    if isinstance(p, str):
        return p
    return ""


def _loads_truncated_json(blob: str) -> dict[str, Any] | None:
    """Parse complete JSON, or docker-log JSON cut off at 180 chars.

    Truncated logs often end mid-field (e.g. `, "replyI`). Drop the incomplete
    tail and close open braces so string escapes stay intact.
    """
    try:
        obj = json.loads(blob)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass

    s = blob.rstrip()
    in_str = False
    esc = False
    stack: list[str] = []
    last_complete = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                last_complete = i + 1
            i += 1
            continue
        if ch.isspace():
            i += 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch in "{[":
            stack.append(ch)
            i += 1
            continue
        if ch in "}]":
            if stack:
                stack.pop()
            last_complete = i + 1
            i += 1
            continue
        if ch in ",:":
            i += 1
            continue
        m = re.match(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null", s[i:])
        if m:
            i += m.end()
            last_complete = i
            continue
        break
    s = s[:last_complete].rstrip().rstrip(",")
    for ch in reversed(stack):
        s += "}" if ch == "{" else "]"
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _regex_packet(blob: str) -> dict[str, Any] | None:
    m_from = re.search(r'"from"\s*:\s*(\d+)', blob)
    if not m_from:
        return None
    dec: dict[str, Any] = {}
    m_port = re.search(r'"portnum"\s*:\s*"([^"]+)"', blob)
    if m_port:
        dec["portnum"] = m_port.group(1)
    m_text = re.search(r'"text"\s*:\s*"((?:\\.|[^"\\])*)"', blob)
    if m_text:
        dec["text"] = m_text.group(1)
    m_pay = re.search(r'"payload"\s*:\s*"(b\'.*?(?<!\\)\'|b".*?(?<!\\)")"', blob)
    if m_pay:
        dec["payload"] = m_pay.group(1)
    env: dict[str, Any] = {"packet": {"from": int(m_from.group(1)), "decoded": dec}}
    m_ts = re.search(r'"ts"\s*:\s*"([^"]+)"', blob)
    if m_ts:
        env["ts"] = m_ts.group(1)
    return env


def extract_json_object(line: str) -> dict[str, Any] | None:
    i = line.find("{")
    if i < 0:
        return None
    blob = line[i:].strip()
    obj = _loads_truncated_json(blob)
    if obj is not None:
        return obj
    return _regex_packet(blob)



def unwrap_packet(env: dict[str, Any]) -> tuple[dict[str, Any], datetime | None]:
    if "data" in env and isinstance(env["data"], dict) and "packet" in env["data"]:
        env = env["data"]
    ts = parse_ts(env.get("ts"))
    pkt = env.get("packet") if isinstance(env.get("packet"), dict) else env
    if not ts and isinstance(pkt, dict) and pkt.get("rxTime"):
        ts = parse_ts(pkt.get("rxTime"))
    return pkt, ts


def format_snippet(long_n: str, short_n: str, nid: str, text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    candidates: list[str] = []
    if long_n:
        candidates.append(long_n)
    if short_n and short_n not in candidates:
        candidates.append(short_n)
    short_id = nid[-4:] if nid else "mesh"
    if short_id not in candidates:
        candidates.append(short_id)
    chosen = candidates[0]
    for cand in candidates:
        # Prefer a name that leaves room for some message text.
        if len(cand) + 2 <= max(8, limit // 2):
            chosen = cand
            break
        chosen = cand
    prefix = f"{chosen}: "
    if len(prefix) >= limit:
        return chosen[:limit]
    room = limit - len(prefix)
    if len(text) <= room:
        return prefix + text
    return prefix + text[:room]


class MeshState:
    def __init__(self, my_node_id: str, recent_s: int, count_own: bool, snippet_max: int) -> None:
        self.my_node_id = my_node_id.lower()
        self.recent_s = recent_s
        self.count_own = count_own
        self.snippet_max = snippet_max
        self.names = NameBook()
        self.heard: dict[str, float] = {}
        self.last_snippet = ""
        self.last_snippet_ts = 0.0
        self._lock = threading.Lock()
        self.packets = 0
        self.texts = 0

    def handle_raw(self, raw: str, default_ts: float | None = None) -> None:
        env = extract_json_object(raw)
        if not env:
            return
        pkt, ts = unwrap_packet(env)
        if not isinstance(pkt, dict):
            return
        when = ts.timestamp() if ts is not None else (default_ts or time.time())
        self.handle_packet(pkt, when)

    def handle_packet(self, pkt: dict[str, Any], when: float) -> None:
        self.names.learn(pkt)
        from_num = to_num(pkt.get("from") if pkt.get("from") is not None else pkt.get("fromId"))
        if from_num is None:
            return
        nid = str(pkt.get("fromId") or node_id(from_num))
        dec = pkt.get("decoded") or {}
        portnum = dec.get("portnum")
        with self._lock:
            self.packets += 1
            self.heard[nid] = when
            if portnum == "TEXT_MESSAGE_APP":
                text = payload_text(dec).strip()
                if text and when >= self.last_snippet_ts:
                    long_n, short_n = self.names.parts(nid)
                    snippet = format_snippet(long_n, short_n, nid, text, self.snippet_max)
                    self.last_snippet = snippet
                    self.last_snippet_ts = when
                    self.texts += 1

    def snapshot(self, now: float | None = None) -> tuple[int, str]:
        now = now or time.time()
        cutoff = now - self.recent_s
        with self._lock:
            stale = [k for k, t in self.heard.items() if t < cutoff]
            for k in stale:
                del self.heard[k]
            count = 0
            for nid in self.heard:
                if not self.count_own and nid.lower() == self.my_node_id:
                    continue
                count += 1
            return count, self.last_snippet


def aio_request(cfg: dict[str, str], method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    url = f"{AIO_BASE}/{cfg['AIO_USERNAME']}{path}"
    data = None if body is None else json.dumps(body).encode()
    headers = {
        "X-AIO-Key": cfg["AIO_KEY"],
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Adafruit IO HTTP {exc.code} {method} {path}: {err}") from None


def short_feed_key(raw: Any) -> str:
    k = "" if raw is None else str(raw)
    if "." in k:
        return k.split(".", 1)[1]
    return k


def ensure_feeds(cfg: dict[str, str]) -> None:
    group = cfg.get("AIO_GROUP") or DEFAULT_GROUP
    data = aio_request(cfg, "GET", f"/groups/{group}")
    existing = set()
    for f in (data or {}).get("feeds") or []:
        existing.add(short_feed_key(f.get("key")))
    for key, name in FEEDS:
        if key in existing:
            continue
        log(f"creating feed {group}.{key}")
        aio_request(cfg, "POST", f"/groups/{group}/feeds", {"name": name, "key": key})


def publish_feeds(cfg: dict[str, str], feeds: dict[str, str]) -> int:
    feeds = {k: v for k, v in feeds.items() if v is not None and str(v) != ""}
    if not feeds:
        return 0
    group = cfg.get("AIO_GROUP") or DEFAULT_GROUP
    body = {"feeds": [{"key": k, "value": str(v)} for k, v in feeds.items()]}
    result = aio_request(cfg, "POST", f"/groups/{group}/data", body)
    n = len(result) if isinstance(result, list) else 0
    parts = [f"{k}={v}" for k, v in feeds.items()]
    log(f"published {n} points to {group}: " + ", ".join(parts))
    return n


def fetch_gate(url: str, timeout: float = 8.0) -> str | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
    except Exception as exc:  # noqa: BLE001
        log(f"gate status error ({url}): {exc}")
        return None
    if not isinstance(data, dict):
        log("gate status returned non-object JSON")
        return None
    raw = data.get("gate_state")
    if raw is None:
        log("gate status missing gate_state")
        return None
    state = str(raw).strip().lower()
    if state in ("not_closed", "not closed", "open", "1"):
        return "open"
    if state in ("closed", "0"):
        return "closed"
    log(f"gate status unexpected gate_state={state!r}")
    return None


def backfill_from_docker(state: MeshState, container: str, since: str) -> None:
    try:
        proc = subprocess.run(
            ["docker", "logs", "--since", since, container],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001
        log(f"mesh log backfill skipped: {exc}")
        return
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()[-1:] or ["error"]
        log(f"mesh log backfill skipped ({container}): {err[0][:200]}")
        return
    now = time.time()
    n = 0
    for line in proc.stdout.splitlines():
        if "ranch/mesh/rx" not in line and '"packet"' not in line:
            continue
        state.handle_raw(line, default_ts=now)
        n += 1
    nodes, snippet = state.snapshot()
    log(
        f"backfilled {n} mesh rx lines from {container}: "
        f"nodes={nodes} snippet={snippet!r} texts={state.texts}"
    )


class MqttListener(threading.Thread):
    def __init__(self, host: str, port: str, topic: str, state: MeshState) -> None:
        super().__init__(name="mqtt-mesh", daemon=True)
        self.host = host
        self.port = port
        self.topic = topic
        self.state = state
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            cmd = [
                "mosquitto_sub",
                "-h",
                self.host,
                "-p",
                str(self.port),
                "-k",
                "30",
                "-i",
                "ranch-aio-status",
                "-t",
                self.topic,
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                )
            except Exception as exc:  # noqa: BLE001
                log(f"mosquitto_sub failed to start: {exc}")
                self._stop.wait(10)
                continue
            log(f"subscribed to mqtt {self.host}:{self.port} {self.topic}")
            try:
                assert proc.stdout is not None
                while not self._stop.is_set():
                    line = proc.stdout.readline()
                    if line == "":
                        break
                    self.state.handle_raw(line)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            if self._stop.is_set():
                break
            err = ""
            if proc.stderr is not None:
                try:
                    err = proc.stderr.read()[-200:]
                except Exception:
                    err = ""
            log(f"mosquitto_sub exited rc={proc.returncode} {err!r}; retry in 5s")
            self._stop.wait(5)


def current_values(cfg: dict[str, str], state: MeshState, last_gate: str | None) -> tuple[dict[str, str], str | None]:
    nodes, snippet = state.snapshot()
    gate = fetch_gate(cfg.get("GATE_URL") or DEFAULT_GATE_URL)
    if gate is None:
        gate = last_gate
    out: dict[str, str] = {
        "nodes": str(int(nodes)),
        "mesh": snippet,
    }
    if gate is not None:
        out["gate"] = gate
    return out, gate


def select_to_publish(
    values: dict[str, str],
    last_sent: dict[str, str],
    last_times: dict[str, float],
    now: float,
    min_s: float,
    heartbeat_s: float,
    force: bool,
) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in values.items():
        prev = last_sent.get(key)
        last_t = last_times.get(key, 0.0)
        changed = prev is None or prev != value
        due_heartbeat = (now - last_t) >= heartbeat_s
        spaced = (now - last_t) >= min_s
        if force or prev is None:
            out[key] = value
        elif changed and spaced:
            out[key] = value
        elif due_heartbeat and spaced:
            out[key] = value
    return out


def run_loop(cfg: dict[str, str], once: bool) -> int:
    group = cfg.get("AIO_GROUP") or DEFAULT_GROUP
    my_id = cfg.get("MY_NODE_ID") or DEFAULT_MY_NODE_ID
    recent_s = int(cfg.get("MESH_RECENT_S") or DEFAULT_RECENT_S)
    count_own = str(cfg.get("MESH_COUNT_OWN") or "false").lower() in ("1", "true", "yes", "on")
    snippet_max = int(cfg.get("MESH_SNIPPET_MAX") or DEFAULT_SNIPPET_MAX)
    interval = int(cfg.get("STATUS_INTERVAL_S") or DEFAULT_LOOP_S)
    min_s = int(cfg.get("STATUS_MIN_PUBLISH_S") or DEFAULT_MIN_PUBLISH_S)
    heartbeat_s = int(cfg.get("STATUS_HEARTBEAT_S") or DEFAULT_HEARTBEAT_S)
    container = cfg.get("MESH_BACKFILL_CONTAINER") or BACKFILL_CONTAINER

    try:
        ensure_feeds(cfg)
    except Exception as exc:  # noqa: BLE001
        log(f"ensure feeds failed: {exc}")
        return 1

    state = MeshState(my_id, recent_s, count_own, snippet_max)
    backfill_from_docker(state, container, BACKFILL_LOG_SINCE)

    listener = MqttListener(
        cfg.get("MESH_MQTT_HOST") or DEFAULT_MQTT_HOST,
        cfg.get("MESH_MQTT_PORT") or DEFAULT_MQTT_PORT,
        cfg.get("MESH_MQTT_TOPIC") or DEFAULT_MQTT_TOPIC,
        state,
    )
    listener.start()
    listen_s = 12 if once else 1
    log(f"listening for mesh rx ({listen_s}s)")
    time.sleep(listen_s)

    last_sent: dict[str, str] = {}
    last_times: dict[str, float] = {}
    last_gate: str | None = None
    force = True

    def tick() -> int:
        nonlocal last_gate, force
        values, last_gate = current_values(cfg, state, last_gate)
        now = time.time()
        to_send = select_to_publish(
            values, last_sent, last_times, now, min_s, heartbeat_s, force
        )
        force = False
        if not to_send:
            return 0
        try:
            publish_feeds(cfg, to_send)
        except Exception as exc:  # noqa: BLE001
            log(f"publish failed: {exc}")
            return 1
        for k, v in to_send.items():
            last_sent[k] = v
            last_times[k] = now
        return 0

    if once:
        rc = tick()
        listener.stop()
        return rc

    log(
        f"starting status publisher to {group} every {interval}s "
        f"(heartbeat {heartbeat_s}s, min spacing {min_s}s, recent {recent_s}s)"
    )
    while True:
        tick()
        time.sleep(max(5, interval))


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish ranch mesh and gate status to Adafruit IO")
    parser.add_argument("--once", action="store_true", help="publish one batch and exit")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help="path to config.env (default: alongside this script)",
    )
    args = parser.parse_args()
    cfg = load_config(Path(args.config))
    return run_loop(cfg, once=args.once)


if __name__ == "__main__":
    sys.exit(main())
