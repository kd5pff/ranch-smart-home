// Sunrise / sunset, computed locally from a location fallback chain.
// fēnix 5 Plus is CIQ 3.2.8 / 3.3.3, so Toybox.Weather is available
// (phone observation location via Garmin Connect). 32-bit floats are
// accurate to about a minute at mid-latitudes.

import Toybox.Activity;
import Toybox.Lang;
import Toybox.Math;
import Toybox.Position;
import Toybox.Time;
import Toybox.Time.Gregorian;
import Toybox.Weather;

module SunCalc {

    // Fallback location, used when no GPS or phone location is available.
    // EXAMPLE values: set your own latitude / longitude before building.
    const RANCH_LAT = 35.0;
    const RANCH_LON = -97.0;

    // Returns [riseHour, riseMin, setHour, setMin] in local 24h clock
    // hours, or null only if the sun does not rise/set (polar day/night).
    // A location is always available because the ranch is the last fallback.
    function today() as Array<Number>? {
        var loc = [RANCH_LAT, RANCH_LON] as Array<Float>;
        try {
            loc = resolveLocation();
        } catch (e) {
        }
        return forLocation(loc[0], loc[1], Time.now());
    }

    // 1) Weather.getCurrentConditions().observationLocationPosition
    //    (phone, via Garmin Connect) — CIQ 3.2+ only
    // 2) Position.getInfo() last known
    // 3) Activity currentLocation
    // 4) the RANCH_LAT / RANCH_LON constants above
    function resolveLocation() as Array<Float> {
        var loc;
        loc = fromWeather();
        if (loc != null) {
            return loc;
        }
        loc = fromPosition();
        if (loc != null) {
            return loc;
        }
        loc = fromActivity();
        if (loc != null) {
            return loc;
        }
        return [RANCH_LAT, RANCH_LON] as Array<Float>;
    }

    // Phone location from Garmin Connect weather (CIQ 3.2+).
    function fromWeather() as Array<Float>? {
        try {
            if (!(Toybox has :Weather) || !(Weather has :getCurrentConditions)) {
                return null;
            }
            var c = Weather.getCurrentConditions();
            if (c == null) {
                return null;
            }
            if (!(c has :observationLocationPosition) || c.observationLocationPosition == null) {
                return null;
            }
            return toLatLon(c.observationLocationPosition);
        } catch (e) {
            return null;
        }
    }

    function fromPosition() as Array<Float>? {
        try {
            if (!(Position has :getInfo)) {
                return null;
            }
            var info = Position.getInfo();
            if (info == null || info.position == null) {
                return null;
            }
            if ((info has :accuracy) && (info.accuracy == Position.QUALITY_NOT_AVAILABLE)) {
                return null;
            }
            return toLatLon(info.position);
        } catch (e) {
            return null;
        }
    }

    function fromActivity() as Array<Float>? {
        try {
            var info = Activity.getActivityInfo();
            if (info == null || info.currentLocation == null) {
                return null;
            }
            return toLatLon(info.currentLocation);
        } catch (e) {
            return null;
        }
    }

    function toLatLon(loc as Position.Location) as Array<Float>? {
        var deg = loc.toDegrees();
        if (deg == null || deg.size() < 2) {
            return null;
        }
        var lat = (deg[0] as Number).toFloat();
        var lon = (deg[1] as Number).toFloat();
        if (lat < -90.0 || lat > 90.0 || lon < -180.0 || lon > 180.0) {
            return null;
        }
        return [lat, lon] as Array<Float>;
    }

    function forLocation(lat as Float, lon as Float, now as Time.Moment) as Array<Number>? {
        var unix = now.value().toFloat();
        var jd = unix / 86400.0 + 2440587.5;
        var n = Math.round(jd - 2451545.0 + 0.0008);
        var jStar = n - (lon / 360.0);
        var mDeg = wrap360(357.5291 + 0.98560028 * jStar);
        var m = rad(mDeg);
        var c = 1.9148 * Math.sin(m) + 0.0200 * Math.sin(2.0 * m) + 0.0003 * Math.sin(3.0 * m);
        var lam = rad(wrap360(mDeg + c + 180.0 + 102.9372));
        var jTransit = 2451545.0 + jStar + 0.0053 * Math.sin(m) - 0.0069 * Math.sin(2.0 * lam);
        var sinDec = Math.sin(lam) * Math.sin(rad(23.4397));
        var dec = Math.asin(sinDec);
        var latR = rad(lat);
        var cosW = (Math.sin(rad(-0.833)) - Math.sin(latR) * sinDec) / (Math.cos(latR) * Math.cos(dec));
        if (cosW < -1.0 || cosW > 1.0) {
            return null;
        }
        var w = Math.acos(cosW);
        var wDays = w / (2.0 * 3.14159265);
        var rise = julianToLocal(jTransit - wDays);
        var set = julianToLocal(jTransit + wDays);
        if (rise == null || set == null) {
            return null;
        }
        return [rise[0], rise[1], set[0], set[1]] as Array<Number>;
    }

    function julianToLocal(jd as Float) as Array<Number>? {
        var unix = ((jd - 2440587.5) * 86400.0).toNumber();
        var info = Gregorian.info(new Time.Moment(unix), Time.FORMAT_SHORT);
        return [info.hour, info.min] as Array<Number>;
    }

    function rad(deg as Float) as Float {
        return deg * 3.14159265 / 180.0;
    }

    function wrap360(x as Float) as Float {
        var y = x - (360.0 * Math.floor(x / 360.0).toFloat());
        if (y < 0.0) {
            y += 360.0;
        }
        return y;
    }
}
