package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.domain.DayFigure
import com.xmglord.healthplanner.domain.PeriodSummary
import com.xmglord.healthplanner.domain.periodSummary
import java.time.LocalDate

private const val WEEK = 7L

@Composable
fun ProgressScreen(snapshot: Snapshot, today: LocalDate) = LazyColumn(
    contentPadding = ScreenPadding,
    verticalArrangement = Arrangement.spacedBy(12.dp),
) {
    // Today is not over, so it would drag the mean down.
    val last = snapshot.between(today.minusDays(WEEK), today.minusDays(1))
    val before = snapshot.between(today.minusDays(2 * WEEK), today.minusDays(WEEK + 1))
    item { Title(stringResource(R.string.weight_trend)) }
    item { WeightCard(snapshot) }
    item { Title(stringResource(R.string.last_week)) }
    item {
        Section {
            Averages(stringResource(R.string.energy), "kcal", R.string.kcal, last, before, limited = true) { it.target?.kcal }
            Averages(stringResource(R.string.protein), "protein_g", R.string.grams, last, before) { it.target?.proteinG }
        }
    }
}

private fun Snapshot.between(from: LocalDate, to: LocalDate) = days.filter { it.day in from..to }

/** The mean of the week against the mean of its targets, and the week before under it (R9.8). */
@Composable
private fun Averages(
    label: String,
    nutrient: String,
    unit: Int,
    last: List<DayView>,
    before: List<DayView>,
    limited: Boolean = false, // going over it matters; for protein only its ceiling does
    target: (DayView) -> Double?,
) {
    // A day with nothing logged is a day not recorded, not a fast.
    fun summary(days: List<DayView>): PeriodSummary =
        periodSummary(days.filter { it.entries.isNotEmpty() }.map { DayFigure(it.total(nutrient), target(it)) })

    val week = summary(last)
    val previous = summary(before)
    Column(Modifier.padding(vertical = 8.dp)) {
        Text(label, style = MaterialTheme.typography.titleSmall)
        val mean = week.mean
        val goal = week.target
        if (mean == null || goal == null) {
            Text("–", style = MaterialTheme.typography.headlineSmall)
            return
        }
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(stringResource(unit, mean.shown()), style = MaterialTheme.typography.headlineSmall)
            Small(stringResource(R.string.target_short, stringResource(unit, goal.shown())), Modifier.padding(bottom = 4.dp))
        }
        Meter(mean, goal, Modifier.padding(vertical = 6.dp), over = limited && mean > goal)
        val notes = listOfNotNull(
            pluralStringResource(R.plurals.days_counted, week.n, week.n),
            previous.mean?.let { "${stringResource(R.string.week_before)}: ${stringResource(unit, it.shown())}" },
        )
        Small(notes.joinToString(" · "))
    }
}

/** The stretch the user looks at: the last [days], everything (0), or two dates of their own. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WeightCard(snapshot: Snapshot) = Section {
    var days by rememberSaveable { mutableStateOf(30) }
    var from by rememberSaveable { mutableStateOf<Long?>(null) }
    var to by rememberSaveable { mutableStateOf<Long?>(null) }
    var choosing by rememberSaveable { mutableStateOf(false) }
    val all = snapshot.weight.days
    val own = from?.let { f -> to?.let { t -> LocalDate.ofEpochDay(f)..LocalDate.ofEpochDay(t) } }
    val shown = when {
        own != null -> all.filter { it.day in own }
        days == 0 -> all
        else -> all.takeLast(days)
    }
    val points = shown.dropWhile { it.weighIn == null }.map {
        WeightPoint(it.day, it.weighIn?.get("weight_kg"), it.movingAverage["weight_kg"]?.mean)
    }
    val averages = points.filter { it.average != null }
    val last = averages.lastOrNull()?.average
    if (last != null) {
        Text(stringResource(R.string.weight_kg, last.shown(1)), style = MaterialTheme.typography.headlineSmall)
        val first = averages.first()
        Small(stringResource(R.string.since_day, (last - first.average!!).change(), first.day.short()))
    }
    FlowRow(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((n, label) in listOf(30 to R.string.days_30, 90 to R.string.days_90, 0 to R.string.days_all)) {
            FilterChip(
                own == null && days == n,
                {
                    days = n
                    from = null
                    to = null
                },
                { Text(stringResource(label)) },
            )
        }
        FilterChip(
            own != null,
            { choosing = true },
            { Text(own?.let { "${it.start.short()} – ${it.endInclusive.short()}" } ?: stringResource(R.string.days_own)) },
        )
    }
    if (last == null) {
        Text(stringResource(R.string.no_weigh_ins), Modifier.padding(top = 8.dp))
    } else {
        WeightChart(points, Modifier.fillMaxWidth().height(220.dp).padding(top = 12.dp))
    }
    if (choosing && all.isNotEmpty()) {
        DatesDialog(all.first().day..all.last().day, own, { choosing = false }) {
            from = it.start.toEpochDay()
            to = it.endInclusive.toEpochDay()
        }
    }
}

private const val DAY_MS = 86_400_000L

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DatesDialog(
    limits: ClosedRange<LocalDate>,
    now: ClosedRange<LocalDate>?,
    onClose: () -> Unit,
    onChoose: (ClosedRange<LocalDate>) -> Unit,
) {
    val state = rememberDateRangePickerState(
        initialSelectedStartDateMillis = now?.start?.let { it.toEpochDay() * DAY_MS },
        initialSelectedEndDateMillis = now?.endInclusive?.let { it.toEpochDay() * DAY_MS },
        initialDisplayedMonthMillis = (now?.start ?: limits.endInclusive).withDayOfMonth(1).toEpochDay() * DAY_MS,
        yearRange = limits.start.year..limits.endInclusive.year,
        selectableDates = object : SelectableDates {
            override fun isSelectableDate(utcTimeMillis: Long) = LocalDate.ofEpochDay(utcTimeMillis / DAY_MS) in limits
        },
    )
    val start = state.selectedStartDateMillis
    val end = state.selectedEndDateMillis
    DatePickerDialog(
        onClose,
        confirmButton = {
            TextButton(
                {
                    if (start != null && end != null) {
                        onChoose(LocalDate.ofEpochDay(start / DAY_MS)..LocalDate.ofEpochDay(end / DAY_MS))
                    }
                    onClose()
                },
                enabled = start != null && end != null,
            ) { Text(stringResource(R.string.see)) }
        },
        dismissButton = { TextButton(onClose) { Text(stringResource(R.string.cancel)) } },
    ) { DateRangePicker(state, Modifier.weight(1f), title = null, headline = null, showModeToggle = false) }
}
