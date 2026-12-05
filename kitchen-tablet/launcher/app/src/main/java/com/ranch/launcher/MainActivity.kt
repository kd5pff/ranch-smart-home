package com.ranch.launcher

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.runtime.getValue
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.ranch.launcher.ui.LauncherScreen
import com.ranch.launcher.ui.RanchTheme

class MainActivity : ComponentActivity() {
    private val viewModel: LauncherViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
            hide(WindowInsetsCompat.Type.navigationBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (viewModel.state.value.showSettings) {
                    viewModel.openSettings(false)
                } else {
                    moveTaskToBack(true)
                }
            }
        })
        setContent {
            val state by viewModel.state.collectAsStateWithLifecycle()
            RanchTheme {
                LauncherScreen(
                    state = state,
                    onQuery = viewModel::onQuery,
                    onOpenSettings = { viewModel.openSettings(true) },
                    onCloseSettings = { viewModel.openSettings(false) },
                    onSaveSettings = viewModel::saveSettings,
                    onResetUrls = viewModel::resetUrls,
                    onLaunch = viewModel::launch,
                    onToggleFavorite = viewModel::toggleFavorite,
                    isFavorite = viewModel::isFavorite,
                    onRefresh = viewModel::refreshTiles,
                )
            }
        }
    }

    override fun onResume() {
        super.onResume()
        viewModel.reloadApps()
        viewModel.refreshTiles()
    }
}
