package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.StringRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.ExerciseProgress
import com.xmglord.healthplanner.api.Progress
import com.xmglord.healthplanner.api.RunProgress
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.StrengthProgress
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import kotlin.math.abs
import kotlin.math.roundToInt

/*
 * What two months of weigh-ins, sessions and runs say (R9.56-R9.59). The figures are the server's; with
 * few of them it says so and concludes nothing.
 */

private enum class View(@param:StringRes val label: Int) {
    ALL(R.string.progress_all),
    BODY(R.string.progress_body),
    STRENGTH(R.string.progress_strength),
    RUNNING(R.string.progress_running),
}

private const val SAME = 0.02 // as the server's: two per cent either way is the same
private const val SAME_KG = 0.5
private const val LATEST = 6
private const val SECONDS = "seconds"

private enum class Way { UP, SAME, DOWN }

private fun Double.way() = if (this > SAME) Way.UP else if (this < -SAME) Way.DOWN else Way.SAME

@Composable
private fun percent(share: Double): String = "${(100 * share).change(0)}%"

@Composable
fun ProgressScreen(snapshot: Snapshot) {
    var view by rememberSaveable { mutableStateOf(View.ALL) }
    var opened by rememberSaveable { mutableStateOf<String?>(null) }
    val progress = snapshot.training?.progress
    BackHandler(view != View.ALL) { view = View.ALL }
    BackHandler(opened != null) { opened = null }
    Column {
        if (progress != null) {
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp)) {
                for (v in View.entries) {
                    SegmentedButton(
                        v == view,
                        {
                            view = v
                            opened = null
                        },
                        SegmentedButtonDefaults.itemShape(v.ordinal, View.entries.size),
                        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 8.dp),
                        icon = {},
                    ) { Text(stringResource(v.label), maxLines = 1, style = MaterialTheme.typography.labelMedium) }
                }
            }
        }
        if (progress == null || view == View.BODY) return@Column BodyProgress(snapshot)
        val exercise = progress.strength.exercises.find { it.exercise == opened }
        LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            when {
                view == View.RUNNING -> running(progress.runs)
                view == View.STRENGTH && exercise != null -> one(exercise) { opened = null }
                view == View.STRENGTH -> strength(progress.strength) { opened = it }
                else -> all(snapshot, progress)
            }
        }
    }
}

// All together -------------------------------------------------------------------------------------

private fun LazyListScope.all(snapshot: Snapshot, progress: Progress) {
    val weight = snapshot.weight.days.settled().filter { it.day >= progress.since }
        .mapNotNull { d -> d.movingAverage["weight_kg"]?.mean?.let { d.day to it } }
    val lost = if (weight.size > 1) weight.last().second - weight.first().second else null
    val strength = progress.strength.change
    val pace = progress.runs.change
    item {
        Section {
            CardTitle(stringResource(headline(lost, strength)))
            Small(stringResource(if (strength == null) R.string.progress_wait else R.string.progress_span))
        }
    }
    if (lost != null) {
        item {
            Figure(stringResource(R.string.weight_trend), stringResource(R.string.weight_kg, weight.last().second.shown(1)), "${lost.change()} kg") {
                Trend(weight, stringResource(R.string.weight_trend), MaterialTheme.colorScheme.primary) { stringResource(R.string.weight_kg, it.shown(1)) }
            }
        }
    }
    if (strength != null) {
        item {
            Figure(stringResource(R.string.progress_strength), percent(strength), stringResource(R.string.progress_mean, progress.strength.exercises.count { it.change != null })) {
                Trend(progress.strength.weeks.map { it.until to it.index }, stringResource(R.string.progress_strength), MaterialTheme.colorScheme.tertiary) {
                    percent(it / 100 - 1)
                }
            }
        }
    }
    if (pace != null) item { Pace(progress.runs) }
    item {
        Section {
            CardTitle(stringResource(R.string.progress_steady))
            Fact(stringResource(R.string.progress_strength), stringResource(R.string.per_week, progress.strength.perWeek.shown(1)))
            Fact(stringResource(R.string.progress_running), stringResource(R.string.per_week, progress.runs.perWeek.shown(1)))
            Small(stringResource(R.string.last_four_weeks), Modifier.padding(top = 4.dp))
        }
    }
}

private fun headline(lost: Double?, strength: Double?): Int = when {
    strength == null -> R.string.progress_few
    lost != null && lost < -SAME_KG -> when (strength.way()) {
        Way.UP -> R.string.lighter_stronger
        Way.SAME -> R.string.lighter_same
        Way.DOWN -> R.string.lighter_weaker
    }
    else -> when (strength.way()) {
        Way.UP -> R.string.stronger
        Way.SAME -> R.string.as_strong
        Way.DOWN -> R.string.weaker
    }
}

// Strength -----------------------------------------------------------------------------------------

@Composable
private fun verdict(change: Double?): String = stringResource(
    when (change?.way()) {
        null -> R.string.few_sessions
        Way.UP -> R.string.goes_up
        Way.SAME -> R.string.stays
        Way.DOWN -> R.string.goes_down
    },
)

@Composable
private fun values(values: List<Double>, measure: String): String =
    values.map { it.shown() }.joinToString(" · ") + if (measure == SECONDS) " s" else ""

@Composable
private fun load(e: ExerciseProgress): String {
    val last = e.sessions.last()
    return if (last.load.isEmpty()) stringResource(R.string.training_no_load) else last.load.parts()
}

private fun LazyListScope.strength(strength: StrengthProgress, onOpen: (String) -> Unit) {
    if (strength.exercises.isEmpty()) {
        item { Section { Text(stringResource(R.string.progress_few)) } }
        return
    }
    item {
        Section {
            val ways = strength.exercises.mapNotNull { it.change?.way() }
            CardTitle(stringResource(R.string.up_same_down, ways.count { it == Way.UP }, ways.count { it == Way.SAME }, ways.count { it == Way.DOWN }))
            Small(stringResource(R.string.strength_how))
        }
    }
    item {
        Section {
            for (e in strength.exercises) {
                if (e !== strength.exercises.first()) HorizontalDivider()
                Row(
                    Modifier.fillMaxWidth().clickable { onOpen(e.exercise) }.heightIn(min = 60.dp).padding(vertical = 8.dp),
                    Arrangement.spacedBy(12.dp),
                    Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(e.exercise, fontWeight = FontWeight.SemiBold)
                        Small("${values(e.sessions.last().values, e.measure)} · ${load(e)}")
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        e.change?.let { Text(percent(it), style = MaterialTheme.typography.titleMedium, color = ink(it)) }
                        Small(verdict(e.change))
                    }
                }
            }
        }
    }
    if (strength.sets.any { it.perWeek > 0 }) {
        item {
            Section {
                CardTitle(stringResource(R.string.sets_a_week))
                Small(stringResource(R.string.last_four_weeks))
                val most = strength.sets.maxOf { it.perWeek }
                for (g in strength.sets) {
                    Row(Modifier.fillMaxWidth().padding(top = 10.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                        Text(g.name, Modifier.width(96.dp), maxLines = 1)
                        Box(Modifier.weight(1f)) {
                            Box(
                                Modifier.fillMaxWidth((g.perWeek / most).toFloat().coerceAtLeast(0.01f)).height(12.dp)
                                    .clip(RoundedCornerShape(4.dp)).background(MaterialTheme.colorScheme.primary),
                            )
                        }
                        Text(g.perWeek.shown())
                    }
                }
            }
        }
    }
}

@Composable
private fun ink(change: Double): Color = when (change.way()) {
    Way.UP -> MaterialTheme.colorScheme.primary
    Way.SAME -> MaterialTheme.colorScheme.onSurface
    Way.DOWN -> MaterialTheme.colorScheme.tertiary
}

private fun LazyListScope.one(e: ExerciseProgress, onBack: () -> Unit) {
    item { TextButton(onBack) { Text("‹ " + stringResource(R.string.progress_strength)) } }
    item {
        val change = e.change
        Figure(e.exercise, change?.let { percent(it) }.orEmpty(), verdict(change)) {
            val points = e.sessions.mapNotNull { s -> s.index?.let { s.day to it } }
            if (points.isEmpty()) {
                Small(stringResource(R.string.progress_wait))
            } else {
                Trend(points, e.exercise, MaterialTheme.colorScheme.tertiary) { percent(it / 100 - 1) }
                Small(stringResource(R.string.strength_how))
            }
        }
    }
    item {
        Section {
            CardTitle(stringResource(R.string.latest_sessions))
            for (s in e.sessions.takeLast(LATEST).reversed()) {
                HorizontalDivider(Modifier.padding(top = 8.dp))
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(s.day.short())
                        Small(if (s.load.isEmpty()) stringResource(R.string.training_no_load) else s.load.parts())
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text(values(s.values, e.measure), fontWeight = FontWeight.SemiBold)
                        if (s.rir.any { it != null }) Small("RIR " + s.rir.map { it?.shown() ?: "–" }.joinToString(" · "))
                    }
                }
            }
        }
    }
}

// Running ------------------------------------------------------------------------------------------

private fun clock(seconds: Double): String = seconds.roundToInt().let { "%d:%02d".format(it / 60, it % 60) }

@Composable
private fun Pace(runs: RunProgress) {
    val ends = runs.easy.map { it.levelS }
    val now = ends.takeLast(2).average()
    val before = ends.take(2).average()
    val change = runs.change ?: 0.0
    val title = stringResource(
        when (change.way()) { // fewer seconds are better
            Way.DOWN -> R.string.faster_same_heart
            Way.SAME -> R.string.same_pace
            Way.UP -> R.string.slower_same_heart
        },
    )
    Figure(title, clock(now), stringResource(R.string.pace_at, runs.atHr ?: 0, clock(before))) {
        // Up is faster, so what is drawn is the pace upside down.
        Trend(runs.easy.map { it.day to -it.levelS }, title, RunBlue) { stringResource(R.string.pace, clock(-it)) }
        Small(stringResource(R.string.up_is_faster))
    }
}

private fun LazyListScope.running(runs: RunProgress) {
    item {
        if (runs.change != null) {
            Pace(runs)
        } else {
            Section {
                CardTitle(stringResource(R.string.few_easy_runs))
                Small(stringResource(R.string.few_easy_runs_body))
            }
        }
    }
    val most = runs.weeks.maxOfOrNull { it.metres } ?: 0.0
    if (most > 0) {
        item {
            Section {
                CardTitle(stringResource(R.string.km_a_week))
                Row(Modifier.fillMaxWidth().padding(top = 12.dp), Arrangement.spacedBy(6.dp), Alignment.Bottom) {
                    for (w in runs.weeks) {
                        Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                            Small((w.metres / 1000).shown())
                            Box(
                                Modifier.fillMaxWidth().height((90 * w.metres / most).coerceAtLeast(2.0).dp)
                                    .clip(RoundedCornerShape(topStart = 4.dp, topEnd = 4.dp))
                                    .background(RunBlue.copy(alpha = if (w === runs.weeks.last()) 1f else 0.55f)),
                            )
                        }
                    }
                }
                Row(Modifier.fillMaxWidth().padding(top = 4.dp), Arrangement.SpaceBetween) {
                    Small(runs.weeks.first().monday.short())
                    Small(stringResource(R.string.this_week))
                }
            }
        }
    }
    item {
        Section {
            runs.longestM?.let { Fact(stringResource(R.string.longest_run), km(it)) }
            runs.underShare?.let { Fact(stringResource(R.string.easy_under), "${(100 * it).shown()}%") }
            if (runs.repeats.isNotEmpty()) Fact(stringResource(R.string.interval_repeats), runs.repeats.joinToString(" · "))
            Fact(stringResource(R.string.runs_done), stringResource(R.string.per_week, runs.perWeek.shown(1)))
        }
    }
}

// Pieces -------------------------------------------------------------------------------------------

@Composable
private fun Figure(title: String, value: String, detail: String, chart: @Composable () -> Unit) = Section {
    CardTitle(title)
    Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(8.dp)) {
        if (value.isNotEmpty()) Text(value, Modifier.alignByBaseline(), style = MaterialTheme.typography.headlineMedium)
        Small(detail, Modifier.alignByBaseline())
    }
    chart()
}

@Composable
private fun Fact(name: String, value: String) = Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), Arrangement.spacedBy(12.dp)) {
    Text(name, Modifier.weight(1f))
    Text(value, fontWeight = FontWeight.SemiBold)
}

/** One line over its days. Touching it reads the nearest one; otherwise it says the two ends. */
@Composable
private fun Trend(points: List<Pair<LocalDate, Double>>, name: String, color: Color, say: @Composable (Double) -> String) {
    if (points.isEmpty()) return
    var read by remember(points) { mutableStateOf<Int?>(null) }
    val low = points.minOf { it.second }
    val high = points.maxOf { it.second }
    val first = points.first()
    val last = points.last()
    val length = ChronoUnit.DAYS.between(first.first, last.first).coerceAtLeast(1)
    fun at(i: Int) = ChronoUnit.DAYS.between(first.first, points[i].first).toFloat() / length
    val description = stringResource(R.string.trend_description, first.first.short(), last.first.short(), say(first.second), say(last.second), name)
    val guide = MaterialTheme.colorScheme.outlineVariant
    Canvas(
        Modifier.fillMaxWidth().height(96.dp).padding(top = 12.dp).semantics { contentDescription = description }
            .pointerInput(points) { detectTapGestures { touch -> read = points.indices.minBy { abs(at(it) - touch.x / size.width) } } },
    ) {
        val edge = 6.dp.toPx()
        fun spot(i: Int) = Offset(
            edge + (size.width - 2 * edge) * at(i),
            if (high - low < 1e-9) size.height / 2 else edge + (size.height - 2 * edge) * ((high - points[i].second) / (high - low)).toFloat(),
        )
        drawLine(guide, Offset(0f, size.height), Offset(size.width, size.height), 1.dp.toPx())
        val line = Path().apply {
            moveTo(spot(0).x, spot(0).y)
            for (i in 1..points.lastIndex) lineTo(spot(i).x, spot(i).y)
        }
        drawPath(line, color, style = Stroke(2.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
        val marked = read ?: points.lastIndex
        read?.let { drawLine(guide, Offset(spot(it).x, 0f), Offset(spot(it).x, size.height), 1.dp.toPx()) }
        drawCircle(color, 5.dp.toPx(), spot(marked))
    }
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), Arrangement.SpaceBetween) {
        val chosen = read
        if (chosen == null) {
            Small("${first.first.short()}: ${say(first.second)}")
            Small("${last.first.short()}: ${say(last.second)}")
        } else {
            Small("${points[chosen].first.short()}: ${say(points[chosen].second)}", color = MaterialTheme.colorScheme.onSurface)
        }
    }
}
