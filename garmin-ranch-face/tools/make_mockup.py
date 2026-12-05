#!/usr/bin/env python3
"""Render the Ranch Fenix 5 watch-face mockup at 240x240 and 2x.

Uses the official fēnix 5 64-color MIP palette (2-bit per channel).
All on-face values are SAMPLE data — see SAMPLE dict and README.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT_1X = ROOT / "mockup.png"
OUT_2X = ROOT / "mockup-2x.png"
ICON = ROOT / "resources" / "drawables" / "launcher_icon.png"

# Official Garmin 64-color MIP palette (0x00/55/AA/FF per channel)
PALETTE = [
    (r, g, b)
    for r in (0x00, 0x55, 0xAA, 0xFF)
    for g in (0x00, 0x55, 0xAA, 0xFF)
    for b in (0x00, 0x55, 0xAA, 0xFF)
]

# Ranch palette, snapped to MIP colors
BG = (0x00, 0x00, 0x00)
BRASS = (0xFF, 0xAA, 0x55)       # #E4C79A -> 0xFFAA55
GREEN = (0xAA, 0xFF, 0xAA)       # #D7F0A8 -> 0xAAFFAA
GREEN_HI = (0xAA, 0xFF, 0x55)    # punchier value green
TEXT = (0xFF, 0xFF, 0xFF)
CREAM = (0xFF, 0xFF, 0xAA)       # warm cream for the time
MUTED = (0xAA, 0xAA, 0xAA)
LINE = (0x55, 0x55, 0x55)
DARK_BRASS = (0xAA, 0x55, 0x00)
FAULT = (0xFF, 0xAA, 0xAA)

FONT_DIR_SSP = Path("/usr/share/fonts/truetype/sand-box/custom/Source Sans Pro")
FONT_DIR_BC = Path("/usr/share/fonts/truetype/sand-box/google/Barlow Condensed")

# --- SAMPLE DATA (not live) -------------------------------------------------
# Example figures for the mockup, not a surveyed place. Sunrise and sunset
# are 35.0000, -97.0000 (America/Chicago) on 25 Nov 2026, rounded to the minute.
# Weather, elevation, steps, heart rate, and battery are sample values.
# Mesh and gate lines are placeholders. Moon phase is computed for 25 Nov 2026.
SAMPLE = {
    "time": "20:29",
    "dow": "WED",
    "day": "25",
    "mon": "NOV",
    "battery": 81,
    "hr": 94,
    "temp_f": 39,
    "wind": 8,
    "gust": 19,
    "rain": "0.01",
    "age": "3m",
    "mesh_from": "RANCH",
    "mesh_text": "afternoon check",
    "nodes": 7,
    "gate": "CLOSED",
    "sunrise": "7:12",
    "sunset": "17:18",
    "steps": "3,693",
    "elev_ft": 787,
    "baro_inhg": "29.14",
    "moon_year": 2026,
    "moon_month": 11,
    "moon_day": 25,
}

SCALE = 4  # render at 960, downscale to 240, then quantize
SIZE = 240 * SCALE


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size * SCALE)


def F_time():
    return font(FONT_DIR_BC / "BarlowCondensed-Light.ttf", 64)


def F_temp():
    return font(FONT_DIR_BC / "BarlowCondensed-Light.ttf", 28)


def F_value():
    return font(FONT_DIR_SSP / "SourceSansPro-Regular.ttf", 14)


def F_value_sm():
    return font(FONT_DIR_SSP / "SourceSansPro-Regular.ttf", 13)


def F_label():
    return font(FONT_DIR_SSP / "SourceSansPro-Semibold.ttf", 9)


def F_date():
    return font(FONT_DIR_SSP / "SourceSansPro-Semibold.ttf", 11)


def F_tiny():
    return font(FONT_DIR_SSP / "SourceSansPro-Regular.ttf", 10)


def F_steps():
    return font(FONT_DIR_SSP / "SourceSansPro-Semibold.ttf", 13)


def text_size(draw: ImageDraw.ImageDraw, text: str, fnt) -> tuple[int, int]:
    b = draw.textbbox((0, 0), text, font=fnt)
    return b[2] - b[0], b[3] - b[1]


def draw_spaced(draw, xy, text, fnt, fill, tracking=1.2, anchor="mm"):
    """Draw text with extra tracking, in scale-independent 'px' (240-space)."""
    tracking_px = int(tracking * SCALE)
    widths = []
    for ch in text:
        w, _ = text_size(draw, ch, fnt)
        widths.append(w)
    total = sum(widths) + tracking_px * (len(text) - 1 if text else 0)
    ax, ay = anchor
    x, y = xy
    # anchor: left/center/right + top/mid/baseline-ish
    if "m" in (anchor if isinstance(anchor, str) else ""):
        pass
    anchor = anchor if isinstance(anchor, str) else "mm"
    if anchor[0] == "m":
        x = x - total // 2
    elif anchor[0] == "r":
        x = x - total
    # vertical: use a dummy bbox
    dummy = draw.textbbox((0, 0), text, font=fnt)
    h = dummy[3] - dummy[1]
    if len(anchor) > 1 and anchor[1] == "m":
        y = y - dummy[1] - h // 2
    elif len(anchor) > 1 and anchor[1] == "s":
        y = y - dummy[3]
    elif len(anchor) > 1 and anchor[1] == "t":
        y = y - dummy[1]
    cx = x
    for ch, w in zip(text, widths):
        draw.text((cx, y), ch, font=fnt, fill=fill)
        cx += w + tracking_px
    return total


def circle_mask(size: int) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.ellipse((0, 0, size - 1, size - 1), fill=255)
    return m


def nearest_palette(px):
    r, g, b = px[:3]
    # snap each channel to 0x00/55/AA/FF
    def snap(c):
        return min((0x00, 0x55, 0xAA, 0xFF), key=lambda k: abs(k - c))
    return (snap(r), snap(g), snap(b))


def quantize_no_dither(im: Image.Image) -> Image.Image:
    src = im.convert("RGB")
    pixels = list(src.getdata())
    src.putdata([nearest_palette(p) for p in pixels])
    return src


def draw_battery(draw, cx, cy, pct, color, fill):
    # coordinates in 960 space; icon ~16x8 at 1x
    w, h = 16 * SCALE, 8 * SCALE
    x0 = cx - w // 2
    y0 = cy - h // 2
    # body
    draw.rounded_rectangle(
        [x0, y0, x0 + w - 2 * SCALE, y0 + h],
        radius=1 * SCALE,
        outline=color,
        width=max(1, SCALE // 2 + 1),
    )
    # nub
    nub_w, nub_h = 2 * SCALE, 4 * SCALE
    draw.rectangle(
        [x0 + w - 2 * SCALE, cy - nub_h // 2, x0 + w, cy + nub_h // 2],
        fill=color,
    )
    # fill
    inner_pad = 2 * SCALE
    inner_w = w - 2 * SCALE - 2 * inner_pad
    fill_w = max(0, int(inner_w * pct / 100))
    if fill_w > 0:
        draw.rectangle(
            [
                x0 + inner_pad,
                y0 + inner_pad,
                x0 + inner_pad + fill_w,
                y0 + h - inner_pad,
            ],
            fill=fill,
        )


def draw_heart(draw, cx, cy, color, s=5):
    s = s * SCALE
    # two circles + a diamond/triangle
    r = int(s * 0.55)
    left = (cx - r, cy - int(s * 0.15))
    right = (cx + r, cy - int(s * 0.15))
    draw.ellipse([left[0] - r, left[1] - r, left[0] + r, left[1] + r], fill=color)
    draw.ellipse([right[0] - r, right[1] - r, right[0] + r, right[1] + r], fill=color)
    path = [
        (cx - 2 * r, cy - int(s * 0.05)),
        (cx, cy + int(s * 1.15)),
        (cx + 2 * r, cy - int(s * 0.05)),
    ]
    draw.polygon(path, fill=color)





# Synodic month, matching source/MoonPhase.mc. 0=new, 4=full.
_SYNODIC = 29.53058867
_NEW_MOON_UNIX = 947182440  # 2000-01-06 18:14 UTC


def moon_phase_index(year: int, month: int, day: int) -> int:
    """Return 0-7 (0=new, 4=full) for the civil date at 12:00 UTC."""
    import datetime
    dt = datetime.datetime(year, month, day, 12, 0, 0)
    # naive UTC
    unix = (dt - datetime.datetime(1970, 1, 1)).total_seconds()
    days = (unix - _NEW_MOON_UNIX) / 86400.0
    age = days % _SYNODIC
    if age < 0:
        age += _SYNODIC
    idx = int(math.floor(age / _SYNODIC * 8.0 + 0.5)) % 8
    return idx


def moon_patch(r: int, idx: int) -> Image.Image:
    """Small RGB moon disc on a black field, 8 discrete MIP-friendly phases.

    Lighting is northern-hemisphere: waxing is the right side. Same-radius
    offset circles, then a circular mask, keep crescents and gibbous clean.
    """
    pad = 2 * SCALE
    s = 2 * r + 2 * pad
    fill = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(fill)
    c = s // 2
    bbox = [c - r, c - r, c + r, c + r]
    ow = max(SCALE, 2)
    # Circle of radius r centered at c+dx
    def disc(dx, color):
        d.ellipse([c + dx - r, c - r, c + dx + r, c + r], fill=color)

    if idx == 4:
        d.ellipse(bbox, fill=CREAM)
    elif idx == 2:  # first quarter
        d.pieslice(bbox, -90, 90, fill=CREAM)
    elif idx == 6:  # last quarter
        d.pieslice(bbox, 90, 270, fill=CREAM)
    elif idx == 1:  # waxing crescent: lit lens on the right
        disc(r, CREAM)
    elif idx == 7:  # waning crescent: lit lens on the left
        disc(-r, CREAM)
    elif idx == 3:  # waxing gibbous: dark cap on the left
        d.ellipse(bbox, fill=CREAM)
        disc(-r, BG)
    elif idx == 5:  # waning gibbous: dark cap on the right
        d.ellipse(bbox, fill=CREAM)
        disc(r, BG)
    # idx 0 = new: outline only
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).ellipse(bbox, fill=255)
    im = Image.new("RGB", (s, s), BG)
    im.paste(fill, (0, 0), mask)
    ImageDraw.Draw(im).ellipse(bbox, outline=BRASS, width=ow)
    return im


def paste_moon(face: Image.Image, cx: int, cy: int, r: int, idx: int) -> None:
    patch = moon_patch(r, idx)
    s = patch.size[0]
    face.paste(patch, (cx - s // 2, cy - s // 2))


def y(px240: float) -> int:
    return int(px240 * SCALE)


def x(px240: float) -> int:
    return int(px240 * SCALE)


def render_face() -> Image.Image:
    im = Image.new("RGB", (SIZE, SIZE), BG)
    d = ImageDraw.Draw(im)
    cx, cy = SIZE // 2, SIZE // 2

    # outer brass bezel ring (inside the 240 circle)
    d.ellipse([y(1.5), y(1.5), y(238.5), y(238.5)], outline=DARK_BRASS, width=max(1, SCALE))
    d.ellipse([y(3), y(3), y(237), y(237)], outline=BRASS, width=max(1, SCALE))

    # 12 o'clock pip
    d.rectangle([cx - 2 * SCALE, y(7), cx + 2 * SCALE, y(14)], fill=BRASS)

    # ----- top: battery / HR -----
    # left cluster at ~x=62, y=30
    bat_val = f"{SAMPLE['battery']}%"
    # battery icon then percent
    left_x = x(58)
    top_y = y(30)
    draw_battery(d, left_x, top_y, SAMPLE["battery"], BRASS, GREEN)
    d.text((left_x + y(14), top_y), bat_val, font=F_tiny(), fill=TEXT, anchor="lm")

    right_x = x(182)
    draw_heart(d, right_x - y(16), top_y, (0xFF, 0x55, 0x55), s=5)
    d.text((right_x - y(8), top_y), str(SAMPLE["hr"]), font=F_tiny(), fill=TEXT, anchor="lm")

    # ----- date + moon -----
    # Date and a small phase icon, centered as a group. Moon is computed
    # from the sample civil date (full on 25 Nov 2026).
    date = f"{SAMPLE['dow']}  {SAMPLE['day']}  {SAMPLE['mon']}"
    tracking_px = int(1.6 * SCALE)
    date_w = sum(text_size(d, ch, F_date())[0] for ch in date)
    date_w += tracking_px * (len(date) - 1)
    moon_r = y(7)
    moon_gap = y(6)
    group = date_w + moon_gap + 2 * moon_r
    date_left = cx - group // 2
    draw_spaced(d, (date_left, y(48)), date, F_date(), BRASS, tracking=1.6, anchor="lm")
    moon_idx = moon_phase_index(SAMPLE["moon_year"], SAMPLE["moon_month"], SAMPLE["moon_day"])
    paste_moon(im, date_left + date_w + moon_gap + moon_r, y(48), moon_r, moon_idx)

    # ----- time (kept large; mid-section is tightened to fit elev/baro) -----
    d.text((cx, y(86)), SAMPLE["time"], font=F_time(), fill=CREAM, anchor="mm")

    rule(d, y(110))

    # ----- ranch block (no ranch pressure — watch BARO is a separate row) -----
    draw_spaced(d, (x(52), y(117)), "RANCH", F_label(), BRASS, tracking=1.8, anchor="lm")
    d.text((x(188), y(117)), SAMPLE["age"], font=F_tiny(), fill=MUTED, anchor="rm")

    temp = f"{SAMPLE['temp_f']}°"
    items = [
        (temp, GREEN_HI, F_temp()),
        (f"{SAMPLE['wind']} mph", TEXT, F_value()),
        (f"G{SAMPLE['gust']}", TEXT, F_value()),
        (f"{SAMPLE['rain']}\"", TEXT, F_value()),
    ]
    gap = y(10)
    widths = [text_size(d, txt, f)[0] for txt, _, f in items]
    total = sum(widths) + gap * (len(items) - 1)
    cursor = cx - total // 2
    val_y = y(134)
    for (txt, col, f), w in zip(items, widths):
        d.text((cursor + w // 2, val_y), txt, font=f, fill=col, anchor="mm")
        cursor += w + gap

    rule(d, y(146))

    # ----- mesh + gate -----
    draw_spaced(d, (x(52), y(155)), "MESH", F_label(), BRASS, tracking=1.8, anchor="lm")
    d.text((x(90), y(155)), f"{SAMPLE['nodes']}n", font=F_tiny(), fill=GREEN, anchor="lm")

    right = x(188)
    gate_val = SAMPLE["gate"]
    gv_w, _ = text_size(d, gate_val, F_tiny())
    gate_gap = y(6)
    d.text((right, y(155)), gate_val, font=F_tiny(), fill=GREEN_HI, anchor="rm")
    draw_spaced(d, (right - gv_w - gate_gap, y(155)), "GATE", F_label(), BRASS, tracking=1.8, anchor="rm")

    snippet = f"{SAMPLE['mesh_from']}: {SAMPLE['mesh_text']}"
    d.text((cx, y(167)), snippet, font=F_value_sm(), fill=TEXT, anchor="mm")

    rule(d, y(178))

    # ----- watch elevation + barometer (not ranch pressure) -----
    left = x(52)
    right = x(188)
    d.text((left, y(189)), f"{SAMPLE['elev_ft']} ft", font=F_value(), fill=TEXT, anchor="lm")
    baro = SAMPLE["baro_inhg"]
    bw, _ = text_size(d, baro, F_value())
    d.text((right, y(189)), baro, font=F_value(), fill=TEXT, anchor="rm")
    draw_spaced(d, (right - bw - y(5), y(189)), "BARO", F_label(), BRASS, tracking=1.4, anchor="rm")

    # ----- sunrise / steps / sunset -----
    val_y = y(202)
    lab_y = y(214)
    d.text((left, val_y), SAMPLE["sunrise"], font=F_steps(), fill=TEXT, anchor="lm")
    draw_spaced(d, (left, lab_y), "SR", F_label(), BRASS, tracking=1.4, anchor="lm")

    d.text((cx, val_y), SAMPLE["steps"], font=F_steps(), fill=CREAM, anchor="mm")
    draw_spaced(d, (cx, lab_y), "STEPS", F_label(), MUTED, tracking=1.6, anchor="mm")

    d.text((right, val_y), SAMPLE["sunset"], font=F_steps(), fill=TEXT, anchor="rm")
    draw_spaced(d, (right, lab_y), "SS", F_label(), BRASS, tracking=1.4, anchor="rm")

    return im


def rule(draw, ypix):
    # short horizontal rule that stops before the bezel
    draw.line([(x(48), ypix), (x(192), ypix)], fill=LINE, width=max(1, SCALE // 2))


def downscale(im_hi: Image.Image, out_size: int) -> Image.Image:
    # slight blur to gather AA, then resize, then hard quantize
    softened = im_hi.filter(ImageFilter.BoxBlur(0.4 * (im_hi.size[0] / out_size)))
    small = softened.resize((out_size, out_size), Image.Resampling.LANCZOS)
    q = quantize_no_dither(small)
    # apply circular mask with transparent corners
    rgba = q.convert("RGBA")
    mask = circle_mask(out_size)
    rgba.putalpha(mask)
    # force outside to transparent already; inside keep
    return rgba


def make_icon():
    s = 40
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([1, 1, s - 2, s - 2], fill=BG, outline=BRASS, width=2)
    # simple "R" in brass / a ranch mark: brass arc + green tick
    try:
        f = ImageFont.truetype(str(FONT_DIR_BC / "BarlowCondensed-SemiBold.ttf"), 26)
    except OSError:
        f = ImageFont.truetype(str(FONT_DIR_SSP / "SourceSansPro-Semibold.ttf"), 22)
    d.text((s // 2, s // 2 - 1), "R", font=f, fill=GREEN, anchor="mm")
    ICON.parent.mkdir(parents=True, exist_ok=True)
    # quantize non-transparent pixels
    px = im.load()
    for y_ in range(s):
        for x_ in range(s):
            r, g, b, a = px[x_, y_]
            if a < 16:
                px[x_, y_] = (0, 0, 0, 0)
            else:
                rr, gg, bb = nearest_palette((r, g, b))
                px[x_, y_] = (rr, gg, bb, 255)
    im.save(ICON)
    return ICON


def main():
    hi = render_face()
    face_240 = downscale(hi, 240)
    face_480 = downscale(hi, 480)
    # 2x can also be nearest of 240 for true MIP pixels — use the clean 480
    # render (better typography) which is still palette-quantized.
    OUT_1X.parent.mkdir(parents=True, exist_ok=True)
    face_240.save(OUT_1X, "PNG")
    face_480.save(OUT_2X, "PNG")
    make_icon()
    print(f"wrote {OUT_1X} {face_240.size} {OUT_1X.stat().st_size} bytes")
    print(f"wrote {OUT_2X} {face_480.size} {OUT_2X.stat().st_size} bytes")
    print(f"wrote {ICON} {ICON.stat().st_size} bytes")


if __name__ == "__main__":
    main()
