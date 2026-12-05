package com.ranch.launcher.data

data class TileState(
    val title: String,
    val value: String = "—",
    val detail: String = "",
    val status: Status = Status.LOADING,
    val statusLabel: String = "…",
    val sourceHost: String = "",
) {
    enum class Status { LOADING, LIVE, STALE, OFFLINE, FAULT }
}

data class WeatherReading(
    val tempF: Double?,
    val humidity: Double?,
    val windMph: Double?,
    val gustMph: Double?,
    val source: String?,
    val ageSeconds: Long?,
    val rainIn: Double? = null,
    val pressureInHg: Double? = null,
)

data class GateReading(
    val gateState: String?,
    val rssi: Int?,
    val firmware: String?,
)

data class RvReading(
    val tempF: Double?,
    val humidity: Double?,
    val rssi: Int?,
    val ageSeconds: Long?,
    val stale: Boolean,
    val status: String?,
    val outOfRange: Boolean,
)

data class LaunchApp(
    val packageName: String,
    val label: String,
    val activityName: String,
)

data class RanchUrls(
    val weatherLan: String,
    val weatherFallback: String,
    val gateLan: String,
    val gateFallback: String,
    val rvLan: String,
    val rvFallback: String,
    val refreshSeconds: Int,
) {
    fun weatherUrls(): List<String> = listOf(weatherLan, weatherFallback).map { it.trim() }.filter { it.isNotEmpty() }
    fun gateUrls(): List<String> = listOf(gateLan, gateFallback).map { it.trim() }.filter { it.isNotEmpty() }
    fun rvUrls(): List<String> = listOf(rvLan, rvFallback).map { it.trim() }.filter { it.isNotEmpty() }

    companion object {
        val defaults = RanchUrls(
            weatherLan = "http://RANCH_BRIDGE_IP:8080/api/current",
            weatherFallback = "http://RANCH_BRIDGE_TAILSCALE_IP:8080/api/current",
            gateLan = "http://GATE_CONTROLLER_IP/api/status",
            gateFallback = "",
            // temp-rv (TEMP_RV_IP) has no HTTP JSON route; the Pi weather
            // dashboard exposes the MQTT reading at /api/sensors.
            rvLan = "http://RANCH_BRIDGE_IP:8080/api/sensors",
            rvFallback = "http://RANCH_BRIDGE_TAILSCALE_IP:8080/api/sensors",
            refreshSeconds = 45,
        )
    }
}
