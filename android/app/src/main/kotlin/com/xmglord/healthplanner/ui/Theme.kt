package com.xmglord.healthplanner.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Meal

/*
 * "Calma": deep green and sand, large thin figures. One theme whatever the phone's setting, chosen
 * by the user among five (requirements §9.6).
 */

val Meal.color: Color
    get() = when (this) {
        Meal.BREAKFAST -> Color(0xFFE9CFA1)
        Meal.LUNCH -> Color(0xFFD98F6C)
        Meal.DINNER -> Color(0xFF8FB8D6)
        Meal.SNACK -> Color(0xFFC9A3CF)
    }

/** Easy running, in the ring's own blue. */
val RunBlue = Color(0xFF8FB8D6)

private val Calma = darkColorScheme(
    primary = Color(0xFFE9CFA1),
    onPrimary = Color(0xFF1C1508),
    primaryContainer = Color(0xFF4A4330),
    onPrimaryContainer = Color(0xFFF6E7C9),
    secondary = Color(0xFFA9B8B2),
    onSecondary = Color(0xFF12211F),
    secondaryContainer = Color(0xFF2F4A47),
    onSecondaryContainer = Color(0xFFF1ECE2),
    tertiary = Color(0xFFD98F6C),
    onTertiary = Color(0xFF2A1206),
    tertiaryContainer = Color(0xFF573726),
    onTertiaryContainer = Color(0xFFFBE3D5),
    error = Color(0xFFFFB4A0),
    onError = Color(0xFF561F0F),
    background = Color(0xFF0E1F1E),
    onBackground = Color(0xFFF1ECE2),
    surface = Color(0xFF0E1F1E),
    onSurface = Color(0xFFF1ECE2),
    surfaceVariant = Color(0xFF2F4A47),
    onSurfaceVariant = Color(0xFFA9B8B2),
    surfaceContainerLowest = Color(0xFF0A1817),
    surfaceContainerLow = Color(0xFF19302E),
    surfaceContainer = Color(0xFF0A1817),
    surfaceContainerHigh = Color(0xFF213C39),
    surfaceContainerHighest = Color(0xFF2F4A47),
    outline = Color(0xFF7F958E),
    outlineVariant = Color(0xFF2F4A47),
)

/** Manrope, SIL Open Font License (assets/licenses). One variable file. */
@OptIn(ExperimentalTextApi::class)
private fun manrope(weight: FontWeight) =
    Font(R.font.manrope, weight, variationSettings = FontVariation.Settings(FontVariation.weight(weight.weight)))

private val Manrope = FontFamily(
    manrope(FontWeight.Light),
    manrope(FontWeight.Normal),
    manrope(FontWeight.Medium),
    manrope(FontWeight.SemiBold),
    manrope(FontWeight.Bold),
)

private val Type = Typography().run {
    fun TextStyle.own(weight: FontWeight? = null) = copy(fontFamily = Manrope, fontWeight = weight ?: fontWeight)
    Typography(
        displayLarge.own(FontWeight.Light), displayMedium.own(FontWeight.Light), displaySmall.own(FontWeight.Light),
        headlineLarge.own(FontWeight.Light), headlineMedium.own(FontWeight.Light), headlineSmall.own(FontWeight.Light),
        titleLarge.own(FontWeight.SemiBold), titleMedium.own(FontWeight.SemiBold), titleSmall.own(FontWeight.SemiBold),
        bodyLarge.own(), bodyMedium.own(), bodySmall.own(),
        labelLarge.own(FontWeight.SemiBold), labelMedium.own(FontWeight.SemiBold), labelSmall.own(),
    )
}

@Composable
fun PlannerTheme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = Calma, typography = Type, content = content)
