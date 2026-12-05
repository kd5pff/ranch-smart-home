package com.ranch.launcher.ui

import android.graphics.drawable.Drawable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.painter.BitmapPainter
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.graphics.drawable.toBitmap
import com.ranch.launcher.LauncherUiState
import com.ranch.launcher.data.LaunchApp
import com.ranch.launcher.data.RanchUrls
import com.ranch.launcher.data.TileState

private val TileShape = RoundedCornerShape(18.dp)
private val FaultInk = Color(0xFF2A1510)

@Composable
fun LauncherScreen(
    state: LauncherUiState,
    onQuery: (String) -> Unit,
    onOpenSettings: () -> Unit,
    onCloseSettings: () -> Unit,
    onSaveSettings: (RanchUrls, String, String) -> Unit,
    onResetUrls: () -> Unit,
    onLaunch: (LaunchApp) -> Unit,
    onToggleFavorite: (LaunchApp) -> Unit,
    isFavorite: (LaunchApp) -> Boolean,
    onRefresh: () -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(RanchBg)
            .ranchGrid()
            .windowInsetsPadding(WindowInsets.statusBars)
            .windowInsetsPadding(WindowInsets.navigationBars),
    ) {
        if (state.showSettings) {
            SettingsPane(
                urls = state.urls,
                aioUsername = state.aioUsername,
                aioKey = state.aioKey,
                onClose = onCloseSettings,
                onSave = onSaveSettings,
                onReset = onResetUrls,
            )
        } else {
            HomePane(
                state = state,
                onQuery = onQuery,
                onOpenSettings = onOpenSettings,
                onLaunch = onLaunch,
                onToggleFavorite = onToggleFavorite,
                isFavorite = isFavorite,
                onRefresh = onRefresh,
            )
        }
    }
}

@Composable
private fun HomePane(
    state: LauncherUiState,
    onQuery: (String) -> Unit,
    onOpenSettings: () -> Unit,
    onLaunch: (LaunchApp) -> Unit,
    onToggleFavorite: (LaunchApp) -> Unit,
    isFavorite: (LaunchApp) -> Boolean,
    onRefresh: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 28.dp, vertical = 12.dp),
    ) {
        Header(state, onOpenSettings, onRefresh)
        if (state.errorMessage.isNotBlank()) {
            Text(
                text = state.errorMessage,
                color = RanchFault,
                fontSize = 13.sp,
                modifier = Modifier.padding(top = 8.dp, bottom = 4.dp),
            )
        }
        Spacer(Modifier.height(14.dp))
        TileRow(state, onRefresh)
        Spacer(Modifier.height(14.dp))
        FavoritesDock(state.favorites, onLaunch, onToggleFavorite)
        Spacer(Modifier.height(12.dp))
        SearchBar(state.query, onQuery)
        Spacer(Modifier.height(8.dp))
        AppGrid(
            apps = state.filteredApps,
            onLaunch = onLaunch,
            onToggleFavorite = onToggleFavorite,
            isFavorite = isFavorite,
            searching = state.query.isNotBlank(),
        )
    }
}

@Composable
private fun Header(state: LauncherUiState, onOpenSettings: () -> Unit, onRefresh: () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.Bottom,
    ) {
        Column(Modifier.weight(1f)) {
            Text(
                text = state.clock.ifBlank { "—" },
                color = RanchText,
                fontSize = 64.sp,
                fontWeight = FontWeight.Light,
                letterSpacing = (-1.5).sp,
                lineHeight = 64.sp,
            )
            Text(
                text = state.date.uppercase(),
                color = RanchBrass,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 2.4.sp,
            )
        }
        Column(horizontalAlignment = Alignment.End) {
            Text(
                text = "RANCH",
                color = RanchBrass,
                fontSize = 18.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 8.sp,
            )
            Text(
                text = if (state.lastRefreshAt.isBlank()) "Tiles idle" else "Updated ${state.lastRefreshAt}",
                color = RanchMuted,
                fontSize = 12.sp,
            )
        }
        Spacer(Modifier.width(8.dp))
        IconButton(onClick = onRefresh) {
            Icon(Icons.Outlined.Refresh, contentDescription = "Refresh tiles", tint = RanchBrass)
        }
        IconButton(onClick = onOpenSettings) {
            Icon(Icons.Outlined.Settings, contentDescription = "Settings", tint = RanchBrass)
        }
    }
}

@Composable
private fun TileRow(state: LauncherUiState, onRefresh: () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        listOf(state.weather, state.gate, state.rv).forEach { tile ->
            LiveTile(tile = tile, modifier = Modifier.weight(1f), onClick = onRefresh)
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun LiveTile(tile: TileState, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val badgeBg = when (tile.status) {
        TileState.Status.LIVE -> RanchGreen
        TileState.Status.STALE -> RanchBrass
        TileState.Status.OFFLINE, TileState.Status.FAULT -> RanchFault
        TileState.Status.LOADING -> RanchBg3
    }
    val badgeFg = when (tile.status) {
        TileState.Status.LIVE -> RanchGreenInk
        TileState.Status.STALE -> RanchGreenInk
        TileState.Status.OFFLINE, TileState.Status.FAULT -> FaultInk
        TileState.Status.LOADING -> RanchMuted
    }
    val valueColor = if (tile.status == TileState.Status.FAULT || tile.status == TileState.Status.OFFLINE) {
        RanchFault
    } else {
        RanchText
    }
    Column(
        modifier = modifier
            .clip(TileShape)
            .background(RanchBg2)
            .border(1.dp, RanchBrassLine, TileShape)
            .combinedClickable(onClick = onClick, onLongClick = onClick)
            .padding(horizontal = 18.dp, vertical = 16.dp)
            .height(132.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Text(
                text = tile.title.uppercase(),
                color = RanchBrass,
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 2.sp,
                modifier = Modifier.weight(1f),
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(badgeBg)
                    .padding(horizontal = 8.dp, vertical = 3.dp),
            ) {
                Text(
                    text = tile.statusLabel.uppercase(),
                    color = badgeFg,
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.2.sp,
                )
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(
            text = tile.value,
            color = valueColor,
            fontSize = 36.sp,
            fontWeight = FontWeight.Light,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.weight(1f))
        Text(
            text = listOf(tile.detail, tile.sourceHost)
                .filter { it.isNotBlank() }
                .joinToString("  ·  ")
                .ifBlank { "Waiting" },
            color = RanchMuted,
            fontSize = 12.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun FavoritesDock(
    favorites: List<LaunchApp>,
    onLaunch: (LaunchApp) -> Unit,
    onToggleFavorite: (LaunchApp) -> Unit,
) {
    Column {
        Text(
            text = "FAVORITES",
            color = RanchBrass,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = 2.sp,
        )
        Spacer(Modifier.height(8.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(TileShape)
                .background(RanchBg2)
                .border(1.dp, RanchBrassLine, TileShape)
                .padding(horizontal = 12.dp, vertical = 10.dp)
                .height(84.dp),
            contentAlignment = Alignment.CenterStart,
        ) {
            if (favorites.isEmpty()) {
                Text(
                    "Long-press an app below to pin it here.",
                    color = RanchMuted,
                    fontSize = 14.sp,
                )
            } else {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                    items(favorites, key = { it.packageName }) { app ->
                        AppIcon(
                            app = app,
                            compact = false,
                            onClick = { onLaunch(app) },
                            onLongClick = { onToggleFavorite(app) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SearchBar(query: String, onQuery: (String) -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(RanchBg2)
            .border(1.dp, RanchBrassLine, RoundedCornerShape(14.dp))
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            "SEARCH",
            color = RanchBrass,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = 1.8.sp,
        )
        Spacer(Modifier.width(14.dp))
        BasicTextField(
            value = query,
            onValueChange = onQuery,
            singleLine = true,
            cursorBrush = SolidColor(RanchGreen),
            textStyle = TextStyle(color = RanchText, fontSize = 16.sp),
            modifier = Modifier.weight(1f),
            decorationBox = { inner ->
                if (query.isEmpty()) Text("Apps", color = RanchMuted, fontSize = 16.sp)
                inner()
            },
        )
    }
}

@Composable
private fun AppGrid(
    apps: List<LaunchApp>,
    onLaunch: (LaunchApp) -> Unit,
    onToggleFavorite: (LaunchApp) -> Unit,
    isFavorite: (LaunchApp) -> Boolean,
    searching: Boolean,
) {
    val sections = remember(apps, searching) {
        if (searching) {
            listOf("" to apps)
        } else {
            apps.groupBy {
                it.label.firstOrNull()?.uppercaseChar()?.takeIf { ch -> ch.isLetter() }?.toString() ?: "#"
            }.toSortedMap().toList()
        }
    }
    LazyVerticalGrid(
        columns = GridCells.Adaptive(96.dp),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(bottom = 16.dp, top = 4.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        sections.forEach { (letter, group) ->
            if (letter.isNotEmpty()) {
                item(span = { GridItemSpan(maxLineSpan) }, key = "h-$letter") {
                    Text(
                        text = letter,
                        color = RanchBrass,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        letterSpacing = 2.sp,
                        modifier = Modifier.padding(top = 8.dp, start = 4.dp, bottom = 2.dp),
                    )
                }
            }
            items(group, key = { it.packageName }) { app ->
                AppIcon(
                    app = app,
                    compact = true,
                    favored = isFavorite(app),
                    onClick = { onLaunch(app) },
                    onLongClick = { onToggleFavorite(app) },
                )
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun AppIcon(
    app: LaunchApp,
    compact: Boolean,
    favored: Boolean = false,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
) {
    val context = LocalContext.current
    val painter = remember(app.packageName) {
        runCatching {
            val drawable: Drawable = context.packageManager.getApplicationIcon(app.packageName)
            val bmp = drawable.toBitmap(width = 192, height = 192)
            BitmapPainter(bmp.asImageBitmap())
        }.getOrNull()
    }
    Column(
        modifier = Modifier
            .combinedClickable(onClick = onClick, onLongClick = onLongClick)
            .padding(6.dp)
            .width(80.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(contentAlignment = Alignment.TopEnd) {
            if (painter != null) {
                Image(
                    painter = painter,
                    contentDescription = app.label,
                    modifier = Modifier
                        .size(if (compact) 56.dp else 52.dp)
                        .clip(RoundedCornerShape(14.dp)),
                )
            } else {
                Box(
                    modifier = Modifier
                        .size(if (compact) 56.dp else 52.dp)
                        .clip(RoundedCornerShape(14.dp))
                        .background(RanchBg3),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(app.label.take(1), color = RanchBrass, fontSize = 20.sp)
                }
            }
            if (favored && compact) {
                Box(
                    modifier = Modifier
                        .size(14.dp)
                        .clip(CircleShape)
                        .background(RanchGreen),
                )
            }
        }
        Spacer(Modifier.height(6.dp))
        Text(
            text = app.label,
            color = RanchText,
            fontSize = 12.sp,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun SettingsPane(
    urls: RanchUrls,
    aioUsername: String,
    aioKey: String,
    onClose: () -> Unit,
    onSave: (RanchUrls, String, String) -> Unit,
    onReset: () -> Unit,
) {
    var weatherLan by remember(urls) { mutableStateOf(urls.weatherLan) }
    var weatherFb by remember(urls) { mutableStateOf(urls.weatherFallback) }
    var gateLan by remember(urls) { mutableStateOf(urls.gateLan) }
    var gateFb by remember(urls) { mutableStateOf(urls.gateFallback) }
    var rvLan by remember(urls) { mutableStateOf(urls.rvLan) }
    var rvFb by remember(urls) { mutableStateOf(urls.rvFallback) }
    var refresh by remember(urls) { mutableStateOf(urls.refreshSeconds.toString()) }
    var aioUser by remember(aioUsername) { mutableStateOf(aioUsername) }
    var aioKeyField by remember(aioKey) { mutableStateOf(aioKey) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 28.dp, vertical = 16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.weight(1f)) {
                Text("SETTINGS", color = RanchBrass, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 6.sp)
                Text("Read-only tiles. Weather tries the LAN URL first, then Adafruit IO if a key is saved, then the fallback URL.", color = RanchMuted, fontSize = 13.sp)
            }
            SettingsButton("Cancel", onClick = onClose)
            Spacer(Modifier.width(8.dp))
            SettingsButton("Save", primary = true) {
                val seconds = refresh.toIntOrNull()?.coerceIn(30, 60) ?: 45
                onSave(
                    RanchUrls(
                        weatherLan = weatherLan,
                        weatherFallback = weatherFb,
                        gateLan = gateLan,
                        gateFallback = gateFb,
                        rvLan = rvLan,
                        rvFallback = rvFb,
                        refreshSeconds = seconds,
                    ),
                    aioUser,
                    aioKeyField,
                )
            }
        }
        Spacer(Modifier.height(18.dp))
        SectionLabel("Weather")
        Field("LAN URL", weatherLan) { weatherLan = it }
        Field("Fallback URL (Tailscale)", weatherFb) { weatherFb = it }
        Spacer(Modifier.height(12.dp))
        SectionLabel("Adafruit IO")
        Text(
            "Used when the weather LAN URL is unreachable. The key stays on this tablet and is never sent except to io.adafruit.com.",
            color = RanchMuted,
            fontSize = 13.sp,
        )
        Spacer(Modifier.height(6.dp))
        Field("AIO username", aioUser, keyboard = KeyboardType.Ascii) { aioUser = it }
        Field("AIO key", aioKeyField, keyboard = KeyboardType.Password, masked = true) { aioKeyField = it }
        Spacer(Modifier.height(12.dp))
        SectionLabel("Gate")
        Text("Status only. The launcher never calls open or trigger endpoints.", color = RanchMuted, fontSize = 13.sp)
        Spacer(Modifier.height(6.dp))
        Field("LAN URL", gateLan) { gateLan = it }
        Field("Fallback URL", gateFb) { gateFb = it }
        Spacer(Modifier.height(12.dp))
        SectionLabel("RV temp")
        Text(
            "temp-rv itself has no JSON HTTP route. Default is the Pi /api/sensors feed (sensor key “rv”).",
            color = RanchMuted,
            fontSize = 13.sp,
        )
        Spacer(Modifier.height(6.dp))
        Field("LAN URL", rvLan) { rvLan = it }
        Field("Fallback URL", rvFb) { rvFb = it }
        Spacer(Modifier.height(12.dp))
        SectionLabel("Refresh")
        Field("Interval seconds (30–60)", refresh, keyboard = KeyboardType.Number) { refresh = it }
        Spacer(Modifier.height(18.dp))
        SettingsButton("Restore default URLs", onClick = onReset)
    }
}

@Composable
private fun SectionLabel(text: String) {
    Text(
        text = text.uppercase(),
        color = RanchBrass,
        fontSize = 12.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = 2.sp,
        modifier = Modifier.padding(bottom = 8.dp),
    )
}

@Composable
private fun Field(
    label: String,
    value: String,
    keyboard: KeyboardType = KeyboardType.Uri,
    masked: Boolean = false,
    onChange: (String) -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        Text(label, color = RanchMuted, fontSize = 11.sp, letterSpacing = 1.2.sp)
        Spacer(Modifier.height(4.dp))
        BasicTextField(
            value = value,
            onValueChange = onChange,
            singleLine = true,
            cursorBrush = SolidColor(RanchGreen),
            textStyle = TextStyle(color = RanchText, fontSize = 15.sp),
            keyboardOptions = KeyboardOptions(keyboardType = keyboard),
            visualTransformation = if (masked) PasswordVisualTransformation() else VisualTransformation.None,
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(RanchBg2)
                .border(1.dp, RanchBrassLine, RoundedCornerShape(12.dp))
                .padding(horizontal = 14.dp, vertical = 10.dp),
        )
    }
}

@Composable
private fun SettingsButton(label: String, primary: Boolean = false, onClick: () -> Unit) {
    val bg = if (primary) RanchGreen else RanchBg2
    val fg = if (primary) RanchGreenInk else RanchBrass
    val border = if (primary) RanchGreen else RanchBrassLine
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(12.dp))
            .background(bg)
            .border(1.dp, border, RoundedCornerShape(12.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 10.dp),
    ) {
        Text(label, color = fg, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
    }
}

fun Modifier.ranchGrid(): Modifier = this.then(
    Modifier.drawBehind {
        val step = 18.dp.toPx()
        val line = RanchBrass.copy(alpha = 0.04f)
        var x = 0f
        while (x < size.width) {
            drawLine(line, Offset(x, 0f), Offset(x, size.height), 1f)
            x += step
        }
        var y = 0f
        while (y < size.height) {
            drawLine(line, Offset(0f, y), Offset(size.width, y), 1f)
            y += step
        }
    },
)
