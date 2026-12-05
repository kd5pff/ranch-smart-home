#!/usr/bin/env python3
"""240x240 layout preview using official fēnix 5 Plus font heights from
~/.Garmin/ConnectIQ/Devices/fenix5plus/simulator.json (same FNT_FENIX5_*
files as the fenix 5: xtiny/tiny 26 px, numberHot 52 px).

Demo layout values, not a device reading and not a surveyed place.
Clock, battery, heart rate, steps, elevation, and barometer are round figures.
Sunrise 7:16 and sunset 5:16 are the example coordinates 35.0000, -97.0000
(America/Chicago) on 29 Nov 2026, rounded to the minute. Text is top-aligned inside each
getFontHeight() band, the same way Connect IQ drawText works without
VCENTER.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "layout-preview.png"
OUT_2X = ROOT / "layout-preview-2x.png"
SIM = Path.home() / ".Garmin/ConnectIQ/Devices/fenix5plus/simulator.json"

BG = (0x00, 0x00, 0x00)
BRASS = (0xFF, 0xAA, 0x55)
GREEN = (0xAA, 0xFF, 0xAA)
GREEN_HI = (0xAA, 0xFF, 0x55)
TEXT = (0xFF, 0xFF, 0xFF)
CREAM = (0xFF, 0xFF, 0xAA)
MUTED = (0xAA, 0xAA, 0xAA)
DARK_BRASS = (0xAA, 0x55, 0x00)
LINE = (0x55, 0x55, 0x55)
HEART = (0xFF, 0x55, 0x55)

FONT_RC = Path("/usr/share/fonts/truetype/sand-box/google/Roboto Condensed/RobotoCondensed-VariableFont_wght.ttf")
FONT_BC = Path("/usr/share/fonts/truetype/sand-box/google/Barlow Condensed/BarlowCondensed-Medium.ttf")

H_ROW = 26
H_TIME = 52
SIZE = 240
CX = SIZE // 2

BAT = 50
HR = 60
DATE = "SUN 29 NOV"
TIME = "12:00"
STATUS = "SET KEY"
MESH = "--"
GATE = "--"
ELEV = "1000 ft"
BARO = "29.92 in"
RISE = "7:16"
STEPS = "5,000"
SET = "5:16"


def load_fonts():
    row = ImageFont.truetype(str(FONT_RC), H_ROW)
    try:
        row.set_variation_by_name("Regular")
    except Exception:
        pass
    time_f = ImageFont.truetype(str(FONT_BC), H_TIME)
    return row, time_f


def text_w(draw, text, font):
    b = draw.textbbox((0, 0), text, font=font, anchor="lt")
    return b[2] - b[0]


def text_box(draw, xy, text, font, anchor="lt"):
    b = draw.textbbox(xy, text, font=font, anchor=anchor)
    return b


def row_left(y, row_h):
    r = SIZE / 2 - 10
    mid = y + row_h / 2
    dy = mid - SIZE / 2
    v = r * r - dy * dy
    if v <= 0:
        return SIZE / 2
    return SIZE / 2 - math.sqrt(v)


def row_right(y, row_h):
    return SIZE - row_left(y, row_h)


def moon_phase_index(year, month, day):
    import datetime

    syn = 29.53058867
    new_moon = 947182440
    dt = datetime.datetime(year, month, day, 12, 0, 0)
    unix = (dt - datetime.datetime(1970, 1, 1)).total_seconds()
    age = ((unix - new_moon) / 86400.0) % syn
    if age < 0:
        age += syn
    return int(math.floor(age / syn * 8.0 + 0.5)) % 8


def draw_moon(draw, cx, cy, r, idx):
    bbox = [cx - r, cy - r, cx + r, cy + r]
    if idx == 0:
        draw.ellipse(bbox, outline=BRASS, width=1)
        return
    if idx == 4:
        draw.ellipse(bbox, fill=CREAM, outline=BRASS, width=1)
        return
    if idx in (5, 3):
        draw.ellipse(bbox, fill=CREAM)
        off = r if idx == 5 else -r
        draw.ellipse([cx + off - r, cy - r, cx + off + r, cy + r], fill=BG)
        draw.ellipse(bbox, outline=BRASS, width=1)
        return
    if idx == 2:
        draw.pieslice(bbox, -90, 90, fill=CREAM, outline=BRASS)
        return
    if idx == 6:
        draw.pieslice(bbox, 90, 270, fill=CREAM, outline=BRASS)
        return
    draw.ellipse(bbox, outline=BRASS, width=1)


def draw_battery(draw, cx, cy, pct):
    bw, bh = 16, 8
    left, top = cx - bw / 2, cy - bh / 2
    draw.rectangle([left, top, left + bw - 2, top + bh], outline=BRASS)
    draw.rectangle([left + bw - 2, cy - 2, left + bw, cy + 2], fill=BRASS)
    inner = ((bw - 6) * pct) / 100
    if inner > 0:
        draw.rectangle([left + 2, top + 2, left + 2 + inner, top + bh - 2], fill=GREEN)


def draw_heart(draw, cx, cy):
    draw.ellipse([cx - 4, cy - 3, cx, cy + 1], fill=HEART)
    draw.ellipse([cx, cy - 3, cx + 4, cy + 1], fill=HEART)
    draw.polygon([(cx - 4, cy), (cx, cy + 5), (cx + 4, cy)], fill=HEART)


def draw_phone(draw, cx, cy, on=True):
    col = GREEN if on else LINE
    draw.rounded_rectangle([cx - 4, cy - 6, cx + 4, cy + 6], radius=1, outline=col)
    draw.line([cx - 2, cy + 4, cx + 2, cy + 4], fill=col)
    if on:
        draw.ellipse([cx - 1, cy - 4, cx + 1, cy - 2], fill=col)


def draw_wifi(draw, cx, cy, on=True):
    col = GREEN if on else LINE
    draw.arc([cx - 6, cy - 2, cx + 6, cy + 10], start=200, end=340, fill=col, width=1)
    draw.arc([cx - 4, cy, cx + 4, cy + 8], start=200, end=340, fill=col, width=1)
    draw.ellipse([cx - 1, cy + 3, cx + 1, cy + 5], fill=col)


def render():
    sim = json.loads(SIM.read_text())
    names = {f["name"]: f["filename"] for f in sim["fonts"][0]["fonts"]}
    assert "26PX" in names["xtiny"] and "26PX" in names["tiny"]
    assert "52PX" in names["numberHot"]

    row_f, time_f = load_fonts()
    im = Image.new("RGB", (SIZE, SIZE), BG)
    d = ImageDraw.Draw(im)

    d.ellipse([2, 2, 237, 237], outline=DARK_BRASS, width=2)
    d.ellipse([3, 3, 236, 236], outline=BRASS, width=1)
    d.rectangle([CX - 2, 5, CX + 2, 10], fill=BRASS)

    bands = []  # (name, y0, y1)
    glyphs = []  # (name, x0, y0, x1, y1)

    def add_band(name, y, h):
        bands.append((name, y, y + h))

    def add_glyph(name, box):
        glyphs.append((name, box[0], box[1], box[2], box[3]))

    top_inset, bot_inset = 12, 12
    y = top_inset

    # --- top: battery / HR ---
    left, right = row_left(y, H_ROW), row_right(y, H_ROW)
    midy = y + H_ROW / 2
    draw_battery(d, left + 8, midy, BAT)
    bat = f"{BAT}%"
    d.text((left + 18, y), bat, font=row_f, fill=TEXT, anchor="lt")
    add_glyph("bat", text_box(d, (left + 18, y), bat, row_f, "lt"))
    hr = str(HR)
    hw = text_w(d, hr, row_f)
    d.text((right, y), hr, font=row_f, fill=TEXT, anchor="rt")
    add_glyph("hr", text_box(d, (right, y), hr, row_f, "rt"))
    draw_heart(d, right - hw - 8, midy)
    add_band("top", y, H_ROW)
    y += H_ROW + 1

    # --- date + moon ---
    tw = text_w(d, DATE, row_f)
    r = 6
    gap = 5
    date_left = CX - (tw + gap + 2 * r) / 2
    d.text((date_left, y), DATE, font=row_f, fill=BRASS, anchor="lt")
    add_glyph("date", text_box(d, (date_left, y), DATE, row_f, "lt"))
    idx = moon_phase_index(2026, 11, 29)
    mx, my = date_left + tw + gap + r, y + H_ROW / 2
    draw_moon(d, mx, my, r, idx)
    add_glyph("moon", (mx - r, my - r, mx + r, my + r))
    row_l, row_r = row_left(y, H_ROW), row_right(y, H_ROW)
    moon_r = mx + r
    if row_l + 8 < date_left - 2:
        px, py = row_l + 6, y + H_ROW / 2
        draw_phone(d, px, py, True)
        add_glyph("phone", (px - 5, py - 7, px + 5, py + 7))
    if row_r - 7 > moon_r + 3:
        wx, wy = row_r - 5, y + H_ROW / 2
        draw_wifi(d, wx, wy, True)
        add_glyph("wifi", (wx - 6, wy - 6, wx + 6, wy + 6))
    add_band("date", y, H_ROW)
    y += H_ROW + 2

    # --- time + sun times in the same 52 px band ---
    d.text((CX, y), TIME, font=time_f, fill=CREAM, anchor="mt")
    add_glyph("time", text_box(d, (CX, y), TIME, time_f, "mt"))
    time_w = text_w(d, TIME, time_f)
    sy = y + (H_TIME - H_ROW) / 2
    sleft, sright = row_left(sy, H_ROW), row_right(sy, H_ROW)
    time_l, time_r = CX - time_w / 2, CX + time_w / 2
    # Sunrise/sunset are omitted when unknown ("--:--"), same as the watch face.
    if RISE != "--:--":
        rise_w = text_w(d, RISE, row_f)
        if sleft + rise_w + 4 <= time_l:
            d.text((sleft, sy), RISE, font=row_f, fill=MUTED, anchor="lt")
            add_glyph("rise", text_box(d, (sleft, sy), RISE, row_f, "lt"))
    if SET != "--:--":
        set_w = text_w(d, SET, row_f)
        if time_r + 4 + set_w <= sright:
            d.text((sright, sy), SET, font=row_f, fill=MUTED, anchor="rt")
            add_glyph("set", text_box(d, (sright, sy), SET, row_f, "rt"))
    add_band("time", y, H_TIME)
    y += H_TIME + 3

    # --- status (SET KEY alone) ---
    d.text((CX, y), STATUS, font=row_f, fill=MUTED, anchor="mt")
    add_glyph("status", text_box(d, (CX, y), STATUS, row_f, "mt"))
    add_band("status", y, H_ROW)
    y += H_ROW + 2

    # --- mesh / gate one line ---
    left, right = row_left(y, H_ROW), row_right(y, H_ROW)
    mesh = f"MESH {MESH}"
    gate = f"GATE {GATE}"
    mw = text_w(d, mesh, row_f)
    gw = text_w(d, gate, row_f)
    d.text((left, y), "MESH", font=row_f, fill=BRASS, anchor="lt")
    mlw = text_w(d, "MESH ", row_f)
    d.text((left + mlw, y), MESH, font=row_f, fill=MUTED, anchor="lt")
    add_glyph("mesh", text_box(d, (left, y), mesh, row_f, "lt"))
    glw = text_w(d, "GATE ", row_f)
    d.text((right - gw, y), "GATE", font=row_f, fill=BRASS, anchor="lt")
    d.text((right - gw + glw, y), GATE, font=row_f, fill=MUTED, anchor="lt")
    add_glyph("gate", text_box(d, (right, y), gate, row_f, "rt"))
    add_band("mesh", y, H_ROW)
    y += H_ROW + 2

    # --- elev / baro ---
    left, right = row_left(y, H_ROW), row_right(y, H_ROW)
    d.text((left, y), ELEV, font=row_f, fill=TEXT, anchor="lt")
    add_glyph("elev", text_box(d, (left, y), ELEV, row_f, "lt"))
    d.text((right, y), BARO, font=row_f, fill=TEXT, anchor="rt")
    add_glyph("baro", text_box(d, (right, y), BARO, row_f, "rt"))
    add_band("elev", y, H_ROW)
    y += H_ROW + 2

    # --- steps, pinned near bottom ---
    bot_y = SIZE - bot_inset - H_ROW
    if bot_y < y:
        bot_y = y
    d.text((CX, bot_y), STEPS, font=row_f, fill=CREAM, anchor="mt")
    add_glyph("steps", text_box(d, (CX, bot_y), STEPS, row_f, "mt"))
    add_band("steps", bot_y, H_ROW)

    v_overlaps = []
    for i, a in enumerate(bands):
        for b in bands[i + 1 :]:
            if a[2] > b[1] and b[2] > a[1]:
                v_overlaps.append((a[0], b[0], a[1], a[2], b[1], b[2]))

    g_overlaps = []
    for i, a in enumerate(glyphs):
        for b in glyphs[i + 1 :]:
            if a[3] > b[1] and b[3] > a[1] and a[4] > b[2] and b[4] > a[2]:
                g_overlaps.append((a[0], b[0]))

    # Ink-pixel check comes after the circular mask is applied, below.
    chord_overflow = []

    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, SIZE - 1, SIZE - 1), fill=255)
    im = im.convert("RGBA")
    im.putalpha(mask)

    def snap(c):
        return min((0x00, 0x55, 0xAA, 0xFF), key=lambda k: abs(k - c))

    px = im.load()
    for yy in range(SIZE):
        for xx in range(SIZE):
            r_, g, b, a = px[xx, yy]
            if a < 16:
                px[xx, yy] = (0, 0, 0, 0)
            else:
                px[xx, yy] = (snap(r_), snap(g), snap(b), 255)

    # Any opaque pixel outside the inner bezel (r = 116) is a real clip.
    r_safe = SIZE / 2 - 4
    r2 = r_safe * r_safe
    ink_out = 0
    for yy in range(SIZE):
        for xx in range(SIZE):
            a = px[xx, yy][3]
            if a < 16:
                continue
            dx, dy = xx - CX, yy - SIZE / 2
            if dx * dx + dy * dy > r2:
                ink_out += 1
    # The bezel stroke lives at r≈117–120, so it is expected outside r=116.
    # Flag only content that sits in the gap between the layout inset and the bezel.
    gap = 0
    for yy in range(SIZE):
        for xx in range(SIZE):
            a = px[xx, yy][3]
            if a < 16:
                continue
            dx, dy = xx - CX, yy - SIZE / 2
            r2p = dx * dx + dy * dy
            if 113 * 113 < r2p <= 116 * 116:
                # ignore 12 o'clock pip
                if yy <= 12 and abs(xx - CX) <= 3:
                    continue
                gap += 1
    chord_overflow = [("ink_in_bezel_gap", gap, 0)] if gap else []
    print("opaque pixels outside r=116 (includes bezel):", ink_out)

    im.save(OUT)
    im.resize((480, 480), Image.Resampling.NEAREST).save(OUT_2X)
    print("bands:")
    for name, y0, y1 in bands:
        print(f"  {name:8s}  y={y0:6.1f}..{y1:6.1f}  h={y1-y0:.0f}")
    print("glyph boxes:")
    for name, x0, y0, x1, y1 in glyphs:
        print(f"  {name:8s}  ({x0:.1f},{y0:.1f})-({x1:.1f},{y1:.1f})")
    print("vertical band overlaps:", v_overlaps or "none")
    print("glyph overlaps:", g_overlaps or "none")
    print("chord overflow:", chord_overflow or "none")
    print("wrote", OUT, OUT.stat().st_size)
    print("wrote", OUT_2X, OUT_2X.stat().st_size)
    names = {g[0] for g in glyphs}
    if RISE != "--:--" and "rise" not in names:
        raise SystemExit("sunrise was not placed (would overflow the time band)")
    if SET != "--:--" and "set" not in names:
        raise SystemExit("sunset was not placed (would overflow the time band)")
    if v_overlaps or g_overlaps:
        raise SystemExit("preview still has overlaps")


if __name__ == "__main__":
    render()
