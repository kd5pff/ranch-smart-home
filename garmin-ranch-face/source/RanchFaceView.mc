// fēnix 5 240x240 MIP layout. Colors are from the official 64-color
// palette, snapped to the Ranch dashboard brass / green scheme.
// Weather, mesh, and gate come from Application.Storage (filled by
// the background service). Time, date, battery, HR, steps,
// sunrise/sunset, elevation, watch barometer, and moon phase are
// local to the watch. Ranch pressure is intentionally not shown.

import Toybox.Activity;
import Toybox.ActivityMonitor;
import Toybox.Application.Storage;
import Toybox.Background;
import Toybox.Graphics;
import Toybox.Lang;
import Toybox.Math;
import Toybox.SensorHistory;
import Toybox.System;
import Toybox.Time;
import Toybox.Time.Gregorian;
import Toybox.WatchUi;

class RanchFaceView extends WatchUi.WatchFace {

    // Official fēnix 5 64-color palette, ranch mapping.
    const COL_BG = 0x000000;
    const COL_BRASS = 0xFFAA55;
    const COL_GREEN = 0xAAFFAA;
    const COL_GREEN_HI = 0xAAFF55;
    const COL_TEXT = 0xFFFFFF;
    const COL_CREAM = 0xFFFFAA;
    const COL_MUTED = 0xAAAAAA;
    const COL_LINE = 0x555555;
    const COL_DARK_BRASS = 0xAA5500;
    const COL_FAULT = 0xFFAAAA;
    const COL_HEART = 0xFF5555;

    function initialize() {
        WatchFace.initialize();
    }

    function onLayout(dc as Graphics.Dc) as Void {
    }

    function onShow() as Void {
        registerBg();
    }

    function onHide() as Void {
    }

    function onEnterSleep() as Void {
    }

    function onExitSleep() as Void {
    }

    function onUpdate(dc as Graphics.Dc) as Void {
        var w = dc.getWidth();
        var h = dc.getHeight();
        var cx = w / 2;

        dc.setColor(COL_BG, COL_BG);
        dc.clear();

        // Bezel
        dc.setPenWidth(2);
        dc.setColor(COL_DARK_BRASS, COL_BG);
        dc.drawCircle(cx, h / 2, cx - 2);
        dc.setPenWidth(1);
        dc.setColor(COL_BRASS, COL_BG);
        dc.drawCircle(cx, h / 2, cx - 3);
        // 12 o'clock pip, kept above the first text row
        dc.setColor(COL_BRASS, COL_BG);
        dc.fillRectangle(cx - 2, 5, 4, 5);

        // fēnix 5: XTINY and TINY are both 26 px, NUMBER_HOT is 52 px.
        // Stack every row by getFontHeight() so labels cannot sit on each other.
        var rowH = dc.getFontHeight(Graphics.FONT_XTINY);
        var timeH = dc.getFontHeight(Graphics.FONT_NUMBER_HOT);
        var topInset = 12;
        var botInset = 12;

        var y = topInset;
        drawTop(dc, y, rowH);
        y += rowH + 1;
        drawDate(dc, y, rowH);
        y += rowH + 2;
        drawTime(dc, y, timeH);
        y += timeH + 3;
        drawRanch(dc, y, rowH);
        y += rowH + 2;
        drawMeshGate(dc, y, rowH);
        y += rowH + 2;
        drawElevBaro(dc, y, rowH);
        y += rowH + 2;

        var botY = h - botInset - rowH;
        if (botY < y) {
            botY = y;
        }
        drawSunSteps(dc, botY, rowH);
    }

    // Left edge of the usable chord at this row, inset from the bezel.
    function rowLeft(dc as Graphics.Dc, y as Number, rowH as Number) as Number {
        var w = dc.getWidth();
        var r = w / 2 - 10;
        var mid = y + rowH / 2;
        var cy = dc.getHeight() / 2;
        var dy = mid - cy;
        var v = r * r - dy * dy;
        if (v <= 0) {
            return w / 2;
        }
        return w / 2 - Math.sqrt(v).toNumber();
    }

    function rowRight(dc as Graphics.Dc, y as Number, rowH as Number) as Number {
        return dc.getWidth() - rowLeft(dc, y, rowH);
    }

    function drawTop(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var font = Graphics.FONT_XTINY;
        var left = rowLeft(dc, y, rowH);
        var right = rowRight(dc, y, rowH);
        var midY = y + rowH / 2;

        var bat = System.getSystemStats().battery.toNumber();
        drawBattery(dc, left + 8, midY, bat);
        dc.setColor(COL_TEXT, COL_BG);
        dc.drawText(left + 18, y, font, bat.format("%d") + "%", Graphics.TEXT_JUSTIFY_LEFT);

        var hr = currentHr();
        var hrStr = hr == null ? "--" : hr.format("%d");
        var hrW = dc.getTextWidthInPixels(hrStr, font);
        dc.setColor(COL_TEXT, COL_BG);
        dc.drawText(right, y, font, hrStr, Graphics.TEXT_JUSTIFY_RIGHT);
        drawHeart(dc, right - hrW - 8, midY);
    }

    function phoneIsConnected() as Boolean {
        return System.getDeviceSettings().phoneConnected;
    }

    // Null if this device does not expose a Wi-Fi connection state.
    function wifiConnected() as Boolean? {
        var s = System.getDeviceSettings();
        if (!(s has :connectionInfo) || s.connectionInfo == null) {
            return null;
        }
        var info = s.connectionInfo[:wifi];
        if (info == null) {
            return null;
        }
        return info.state == System.CONNECTION_STATE_CONNECTED;
    }

    function drawPhoneIcon(dc as Graphics.Dc, x as Number, y as Number, on as Boolean) as Void {
        dc.setColor(on ? COL_GREEN : COL_LINE, COL_BG);
        dc.setPenWidth(1);
        dc.drawRoundedRectangle(x - 4, y - 6, 8, 12, 1);
        dc.drawLine(x - 2, y + 4, x + 2, y + 4);
        if (on) {
            dc.fillCircle(x, y - 3, 1);
        }
    }

    function drawWifiIcon(dc as Graphics.Dc, x as Number, y as Number, on as Boolean) as Void {
        dc.setColor(on ? COL_GREEN : COL_LINE, COL_BG);
        dc.setPenWidth(1);
        dc.drawArc(x, y + 4, 6, Graphics.ARC_COUNTER_CLOCKWISE, 40, 140);
        dc.drawArc(x, y + 4, 4, Graphics.ARC_COUNTER_CLOCKWISE, 45, 135);
        dc.fillCircle(x, y + 4, 1);
    }

    function drawDate(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var now = Time.now();
        var info = Gregorian.info(now, Time.FORMAT_MEDIUM);
        var dow = info.day_of_week.toString().toUpper();
        var mon = info.month.toString().toUpper();
        var day = info.day.format("%d");
        var s = dow + " " + day + " " + mon;
        var font = Graphics.FONT_XTINY;
        var tw = dc.getTextWidthInPixels(s, font);
        var r = 6;
        var gap = 5;
        var cx = dc.getWidth() / 2;
        var midY = y + rowH / 2;
        var left = cx - (tw + gap + 2 * r) / 2;
        dc.setColor(COL_BRASS, COL_BG);
        dc.drawText(left, y, font, s, Graphics.TEXT_JUSTIFY_LEFT);
        MoonPhase.draw(dc, left + tw + gap + r, midY, r, MoonPhase.index(now));

        // Phone (and Wi-Fi, if the device exposes it) on the date-row ends,
        // only when they stay clear of the date and moon.
        var rowL = rowLeft(dc, y, rowH);
        var rowR = rowRight(dc, y, rowH);
        var moonR = left + tw + gap + 2 * r;
        if (rowL + 8 < left - 2) {
            drawPhoneIcon(dc, rowL + 6, midY, phoneIsConnected());
        }
        var wifi = wifiConnected();
        if (wifi != null && rowR - 7 > moonR + 3) {
            drawWifiIcon(dc, rowR - 5, midY, wifi);
        }
    }

    function drawTime(dc as Graphics.Dc, y as Number, timeH as Number) as Void {
        var clock = System.getClockTime();
        var hour = clock.hour;
        if (!System.getDeviceSettings().is24Hour) {
            hour = hour % 12;
            if (hour == 0) {
                hour = 12;
            }
        }
        var s = hour.format("%d") + ":" + clock.min.format("%02d");
        if (System.getDeviceSettings().is24Hour) {
            s = hour.format("%02d") + ":" + clock.min.format("%02d");
        }
        var cx = dc.getWidth() / 2;
        var fontTime = Graphics.FONT_NUMBER_HOT;
        dc.setColor(COL_CREAM, COL_BG);
        // Top-aligned so the NUMBER_HOT block occupies [y, y+timeH].
        dc.drawText(cx, y, fontTime, s, Graphics.TEXT_JUSTIFY_CENTER);

        // Sunrise / sunset sit in the leftover width of this same band.
        // The bottom chord is too narrow for --:--  steps  --:-- together.
        var font = Graphics.FONT_XTINY;
        var rowH = dc.getFontHeight(font);
        var sy = y + (timeH - rowH) / 2;
        if (sy < y) {
            sy = y;
        }
        // 12-hour, no am/pm: sunrise is on the left, sunset on the right.
        // 24-hour "17:14" does not fit beside FONT_NUMBER_HOT "20:03".
        var rise = "";
        var setn = "";
        var sun = SunCalc.today();
        if (sun != null && sun.size() >= 4) {
            rise = formatSun(sun[0] as Number, sun[1] as Number);
            setn = formatSun(sun[2] as Number, sun[3] as Number);
        }
        var timeW = dc.getTextWidthInPixels(s, fontTime);
        var left = rowLeft(dc, sy, rowH);
        var right = rowRight(dc, sy, rowH);
        var riseW = dc.getTextWidthInPixels(rise, font);
        var setW = dc.getTextWidthInPixels(setn, font);
        var timeL = cx - timeW / 2;
        var timeR = cx + timeW / 2;
        if (!rise.equals("") && left + riseW + 4 <= timeL) {
            dc.setColor(COL_MUTED, COL_BG);
            dc.drawText(left, sy, font, rise, Graphics.TEXT_JUSTIFY_LEFT);
        }
        if (!setn.equals("") && timeR + 4 + setW <= right) {
            dc.setColor(COL_MUTED, COL_BG);
            dc.drawText(right, sy, font, setn, Graphics.TEXT_JUSTIFY_RIGHT);
        }
    }

    function formatSun(hour as Number, min as Number) as String {
        var h = hour;
        if (h == 0) {
            h = 12;
        } else if (h > 12) {
            h = h - 12;
        }
        return h.format("%d") + ":" + min.format("%02d");
    }

    function drawRanch(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var data = Storage.getValue("ranch");
        var cx = dc.getWidth() / 2;
        var font = Graphics.FONT_XTINY;
        var age = ageLabel(data);
        var hasWx = false;
        var temp = "--";
        var wind = "--";
        var gust = "";
        var rain = "--";
        if (data instanceof Dictionary) {
            var d = data as Dictionary;
            if (d.get("t") != null) {
                hasWx = true;
                temp = fmtNum(d.get("t"), "%d") + "°";
                wind = fmtNum(d.get("w"), "%d");
                if (!wind.equals("--")) { wind = wind + "mph"; }
                var g = fmtNum(d.get("g"), "%d");
                gust = g.equals("--") ? "" : "G" + g;
                rain = fmtRain(d.get("r"));
            }
        }

        // Status (SET KEY / ERR / —) gets this one line to itself. Never
        // pair it with a RANCH label, and never let it sit on another row.
        if (!hasWx) {
            dc.setColor(COL_MUTED, COL_BG);
            dc.drawText(cx, y, font, age, Graphics.TEXT_JUSTIFY_CENTER);
            return;
        }

        var parts = [temp, wind, gust, rain];
        var colors = [COL_GREEN_HI, COL_TEXT, COL_TEXT, COL_TEXT];
        var total = 0;
        var widths = new [4];
        var count = 0;
        for (var i = 0; i < 4; i++) {
            if ((parts[i] as String).equals("")) {
                widths[i] = 0;
                continue;
            }
            widths[i] = dc.getTextWidthInPixels(parts[i] as String, font);
            total += widths[i] as Number;
            count++;
        }
        var gap = 6;
        if (count > 1) {
            total += gap * (count - 1);
        }
        var ageW = 0;
        if (!age.equals("—") && !age.equals("SET KEY") && !age.equals("ERR")) {
            ageW = dc.getTextWidthInPixels(age, font);
        }
        var left = rowLeft(dc, y, rowH);
        var right = rowRight(dc, y, rowH);
        var x = cx - total / 2;
        if (ageW > 0 && x + total + 4 + ageW > right) {
            x = left;
        }
        for (var i = 0; i < 4; i++) {
            if ((parts[i] as String).equals("")) {
                continue;
            }
            dc.setColor(colors[i], COL_BG);
            dc.drawText(x, y, font, parts[i] as String, Graphics.TEXT_JUSTIFY_LEFT);
            x += (widths[i] as Number) + gap;
        }
        if (ageW > 0) {
            dc.setColor(COL_MUTED, COL_BG);
            dc.drawText(right, y, font, age, Graphics.TEXT_JUSTIFY_RIGHT);
        }
    }

    function drawMeshGate(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var data = Storage.getValue("ranch");
        var nodes = "--";
        var snippet = "";
        var gate = "--";
        var gateColor = COL_MUTED;
        if (data instanceof Dictionary) {
            var d = data as Dictionary;
            if (d.get("n") != null) {
                nodes = fmtNum(d.get("n"), "%d");
            }
            if (d.get("m") != null) {
                snippet = trimSnippet(d.get("m").toString(), 18);
            }
            if (d.get("gt") != null) {
                gate = gateLabel(d.get("gt").toString());
                if (gate.equals("CLSD")) {
                    gateColor = COL_GREEN_HI;
                } else {
                    gateColor = COL_FAULT;
                }
            }
        }

        var font = Graphics.FONT_XTINY;
        var left = rowLeft(dc, y, rowH);
        var right = rowRight(dc, y, rowH);
        var avail = right - left;
        var meshLab = "MESH ";
        var gateLab = "GATE ";
        var meshW = dc.getTextWidthInPixels(meshLab + nodes, font);
        var gateW = dc.getTextWidthInPixels(gateLab + gate, font);
        if (meshW + 8 + gateW > avail) {
            gateLab = "";
            gateW = dc.getTextWidthInPixels(gate, font);
        }
        if (meshW + 8 + gateW > avail) {
            meshLab = "";
            meshW = dc.getTextWidthInPixels(nodes, font);
        }

        if (!meshLab.equals("")) {
            dc.setColor(COL_BRASS, COL_BG);
            dc.drawText(left, y, font, "MESH", Graphics.TEXT_JUSTIFY_LEFT);
            var labW = dc.getTextWidthInPixels(meshLab, font);
            dc.setColor(nodes.equals("--") ? COL_MUTED : COL_GREEN, COL_BG);
            dc.drawText(left + labW, y, font, nodes, Graphics.TEXT_JUSTIFY_LEFT);
        } else {
            dc.setColor(nodes.equals("--") ? COL_MUTED : COL_GREEN, COL_BG);
            dc.drawText(left, y, font, nodes, Graphics.TEXT_JUSTIFY_LEFT);
        }

        if (!gateLab.equals("")) {
            var gLabW = dc.getTextWidthInPixels(gateLab, font);
            dc.setColor(COL_BRASS, COL_BG);
            dc.drawText(right - gateW, y, font, "GATE", Graphics.TEXT_JUSTIFY_LEFT);
            dc.setColor(gateColor, COL_BG);
            dc.drawText(right - gateW + gLabW, y, font, gate, Graphics.TEXT_JUSTIFY_LEFT);
        } else {
            dc.setColor(gateColor, COL_BG);
            dc.drawText(right, y, font, gate, Graphics.TEXT_JUSTIFY_RIGHT);
        }

        // Snippet only if it fits on this same line. Never add a second row.
        if (!snippet.equals("")) {
            var midL = left + meshW + 6;
            var midR = right - gateW - 6;
            var sw = dc.getTextWidthInPixels(snippet, font);
            if (midL + sw <= midR) {
                dc.setColor(COL_TEXT, COL_BG);
                dc.drawText((midL + midR) / 2, y, font, snippet, Graphics.TEXT_JUSTIFY_CENTER);
            }
        }
    }

    function drawElevBaro(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var font = Graphics.FONT_XTINY;
        var left = rowLeft(dc, y, rowH);
        var right = rowRight(dc, y, rowH);
        // Short unit labels so the pair fits the lower chord: ft and in (inHg).
        var elev = currentElevationFt();
        var elevStr = elev == null ? "-- ft" : (comma(elev) + " ft");
        dc.setColor(COL_TEXT, COL_BG);
        dc.drawText(left, y, font, elevStr, Graphics.TEXT_JUSTIFY_LEFT);

        var baro = currentBaroInHg();
        var baroStr = baro == null ? "-- in" : (baro.format("%.2f") + " in");
        dc.setColor(COL_TEXT, COL_BG);
        dc.drawText(right, y, font, baroStr, Graphics.TEXT_JUSTIFY_RIGHT);
    }

    function drawSunSteps(dc as Graphics.Dc, y as Number, rowH as Number) as Void {
        var font = Graphics.FONT_XTINY;
        var cx = dc.getWidth() / 2;
        var steps = ActivityMonitor.getInfo().steps;
        var stepStr = steps == null ? "--" : comma(steps);

        // Steps only on this row. Sunrise/sunset are in the time band,
        // where the chord is wide enough. No SR/STEPS/SS label row.
        dc.setColor(COL_CREAM, COL_BG);
        dc.drawText(cx, y, font, stepStr, Graphics.TEXT_JUSTIFY_CENTER);

        // Tiny last-fetch debug code on the left (200, -104, RG, …).
        var dbg = debugCode();
        if (!dbg.equals("")) {
            var left = rowLeft(dc, y, rowH);
            var stepW = dc.getTextWidthInPixels(stepStr, font);
            var dbgW = dc.getTextWidthInPixels(dbg, font);
            if (left + dbgW + 4 < cx - stepW / 2) {
                dc.setColor(COL_MUTED, COL_BG);
                dc.drawText(left, y, font, dbg, Graphics.TEXT_JUSTIFY_LEFT);
            }
        }
    }

    function debugCode() as String {
        var data = Storage.getValue("ranch");
        if (data instanceof Dictionary) {
            var d = data as Dictionary;
            if (d.get("c") != null) {
                return d.get("c").toString();
            }
            if (d.get("err") != null) {
                return d.get("err").toString();
            }
            if (d.get("t") != null) {
                return "200";
            }
        }
        if (AioSecrets.KEY.length() > 0) {
            return "RG";
        }
        return "";
    }

    function drawBattery(dc as Graphics.Dc, x as Number, y as Number, pct as Number) as Void {
        var bw = 16;
        var bh = 8;
        var left = x - bw / 2;
        var top = y - bh / 2;
        dc.setColor(COL_BRASS, COL_BG);
        dc.setPenWidth(1);
        dc.drawRectangle(left, top, bw - 2, bh);
        dc.fillRectangle(left + bw - 2, y - 2, 2, 4);
        var inner = ((bw - 6) * pct) / 100;
        if (inner > 0) {
            dc.setColor(COL_GREEN, COL_BG);
            dc.fillRectangle(left + 2, top + 2, inner, bh - 4);
        }
    }

    function drawHeart(dc as Graphics.Dc, x as Number, y as Number) as Void {
        dc.setColor(COL_HEART, COL_BG);
        // Two small circles + a V, compact enough for MIP.
        dc.fillCircle(x - 2, y - 1, 2);
        dc.fillCircle(x + 2, y - 1, 2);
        dc.fillPolygon([[x - 4, y - 1], [x, y + 5], [x + 4, y - 1]]);
    }

    function currentHr() as Number? {
        var info = Activity.getActivityInfo();
        if (info != null && info.currentHeartRate != null) {
            return info.currentHeartRate;
        }
        if (SensorHistory has :getHeartRateHistory) {
            var iter = SensorHistory.getHeartRateHistory({:period => 1, :order => SensorHistory.ORDER_NEWEST_FIRST});
            if (iter != null) {
                var sample = iter.next();
                if (sample != null && sample.data != null) {
                    return sample.data as Number;
                }
            }
        }
        return null;
    }

    // Activity.Info.altitude is meters, API 1.0. Then SensorHistory (meters).
    function currentElevationFt() as Number? {
        var info = Activity.getActivityInfo();
        if (info != null && info.altitude != null) {
            return (info.altitude * 3.28084).toNumber();
        }
        if (SensorHistory has :getElevationHistory) {
            var iter = SensorHistory.getElevationHistory({:period => 1, :order => SensorHistory.ORDER_NEWEST_FIRST});
            if (iter != null) {
                var sample = iter.next();
                if (sample != null && sample.data != null) {
                    return ((sample.data as Float) * 3.28084).toNumber();
                }
            }
        }
        return null;
    }

    // Watch barometer, ambient Pascals, shown in inHg. Not the ranch feed.
    // Activity.Info.ambientPressure is API 2.4 and is supported on fēnix 5.
    function currentBaroInHg() as Float? {
        var info = Activity.getActivityInfo();
        if (info != null && info.ambientPressure != null) {
            return info.ambientPressure / 3386.389;
        }
        if (SensorHistory has :getPressureHistory) {
            var iter = SensorHistory.getPressureHistory({:period => 1, :order => SensorHistory.ORDER_NEWEST_FIRST});
            if (iter != null) {
                var sample = iter.next();
                if (sample != null && sample.data != null) {
                    return (sample.data as Float) / 3386.389;
                }
            }
        }
        return null;
    }

    function registerBg() as Void {
        if (!(System has :ServiceDelegate)) {
            return;
        }
        // Use the compiled-in key, never a stale empty stored property.
        var key = AioSecrets.KEY;
        if (key.length() == 0) {
            return;
        }
        var dur = new Time.Duration(5 * 60);
        if (Background has :registerForTemporalEvent) {
            try {
                Background.registerForTemporalEvent(dur);
            } catch (e) {
            }
        }
    }

    function ageLabel(data as Object?) as String {
        var hasKey = AioSecrets.KEY.length() > 0;
        if (!(data instanceof Dictionary)) {
            if (!hasKey) {
                return "SET KEY";
            }
            return "—";
        }
        var d = data as Dictionary;
        if (d.get("err") != null && d.get("ts") == null && d.get("t") == null) {
            var err = d.get("err").toString();
            if (err.equals("nokey")) {
                return hasKey ? "—" : "SET KEY";
            }
            // Show the HTTP / Garmin code (e.g. -104, -403, 401) so a
            // photo of the face is enough to diagnose a failed fetch.
            return err;
        }
        var ts = d.get("ts");
        if (ts == null) {
            return "—";
        }
        var age = Time.now().value() - (ts as Number);
        if (age < 0) {
            age = 0;
        }
        if (age < 60) {
            return age.format("%d") + "s";
        }
        if (age < 3600) {
            return (age / 60).format("%d") + "m";
        }
        if (age < 86400) {
            return (age / 3600).format("%d") + "h";
        }
        return (age / 86400).format("%d") + "d";
    }

    function errLabel(err as Object?) as String {
        if (err == null) {
            return "--";
        }
        if (err.equals("nokey")) {
            return "SET KEY";
        }
        return "ERR";
    }

    function fmtNum(v as Object?, fmt as String) as String {
        if (v == null) {
            return "--";
        }
        if (v instanceof Float) {
            return (v as Float).toNumber().format(fmt);
        }
        if (v instanceof Number) {
            return (v as Number).format(fmt);
        }
        var f = v.toString().toFloat();
        if (f == null) {
            return "--";
        }
        return f.toNumber().format(fmt);
    }

    function fmtRain(v as Object?) as String {
        if (v == null) {
            return "--";
        }
        var f = 0.0;
        if (v instanceof Float) {
            f = v as Float;
        } else if (v instanceof Number) {
            f = (v as Number).toFloat();
        } else {
            var parsed = v.toString().toFloat();
            if (parsed == null) {
                return "--";
            }
            f = parsed;
        }
        // Two decimals, then a straight-quote inch mark.
        return f.format("%.2f") + "\"";
    }

    function gateLabel(raw as String) as String {
        var s = raw.toLower();
        if (s.equals("closed") || s.equals("0") || s.find("close") != null) {
            return "CLSD";
        }
        return "OPEN";
    }

    function trimSnippet(s as String, max as Number) as String {
        if (s.length() <= max) {
            return s;
        }
        return s.substring(0, max - 1) + "...";
    }

    function comma(n as Number) as String {
        if (n < 1000) {
            return n.format("%d");
        }
        var hi = n / 1000;
        var lo = n % 1000;
        return hi.format("%d") + "," + lo.format("%03d");
    }
}
