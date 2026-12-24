package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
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

@Composable
private fun WeightCard(snapshot: Snapshot) = Section {
    var range by rememberSaveable { mutableStateOf(30) }
    val points = snapshot.weight.days.takeLast(range).dropWhile { it.weighIn == null }.map {
        WeightPoint(it.day, it.weighIn?.get("weight_kg"), it.movingAverage["weight_kg"]?.mean)
    }
    val latest = points.lastOrNull { it.average != null }?.average
    if (latest == null) {
        Text(stringResource(R.string.no_weigh_ins))
        return@Section
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(stringResource(R.string.weight_kg, latest.shown(1)), style = MaterialTheme.typography.headlineSmall)
            snapshot.weight.summary.weightKgPerWeek?.let { Small(stringResource(R.string.per_week, it.change(2))) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(range == 30, { range = 30 }, { Text(stringResource(R.string.days_30)) })
            FilterChip(range == 90, { range = 90 }, { Text(stringResource(R.string.days_90)) })
        }
    }
    WeightChart(points, Modifier.fillMaxWidth().height(220.dp).padding(top = 12.dp))
}
