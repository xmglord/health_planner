package com.xmglord.healthplanner.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val Light = lightColorScheme(
    primary = Color(0xFF1F6B4F),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFCDEBDC),
    onPrimaryContainer = Color(0xFF06291C),
    secondary = Color(0xFF59655E),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFE3E9E4),
    onSecondaryContainer = Color(0xFF19211C),
    tertiary = Color(0xFF8A5A00),
    onTertiary = Color.White,
    tertiaryContainer = Color(0xFFFFE2AE),
    onTertiaryContainer = Color(0xFF2B1B00),
    background = Color(0xFFF7F8F5),
    onBackground = Color(0xFF181C19),
    surface = Color(0xFFF7F8F5),
    onSurface = Color(0xFF181C19),
    surfaceVariant = Color(0xFFE1E5E0),
    onSurfaceVariant = Color(0xFF4A534D),
    surfaceContainerLowest = Color.White,
    surfaceContainerLow = Color.White,
    surfaceContainer = Color(0xFFEFF2ED),
    surfaceContainerHigh = Color(0xFFE9EDE8),
    surfaceContainerHighest = Color(0xFFE3E8E2),
    outline = Color(0xFF78827B),
    outlineVariant = Color(0xFFCBD2CC),
)

private val Dark = darkColorScheme(
    primary = Color(0xFF86D3B0),
    onPrimary = Color(0xFF063725),
    primaryContainer = Color(0xFF1B513B),
    onPrimaryContainer = Color(0xFFCDEBDC),
    secondary = Color(0xFFBFCAC2),
    onSecondary = Color(0xFF2A332D),
    secondaryContainer = Color(0xFF363F39),
    onSecondaryContainer = Color(0xFFDDE5DF),
    tertiary = Color(0xFFF2BE63),
    onTertiary = Color(0xFF442B00),
    tertiaryContainer = Color(0xFF5B3D00),
    onTertiaryContainer = Color(0xFFFFE2AE),
    background = Color(0xFF111512),
    onBackground = Color(0xFFE2E6E1),
    surface = Color(0xFF111512),
    onSurface = Color(0xFFE2E6E1),
    surfaceVariant = Color(0xFF3F4842),
    onSurfaceVariant = Color(0xFFB9C3BB),
    surfaceContainerLowest = Color(0xFF0C100D),
    surfaceContainerLow = Color(0xFF1A1F1B),
    surfaceContainer = Color(0xFF1E2420),
    surfaceContainerHigh = Color(0xFF282F2A),
    surfaceContainerHighest = Color(0xFF333A35),
    outline = Color(0xFF8A948C),
    outlineVariant = Color(0xFF3F4842),
)

@Composable
fun PlannerTheme(dark: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (dark) Dark else Light, content = content)
}
