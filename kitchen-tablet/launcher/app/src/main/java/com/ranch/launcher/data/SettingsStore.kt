package com.ranch.launcher.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys

class SettingsStore(context: Context) {
    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private val secure: SharedPreferences = initSecure()

    fun loadUrls(): RanchUrls {
        val d = RanchUrls.defaults
        return RanchUrls(
            weatherLan = prefs.getString(KEY_WEATHER_LAN, d.weatherLan) ?: d.weatherLan,
            weatherFallback = prefs.getString(KEY_WEATHER_FB, d.weatherFallback) ?: d.weatherFallback,
            gateLan = prefs.getString(KEY_GATE_LAN, d.gateLan) ?: d.gateLan,
            gateFallback = prefs.getString(KEY_GATE_FB, d.gateFallback) ?: d.gateFallback,
            rvLan = prefs.getString(KEY_RV_LAN, d.rvLan) ?: d.rvLan,
            rvFallback = prefs.getString(KEY_RV_FB, d.rvFallback) ?: d.rvFallback,
            refreshSeconds = prefs.getInt(KEY_REFRESH, d.refreshSeconds).coerceIn(30, 60),
        )
    }

    fun saveUrls(urls: RanchUrls) {
        prefs.edit()
            .putString(KEY_WEATHER_LAN, urls.weatherLan.trim())
            .putString(KEY_WEATHER_FB, urls.weatherFallback.trim())
            .putString(KEY_GATE_LAN, urls.gateLan.trim())
            .putString(KEY_GATE_FB, urls.gateFallback.trim())
            .putString(KEY_RV_LAN, urls.rvLan.trim())
            .putString(KEY_RV_FB, urls.rvFallback.trim())
            .putInt(KEY_REFRESH, urls.refreshSeconds.coerceIn(30, 60))
            .apply()
    }

    fun loadAioUsername(): String {
        val value = prefs.getString(KEY_AIO_USER, DEFAULT_AIO_USER)?.trim().orEmpty()
        return value.ifBlank { DEFAULT_AIO_USER }
    }

    fun saveAioUsername(username: String) {
        val cleaned = username.trim().ifBlank { DEFAULT_AIO_USER }
        prefs.edit().putString(KEY_AIO_USER, cleaned).apply()
    }

    fun loadAioKey(): String {
        migrateBootstrapKey()
        return secure.getString(KEY_AIO_KEY, "")?.trim().orEmpty()
    }

    fun saveAioKey(key: String) {
        val cleaned = key.trim()
        secure.edit().putString(KEY_AIO_KEY, cleaned).apply()
        if (prefs.contains(KEY_AIO_KEY)) {
            prefs.edit().remove(KEY_AIO_KEY).apply()
        }
    }

    fun hasAioKey(): Boolean = loadAioKey().isNotEmpty()

    fun loadFavorites(): List<String> {
        val raw = prefs.getString(KEY_FAVS, "") ?: ""
        return raw.split('\u0001').map { it.trim() }.filter { it.isNotEmpty() }
    }

    fun saveFavorites(packages: List<String>) {
        prefs.edit().putString(KEY_FAVS, packages.distinct().joinToString("\u0001")).apply()
    }

    /**
     * If a plaintext aio_key was written into the regular private prefs
     * (for example via a test injection), move it into the encrypted store
     * and delete the plaintext copy.
     */
    private fun migrateBootstrapKey() {
        val bootstrap = prefs.getString(KEY_AIO_KEY, null)?.trim().orEmpty()
        if (bootstrap.isEmpty()) return
        secure.edit().putString(KEY_AIO_KEY, bootstrap).apply()
        prefs.edit().remove(KEY_AIO_KEY).apply()
    }

    private fun initSecure(): SharedPreferences {
        return try {
            val masterKeyAlias = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
            EncryptedSharedPreferences.create(
                PREFS_SECURE,
                masterKeyAlias,
                appContext,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
            )
        } catch (_: Exception) {
            appContext.getSharedPreferences(PREFS_SECURE_FALLBACK, Context.MODE_PRIVATE)
        }
    }

    companion object {
        const val DEFAULT_AIO_USER = "your_aio_username"
        private const val PREFS = "ranch_launcher"
        private const val PREFS_SECURE = "ranch_launcher_secure"
        private const val PREFS_SECURE_FALLBACK = "ranch_launcher_secure_fallback"
        private const val KEY_WEATHER_LAN = "weather_lan"
        private const val KEY_WEATHER_FB = "weather_fb"
        private const val KEY_GATE_LAN = "gate_lan"
        private const val KEY_GATE_FB = "gate_fb"
        private const val KEY_RV_LAN = "rv_lan"
        private const val KEY_RV_FB = "rv_fb"
        private const val KEY_REFRESH = "refresh_s"
        private const val KEY_FAVS = "favorites"
        private const val KEY_AIO_USER = "aio_username"
        private const val KEY_AIO_KEY = "aio_key"
    }
}
