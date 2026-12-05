package com.ranch.launcher

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.ranch.launcher.data.AppCatalog
import com.ranch.launcher.data.LaunchApp
import com.ranch.launcher.data.RanchRepository
import com.ranch.launcher.data.RanchUrls
import com.ranch.launcher.data.SettingsStore
import com.ranch.launcher.data.TileState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

data class LauncherUiState(
    val clock: String = "",
    val date: String = "",
    val weather: TileState = TileState("Weather"),
    val gate: TileState = TileState("Gate"),
    val rv: TileState = TileState("RV temp"),
    val apps: List<LaunchApp> = emptyList(),
    val favorites: List<LaunchApp> = emptyList(),
    val query: String = "",
    val urls: RanchUrls = RanchUrls.defaults,
    val aioUsername: String = "your_aio_username",
    val aioKey: String = "",
    val showSettings: Boolean = false,
    val lastRefreshAt: String = "",
    val errorMessage: String = "",
) {
    val filteredApps: List<LaunchApp>
        get() {
            val q = query.trim().lowercase()
            if (q.isEmpty()) return apps
            return apps.filter { it.label.lowercase().contains(q) || it.packageName.lowercase().contains(q) }
        }
}

class LauncherViewModel(app: Application) : AndroidViewModel(app) {
    private val store = SettingsStore(app)
    private val catalog = AppCatalog(app)
    private val repo = RanchRepository()

    private val _state = MutableStateFlow(
        LauncherUiState(
            urls = store.loadUrls(),
            aioUsername = store.loadAioUsername(),
            aioKey = store.loadAioKey(),
        ),
    )
    val state: StateFlow<LauncherUiState> = _state

    private var loop: Job? = null
    private val timeFmt = DateTimeFormatter.ofPattern("h:mm", Locale.US)
    private val dateFmt = DateTimeFormatter.ofPattern("EEEE, MMMM d", Locale.US)
    private val stampFmt = DateTimeFormatter.ofPattern("h:mm:ss a", Locale.US)

    init {
        reloadApps()
        tickClock()
        startRefreshLoop()
    }

    fun onQuery(q: String) {
        _state.update { it.copy(query = q) }
    }

    fun openSettings(open: Boolean) {
        _state.update {
            it.copy(
                showSettings = open,
                urls = store.loadUrls(),
                aioUsername = store.loadAioUsername(),
                aioKey = store.loadAioKey(),
            )
        }
    }

    fun saveSettings(urls: RanchUrls, aioUsername: String, aioKey: String) {
        val cleaned = urls.copy(refreshSeconds = urls.refreshSeconds.coerceIn(30, 60))
        val user = aioUsername.trim().ifBlank { "your_aio_username" }
        store.saveUrls(cleaned)
        store.saveAioUsername(user)
        store.saveAioKey(aioKey)
        _state.update {
            it.copy(
                urls = cleaned,
                aioUsername = user,
                aioKey = aioKey.trim(),
                showSettings = false,
            )
        }
        refreshTiles()
        startRefreshLoop()
    }

    fun resetUrls() {
        store.saveUrls(RanchUrls.defaults)
        _state.update { it.copy(urls = RanchUrls.defaults) }
    }

    fun launch(app: LaunchApp) {
        catalog.launch(app)
    }

    fun toggleFavorite(app: LaunchApp) {
        val current = store.loadFavorites().toMutableList()
        if (current.contains(app.packageName)) current.remove(app.packageName)
        else current.add(app.packageName)
        store.saveFavorites(current)
        reloadApps()
    }

    fun isFavorite(app: LaunchApp): Boolean =
        _state.value.favorites.any { it.packageName == app.packageName }

    fun reloadApps() {
        viewModelScope.launch(Dispatchers.Default) {
            try {
                val apps = catalog.installedLaunchers()
                val favOrder = store.loadFavorites()
                val byPkg = apps.associateBy { it.packageName }
                val favs = favOrder.mapNotNull { byPkg[it] }
                _state.update { it.copy(apps = apps, favorites = favs, errorMessage = "") }
            } catch (t: Throwable) {
                _state.update { it.copy(errorMessage = "Could not load apps: ${t.short()}") }
            }
        }
    }

    fun refreshTiles() {
        val urls = _state.value.urls
        viewModelScope.launch {
            val weather = withContext(Dispatchers.IO) {
                runCatching {
                    val (reading, host) = repo.fetchWeather(
                        urls.weatherUrls(),
                        aioUsername = store.loadAioUsername(),
                        aioKey = store.loadAioKey(),
                    )
                    RanchRepository.weatherTile(reading, host)
                }.getOrElse { RanchRepository.offline("Weather", it.short()) }
            }
            val gate = withContext(Dispatchers.IO) {
                runCatching {
                    val (reading, host) = repo.fetchGate(urls.gateUrls())
                    RanchRepository.gateTile(reading, host)
                }.getOrElse { RanchRepository.offline("Gate", it.short()) }
            }
            val rv = withContext(Dispatchers.IO) {
                runCatching {
                    val (reading, host) = repo.fetchRv(urls.rvUrls())
                    RanchRepository.rvTile(reading, host)
                }.getOrElse { RanchRepository.offline("RV temp", it.short()) }
            }
            val now = LocalDateTime.now()
            _state.update {
                it.copy(
                    weather = weather,
                    gate = gate,
                    rv = rv,
                    lastRefreshAt = now.format(stampFmt),
                )
            }
        }
    }

    private fun startRefreshLoop() {
        loop?.cancel()
        loop = viewModelScope.launch {
            refreshTiles()
            while (isActive) {
                val seconds = _state.value.urls.refreshSeconds.coerceIn(30, 60)
                delay(seconds * 1000L)
                refreshTiles()
            }
        }
    }

    private fun tickClock() {
        viewModelScope.launch {
            while (isActive) {
                val now = LocalDateTime.now()
                _state.update { it.copy(clock = now.format(timeFmt), date = now.format(dateFmt)) }
                delay(1_000)
            }
        }
    }

    private fun Throwable.short(): String =
        (message ?: javaClass.simpleName).take(80)
}
