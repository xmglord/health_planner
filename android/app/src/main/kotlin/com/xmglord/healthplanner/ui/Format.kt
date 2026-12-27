package com.xmglord.healthplanner.ui

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Meal
import java.text.NumberFormat
import java.text.Normalizer
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

@Composable
fun locale(): Locale = LocalConfiguration.current.locales[0]

/** At most [decimals] decimals, none when it is whole. */
fun Double.shown(locale: Locale, decimals: Int = 0): String =
    NumberFormat.getNumberInstance(locale).apply { maximumFractionDigits = decimals }.format(this)
        .let { if (it == "-0") "0" else it }

@Composable
fun Double.shown(decimals: Int = 0): String = shown(locale(), decimals)

/** With its sign, for a change. */
@Composable
fun Double.change(decimals: Int = 1): String = (if (this > 0) "+" else "") + shown(decimals)

/** What a person types on a numeric keyboard in either language: a comma or a point. */
fun String.typedNumber(): Double? =
    trim().replace(',', '.').takeIf { it.matches(Regex("""\d+(\.\d*)?|\.\d+""")) }?.toDoubleOrNull()

fun Double.typed(): String = if (this % 1.0 == 0.0) toLong().toString() else toString()

/** Matches words in any order, whatever their case or accents. */
fun String.matches(query: String): Boolean {
    val name = folded()
    return query.folded().split(' ').filter { it.isNotBlank() }.all { it in name }
}

private fun String.folded(): String =
    Normalizer.normalize(lowercase(), Normalizer.Form.NFD).replace(Regex("""\p{Mn}+"""), "")

@Composable
fun LocalDate.long(): String =
    format(DateTimeFormatter.ofPattern("EEEE d MMM", locale())).replaceFirstChar { it.titlecase(locale()) }

/** The same inside a sentence, where only English keeps the capital. */
@Composable
fun LocalDate.within(): String = format(DateTimeFormatter.ofPattern("EEEE d MMM", locale()))

@Composable
fun LocalDate.short(): String = format(DateTimeFormatter.ofPattern("d MMM", locale()))

@Composable
fun LocalDate.relativeTo(today: LocalDate): String = when (this) {
    today -> stringResource(R.string.today)
    today.plusDays(1) -> stringResource(R.string.tomorrow)
    today.minusDays(1) -> stringResource(R.string.yesterday)
    else -> long()
}

@get:StringRes
val Meal.label: Int
    get() = when (this) {
        Meal.BREAKFAST -> R.string.meal_breakfast
        Meal.LUNCH -> R.string.meal_lunch
        Meal.DINNER -> R.string.meal_dinner
        Meal.SNACK -> R.string.meal_snack
    }

@get:StringRes
val DayTypeName?.label: Int
    get() = when (this) {
        DayTypeName.REST -> R.string.type_rest
        DayTypeName.STRENGTH -> R.string.type_strength
        DayTypeName.CARDIO -> R.string.type_cardio
        DayTypeName.STRENGTH_CARDIO -> R.string.type_strength_cardio
        null -> R.string.type_none
    }

@StringRes
fun unitLabel(unit: String): Int = when (unit) {
    "g" -> R.string.unit_g
    "ml" -> R.string.unit_ml
    "piece" -> R.string.unit_piece
    "package" -> R.string.unit_package
    "tbsp" -> R.string.unit_tbsp
    "tsp" -> R.string.unit_tsp
    else -> R.string.unit_cup
}

@Composable
fun amount(value: Double, unit: String): String {
    val shown = value.shown(1)
    val counted = when (unit) {
        "piece" -> R.plurals.pieces
        "package" -> R.plurals.packages
        "cup" -> R.plurals.cups
        else -> return "$shown ${stringResource(unitLabel(unit))}"
    }
    return pluralStringResource(counted, if (value == 1.0) 1 else 2, shown)
}
