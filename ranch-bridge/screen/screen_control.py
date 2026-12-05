#!/usr/bin/env python3
"""
screen_control.py - turn the ranch-bridge touchscreen on with motion (PIR on
GPIO24) or touch/keyboard/mouse activity, and off after an idle period.

Display found on ranch-bridge (2026-09-30): 7" HDMI panel "CL07-HDMI" 1024x600
on HDMI-A-1, labwc (Wayland) session, ILITEK USB touch controller (configured in
~/.config/labwc/rc.xml). No /sys/class/backlight device exists, so the default
method is Wayland DPMS via `wlopm` (falls back to `wlr-randr --off/--on`).

Every setting below can be overridden with an environment variable named
SC_<SETTING>, e.g. SC_IDLE_TIMEOUT=300 (the systemd unit reads
/opt/ranch-smart-home/ranch-bridge/screen/screen-control.env), or with CLI flags.

Usage:
  screen_control.py                 run the service loop
  screen_control.py --test [SECS]   print method, sensor level, input events (no screen changes)
  screen_control.py --on | --off    force the screen on/off once and exit
  screen_control.py --status        print display status and exit
  screen_control.py --wake          ask the running service to turn the screen on (SIGUSR1);
                                    counts as activity, so the idle timer restarts

External wake: send SIGUSR1 to the service process (e.g.
  kill -USR1 $(systemctl show -p MainPID --value screen-control)
or `screen_control.py --wake`). Used by mesh-popup when a Meshtastic text arrives.
"""

# ============================ CONFIG ============================
IDLE_TIMEOUT = 120            # seconds with no motion/touch before screen turns off
PIR_ENABLED = True            # set False to ignore the PIR completely (touch only)
PIR_GPIO = 24                 # BCM pin of the PIR output
PIR_PULL = "down"             # "down", "up" or "none"
PIR_HOLD_WHILE_HIGH = True    # while PIR output is HIGH, keep the screen on
PIR_STUCK_HIGH_SECONDS = 0    # >0: if PIR stays HIGH longer than this, treat it as stuck and
                              # stop holding the screen on until it goes LOW again. 0 = never.
PIR_CONFIRM_COUNT = 2         # a PIR rising edge only counts as motion if at least this many
                              # rising edges (including this one) fall within PIR_CONFIRM_WINDOW s.
                              # Isolated pulses are logged and ignored. 1 = every edge counts.
PIR_CONFIRM_WINDOW = 30.0     # seconds (see PIR_CONFIRM_COUNT)
PIR_EDGE_DEDUP = 2.0          # edges closer than this are the same pulse (alert + poll both saw it)
PIR_CONFIRM_HIGH_SECONDS = 4.0  # a PIR output that stays HIGH continuously this long counts as
                              # confirmed motion right away (HC-SR501 H/repeat mode with someone moving).
                              # False triggers are ~1-2 s pulses. 0 = disabled.
WAKE_INPUTS = "touch,pointer,keyboard"  # which input device kinds count as activity
INPUT_EXCLUDE = "vc4-hdmi,pwr_button"   # device-name substrings to ignore
SUPPRESS_WAKE_TOUCH = True    # grab inputs while screen is off so the waking touch/click
                              # is NOT delivered to the desktop
INPUT_RESCAN_SECONDS = 5      # how often to look for newly plugged input devices
DISPLAY_METHOD = "auto"       # auto | backlight | wlopm | wlr-randr | xset | vcgencmd
OUTPUT_NAME = "auto"          # Wayland output name (e.g. HDMI-A-1, DSI-1) or auto
BACKLIGHT_DEVICE = "auto"     # /sys/class/backlight/<name> or auto
DESKTOP_UID = 1000            # uid of the desktop (labwc) user, for XDG_RUNTIME_DIR
SCREEN_ON_AT_EXIT = True      # turn the screen back on when the service stops
POLL_INTERVAL = 0.25          # main loop tick (seconds)
WAKE_SIGNAL_HOLD = 0          # SIGUSR1/--wake keeps the screen on at least this many seconds.
                              # 0 = treat it like any other activity (full IDLE_TIMEOUT).
SERVICE_NAME = "screen-control"  # systemd unit that --wake signals
LOG_LEVEL = "INFO"
# ================================================================

import argparse
import collections
import glob
import logging
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time

log = logging.getLogger("screen-control")


def _apply_env_overrides():
    g = globals()
    for name in [k for k in list(g) if k.isupper() and not k.startswith("_")]:
        val = os.environ.get("SC_" + name)
        if val is None:
            continue
        cur = g[name]
        try:
            if isinstance(cur, bool):
                g[name] = val.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(cur, int):
                g[name] = int(float(val))
            elif isinstance(cur, float):
                g[name] = float(val)
            else:
                g[name] = val
        except ValueError:
            print(f"bad value for SC_{name}={val!r}, keeping {cur!r}", file=sys.stderr)


def _wayland_env():
    env = dict(os.environ)
    rt = env.get("XDG_RUNTIME_DIR") or f"/run/user/{DESKTOP_UID}"
    env["XDG_RUNTIME_DIR"] = rt
    if not env.get("WAYLAND_DISPLAY") or not os.path.exists(os.path.join(rt, env["WAYLAND_DISPLAY"])):
        socks = sorted(p for p in glob.glob(os.path.join(rt, "wayland-*")) if re.search(r"wayland-\d+$", p))
        if socks:
            env["WAYLAND_DISPLAY"] = os.path.basename(socks[0])
    env.setdefault("DISPLAY", ":0")
    return env


def _run(cmd, env=None, timeout=10):
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def _drm_status():
    out = []
    for c in sorted(glob.glob("/sys/class/drm/card*-*")):
        try:
            st = open(os.path.join(c, "status")).read().strip()
            if st != "connected":
                continue
            dpms = open(os.path.join(c, "dpms")).read().strip()
            en = open(os.path.join(c, "enabled")).read().strip()
            out.append(f"{os.path.basename(c)}: drm dpms={dpms} enabled={en}")
        except OSError:
            pass
    return "; ".join(out)


# ------------------------- display drivers -------------------------
class Display:
    name = "none"

    def on(self): ...
    def off(self): ...
    def status(self): return "unknown"


class BacklightDisplay(Display):
    name = "backlight"

    def __init__(self, path):
        self.path = path
        self.name = f"backlight ({path})"

    def _w(self, f, v):
        with open(os.path.join(self.path, f), "w") as fh:
            fh.write(str(v))

    def _r(self, f):
        try:
            return open(os.path.join(self.path, f)).read().strip()
        except OSError as e:
            return f"?({e.strerror})"

    def on(self):
        self._w("bl_power", 0)
        if self._r("brightness") == "0":
            self._w("brightness", self._r("max_brightness"))
        return True

    def off(self):
        self._w("bl_power", 4)
        return True

    def status(self):
        return f"bl_power={self._r('bl_power')} brightness={self._r('brightness')}/{self._r('max_brightness')}"


class WaylandDisplay(Display):
    def __init__(self, tool, output):
        self.tool = tool
        self.output = output
        self.name = f"{tool} (output {output or 'auto'})"

    def _outputs(self):
        rc, out = _run(["wlr-randr"], env=_wayland_env())
        if rc != 0:
            return []
        return re.findall(r"^(\S+) \"", out, re.M)

    def _target(self):
        if self.output and self.output != "auto":
            return self.output
        outs = self._outputs()
        return outs[0] if outs else None

    def _do(self, state):
        tgt = self._target()
        if not tgt:
            log.warning("no Wayland output found (compositor not running yet?)")
            return False
        if self.tool == "wlopm":
            cmd = ["wlopm", f"--{state}", tgt]
        else:
            cmd = ["wlr-randr", "--output", tgt, f"--{state}"]
        rc, out = _run(cmd, env=_wayland_env())
        if rc != 0:
            log.warning("%s failed (rc=%s): %s", " ".join(cmd), rc, out)
            return False
        return True

    def on(self): return self._do("on")
    def off(self): return self._do("off")

    def status(self):
        env = _wayland_env()
        if self.tool == "wlopm":
            rc, out = _run(["wlopm"], env=env)
        else:
            rc, out = _run(["wlr-randr"], env=env)
            names = re.findall(r"^(\S+) \"", out, re.M)
            states = re.findall(r"Enabled: (\w+)", out)
            out = "; ".join(f"{n} enabled={e}" for n, e in zip(names, states))
        s = out.replace("\n", "; ") if rc == 0 else f"error: {out}"
        d = _drm_status()
        return f"{s} | {d}" if d else s


class XsetDisplay(Display):
    name = "xset dpms"

    def on(self): return _run(["xset", "dpms", "force", "on"], env=_wayland_env())[0] == 0
    def off(self): return _run(["xset", "dpms", "force", "off"], env=_wayland_env())[0] == 0
    def status(self): return _run(["xset", "q"], env=_wayland_env())[1].split("DPMS is")[-1].strip()


class VcgencmdDisplay(Display):
    name = "vcgencmd display_power"

    def on(self): return _run(["vcgencmd", "display_power", "1"])[0] == 0
    def off(self): return _run(["vcgencmd", "display_power", "0"])[0] == 0
    def status(self): return _run(["vcgencmd", "display_power"])[1]


def pick_display():
    m = DISPLAY_METHOD
    bl = None
    if BACKLIGHT_DEVICE != "auto":
        bl = BACKLIGHT_DEVICE if BACKLIGHT_DEVICE.startswith("/") else f"/sys/class/backlight/{BACKLIGHT_DEVICE}"
    else:
        devs = sorted(glob.glob("/sys/class/backlight/*"))
        bl = devs[0] if devs else None
    env = _wayland_env()
    has_wl = bool(env.get("WAYLAND_DISPLAY"))
    if m == "backlight" or (m == "auto" and bl and os.access(os.path.join(bl, "bl_power"), os.W_OK)):
        return BacklightDisplay(bl)
    if m == "wlopm" or (m == "auto" and shutil.which("wlopm") and has_wl):
        return WaylandDisplay("wlopm", OUTPUT_NAME)
    if m == "wlr-randr" or (m == "auto" and shutil.which("wlr-randr") and has_wl):
        return WaylandDisplay("wlr-randr", OUTPUT_NAME)
    if m == "xset" or (m == "auto" and shutil.which("xset") and os.path.exists("/tmp/.X11-unix/X0")):
        return XsetDisplay()
    if m == "auto" and shutil.which("wlopm"):
        # compositor not up yet (boot) - assume Wayland; commands retry later
        return WaylandDisplay("wlopm", OUTPUT_NAME)
    return VcgencmdDisplay()


# ------------------------- PIR sensor -------------------------
def find_gpiochip(line=None):
    """Return the gpiochip number that has a line named GPIO<line> (Pi 5 kernels number
    the RP1 chip 0, 4, or e.g. 11..16 depending on version)."""
    import lgpio
    line = PIR_GPIO if line is None else line
    chips = sorted(int(m.group(1)) for p in glob.glob("/dev/gpiochip*")
                   if (m := re.search(r"gpiochip(\d+)$", p)))
    for n in chips:
        try:
            h = lgpio.gpiochip_open(n)
        except Exception:  # noqa: BLE001
            continue
        try:
            info = lgpio.gpio_get_line_info(h, line)
            if any(isinstance(x, str) and x == f"GPIO{line}" for x in info):
                return n
        except Exception:  # noqa: BLE001
            pass
        finally:
            lgpio.gpiochip_close(h)
    return None


class Pir:
    """PIR input via lgpio directly (gpiozero 2.0.1's LGPIOFactory ignores its chip
    argument and only tries gpiochip4/0, which don't exist on this kernel)."""

    def __init__(self):
        self.lg = None
        self.h = None
        self.cb = None
        self.source = "disabled"
        self.edge = threading.Event()
        if not PIR_ENABLED:
            return
        try:
            import lgpio
            chip = find_gpiochip()
            if chip is None:
                raise RuntimeError(f"no gpiochip has a line named GPIO{PIR_GPIO}")
            flags = {"down": lgpio.SET_PULL_DOWN, "up": lgpio.SET_PULL_UP}.get(PIR_PULL, lgpio.SET_PULL_NONE)
            self.h = lgpio.gpiochip_open(chip)
            try:
                lgpio.gpio_claim_alert(self.h, PIR_GPIO, lgpio.RISING_EDGE, flags)
                self.cb = lgpio.callback(self.h, PIR_GPIO, lgpio.RISING_EDGE, lambda *a: self.edge.set())
                mode = "rising-edge alert + polling"
            except Exception:  # noqa: BLE001
                lgpio.gpio_claim_input(self.h, PIR_GPIO, flags)
                mode = "polling"
            self.lg = lgpio
            self.source = f"lgpio gpiochip{chip} line {PIR_GPIO} pull-{PIR_PULL} ({mode})"
        except Exception as e:  # noqa: BLE001
            if self.h is not None:
                try:
                    lgpio.gpiochip_close(self.h)
                except Exception:  # noqa: BLE001
                    pass
                self.h = None
            if shutil.which("pinctrl"):
                self.source = f"pinctrl polling GPIO{PIR_GPIO} (lgpio unavailable: {e})"
            else:
                self.source = f"unavailable ({e})"
                log.error("PIR unavailable: %s", e)

    def level(self):
        if self.lg is not None:
            try:
                return int(self.lg.gpio_read(self.h, PIR_GPIO))
            except Exception as e:  # noqa: BLE001
                log.warning("GPIO read failed: %s", e)
                return None
        if self.source.startswith("pinctrl"):
            rc, out = _run(["pinctrl", "lev", str(PIR_GPIO)])
            if rc == 0 and out.strip() in ("0", "1"):
                return int(out.strip())
        return None

    def close(self):
        if self.lg is not None:
            try:
                if self.cb is not None:
                    self.cb.cancel()
                self.lg.gpio_free(self.h, PIR_GPIO)
                self.lg.gpiochip_close(self.h)
            except Exception:  # noqa: BLE001
                pass
            self.lg = None


# ------------------------- input devices -------------------------
class Inputs:
    def __init__(self):
        import evdev  # noqa: F401
        self.evdev = evdev
        self.kinds = {k.strip() for k in WAKE_INPUTS.split(",") if k.strip()}
        self.exclude = [x.strip().lower() for x in INPUT_EXCLUDE.split(",") if x.strip()]
        self.devs = {}       # path -> (device, kind)
        self.grabbed = set()
        self.last_ev = {}
        self.last_scan = 0

    def classify(self, d):
        e = self.evdev.ecodes
        caps = d.capabilities()
        absc = caps.get(e.EV_ABS, [])
        abs_codes = {c[0] if isinstance(c, tuple) else c for c in absc}
        keys = set(caps.get(e.EV_KEY, []))
        rel = set(caps.get(e.EV_REL, []))
        if e.ABS_MT_POSITION_X in abs_codes or (e.ABS_X in abs_codes and e.BTN_TOUCH in keys):
            return "touch"
        if e.REL_X in rel:
            return "pointer"
        if e.KEY_A in keys and e.KEY_SPACE in keys:
            return "keyboard"
        return None

    def rescan(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_scan < INPUT_RESCAN_SECONDS:
            return
        self.last_scan = now
        for path in self.evdev.list_devices():
            if path in self.devs:
                continue
            try:
                d = self.evdev.InputDevice(path)
            except OSError:
                continue
            if any(x in d.name.lower() for x in self.exclude):
                d.close()
                continue
            kind = self.classify(d)
            if kind and kind in self.kinds:
                self.devs[path] = (d, kind)
                log.info("watching input %s: %s [%s]", path, d.name, kind)
            else:
                d.close()

    def drop(self, path, quiet=False):
        d, kind = self.devs.pop(path, (None, None))
        self.grabbed.discard(path)
        if d:
            if not quiet:
                log.info("input %s (%s) went away", path, d.name)
            try:
                d.close()
            except Exception:  # noqa: BLE001
                pass

    def fds(self):
        return {d.fd: p for p, (d, _) in self.devs.items()}

    def read(self, fd_path, ready):
        """Return list of (path, kind, event) for activity events."""
        e = self.evdev.ecodes
        out = []
        for fd in ready:
            path = fd_path.get(fd)
            if path not in self.devs:
                continue
            d, kind = self.devs[path]
            try:
                for ev in d.read():
                    if ev.type in (e.EV_KEY, e.EV_ABS, e.EV_REL):
                        out.append((path, kind, ev))
                        self.last_ev[path] = time.monotonic()
            except BlockingIOError:
                pass
            except OSError:
                self.drop(path)
        return out

    def grab_all(self):
        for path, (d, _) in list(self.devs.items()):
            if path in self.grabbed:
                continue
            try:
                d.grab()
                self.grabbed.add(path)
            except OSError as ex:
                log.debug("could not grab %s: %s", path, ex)

    def release_idle(self, force=False):
        """Ungrab devices once no keys/touches are held (so the waking touch isn't delivered)."""
        now = time.monotonic()
        for path in list(self.grabbed):
            d, _ = self.devs.get(path, (None, None))
            if d is None:
                self.grabbed.discard(path)
                continue
            try:
                held = d.active_keys()
            except OSError:
                held = []
            if force or (not held and now - self.last_ev.get(path, 0) > 0.3):
                try:
                    d.ungrab()
                except OSError:
                    pass
                self.grabbed.discard(path)

    def close(self):
        self.release_idle(force=True)
        for p in list(self.devs):
            self.drop(p, quiet=True)


# ------------------------- main logic -------------------------
class Controller:
    def __init__(self):
        self.display = pick_display()
        self.pir = Pir()
        try:
            self.inputs = Inputs()
        except ImportError as e:
            log.error("python3-evdev missing, touch wake disabled: %s", e)
            self.inputs = None
        self.screen_on = None
        self.last_activity = time.monotonic()
        self.prev_level = 0
        self.high_since = None
        self.stuck_logged = False
        self.pir_edges = collections.deque()   # monotonic times of recent PIR rising edges
        self.pir_confirmed = False             # current HIGH belongs to a confirmed motion event
        self.held_since = None                 # start of the current continuous HIGH (for CONFIRM_HIGH)
        self.running = True
        self.wake_req = threading.Event()

    def request_wake(self, *_):
        # signal handler: only set a flag, the main loop acts on it within POLL_INTERVAL
        self.wake_req.set()

    def external_wake(self, now):
        self.wake_req.clear()
        if WAKE_SIGNAL_HOLD > 0:
            # keep on for at least WAKE_SIGNAL_HOLD s, without extending a longer pending timer
            self.last_activity = max(self.last_activity, now - max(0, IDLE_TIMEOUT - WAKE_SIGNAL_HOLD))
        else:
            self.last_activity = now
        if self.screen_on is True:
            # state says ON, but re-assert in case something else (e.g. --off) blanked it
            self.display.on()
            log.info("external wake (SIGUSR1): screen already on, idle timer restarted")
        else:
            self.set_screen(True, "external wake (SIGUSR1)")

    def set_screen(self, on, reason):
        ok = self.display.on() if on else self.display.off()
        if ok:
            self.screen_on = on
            log.info("screen %s (%s) -> %s", "ON" if on else "OFF", reason, self.display.status())
            if self.inputs and SUPPRESS_WAKE_TOUCH:
                if on:
                    self.inputs.release_idle()
                else:
                    self.inputs.grab_all()
        return ok

    def activity(self, reason):
        self.last_activity = time.monotonic()
        if self.screen_on is not True:
            self.set_screen(True, reason)

    def tick_pir(self, now):
        lvl = self.pir.level()
        if lvl is None:
            return
        edge = self.pir.edge.is_set()
        self.pir.edge.clear()
        if (lvl and not self.prev_level) or edge:
            self.high_since = now
            self.stuck_logged = False
            if self.pir_edges and now - self.pir_edges[-1] < PIR_EDGE_DEDUP:
                pass  # same pulse seen twice (edge alert + level poll); already handled
            else:
                self.pir_edges.append(now)
                while self.pir_edges and now - self.pir_edges[0] > PIR_CONFIRM_WINDOW:
                    self.pir_edges.popleft()
                n = len(self.pir_edges)
                if PIR_CONFIRM_COUNT <= 1 or n >= PIR_CONFIRM_COUNT:
                    self.pir_confirmed = True
                    log.info("motion detected (GPIO%d rising edge, confirmed: %d edges in %gs)",
                             PIR_GPIO, n, PIR_CONFIRM_WINDOW)
                    self.activity("motion: GPIO%d rising edge (confirmed)" % PIR_GPIO)
                else:
                    self.pir_confirmed = False
                    log.info("PIR pulse ignored (unconfirmed, %d/%d edges in %gs)",
                             n, PIR_CONFIRM_COUNT, PIR_CONFIRM_WINDOW)
        if lvl:
            if self.high_since is None:
                self.high_since = now
            if self.held_since is None:
                self.held_since = now
            stuck = PIR_STUCK_HIGH_SECONDS > 0 and now - self.high_since > PIR_STUCK_HIGH_SECONDS
            if stuck and not self.stuck_logged:
                log.warning("PIR HIGH for >%ss - treating as stuck, no longer holding screen on", PIR_STUCK_HIGH_SECONDS)
                self.stuck_logged = True
            held = now - self.held_since
            if (PIR_CONFIRM_HIGH_SECONDS > 0 and not self.pir_confirmed and not stuck
                    and held >= PIR_CONFIRM_HIGH_SECONDS):
                self.pir_confirmed = True
                log.info("motion detected (GPIO%d confirmed (held HIGH %ds))", PIR_GPIO, int(held))
                self.activity("motion: GPIO%d confirmed (held HIGH %ds)" % (PIR_GPIO, int(held)))
            if PIR_HOLD_WHILE_HIGH and not stuck and self.pir_confirmed:
                self.last_activity = now
                if self.screen_on is False:
                    self.set_screen(True, "motion: GPIO%d HIGH" % PIR_GPIO)
        else:
            if self.prev_level:
                log.info("PIR went LOW")
            self.high_since = None
            self.held_since = None
            self.pir_confirmed = False
        self.prev_level = lvl

    def run(self):
        log.info("starting: method=%s, pir=%s, idle_timeout=%ss, hold_while_high=%s, stuck_after=%ss, "
                 "pir_confirm=%d edges in %gs or held HIGH >= %gs",
                 self.display.name, self.pir.source, IDLE_TIMEOUT, PIR_HOLD_WHILE_HIGH, PIR_STUCK_HIGH_SECONDS,
                 PIR_CONFIRM_COUNT, PIR_CONFIRM_WINDOW, PIR_CONFIRM_HIGH_SECONDS)
        if self.inputs:
            self.inputs.rescan(force=True)
            if not any(k == "touch" for _, k in self.inputs.devs.values()):
                log.warning("no touchscreen input device found yet (will keep rescanning every %ss)", INPUT_RESCAN_SECONDS)
        lvl = self.pir.level()
        log.info("initial PIR level: %s", lvl)
        self.prev_level = lvl or 0
        if lvl:
            self.high_since = time.monotonic()
        self.set_screen(True, "startup")
        while self.running:
            now = time.monotonic()
            if self.inputs:
                self.inputs.rescan()
                fdmap = self.inputs.fds()
                try:
                    ready, _, _ = select.select(list(fdmap), [], [], POLL_INTERVAL)
                except (OSError, ValueError):
                    ready = []
                    self.inputs.rescan(force=True)
                evs = self.inputs.read(fdmap, ready)
                if evs:
                    path, kind, _ = evs[0]
                    if self.screen_on is not True:
                        self.activity(f"{kind} on {self.inputs.devs.get(path, (None,))[0].name if path in self.inputs.devs else path}")
                    else:
                        self.last_activity = time.monotonic()
                if self.inputs.grabbed and self.screen_on:
                    self.inputs.release_idle()
                if self.screen_on is False and SUPPRESS_WAKE_TOUCH:
                    self.inputs.grab_all()   # grab newly plugged devices too
            else:
                time.sleep(POLL_INTERVAL)
            now = time.monotonic()
            if self.wake_req.is_set():
                self.external_wake(now)
            self.tick_pir(now)
            if self.screen_on is None:
                self.set_screen(True, "retry")
            elif self.screen_on and now - self.last_activity > IDLE_TIMEOUT:
                self.set_screen(False, f"idle {IDLE_TIMEOUT}s")

    def stop(self, *_):
        self.running = False

    def close(self):
        if self.inputs:
            self.inputs.close()
        if SCREEN_ON_AT_EXIT and self.screen_on is not True:
            self.display.on()
            log.info("screen ON (exit)")
        self.pir.close()


def run_test(seconds):
    print(f"== screen_control test ({seconds}s, no screen changes)")
    d = pick_display()
    print(f"display method : {d.name}")
    print(f"display status : {d.status()}")
    bl = glob.glob("/sys/class/backlight/*")
    print(f"backlight devs : {bl or 'none'}")
    env = _wayland_env()
    print(f"wayland        : XDG_RUNTIME_DIR={env.get('XDG_RUNTIME_DIR')} WAYLAND_DISPLAY={env.get('WAYLAND_DISPLAY')}")
    pir = Pir()
    print(f"PIR            : {pir.source}")
    try:
        inp = Inputs()
        inp.rescan(force=True)
        print("inputs         : " + (", ".join(f"{p}={dv.name}[{k}]" for p, (dv, k) in inp.devs.items()) or "none"))
        if not any(k == "touch" for _, k in inp.devs.values()):
            print("WARNING        : no touchscreen input device present")
    except ImportError as e:
        inp = None
        print(f"inputs         : evdev missing ({e})")
    end = time.monotonic() + seconds
    last_print = 0
    prev = None
    while time.monotonic() < end:
        now = time.monotonic()
        lvl = pir.level()
        if now - last_print >= 1 or lvl != prev:
            print(f"[{time.strftime('%H:%M:%S')}] GPIO{PIR_GPIO}={lvl}" + (" (CHANGED)" if prev is not None and lvl != prev else ""))
            last_print, prev = now, lvl
        if inp:
            inp.rescan()
            fdmap = inp.fds()
            ready, _, _ = select.select(list(fdmap), [], [], 0.2)
            for path, kind, ev in inp.read(fdmap, ready):
                print(f"[{time.strftime('%H:%M:%S')}] input {kind} {path}: {inp.evdev.categorize(ev)}")
        else:
            time.sleep(0.2)
    if inp:
        inp.close()
    pir.close()
    print("== test done")


def main():
    _apply_env_overrides()
    ap = argparse.ArgumentParser(description="PIR/touch screen power control")
    ap.add_argument("--test", nargs="?", const=15, type=float, metavar="SECS")
    ap.add_argument("--timeout", type=float, help="idle timeout seconds (overrides config)")
    ap.add_argument("--method", help="display method override")
    ap.add_argument("--on", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--wake", action="store_true", help="signal the running service to wake the screen")
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    global IDLE_TIMEOUT, DISPLAY_METHOD
    if a.timeout:
        IDLE_TIMEOUT = a.timeout
    if a.method:
        DISPLAY_METHOD = a.method
    fmt = "%(levelname)s %(message)s" if os.environ.get("JOURNAL_STREAM") else "%(asctime)s %(levelname)s %(message)s"
    logging.basicConfig(level=logging.DEBUG if a.debug else getattr(logging, LOG_LEVEL.upper(), logging.INFO),
                        format=fmt, stream=sys.stdout)
    if a.test is not None:
        return run_test(a.test)
    if a.wake:
        rc, out = _run(["systemctl", "show", "-p", "MainPID", "--value", SERVICE_NAME])
        pid = int(out) if rc == 0 and out.strip().isdigit() else 0
        if pid > 0:
            os.kill(pid, signal.SIGUSR1)
            print(f"sent SIGUSR1 to {SERVICE_NAME} (pid {pid})")
            return
        print(f"{SERVICE_NAME} not running; turning screen on directly")
        d = pick_display()
        print("on:", d.on())
        return
    if a.on or a.off or a.status:
        d = pick_display()
        if a.on:
            print("on:", d.on())
        if a.off:
            print("off:", d.off())
        print(f"{d.name}: {d.status()}")
        return
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)   # don't die if a wake arrives during startup
    c = Controller()
    signal.signal(signal.SIGUSR1, c.request_wake)
    signal.signal(signal.SIGTERM, c.stop)
    signal.signal(signal.SIGINT, c.stop)
    try:
        c.run()
    finally:
        c.close()
        log.info("stopped")


if __name__ == "__main__":
    main()
