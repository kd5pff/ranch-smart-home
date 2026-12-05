// Background fetch: one compact ranch-weather group request every 5 minutes.
// The X-AIO-Key comes from the compiled AioSecrets constant (not from
// Application.Properties, which can keep a stale empty value across
// sideloads). The group JSON is about 3.5 KB for the current feeds.
// Results are compacted and returned via Background.exit so the 32 KB
// fēnix 5 background budget stays clear of the raw JSON.

import Toybox.Background;
import Toybox.Communications;
import Toybox.Lang;
import Toybox.System;
import Toybox.Time;
import Toybox.Time.Gregorian;

(:background)
class RanchFaceService extends System.ServiceDelegate {

    function initialize() {
        ServiceDelegate.initialize();
    }

    function onTemporalEvent() as Void {
        var key = AioSecrets.KEY;
        var user = AioSecrets.USER;
        if (key == null || key.equals("") || user == null || user.equals("")) {
            Background.exit({"err" => "nokey", "c" => "NK"});
            return;
        }

        // One request for the whole group (weather + nodes + mesh + gate).
        var url = "https://io.adafruit.com/api/v2/" + user + "/groups/ranch-weather";
        var options = {
            :method => Communications.HTTP_REQUEST_METHOD_GET,
            :headers => {
                "X-AIO-Key" => key,
                "Accept" => "application/json"
            },
            :responseType => Communications.HTTP_RESPONSE_CONTENT_TYPE_JSON
        };
        Communications.makeWebRequest(url, null, options, method(:onRx));
    }

    function onRx(code as Number, data as Dictionary or String or Null) as Void {
        // 200 = ok. Negative Garmin codes we care about:
        //  -104 phone not connected (BLE_CONNECTION_UNAVAILABLE)
        //  -300 request timed out
        //  -400 invalid HTTP body
        //  -402 NETWORK_RESPONSE_TOO_LARGE
        //  -403 NETWORK_RESPONSE_OUT_OF_MEMORY
        if (code == 200 && (data instanceof Dictionary)) {
            var out = compactGroup(data as Dictionary);
            out.put("c", 200);
            Background.exit(out);
            return;
        }
        Background.exit({"err" => code, "c" => code});
    }
}

// Compact the Adafruit group JSON into a small Storage dictionary:
//   t,w,g,r  = temperature F, wind mph, gust mph, rain in
//   ts       = latest feed timestamp (Unix seconds)
//   m,n,gt   = mesh snippet, nodes heard, gate state (when those feeds exist)
// Feed keys in the group are "ranch-weather.temperature" etc.; shortKey
// strips the group prefix so "nodes", "mesh", and "gate" match.
(:background)
function compactGroup(data as Dictionary) as Dictionary {
    var out = {} as Dictionary;
    var feeds = data.get("feeds");
    if (feeds == null || !(feeds instanceof Array)) {
        out.put("err", "nofeed");
        return out;
    }

    var latest = 0;
    var n = (feeds as Array).size();
    for (var i = 0; i < n; i++) {
        var f = (feeds as Array)[i];
        if (!(f instanceof Dictionary)) {
            continue;
        }
        var k = shortKey((f as Dictionary).get("key"));
        var v = (f as Dictionary).get("last_value");
        var ts = parseIso((f as Dictionary).get("updated_at"));
        if (ts != null && (ts as Number) > latest) {
            latest = ts as Number;
        }
        if (v == null) {
            continue;
        }
        if (k.equals("temperature")) {
            putFloat(out, "t", v);
        } else if (k.equals("wind-speed")) {
            putFloat(out, "w", v);
        } else if (k.equals("wind-gust")) {
            putFloat(out, "g", v);
        } else if (k.equals("rain")) {
            putFloat(out, "r", v);
        } else if (k.equals("mesh") || k.equals("summary") || k.equals("last")) {
            putMesh(out, v);
        } else if (k.equals("nodes") || k.equals("nodes-heard")) {
            putFloat(out, "n", v);
        } else if (k.equals("gate")) {
            out.put("gt", v.toString());
        }
    }
    if (latest > 0) {
        out.put("ts", latest);
    }
    return out;
}

(:background)
function shortKey(raw as Object?) as String {
    if (raw == null) {
        return "";
    }
    var k = raw.toString();
    var d = k.find(".");
    if (d != null) {
        return k.substring((d as Number) + 1, k.length());
    }
    return k;
}

(:background)
function putFloat(out as Dictionary, key as String, v as Object) as Void {
    if (v instanceof Float || v instanceof Number) {
        out.put(key, v);
        return;
    }
    var s = v.toString();
    var f = s.toFloat();
    if (f != null) {
        out.put(key, f);
    }
}

// Mesh value may be a JSON object, a "nodes|from: text" string, or plain text.
(:background)
function putMesh(out as Dictionary, v as Object) as Void {
    if (v instanceof Dictionary) {
        var d = v as Dictionary;
        var text = d.get("text");
        var from = d.get("from");
        var nodes = d.get("nodes");
        if (nodes == null) {
            nodes = d.get("n");
        }
        if (text == null) {
            text = d.get("m");
        }
        if (from != null && text != null) {
            out.put("m", from.toString() + ": " + text.toString());
        } else if (text != null) {
            out.put("m", text.toString());
        }
        if (nodes != null) {
            putFloat(out, "n", nodes);
        }
        return;
    }
    var s = v.toString();
    // "7|RANCH: afternoon check"
    var bar = s.find("|");
    if (bar != null) {
        var left = s.substring(0, bar as Number);
        var right = s.substring((bar as Number) + 1, s.length());
        putFloat(out, "n", left);
        out.put("m", right);
        return;
    }
    out.put("m", s);
}

// Parse Adafruit's ISO-8601 UTC timestamps (YYYY-MM-DDTHH:MM:SSZ or +00:00).
(:background)
function parseIso(raw as Object?) as Number? {
    if (raw == null) {
        return null;
    }
    var s = raw.toString();
    if (s.length() < 19) {
        return null;
    }
    var year = s.substring(0, 4).toNumber();
    var month = s.substring(5, 7).toNumber();
    var day = s.substring(8, 10).toNumber();
    var hour = s.substring(11, 13).toNumber();
    var minute = s.substring(14, 16).toNumber();
    var second = s.substring(17, 19).toNumber();
    if (year == null || month == null || day == null || hour == null || minute == null || second == null) {
        return null;
    }
    var m = Gregorian.moment({
        :year => year,
        :month => month,
        :day => day,
        :hour => hour,
        :minute => minute,
        :second => second
    });
    return m.value();
}
