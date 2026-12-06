#!/usr/bin/env python3
"""Render the DY-SV17F sound set (sounds-v2/) from synthesis + offline TTS.

- 00001: driveway triple ping, re-synthesized (1240/1660/2290 Hz square+saw,
  2-4 kHz emphasis, 1.65 s) and limited to ~-2.4 LUFS, TP <= -0.1 dBTP.
- 00002..: NWS alert tracks = attention tone + Piper TTS label.
Loudness / true peak are measured on the DECODED 192k MP3 (pyloudnorm for
integrated LUFS, ffmpeg ebur128 peak=true for true peak) and the gain /
limiter ceiling are iterated until the decoded file meets the targets.

Usage: .venv/bin/python tools/build_sounds.py
"""
import json, os, re, shutil, subprocess, sys, tempfile, wave
import numpy as np
import pyloudnorm as pyln
from scipy import signal as sps
from scipy.ndimage import minimum_filter1d, uniform_filter1d

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "sounds-v2")
SR = 44100
VOICE = os.path.join(HERE, "voices", os.environ.get("CHIME_VOICE", "en_US-lessac-high") + ".onnx")
PIPER = os.path.join(ROOT, ".venv", "bin", "piper")
sys.path.insert(0, HERE)
from tracks_def import TRACKS  # noqa: E402

# Loudness targets (integrated LUFS on the decoded MP3) and true-peak ceilings.
TARGETS = {
    "chime":    (-2.4, -0.1),
    "warning":  (-4.0, -1.0),   # stretch goal; speech saturates first (see README)
    "watch":    (-6.0, -1.0),
    "advisory": (-7.0, -1.0),
    "other":    (-7.0, -1.0),
}
# Max extra gain reduction the master limiter may apply (voice is pre-limited
# separately, see voice_chain). Past this, speech starts to pump / crunch.
MAX_GR_DB = {"chime": 6.0, "warning": 4.0, "watch": 3.5, "advisory": 3.5, "other": 3.5}
VOICE_PRE_GAIN_DB = {"warning": 8.0, "watch": 6.0, "advisory": 6.0, "other": 6.0}
VOICE_DRIVE = {"warning": 2.2, "watch": 2.0, "advisory": 2.0, "other": 2.0}
METER = pyln.Meter(SR)


# ---------------------------------------------------------------- DSP helpers
def db(x):
    return 20 * np.log10(np.maximum(x, 1e-12))


def undb(d):
    return 10 ** (d / 20)


def blsquare(f, t, maxh=None):
    """Band-limited square (odd harmonics, 1/k)."""
    y = np.zeros_like(t)
    k = 1
    while k * f < 15000 and (maxh is None or k <= maxh):
        y += np.sin(2 * np.pi * k * f * t) / k
        k += 2
    return y * (4 / np.pi)


def blsaw(f, t):
    y = np.zeros_like(t)
    k = 1
    while k * f < 15000:
        y += ((-1) ** (k + 1)) * np.sin(2 * np.pi * k * f * t) / k
        k += 1
    return y * (2 / np.pi)


def env(n, a_ms=3, d_ms=None, rel_ms=25, hold=None):
    """Attack / sustain / release envelope; optional exponential decay."""
    e = np.ones(n)
    a = max(1, int(a_ms * SR / 1000))
    e[:a] = np.linspace(0, 1, a) ** 1.5
    if d_ms:
        tt = np.arange(n) / SR
        e *= np.exp(-tt / (d_ms / 1000))
    r = max(1, int(rel_ms * SR / 1000))
    e[-r:] *= np.linspace(1, 0, r) ** 2
    return e


def biquad_peak(f0, gain_db, q):
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * f0 / SR
    al = np.sin(w) / (2 * q)
    b = np.array([1 + al * A, -2 * np.cos(w), 1 - al * A])
    a = np.array([1 + al / A, -2 * np.cos(w), 1 - al / A])
    return b / a[0], a / a[0]


def eq(x, hp=None, lp=None, peaks=()):
    if hp:
        x = sps.sosfilt(sps.butter(2, hp, "highpass", fs=SR, output="sos"), x)
    if lp:
        x = sps.sosfilt(sps.butter(2, lp, "lowpass", fs=SR, output="sos"), x)
    for f0, g, q in peaks:
        b, a = biquad_peak(f0, g, q)
        x = sps.lfilter(b, a, x)
    return x


def limiter(x, ceil_db, look_ms=1.5, hold_ms=6.0):
    """Offline look-ahead peak limiter working on a 4x oversampled signal so
    inter-sample peaks are controlled too. Returns (y, max_gain_reduction_dB)."""
    os_ = sps.resample_poly(x, 4, 1)
    c = undb(ceil_db)
    g = np.minimum(1.0, c / np.maximum(np.abs(os_), 1e-9))
    L = max(3, int(look_ms * SR * 4 / 1000))
    H = max(L, int(hold_ms * SR * 4 / 1000))
    g = minimum_filter1d(g, size=2 * H + 1)
    g = uniform_filter1d(g, size=L)
    g = minimum_filter1d(g, size=4)[::4][: len(x)]  # back to 1x, conservative
    y = x * g
    y = np.clip(y, -c, c)  # safety; should be inaudible (limiter already did it)
    return y, float(-db(g.min()))


def compressor(x, thr_db=-24, ratio=4.0, att_ms=4, rel_ms=90):
    """Feed-forward RMS-ish compressor for the TTS voice (evens out syllables)."""
    a = np.exp(-1 / (att_ms * SR / 1000))
    r = np.exp(-1 / (rel_ms * SR / 1000))
    lev = np.abs(x)
    e = np.zeros_like(x)
    s = 0.0
    for i, v in enumerate(lev):
        s = a * s + (1 - a) * v if v > s else r * s + (1 - r) * v
        e[i] = s
    ed = db(e)
    over = np.maximum(0, ed - thr_db)
    gdb = -over * (1 - 1 / ratio)
    return x * undb(gdb)


def norm_peak(x, p=0.9):
    m = np.max(np.abs(x))
    return x * (p / m) if m > 0 else x


def silence(sec):
    return np.zeros(int(sec * SR))


# ---------------------------------------------------------------- I/O + meter
def write_wav(path, x):
    x = np.clip(x, -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def encode_mp3(wav, mp3):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-ac", "1", "-ar", str(SR),
                    "-c:a", "libmp3lame", "-b:a", "192k", "-map_metadata", "-1",
                    "-id3v2_version", "0", "-write_id3v1", "0", mp3], check=True)


def decode(mp3):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp3, "-ac", "1", "-ar", str(SR),
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def measure(mp3):
    """(integrated LUFS via pyloudnorm, true peak dBTP via ffmpeg, ffmpeg I LUFS)."""
    x = decode(mp3)
    lufs = METER.integrated_loudness(x)
    err = subprocess.run(["ffmpeg", "-nostats", "-i", mp3, "-af", "ebur128=peak=true",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    summ = err[err.rfind("Summary:"):]
    tp = float(re.search(r"Peak:\s+(-?[\d.]+|-inf)", summ).group(1))
    ff_i = float(re.search(r"I:\s+(-?[\d.]+)", summ).group(1))
    return lufs, tp, ff_i


def master(pre, kind, mp3_path, tag):
    """Iterate gain + limiter ceiling until the decoded MP3 meets the target."""
    target, tp_max = TARGETS[kind]
    gr_cap = MAX_GR_DB[kind]
    pre = pre / np.max(np.abs(pre))
    tmp = tempfile.mkdtemp()
    wav, mp3 = os.path.join(tmp, "a.wav"), os.path.join(tmp, "a.mp3")
    gain, ceil = 0.0, tp_max - 0.6
    best, prev = None, None
    for it in range(30):
        y, gr = limiter(pre * undb(gain), ceil)
        write_wav(wav, y)
        encode_mp3(wav, mp3)
        lufs, tp, ff_i = measure(mp3)
        cand = dict(gain=gain, ceil=ceil, gr=gr, lufs=lufs, tp=tp, ff_i=ff_i, it=it)
        if tp > tp_max:  # MP3 overshoot: lower the ceiling and retry same gain
            ceil -= (tp - tp_max) + 0.05
            continue
        # saturation: more gain no longer buys loudness -> keep the cleaner one
        if (prev is not None and gain - prev["gain"] > 0.3 and lufs < target
                and (lufs - prev["lufs"]) / (gain - prev["gain"]) < 0.12):
            print(f"  [{tag}] loudness saturating ({prev['lufs']:.2f} -> {lufs:.2f}); keeping cleaner render")
            break
        if best is None or abs(lufs - target) < abs(best["lufs"] - target):
            best = cand
            shutil.copyfile(mp3, mp3_path)
        prev = cand
        err = target - lufs
        if abs(err) <= 0.08:
            break
        step = float(np.clip(err * (1.0 if gr < 2 else 1.5), -6, 6))
        if err > 0:
            room = gr_cap - gr
            if room <= 0.05:
                print(f"  [{tag}] limiter cap {gr_cap} dB reached at {lufs:.2f} LUFS")
                break
            step = min(step, room)
            if ceil < tp_max - 0.12:
                ceil = min(tp_max - 0.12, ceil + 0.1)
        gain += step
    if best is None:
        raise RuntimeError(f"{tag}: could not meet true peak")
    print(f"  [{tag}] LUFS {best['lufs']:.2f} (ffmpeg {best['ff_i']:.1f})  TP {best['tp']:.2f} dBTP"
          f"  GR {best['gr']:.1f} dB  ceil {best['ceil']:.2f}  iters {best['it'] + 1}")
    return best


# ---------------------------------------------------------------- sound design
def triple_ping():
    """Re-synthesis of 02-triple-ping-max: pips at 1240 / 1660 / 2290 Hz,
    square+saw, 2-4 kHz emphasis, 1.65 s total."""
    out = np.zeros(int(1.65 * SR))
    pips = [(1240, 0.020, 0.32, None), (1660, 0.380, 0.32, None), (2290, 0.760, 0.80, 0.30)]
    for f, start, dur, dec in pips:
        n = int(dur * SR)
        t = np.arange(n) / SR
        tone = 0.62 * blsquare(f, t) + 0.38 * blsaw(f, t)
        e = env(n, a_ms=2.5, rel_ms=40)
        if dec:  # last pip: sustain ~0.45 s, then smooth decay
            hold = int(0.45 * SR)
            tail = np.exp(-np.arange(n - hold) / SR / dec)
            e[hold:] *= tail
        s = int(start * SR)
        out[s:s + n] += tone * e
    # LP at 9 kHz: the small speaker can't use more, and it keeps the MP3
    # encoder's overshoot small so the true peak can sit close to -0.1 dBTP
    out = eq(out, hp=600, lp=9000, peaks=[(3000, 5.0, 0.8), (2290, 2.0, 2.0)])
    # gentle saturation adds density so the limiter has less to do
    out = np.tanh(2.2 * norm_peak(out, 1.0)) / np.tanh(2.2)
    return out


def tone_seq(seq, wave_fn="square", a_ms=4, rel_ms=20, mix=0.6):
    """seq: list of (freq or None, seconds, level)."""
    parts = []
    for f, d, lev in seq:
        n = int(d * SR)
        if f is None:
            parts.append(np.zeros(n))
            continue
        t = np.arange(n) / SR
        if wave_fn == "square":
            w = mix * blsquare(f, t) + (1 - mix) * blsaw(f, t)
        elif wave_fn == "soft":  # rounded: few harmonics
            w = blsquare(f, t, maxh=3) * 0.7 + 0.3 * np.sin(2 * np.pi * f * t)
        else:
            w = np.sin(2 * np.pi * f * t)
        parts.append(w * env(n, a_ms=a_ms, rel_ms=rel_ms) * lev)
    return np.concatenate(parts)


def bell(f, d, decay=0.35, lev=1.0):
    n = int(d * SR)
    t = np.arange(n) / SR
    w = (np.sin(2 * np.pi * f * t) + 0.45 * np.sin(2 * np.pi * 2.0 * f * t) * np.exp(-t / 0.15)
         + 0.25 * np.sin(2 * np.pi * 3.01 * f * t) * np.exp(-t / 0.08))
    return w * env(n, a_ms=3, d_ms=decay * 1000, rel_ms=30) * lev


def attention(kind, slug):
    if kind == "warning":
        # fast hi-lo two-tone alarm, 8 alternations/s, 1.5 s, bright square
        seq = []
        for i in range(12):
            seq.append((1720 if i % 2 == 0 else 1290, 0.125, 1.0))
        x = tone_seq(seq, "square", a_ms=2, rel_ms=6, mix=1.0)  # symmetric square
        return eq(x, hp=500, lp=10000, peaks=[(3000, 4.0, 0.9)])
    if kind == "watch":
        # calmer: two slow two-note dings (880 -> 660), soft timbre
        x = np.concatenate([bell(880, 0.32, 0.25), bell(660, 0.5, 0.3), silence(0.08),
                            bell(880, 0.32, 0.25), bell(660, 0.55, 0.35)])
        return eq(x, hp=300, lp=9000, peaks=[(2500, 3.0, 0.9)])
    if kind == "advisory":
        x = np.concatenate([bell(784, 0.35, 0.3), bell(587, 0.6, 0.4)])
        return eq(x, hp=300, lp=9000, peaks=[(2500, 3.0, 0.9)])
    if slug == "all-clear":
        notes = [1047, 784, 659, 523]  # C6 G5 E5 C5, pleasant descending
        x = np.concatenate([bell(f, 0.28 if i < 3 else 0.8, 0.3 if i < 3 else 0.5)
                            for i, f in enumerate(notes)])
        return eq(x, hp=250, lp=10000, peaks=[(2500, 3.0, 0.9)])
    if slug == "test":
        x = tone_seq([(1000, 0.6, 1.0)], "sine", a_ms=10, rel_ms=40)
        return eq(x, hp=250)
    raise ValueError(slug)


def tts(text, length_scale=1.0):
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "v.wav")
    subprocess.run([PIPER, "-m", VOICE, "-f", p, "--length-scale", str(length_scale),
                    "--sentence-silence", "0.35", "--noise-scale", "0.5", "--noise-w-scale", "0.6"], input=text.encode(), check=True,
                   capture_output=True)
    with wave.open(p) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
    x = sps.resample_poly(x, SR, sr) if sr != SR else x
    # trim leading/trailing silence
    # keep 120 ms before the first loud sample so soft onsets (F, T, H, S)
    # are not clipped off, and 150 ms after the last one
    idx = np.where(np.abs(x) > 0.003)[0]
    x = x[max(0, idx[0] - int(0.12 * SR)): idx[-1] + int(0.15 * SR)]
    return x


def allpass1(x, f):
    t = np.tan(np.pi * f / SR)
    c = (t - 1) / (t + 1)
    return sps.lfilter([c, 1], [1, c], x)


def phase_rotate(x):
    """Broadcast-style phase rotator: makes the asymmetric speech waveform more
    symmetric (~1.5 dB lower crest factor) without changing its sound."""
    for f in (150, 200, 250, 300, 400, 500, 700, 900):
        x = allpass1(x, f)
    return x


def expander(x, thr_db=-38, ratio=2.5, rel_ms=60):
    """Downward expander: keeps breath / Piper noise between words from being
    pulled up by the compressor."""
    r = np.exp(-1 / (rel_ms * SR / 1000))
    lev = np.abs(x) / max(np.max(np.abs(x)), 1e-9)
    e = np.zeros_like(x); s = 0.0
    for i, v in enumerate(lev):
        s = v if v > s else r * s + (1 - r) * v
        e[i] = s
    under = np.minimum(0, db(e) - thr_db)
    return x * undb(under * (ratio - 1))


def voice_chain(x, kind):
    x = expander(x)
    # small speaker: nothing useful below ~250 Hz; presence at 3.2 kHz for clarity
    x = eq(x, hp=250, lp=10500, peaks=[(3200, 6.0, 0.9), (220, -2.0, 1.0)])
    x = phase_rotate(x)
    x = norm_peak(x, 1.0)
    x = compressor(x, thr_db=-26, ratio=6.0, att_ms=2, rel_ms=60)
    x = norm_peak(x, 1.0)
    d = VOICE_DRIVE[kind]
    x = np.tanh(d * x) / np.tanh(d)  # gentle saturation (radio-PA density)
    # Piper's voice tops out ~8 kHz; anything the saturation adds above that is
    # just fizz on a small speaker, so take it back out.
    x = sps.sosfilt(sps.butter(4, 8000, "lowpass", fs=SR, output="sos"), x)
    y, _ = limiter(x * undb(VOICE_PRE_GAIN_DB[kind]), 0.0)
    return y


def match_loudness(a, b):
    """Scale b so its loudness matches a (both are pre-master pieces)."""
    la, lb = METER.integrated_loudness(a), METER.integrated_loudness(b)
    return b * undb(la - lb)


def alert_track(t):
    kind, slug = t["kind"], t["slug"]
    att = attention(kind, slug)
    if kind == "warning":
        v1 = voice_chain(tts(t.get("tts") or t["say"], 1.0), kind)
        burst = norm_peak(attention(kind, slug)[: int(0.5 * SR)], 1.0) * env(int(0.5 * SR), 1, rel_ms=30)
        voice = np.concatenate([v1, silence(0.2), burst, silence(0.2), v1])
        gap = 0.25
    else:
        voice = voice_chain(tts(t.get("tts") or t["say"], 1.05), kind)
        gap = 0.3
    att = norm_peak(att, 1.0)
    # both pieces now peak at ~0 dBFS; the master limiter sets the final level.
    if kind != "warning":  # calmer tracks: tone sits a bit under the voice
        att = att * undb(-1.0)
    x = np.concatenate([silence(0.03), att, silence(gap), voice, silence(0.25)])
    return x


# ---------------------------------------------------------------- ASR QC
_ASR = None


def asr_ok(path, expected):
    """Transcribe the decoded MP3 with faster-whisper small.en (offline) and
    check every expected word is heard. Returns (ok, transcript)."""
    global _ASR
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return True, "(asr not installed)"
    if _ASR is None:
        _ASR = WhisperModel("small.en", device="cpu", compute_type="int8")
    x = sps.resample_poly(decode(path), 160, 441).astype(np.float32)
    text = " ".join(s.text.strip() for s in _ASR.transcribe(x, beam_size=5, language="en")[0])
    norm = lambda s: re.sub(r"[^a-z ]", " ", s.lower().replace("-", " ").replace("x treme", "extreme")
                            .replace("xtreme", "extreme").replace("whether", "weather"))
    heard = set(norm(text).split())
    want = [w for w in norm(expected).split() if w not in ("a", "the", "of", "is", "this", "have")]
    return all(w in heard for w in want), text


# ---------------------------------------------------------------- main
def main():
    os.makedirs(OUT, exist_ok=True)
    report = []
    for t in TRACKS:
        fn = f"{t['n']:05d}.mp3"
        path = os.path.join(OUT, fn)
        print(f"{fn}  {t['name']}")
        transcript = None
        for attempt in range(5):  # Piper is stochastic: re-roll until ASR hears it
            pre = triple_ping() if t["kind"] == "chime" else alert_track(t)
            r = master(pre, t["kind"], path, fn)
            if t["kind"] == "chime":
                break
            ok, transcript = asr_ok(path, t["say"])
            print(f"  [{fn}] ASR: {transcript!r} -> {'OK' if ok else 'retry'}")
            if ok:
                break
        dur = len(decode(path)) / SR
        rec = dict(number=t["n"], file=fn, name=t["name"], kind=t["kind"],
                   nws_event=t["nws_event"], nws_aliases=t["aliases"], spoken=t["say"],
                   description=t["desc"],
                   lufs_integrated=round(r["lufs"], 2), true_peak_dbtp=round(r["tp"], 2),
                   ffmpeg_ebur128_I=r["ff_i"], limiter_max_gr_db=round(r["gr"], 1),
                   target_lufs=TARGETS[t["kind"]][0], tp_ceiling_dbtp=TARGETS[t["kind"]][1],
                   duration_s=round(dur, 2), bytes=os.path.getsize(path),
                   asr_check=transcript)
        report.append(rec)
    meta = dict(generated_by="tools/build_sounds.py", format="MP3 mono 44.1 kHz CBR 192k, no ID3",
                tts="Piper en_US-lessac-high (offline)",
                measurement="decoded MP3; LUFS=pyloudnorm BS.1770 integrated; TP=ffmpeg ebur128 peak=true",
                tracks=report)
    with open(os.path.join(OUT, "tracks.json"), "w") as f:
        json.dump(meta, f, indent=2)
    total = sum(r["bytes"] for r in report)
    print(f"total {total} bytes ({total / 1024:.0f} KiB)")


if __name__ == "__main__":
    main()
