package com.xmglord.healthplanner.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.ExerciseDone
import com.xmglord.healthplanner.api.Figures
import com.xmglord.healthplanner.api.PastDay
import com.xmglord.healthplanner.api.PastRun
import com.xmglord.healthplanner.api.PastSession
import com.xmglord.healthplanner.api.PastWeek
import com.xmglord.healthplanner.api.RunDay
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.Side
import com.xmglord.healthplanner.api.Sport
import com.xmglord.healthplanner.api.TrainingDay
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.temporal.TemporalAdjusters
import kotlin.math.roundToInt

/*
 * A day that passed (R9.60): what the watch recorded, never what the week had for it. What was just
 * read, or is in the snapshot, is there before Garmin's figures arrive.
 */

private const val COLUMNS = 3
private const val SECONDS = "seconds"

fun LocalDate.monday(): LocalDate = with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))

/** What the week read from the watch says of a day, with anything stored since. */
fun PastWeek?.on(day: LocalDate, stored: TrainingDay?, ran: RunDay?): PastDay {
    val read = this?.days?.find { it.day == day } ?: PastDay(day)
    val sessions = read.sessions.map { it.done.id }
    val runs = read.runs.map { it.done.id }
    val newRuns = ran?.done.orEmpty().filter { it.id !in runs }.map { PastRun(it) }
    val newSessions = stored?.done.orEmpty().filter { it.id !in sessions }.map { PastSession(it) }
    return read.copy(sessions = read.sessions + newSessions, runs = read.runs + newRuns)
}

val PastDay.trained: Boolean get() = sessions.isNotEmpty() || runs.isNotEmpty() || others.isNotEmpty()

@Composable
fun PastSessionCard(past: PastSession) = Section {
    val figures = past.figures
    SessionTitle(past.done.sessionType ?: stringResource(R.string.type_strength), stringResource(R.string.from_garmin).takeIf { figures != null })
    if (figures != null) {
        val sets = past.done.exercises.sumOf { e -> e.sets.map { it.number }.distinct().size }
        Facts(
            time(figures) to stringResource(R.string.fact_duration),
            sets.toString() to stringResource(R.string.fact_sets),
            *body(figures),
        )
    }
    for (e in past.done.exercises) {
        HorizontalDivider()
        PastExercise(e, past.done.id)
    }
}

/** Touching it opens its sets. */
@Composable
private fun PastExercise(e: ExerciseDone, session: Int) {
    var open by rememberSaveable(session, e.track) { mutableStateOf(false) }
    val seconds = e.measure == SECONDS
    Column(Modifier.fillMaxWidth().clickable { open = !open }.heightIn(min = 56.dp).padding(vertical = 8.dp), Arrangement.Center) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(e.exercise, fontWeight = FontWeight.SemiBold)
                for ((load, kg) in e.sets.map { it.load to it.loadKg }.distinct()) Small(loadText(load, kg))
            }
            Text(e.values { it.value.shown() } + if (seconds) " s" else "")
        }
        if (!open) return@Column
        for (s in e.sets) {
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(12.dp)) {
                val side = when (s.side) {
                    Side.LEFT -> stringResource(R.string.side_left)
                    Side.RIGHT -> stringResource(R.string.side_right)
                    null -> null
                }
                Small(listOfNotNull(stringResource(R.string.set_number, s.number), side?.lowercase(locale())).joinToString(", "), Modifier.weight(1f))
                val did = if (seconds) "${s.value.shown()} s" else pluralStringResource(R.plurals.repetitions, s.value.toInt(), s.value.shown())
                val asked = s.target?.takeIf { it != s.value }?.let { stringResource(R.string.training_plan, it.shown()) }
                val left = s.rir?.takeIf { e.setType != SetType.SKILL }?.let { "RIR ${it.shown()}" }
                Small(listOfNotNull(did, asked, left).joinToString(" · "))
            }
        }
    }
}

@Composable
private fun time(f: Figures) = stringResource(R.string.minutes, (f.durationS / 60).roundToInt().toDouble().shown())

/** What the body did: energy and heart rate, where the watch has them. */
@Composable
fun body(f: Figures): Array<Pair<String, String>> = listOfNotNull(
    f.kcal?.let { it.toDouble().shown() to stringResource(R.string.fact_kcal) },
    f.avgHr?.let { it.toString() to stringResource(R.string.fact_mean_hr) },
    f.maxHr?.let { it.toString() to stringResource(R.string.fact_top_hr) },
).toTypedArray()

@Composable
fun Facts(vararg facts: Pair<String, String>) = Column(Modifier.padding(vertical = 8.dp), Arrangement.spacedBy(8.dp)) {
    for (row in facts.toList().chunked(COLUMNS)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((value, name) in row) {
                Column(Modifier.weight(1f)) {
                    Text(value, style = MaterialTheme.typography.titleMedium)
                    Small(name)
                }
            }
            repeat(COLUMNS - row.size) { Box(Modifier.weight(1f)) }
        }
    }
}

/** The watch has it and its sets, or what kind of run it was, are not stored yet. */
@Composable
fun Unread(f: Figures, day: LocalDate, busy: Boolean, actions: TrainingActions) = Section {
    SessionTitle(f.name, stringResource(R.string.from_garmin))
    val far = f.distanceM.takeIf { it > 0 }?.let { km(it) to stringResource(R.string.fact_distance) }
    Facts(*listOfNotNull(time(f) to stringResource(R.string.fact_duration), far).toTypedArray(), *body(f))
    when (f.kind) {
        Sport.STRENGTH -> BigButton(stringResource(R.string.read_sets), enabled = !busy) { actions.read(day) }
        Sport.RUN -> BigButton(stringResource(R.string.read_the_run), enabled = !busy) { actions.readRun(day) }
        else -> Unit
    }
}

/** A dash instead of a dot: they are there, and they are not training. */
@Composable
fun Walks(walks: List<Figures>) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 8.dp),
    Arrangement.spacedBy(10.dp),
    Alignment.CenterVertically,
) {
    Dash()
    Small(
        listOf(
            pluralStringResource(R.plurals.walks, walks.size, walks.size),
            km(walks.sumOf { it.distanceM }),
            stringResource(R.string.minutes, (walks.sumOf { it.durationS } / 60).roundToInt().toDouble().shown()),
        ).joinToString(" · "),
    )
}

@Composable
fun Dash() = Box(Modifier.size(width = 10.dp, height = 3.dp).clip(RoundedCornerShape(2.dp)).background(MaterialTheme.colorScheme.onSurfaceVariant))
