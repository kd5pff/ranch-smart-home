package com.ranch.launcher.data

import android.net.Uri
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.time.Instant
import java.time.format.DateTimeParseException
import kotlin.math.abs

class RanchRepository {
    data class Fetched(val body: String, val url: String)

    fun fetchWeather(
        urls: List<String>,
        aioUsername: String = "",
        aioKey: String = "",
    ): Pair<WeatherReading, String> {
        val cleaned = urls.map { it.trim() }.filter { it.isNotEmpty() }
        val primary = cleaned.firstOrNull()
        val rest = cleaned.drop(1)
        var last: Exception? = null

        if (primary != null) {
            try {
                val fetched = getFirst(listOf(primary))
                return parseWeather(fetched.body) to hostOf(fetched.url)
            } catch (e: Exception) {
                last = e
            }
        }

        if (aioUsername.isNotBlank() && aioKey.isNotBlank()) {
            try {
                return fetchAdafruitWeather(aioUsername, aioKey) to ADAFRUIT_LABEL
            } catch (e: Exception) {
                last = e
            }
        }

        if (rest.isNotEmpty()) {
            try {
                val fetched = getFirst(rest)
                return parseWeather(fetched.body) to hostOf(fetched.url)
            } catch (e: Exception) {
                last = e
            }
        }

        throw last ?: IOException("No URLs configured")
    }

    fun fetchGate(urls: List<String>): Pair<GateReading, String> {
        val fetched = getFirst(urls)
        return parseGate(fetched.body) to hostOf(fetched.url)
    }

    fun fetchRv(urls: List<String>): Pair<RvReading, String> {
        val fetched = getFirst(urls)
        return parseRv(fetched.body) to hostOf(fetched.url)
    }

    fun getFirst(urls: List<String>, timeoutMs: Int = 4_000): Fetched {
        var last: Exception? = null
        for (raw in urls) {
            val url = raw.trim()
            if (url.isEmpty()) continue
            try {
                assertSafeGet(url)
                return Fetched(httpGet(url, timeoutMs), url)
            } catch (e: Exception) {
                last = e
            }
        }
        throw last ?: IOException("No URLs configured")
    }

    fun fetchAdafruitWeather(username: String, key: String, timeoutMs: Int = 8_000): WeatherReading {
        val user = username.trim()
        if (user.isEmpty() || key.isBlank()) throw IOException("Adafruit IO is not configured")
        val groupUrl = "https://io.adafruit.com/api/v2/${Uri.encode(user)}/groups/ranch-weather"
        return try {
            assertSafeGet(groupUrl)
            parseAdafruitGroup(httpGet(groupUrl, timeoutMs, aioHeaders(key)))
        } catch (_: Exception) {
            parseAdafruitFeeds(fetchAdafruitLastValues(user, key, timeoutMs))
        }
    }

    private fun fetchAdafruitLastValues(
        username: String,
        key: String,
        timeoutMs: Int,
    ): Map<String, Pair<String, String?>> {
        val headers = aioHeaders(key)
        val out = mutableMapOf<String, Pair<String, String?>>()
        var last: Exception? = null
        for (feed in AIO_FEED_KEYS) {
            val url = "https://io.adafruit.com/api/v2/${Uri.encode(username)}/feeds/${Uri.encode("ranch-weather.$feed")}/data/last"
            try {
                assertSafeGet(url)
                val obj = JSONObject(httpGet(url, timeoutMs, headers))
                val value = obj.optString("value")
                val ts = obj.optString("created_at").ifBlank { obj.optString("updated_at") }.ifBlank { null }
                if (value.isNotBlank()) out[feed] = value to ts
            } catch (e: Exception) {
                last = e
            }
        }
        if (out.isEmpty()) throw last ?: IOException("Adafruit IO feeds unavailable")
        return out
    }

    private fun httpGet(
        url: String,
        timeoutMs: Int,
        headers: Map<String, String> = emptyMap(),
    ): String {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            instanceFollowRedirects = false
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            useCaches = false
            setRequestProperty("Accept", "application/json, text/plain;q=0.8")
            setRequestProperty("User-Agent", "RanchLauncher/1.3")
            for ((name, value) in headers) {
                setRequestProperty(name, value)
            }
        }
        try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw IOException("HTTP $code")
            return body
        } finally {
            conn.disconnect()
        }
    }

    private fun aioHeaders(key: String): Map<String, String> = mapOf("X-AIO-Key" to key)

    companion object {
        const val ADAFRUIT_LABEL = "Adafruit"
        private val AIO_FEED_KEYS = listOf(
            "temperature",
            "humidity",
            "wind-speed",
            "wind-gust",
            "rain",
            "pressure",
        )
        private val BLOCKED = listOf(
            "/open", "/trigger", "/pulse", "/relay", "/notify", "/update", "/ota",
        )
        private val VALID_TEMP = -40.0..140.0

        fun assertSafeGet(url: String) {
            val uri = try {
                URI(url)
            } catch (e: Exception) {
                throw IOException("Bad URL")
            }
            val scheme = (uri.scheme ?: "").lowercase()
            if (scheme != "http" && scheme != "https") throw IOException("Unsupported scheme")
            val path = (uri.path ?: "/").lowercase()
            if (BLOCKED.any { path.contains(it) }) {
                throw IOException("Blocked path (read-only launcher)")
            }
        }

        fun hostOf(url: String): String = try {
            URI(url).host ?: url
        } catch (_: Exception) {
            url
        }

        fun parseWeather(body: String): WeatherReading {
            val obj = JSONObject(body)
            val temp = firstDouble(obj, "tempf", "temp_f", "temperature", "temp")
            val humidity = firstDouble(obj, "humidity", "hum", "rh")
            val wind = firstDouble(obj, "windspeedmph", "windmph", "wind_mph", "wind")
            val gust = firstDouble(obj, "windgustmph", "gustmph", "gust")
            val rain = firstDouble(obj, "rain", "dailyrainin", "rainin")
            val pressure = firstDouble(obj, "pressure", "baromrelin", "baromin")
            val source = obj.optString("source", "").ifBlank { null }
            val age = ageSeconds(obj)
            return WeatherReading(temp, humidity, wind, gust, source, age, rain, pressure)
        }

        fun parseAdafruitGroup(body: String): WeatherReading {
            val obj = JSONObject(body)
            val feeds = obj.optJSONArray("feeds") ?: throw IOException("No Adafruit feeds")
            val values = mutableMapOf<String, String>()
            val times = mutableMapOf<String, String>()
            for (i in 0 until feeds.length()) {
                val feed = feeds.getJSONObject(i)
                val key = shortFeedKey(feed.optString("key"))
                if (key.isEmpty()) continue
                val last = feed.optString("last_value")
                if (last.isNotBlank()) values[key] = last
                val ts = feed.optString("updated_at").ifBlank { feed.optString("created_at") }
                if (ts.isNotBlank()) times[key] = ts
            }
            if (values.isEmpty()) throw IOException("Adafruit IO group is empty")
            return readingFromAdafruit(values, times)
        }

        fun parseAdafruitFeeds(valuesWithTimes: Map<String, Pair<String, String?>>): WeatherReading {
            if (valuesWithTimes.isEmpty()) throw IOException("Adafruit IO feeds are empty")
            val values = valuesWithTimes.mapValues { it.value.first }
            val times = valuesWithTimes.mapNotNull { (k, v) -> v.second?.let { k to it } }.toMap()
            return readingFromAdafruit(values, times)
        }

        private fun readingFromAdafruit(
            values: Map<String, String>,
            times: Map<String, String>,
        ): WeatherReading {
            fun num(key: String): Double? = values[key]?.toDoubleOrNull()
            val tempTs = times["temperature"]
            val chosenTs = tempTs ?: times.values.maxByOrNull { parseInstant(it)?.toEpochMilli() ?: Long.MIN_VALUE }
            return WeatherReading(
                tempF = num("temperature"),
                humidity = num("humidity"),
                windMph = num("wind-speed"),
                gustMph = num("wind-gust"),
                source = ADAFRUIT_LABEL,
                ageSeconds = ageFromTimestamp(chosenTs),
                rainIn = num("rain"),
                pressureInHg = num("pressure"),
            )
        }

        private fun shortFeedKey(raw: String): String {
            val key = raw.trim().lowercase()
            if (key.isEmpty()) return ""
            return key.substringAfterLast('.')
        }

        fun parseGate(body: String): GateReading {
            val obj = JSONObject(body)
            val state = obj.optString("gate_state", "").ifBlank { null }
            val rssi = if (obj.has("rssi") && !obj.isNull("rssi")) obj.optInt("rssi") else null
            val fw = obj.optString("fw", "").ifBlank { null }
            return GateReading(state, rssi, fw)
        }

        fun parseRv(body: String): RvReading {
            val root = JSONObject(body)
            val node = when {
                root.has("sensors") -> {
                    val sensors = root.getJSONObject("sensors")
                    sequenceOf("rv", "temp-rv", "temp_rv", "oled")
                        .firstOrNull { sensors.has(it) }
                        ?.let { sensors.getJSONObject(it) }
                        ?: sensors
                }
                else -> root
            }
            val temp = firstDouble(node, "temp_f", "tempf", "temperature", "temp")
            val humidity = firstDouble(node, "humidity", "hum", "rh")
            val rssi = if (node.has("rssi") && !node.isNull("rssi")) node.optInt("rssi") else null
            val age = when {
                node.has("age_s") && !node.isNull("age_s") -> node.optLong("age_s")
                else -> ageSeconds(node)
            }
            val stale = node.optBoolean("stale", false) || (age != null && age > 300)
            val status = node.optString("status", "").ifBlank { null }
            val outOfRange = temp != null && temp !in VALID_TEMP
            return RvReading(temp, humidity, rssi, age, stale, status, outOfRange)
        }

        fun weatherTile(reading: WeatherReading, host: String): TileState {
            val stale = (reading.ageSeconds ?: 0L) > 300L
            val status = when {
                reading.tempF == null -> TileState.Status.FAULT
                stale -> TileState.Status.STALE
                else -> TileState.Status.LIVE
            }
            val value = reading.tempF?.let { formatTemp(it) } ?: "—"
            val fromAdafruit = host.equals(ADAFRUIT_LABEL, ignoreCase = true) ||
                reading.source.equals(ADAFRUIT_LABEL, ignoreCase = true)
            val parts = buildList {
                reading.humidity?.let { add("${it.toInt()}% RH") }
                reading.windMph?.let { wind ->
                    val gust = reading.gustMph?.let { " gust ${it.toInt()}" } ?: ""
                    add("Wind ${wind.toInt()} mph$gust")
                }
                reading.rainIn?.let { add("Rain ${formatInches(it)} in") }
                reading.pressureInHg?.let { add("${formatInches(it)} inHg") }
                reading.source?.takeIf { !it.equals(ADAFRUIT_LABEL, ignoreCase = true) }?.let { add(it) }
            }
            return TileState(
                title = "Weather",
                value = value,
                detail = parts.joinToString("  ·  "),
                status = status,
                statusLabel = statusWord(status, reading.ageSeconds, forceAge = fromAdafruit),
                sourceHost = if (fromAdafruit) ADAFRUIT_LABEL else host,
            )
        }

        fun gateTile(reading: GateReading, host: String): TileState {
            val raw = reading.gateState?.trim().orEmpty()
            val (label, status) = when (raw.lowercase()) {
                "closed" -> "Closed" to TileState.Status.LIVE
                "open" -> "Open" to TileState.Status.LIVE
                "not_closed", "not closed" -> "Not closed" to TileState.Status.LIVE
                "" -> "—" to TileState.Status.FAULT
                else -> raw.replace('_', ' ').replaceFirstChar { it.uppercase() } to TileState.Status.LIVE
            }
            val parts = buildList {
                reading.rssi?.let { add("RSSI $it dBm") }
                reading.firmware?.let { add(it) }
            }
            return TileState(
                title = "Gate",
                value = label,
                detail = parts.joinToString("  ·  "),
                status = status,
                statusLabel = if (status == TileState.Status.LIVE) "Live" else "No data",
                sourceHost = host,
            )
        }

        fun rvTile(reading: RvReading, host: String): TileState {
            val status = when {
                reading.outOfRange -> TileState.Status.FAULT
                reading.tempF == null -> TileState.Status.FAULT
                reading.stale -> TileState.Status.STALE
                else -> TileState.Status.LIVE
            }
            val value = when {
                reading.outOfRange -> "Fault"
                else -> reading.tempF?.let { formatTemp(it) } ?: "—"
            }
            val parts = buildList {
                if (reading.outOfRange) add("Out of range")
                else reading.humidity?.let { add("${it.toInt()}% RH") }
                reading.rssi?.let { add("RSSI $it dBm") }
            }
            return TileState(
                title = "RV temp",
                value = value,
                detail = parts.joinToString("  ·  "),
                status = status,
                statusLabel = statusWord(status, reading.ageSeconds),
                sourceHost = host,
            )
        }

        fun offline(title: String, reason: String = "Offline"): TileState =
            TileState(title = title, value = "—", detail = reason, status = TileState.Status.OFFLINE, statusLabel = "Offline")

        private fun statusWord(status: TileState.Status, age: Long?, forceAge: Boolean = false): String {
            val ageBit = age?.let { formatAge(it) }
            return when (status) {
                TileState.Status.LIVE -> when {
                    forceAge && ageBit != null -> "Live · $ageBit"
                    else -> "Live"
                }
                TileState.Status.STALE -> ageBit?.let { "Stale · $it" } ?: "Stale"
                TileState.Status.OFFLINE -> "Offline"
                TileState.Status.FAULT -> "Fault"
                TileState.Status.LOADING -> "…"
            }
        }

        fun formatAge(ageSeconds: Long): String {
            val age = ageSeconds.coerceAtLeast(0L)
            return when {
                age < 60 -> "${age}s"
                age < 3600 -> "${age / 60}m"
                else -> "${age / 3600}h"
            }
        }

        private fun formatTemp(v: Double): String {
            val shown = if (abs(v - v.toInt()) < 0.05) v.toInt().toString() else String.format("%.1f", v)
            return "$shown°F"
        }

        private fun formatInches(v: Double): String = String.format("%.2f", v)

        private fun firstDouble(obj: JSONObject, vararg keys: String): Double? {
            for (key in keys) {
                if (!obj.has(key) || obj.isNull(key)) continue
                val n = obj.optDouble(key, Double.NaN)
                if (!n.isNaN()) return n
            }
            return null
        }

        private fun ageSeconds(obj: JSONObject): Long? {
            if (obj.has("age_s") && !obj.isNull("age_s")) return obj.optLong("age_s")
            return ageFromTimestamp(obj.optString("ts", ""))
        }

        private fun ageFromTimestamp(raw: String?): Long? {
            val instant = parseInstant(raw) ?: return null
            val age = (System.currentTimeMillis() - instant.toEpochMilli()) / 1000L
            return age.coerceAtLeast(0L)
        }

        private fun parseInstant(raw: String?): Instant? {
            val ts = raw?.trim().orEmpty()
            if (ts.isBlank()) return null
            return try {
                Instant.parse(ts)
            } catch (_: DateTimeParseException) {
                try {
                    Instant.parse(ts.replace(" ", "T"))
                } catch (_: Exception) {
                    null
                }
            }
        }
    }
}
