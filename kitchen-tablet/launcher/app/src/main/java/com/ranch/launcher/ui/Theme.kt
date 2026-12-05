package com.ranch.launcher.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.compose.material3.Typography

val RanchBg = Color(0xFF10120E)
val RanchBg2 = Color(0xFF191C14)
val RanchBg3 = Color(0xFF22261B)
val RanchBrass = Color(0xFFE4C79A)
val RanchBrassLine = Color(0x73E4C79A)
val RanchGreen = Color(0xFFD7F0A8)
val RanchGreenInk = Color(0xFF10200A)
val RanchText = Color(0xFFEDE6D6)
val RanchMuted = Color(0xFF9A937F)
val RanchFault = Color(0xFFF0B5A6)

private val Colors = darkColorScheme(
    primary = RanchBrass,
    onPrimary = Color(0xFF1A140C),
    secondary = RanchGreen,
    onSecondary = RanchGreenInk,
    background = RanchBg,
    onBackground = RanchText,
    surface = RanchBg2,
    onSurface = RanchText,
    outline = RanchBrassLine,
    error = RanchFault,
)

private val Type = Typography(
    displayLarge = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.Light,
        fontSize = 72.sp,
        letterSpacing = (-1).sp,
        color = RanchText,
    ),
    titleMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 13.sp,
        letterSpacing = 2.sp,
        color = RanchBrass,
    ),
    bodyLarge = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.Normal,
        fontSize = 16.sp,
        color = RanchText,
    ),
    bodyMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 14.sp,
        color = RanchMuted,
    ),
    labelSmall = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 10.sp,
        letterSpacing = 1.6.sp,
        color = RanchBrass,
    ),
)

@Composable
fun RanchTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = Colors, typography = Type, content = content)
}
