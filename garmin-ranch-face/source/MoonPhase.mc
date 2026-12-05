// Local moon-phase index and a small MIP icon. 0=new, 4=full.
// Same epoch and synodic month as tools/make_mockup.py.
// Foreground only. Northern-hemisphere lighting (waxing is the right side).

import Toybox.Graphics;
import Toybox.Lang;
import Toybox.Math;
import Toybox.Time;
import Toybox.Time.Gregorian;

module MoonPhase {

    const SYNODIC = 29.53058867;
    // 2000-01-06 18:14 UTC
    const NEW_MOON_UNIX = 947182440;

    function index(now as Time.Moment) as Number {
        var days = (now.value() - NEW_MOON_UNIX).toFloat() / 86400.0;
        var age = days - SYNODIC * Math.floor(days / SYNODIC).toFloat();
        if (age < 0.0) {
            age += SYNODIC;
        }
        var idx = Math.floor(age / SYNODIC * 8.0 + 0.5).toNumber();
        return idx % 8;
    }

    // Draw a r-pixel-radius disc at (cx, cy). Colors are the ranch MIP palette.
    function draw(dc as Graphics.Dc, cx as Number, cy as Number, r as Number, idx as Number) as Void {
        var lit = 0xFFFFAA;
        var dark = 0x000000;
        var brass = 0xFFAA55;

        if (idx == 0) {
            dc.setColor(brass, dark);
            dc.drawCircle(cx, cy, r);
            return;
        }
        if (idx == 4) {
            dc.setColor(lit, dark);
            dc.fillCircle(cx, cy, r);
            dc.setColor(brass, dark);
            dc.drawCircle(cx, cy, r);
            return;
        }

        // Quarters: clip to a half-plane through the diameter, then fill.
        if (idx == 2 || idx == 6) {
            if (idx == 2) {
                dc.setClip(cx, cy - r, r + 1, 2 * r + 1); // right = first quarter
            } else {
                dc.setClip(cx - r, cy - r, r + 1, 2 * r + 1); // left = last quarter
            }
            dc.setColor(lit, dark);
            dc.fillCircle(cx, cy, r);
            dc.clearClip();
            dc.setColor(brass, dark);
            dc.drawCircle(cx, cy, r);
            return;
        }

        // Crescent / gibbous: a same-radius disc offset by r, clipped to
        // the lit or dark half-plane so it cannot spill the other side.
        // A thin black ring then covers any corner spill from the clip box.
        var waxing = (idx == 1 || idx == 3);
        var crescent = (idx == 1 || idx == 7);
        if (crescent) {
            if (waxing) {
                dc.setClip(cx, cy - r, r + 1, 2 * r + 1);
                dc.setColor(lit, dark);
                dc.fillCircle(cx + r, cy, r);
            } else {
                dc.setClip(cx - r, cy - r, r + 1, 2 * r + 1);
                dc.setColor(lit, dark);
                dc.fillCircle(cx - r, cy, r);
            }
        } else {
            dc.setColor(lit, dark);
            dc.fillCircle(cx, cy, r);
            dc.setColor(dark, dark);
            if (waxing) {
                dc.setClip(cx - r, cy - r, r + 1, 2 * r + 1);
                dc.fillCircle(cx - r, cy, r);
            } else {
                dc.setClip(cx, cy - r, r + 1, 2 * r + 1);
                dc.fillCircle(cx + r, cy, r);
            }
        }
        dc.clearClip();
        dc.setColor(dark, dark);
        dc.drawCircle(cx, cy, r + 1);
        dc.drawCircle(cx, cy, r + 2);
        dc.setColor(brass, dark);
        dc.drawCircle(cx, cy, r);
    }
}
