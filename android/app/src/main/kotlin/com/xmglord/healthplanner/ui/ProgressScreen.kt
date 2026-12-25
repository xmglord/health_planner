package com.xmglord.healthplanner.ui

import androidx.annotation.StringRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.coerceAtLeast
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.TrendDay
import com.xmglord.healthplanner.domain.BodyChange
import com.xmglord.healthplanner.domain.BodyMean
import com.xmglord.healthplanner.domain.Pace
import com.xmglord.healthplanner.domain.bodyChange
import com.xmglord.healthplanner.domain.weeklyPace
import java.time.LocalDate
import kotlin.math.abs
import kotlin.math.roundToInt

/*
 * What the weight lost was made of and how fast it goes (R9.22, R9.23), over the dates chosen. The
 * order is the user's: chart, summary, what it was, pace.
 */

/** Three measures of the same weigh-ins, each a 7-day mean. */
private enum class Measure(@param:StringRes val label: Int) {
    WEIGHT(R.string.weight_trend),
    FAT(R.string.fat_mass),
    LEAN(R.string.lean_mass),
}

private fun TrendDay.mean(): BodyMean? {
    val weight = movingAverage["weight_kg"]?.mean ?: return null
    return BodyMean(weight, movingAverage["fat_pct"]?.mean ?: return null)
}

private fun TrendDay.value(measure: Measure): Double? = when (measure) {
    Measure.WEIGHT -> movingAverage["weight_kg"]?.mean
    Measure.FAT -> mean()?.fatKg
    Measure.LEAN -> mean()?.leanKg
}

private const val FULL_WINDOW = 6L
private const val ENOUGH_WEIGH_INS = 4

/** The first days average one or two weigh-ins, which is no place to measure a change from. */
private fun List<TrendDay>.settled(): List<TrendDay> {
    val first = firstOrNull { it.weighIn != null }?.day ?: return emptyList()
    return dropWhile { it.day < first.plusDays(FULL_WINDOW) || (it.movingAverage["weight_kg"]?.n ?: 0) < ENOUGH_WEIGH_INS }
}

@Composable
fun ProgressScreen(snapshot: Snapshot) {
    val all = snapshot.weight.days
    val settled = remember(all) { all.settled() }
    var days by rememberSaveable { mutableStateOf(0) }
    var from by rememberSaveable { mutableStateOf<Long?>(null) }
    var to by rememberSaveable { mutableStateOf<Long?>(null) }
    var choosing by rememberSaveable { mutableStateOf(false) }
    val own = from?.let { f -> to?.let { t -> LocalDate.ofEpochDay(f)..LocalDate.ofEpochDay(t) } }
    val since = own?.start ?: all.lastOrNull()?.day?.takeIf { days > 0 }?.minusDays(days - 1L)
    fun List<TrendDay>.shown() = filter { (since == null || it.day >= since) && (own == null || it.day <= own.endInclusive) }

    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Dates(days, own, { choosing = true }) {
                days = it
                from = null
                to = null
            }
        }
        item { ChartCard(all.shown().dropWhile { it.weighIn == null }) }
        val measured = settled.shown().filter { it.mean() != null }
        val start = measured.firstOrNull()
        val end = measured.lastOrNull()
        if (start != null && end != null && start !== end) {
            val now = end.mean()!!
            val change = bodyChange(start.mean()!!, now)
            item { SummaryCard(now, change, start.day) }
            change.fatSharePct?.let { share -> item { MadeOfCard(share) } }
        }
        val untilEnd = settled.filter { own == null || it.day <= own.endInclusive }
        val pace = weeklyPace(untilEnd.map { it.value(Measure.WEIGHT) })
        if (pace.isNotEmpty()) item { PaceCard(pace, untilEnd.map { it.day }) }
        if (end != null) item { Small(stringResource(R.string.fat_is_estimated), Modifier.padding(horizontal = 8.dp)) }
    }
    if (choosing && all.isNotEmpty()) {
        DatesDialog(all.first().day..all.last().day, own, { choosing = false }) {
            from = it.start.toEpochDay()
            to = it.endInclusive.toEpochDay()
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Dates(days: Int, own: ClosedRange<LocalDate>?, onOwn: () -> Unit, onDays: (Int) -> Unit) =
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((n, label) in listOf(30 to R.string.days_30, 90 to R.string.days_90, 0 to R.string.days_all)) {
            FilterChip(own == null && days == n, { onDays(n) }, { Text(stringResource(label)) })
        }
        FilterChip(
            own != null,
            onOwn,
            { Text(own?.let { "${it.start.short()} – ${it.endInclusive.short()}" } ?: stringResource(R.string.days_own)) },
        )
    }

@Composable
private fun ChartCard(shown: List<TrendDay>) = Section {
    var measure by rememberSaveable { mutableStateOf(Measure.WEIGHT) }
    val points = shown.map {
        WeightPoint(it.day, it.weighIn?.get("weight_kg")?.takeIf { measure == Measure.WEIGHT }, it.value(measure))
    }
    val last = points.lastOrNull { it.average != null }?.average
    CardTitle(stringResource(measure.label) + (last?.let { ": " + stringResource(R.string.weight_kg, it.shown(1)) } ?: ""))
    if (last == null) {
        Text(stringResource(R.string.no_weigh_ins), Modifier.padding(top = 8.dp))
    } else {
        WeightChart(points, stringResource(measure.label), Modifier.fillMaxWidth().height(220.dp).padding(top = 12.dp))
    }
    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        for (m in Measure.entries) {
            SegmentedButton(
                m == measure,
                { measure = m },
                SegmentedButtonDefaults.itemShape(m.ordinal, Measure.entries.size),
                icon = {},
            ) { Text(stringResource(m.label), maxLines = 1) }
        }
    }
}

@Composable
private fun SummaryCard(now: BodyMean, change: BodyChange, since: LocalDate) = Section {
    CardTitle(stringResource(R.string.summary_since, since.short()))
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
        for ((measure, value, moved) in listOf(
            Triple(Measure.WEIGHT, now.weightKg, change.weightKg),
            Triple(Measure.FAT, now.fatKg, change.fatKg),
            Triple(Measure.LEAN, now.leanKg, change.leanKg),
        )) {
            Column(Modifier.weight(1f)) {
                Small(stringResource(measure.label))
                Text(value.shown(1), style = MaterialTheme.typography.headlineMedium)
                Small("${moved.change()} kg")
            }
        }
    }
}

@Composable
private fun MadeOfCard(share: Double) = Section {
    val colors = MaterialTheme.colorScheme
    val fat = share.roundToInt()
    CardTitle(stringResource(R.string.made_of))
    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp).height(34.dp).clip(RoundedCornerShape(10.dp)), Arrangement.spacedBy(2.dp)) {
        Box(Modifier.weight(maxOf(fat, 1).toFloat()).fillMaxHeight().background(colors.primary))
        if (fat < 100) Box(Modifier.weight(100f - fat).fillMaxHeight().background(colors.outline))
    }
    Text(stringResource(R.string.was_fat, fat), fontWeight = FontWeight.Bold)
    if (fat < 100) Small(stringResource(R.string.was_rest, 100 - fat))
}

@Composable
private fun PaceCard(pace: List<Pace>, days: List<LocalDate>) = Section {
    val colors = MaterialTheme.colorScheme
    val now = pace.last().perWeek
    CardTitle(stringResource(R.string.pace_title, now.change(2)))
    pace.dropLast(1).lastOrNull()?.let { before ->
        val more = abs(now) - abs(before.perWeek)
        Small(
            stringResource(
                when {
                    now * before.perWeek < 0 || abs(more) < SAME_PACE -> R.string.pace_before
                    more > 0 -> R.string.pace_faster
                    else -> R.string.pace_slower
                },
                before.perWeek.change(2),
            ),
        )
    }
    val most = maxOf(pace.maxOf { abs(it.perWeek) }, 0.1)
    Row(Modifier.fillMaxWidth().padding(top = 12.dp), Arrangement.spacedBy(10.dp), Alignment.Bottom) {
        for (p in pace) {
            Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(p.perWeek.change(2), style = MaterialTheme.typography.titleMedium)
                Box(
                    Modifier.padding(vertical = 4.dp).fillMaxWidth().height((80 * abs(p.perWeek) / most).dp.coerceAtLeast(3.dp))
                        .clip(RoundedCornerShape(topStart = 8.dp, topEnd = 8.dp))
                        .background(colors.primary.copy(alpha = if (p === pace.last()) 1f else 0.45f)),
                )
                Small(stringResource(R.string.until, days[p.to].short()))
            }
        }
    }
}

private const val SAME_PACE = 0.05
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
