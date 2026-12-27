package com.xmglord.healthplanner.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Figures
import com.xmglord.healthplanner.api.RunDay
import com.xmglord.healthplanner.api.RunDone
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunLimits
import com.xmglord.healthplanner.api.RunPlan
import com.xmglord.healthplanner.api.RunReading
import com.xmglord.healthplanner.api.RunStep
import com.xmglord.healthplanner.api.RunsHome
import java.time.LocalDate
import kotlin.math.roundToInt

private const val USUAL_SPEED = 2.2 // metres a second, while there is no run to take it from

@Composable
fun km(metres: Double): String = stringResource(R.string.km, (metres / 1000).shown(1))

@Composable
private fun minutes(seconds: Double): String = stringResource(R.string.minutes, (seconds / 60).roundToInt().toDouble().shown())

/** About how far it goes, for the week's sum: a time at the pace of the last run of its kind. */
fun RunPlan.metres(): Double {
    distanceM?.let { return it }
    val speed = last?.takeIf { it.durationS > 0 }?.let { it.distanceM / it.durationS } ?: USUAL_SPEED
    return speed * (seconds ?: 0.0)
}

/** One run of a day: what it asks for, when to ease off, and how it went once it is done. */
@Composable
fun RunCard(
    kind: RunKind,
    day: LocalDate,
    today: LocalDate,
    now: RunDay?,
    runs: RunsHome,
    state: TrainingState,
    actions: TrainingActions,
    foot: @Composable () -> Unit,
) {
    val planned = now?.planned?.takeIf { it.plan.kind == kind }
    val done = now?.done.orEmpty()
    val plan = planned?.plan ?: runs.next.find { it.kind == kind } ?: return
    val mine = done.filter { it.kind == kind }
    if (mine.isNotEmpty()) {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { for (run in mine) Done(run, plan.limits) }
        return
    }
    var more by rememberSaveable(day.toEpochDay(), kind) { mutableStateOf(false) }
    val name = kind.title()
    Section {
        SessionTitle(name, stringResource(R.string.on_your_watch).takeIf { planned?.onWatch == true })
        Text(plan.figure(), style = MaterialTheme.typography.displayMedium)
        val main = plan.steps.find { it.role == "main" || it.role == "work" }?.range()
        val total = plan.seconds?.let { stringResource(R.string.run_total, minutes(it)) }
        Small(listOfNotNull(main, total).joinToString(" · "))
        Blocks(plan.steps)
        Text(ease(plan))
        if (more) {
            Steps(plan)
            Why(plan)
        }
        TextButton({ more = !more }) { Text(stringResource(if (more) R.string.less_detail else R.string.more_detail)) }
        when {
            day > today.plusDays(1) -> Small(stringResource(R.string.run_later))
            day < today -> BigButton(stringResource(R.string.run_read), enabled = !state.busy) { actions.readRun(day) }
            planned?.onWatch == true -> if (day == today) {
                BigButton(stringResource(R.string.run_read), enabled = !state.busy) { actions.readRun(day) }
            } else {
                Small(stringResource(R.string.training_on_watch))
            }
            else -> {
                BigButton(stringResource(R.string.training_send), enabled = !state.busy) { actions.sendRun(day, kind, name) }
                if (day == today) TextButton({ actions.readRun(day) }, enabled = !state.busy) { Text(stringResource(R.string.run_did)) }
            }
        }
        foot()
    }
}

/** A run that was not one of the day's, or of a day that passed. */
@Composable
fun OtherRun(run: RunDone, runs: RunsHome?, figures: Figures? = null) = Done(run, runs?.next?.firstOrNull()?.limits, figures)

@Composable
private fun RunPlan.figure(): String = when (kind) {
    RunKind.EASY -> minutes((mainS ?: 0).toDouble())
    RunKind.LONG -> km(distanceM ?: 0.0)
    RunKind.INTERVALS -> stringResource(R.string.run_repeats, repeats ?: 0, ((steps.find { it.role == "work" }?.seconds ?: 0) / 60))
}

@Composable
private fun RunStep.range(): String? = when {
    high == null || low == null -> null
    role == "work" -> stringResource(R.string.bpm_between, low, high)
    else -> stringResource(R.string.bpm_up_to, high)
}

@Composable
private fun Steps(plan: RunPlan) {
    for (step in plan.steps) {
        HorizontalDivider()
        Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), Arrangement.spacedBy(12.dp)) {
            val name = stringResource(step.name())
            Text(if (step.times > 1) stringResource(R.string.step_times, name, step.times) else name, Modifier.weight(1f))
            val long = step.seconds?.let { minutes(it.toDouble()) } ?: km(step.metres ?: 0.0)
            Small(listOfNotNull(long, step.range()).joinToString(", "))
        }
    }
    HorizontalDivider()
}

private fun RunStep.name(): Int = when (role) {
    "warmup" -> R.string.step_warmup
    "work" -> R.string.step_work
    "recovery" -> R.string.step_recovery
    "cooldown" -> R.string.step_cooldown
    else -> R.string.step_main
}

/** The shape of the run: as wide as it lasts, and as tall as it is hard. */
@Composable
private fun Blocks(steps: List<RunStep>) {
    val shown = steps.takeWhile { it.times == 1 } +
        steps.filter { it.times > 1 }.let { inside -> List(inside.firstOrNull()?.times ?: 0) { inside }.flatten() } +
        steps.dropWhile { it.times == 1 }.filter { it.times == 1 }
    val colors = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth().height(72.dp).padding(vertical = 8.dp).clearAndSetSemantics {},
        Arrangement.spacedBy(3.dp),
        Alignment.Bottom,
    ) {
        for (s in shown) {
            val (height, color) = when (s.role) {
                "work" -> 56.dp to colors.tertiary
                "main" -> 36.dp to RunBlue
                "recovery" -> 18.dp to RunBlue
                else -> 14.dp to colors.surfaceContainerHighest
            }
            Box(Modifier.weight((s.seconds ?: 1800).toFloat()).height(height).clip(RoundedCornerShape(5.dp)).background(color))
        }
    }
}

@Composable
private fun ease(plan: RunPlan): String =
    if (plan.kind == RunKind.INTERVALS) {
        stringResource(R.string.run_ease_intervals, plan.limits.recoveryHigh)
    } else {
        stringResource(R.string.run_ease_easy, plan.limits.easyCap, plan.limits.easyBack)
    }

/** What moved it, or why it did not move. */
@Composable
private fun Why(plan: RunPlan) = Column(Modifier.padding(top = 8.dp)) {
    plan.last?.let {
        val was = when (plan.kind) {
            RunKind.EASY -> minutes(it.mainS)
            RunKind.LONG -> km(it.distanceM)
            RunKind.INTERVALS -> stringResource(R.string.run_repeats_done, it.repeats)
        }
        Small(stringResource(R.string.run_last, was, it.day.short()))
    }
    val why = when (plan.outcome) {
        "progress" -> R.string.run_progress
        "hold_gap" -> R.string.run_hold_gap
        "hold_max" -> R.string.run_hold_max
        "capped" -> R.string.run_capped
        "start" -> R.string.run_start
        else -> R.string.run_hold
    }
    Small(stringResource(why))
}

@Composable
private fun Done(run: RunDone, limits: RunLimits?, figures: Figures? = null) = Section {
    SessionTitle(run.kind?.title() ?: stringResource(R.string.run_free), stringResource(if (figures == null) R.string.done_mark else R.string.from_garmin))
    Text(km(run.distanceM), style = MaterialTheme.typography.displayMedium)
    val pace = if (run.distanceM > 0) (run.durationS / (run.distanceM / 1000)).roundToInt() else 0
    val clock = "%d:%02d".format(pace / 60, pace % 60)
    if (figures == null) {
        val mean = run.avgHr?.let { stringResource(R.string.bpm_mean, it) }
        Small(listOfNotNull(minutes(run.durationS), stringResource(R.string.pace, clock), mean).joinToString(" · "))
    } else {
        Facts(
            minutes(run.durationS) to stringResource(R.string.fact_duration),
            clock to stringResource(R.string.fact_pace),
            *body(figures),
        )
    }
    if (run.chart.isNotEmpty() && limits != null) {
        val top = run.chart.max()
        val bottom = minOf(run.chart.min(), limits.easyBack) - 15
        Row(Modifier.fillMaxWidth().height(80.dp).padding(vertical = 8.dp).clearAndSetSemantics {}, Arrangement.spacedBy(2.dp), Alignment.Bottom) {
            for (bpm in run.chart) {
                val over = bpm > limits.easyCap
                Box(
                    Modifier.weight(1f).height((64 * (bpm - bottom) / (top - bottom).coerceAtLeast(1)).coerceAtLeast(2).dp)
                        .clip(RoundedCornerShape(2.dp)).background(if (over) MaterialTheme.colorScheme.tertiary else RunBlue),
                )
            }
        }
        Small(stringResource(R.string.run_chart, limits.easyCap))
    }
    when {
        run.kind == RunKind.INTERVALS && run.asPlanned != null ->
            Text(stringResource(if (run.asPlanned) R.string.run_repeats_well else R.string.run_repeats_short, run.repeats))
        run.underShare != null && run.kind != RunKind.INTERVALS ->
            Text(stringResource(R.string.run_under, minutes(run.mainS * run.underShare), minutes(run.mainS)))
    }
}

/** A run made without its workout: its pace does not say what it was. */
@Composable
fun WhatWasIt(ask: RunReading, day: LocalDate, busy: Boolean, actions: TrainingActions) = Section {
    CardTitle(stringResource(R.string.run_what))
    Small("${km(ask.distanceM)} · ${minutes(ask.durationS)}")
    for (kind in RunKind.entries) {
        OutlinedButton({ actions.sayRun(day, ask.activityId, kind) }, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp), enabled = !busy) {
            Text(kind.title())
        }
    }
    TextButton({ actions.sayRun(day, ask.activityId, null) }, enabled = !busy) { Text(stringResource(R.string.run_other)) }
}
