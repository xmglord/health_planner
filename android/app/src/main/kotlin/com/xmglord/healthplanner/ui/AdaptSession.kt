package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.Swap
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WeekSession
import java.time.LocalDate

/*
 * What hurts and what is missing, inside the session it is about (R8.34, R9.61). Marking it points
 * at exercises. A model may propose others; the user accepts them one by one, and the figures are
 * the rules'.
 */

private const val NOTE_LENGTH = 300
private val SORE = listOf(
    "shoulder" to R.string.region_shoulder,
    "elbow" to R.string.region_elbow,
    "wrist" to R.string.region_wrist,
    "grip" to R.string.region_grip,
    "upper_back" to R.string.region_upper_back,
    "lower_back" to R.string.region_lower_back,
    "hip" to R.string.region_hip,
    "knee" to R.string.region_knee,
    "ankle" to R.string.region_ankle,
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LookAfter(session: WeekSession, home: TrainingHome, on: LocalDate, state: TrainingState, actions: TrainingActions) =
    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        val care = state.care
        val name = session.name.orEmpty()
        var sore by rememberSaveable(on.toEpochDay(), name) { mutableStateOf(care.sore.isNotEmpty()) }
        var missing by rememberSaveable(on.toEpochDay(), name) { mutableStateOf(care.missingOn(on).isNotEmpty()) }
        var note by rememberSaveable(on.toEpochDay(), name) { mutableStateOf("") }
        val gap = Arrangement.spacedBy(8.dp)
        FlowRow(horizontalArrangement = gap) {
            FilterChip(sore || care.sore.isNotEmpty(), { sore = !sore }, { Text(stringResource(R.string.care_sore)) })
            FilterChip(missing || care.missingOn(on).isNotEmpty(), { missing = !missing }, { Text(stringResource(R.string.care_missing)) })
        }
        if (sore) {
            FlowRow(horizontalArrangement = gap) {
                for ((region, label) in SORE) {
                    val marked = region in care.sore
                    FilterChip(marked, { actions.careFor(care.copy(sore = if (marked) care.sore - region else care.sore + region)) }, { Text(stringResource(label)) })
                }
            }
        }
        if (missing) {
            val equipment = home.outlines.flatMap { o -> o.exercises.flatMap { it.equipment } }.distinct().sorted()
            FlowRow(horizontalArrangement = gap) {
                for (e in equipment) {
                    val marked = e in care.missing
                    // Rain is of a day until it is said to be of the week.
                    val whenever = if (care.missing.isEmpty()) on else care.missingOn
                    FilterChip(marked, { actions.careFor(care.copy(missing = if (marked) care.missing - e else care.missing + e, missingOn = whenever)) }, { Text(e) })
                }
            }
            if (care.missing.isNotEmpty()) {
                FlowRow(horizontalArrangement = gap) {
                    FilterChip(care.missingOn == on, { actions.careFor(care.copy(missingOn = on)) }, { Text(stringResource(R.string.care_this_day)) })
                    FilterChip(care.missingOn == null, { actions.careFor(care.copy(missingOn = null)) }, { Text(stringResource(R.string.care_all_week)) })
                }
            }
        }
        if (sore || missing) {
            OutlinedTextField(
                note,
                { note = it.take(NOTE_LENGTH) },
                Modifier.fillMaxWidth().padding(top = 8.dp),
                placeholder = { Text(stringResource(R.string.adapt_example)) },
            )
            val said = note.isNotBlank() || care.sore.isNotEmpty() || care.missingOn(on).isNotEmpty()
            val language = locale().language
            AiButton(stringResource(R.string.adapt_ask), enabled = said && !state.busy) {
                actions.adapt(on, name, session.kind == SessionKind.LIGHT, note.trim(), language)
            }
            Small(stringResource(R.string.care_hint), Modifier.padding(top = 4.dp))
        }
        state.adapted?.takeIf { it.day == on && it.sessionType == name }?.let { Answer(it, state.busy, actions) }
    }

@Composable
private fun Answer(answer: AdaptedSession, busy: Boolean, actions: TrainingActions) {
    val said = answer.said
    AiTag(stringResource(R.string.adapt_answer), Modifier.padding(top = 12.dp))
    when {
        said.seeSomeone -> Text(stringResource(R.string.adapt_stop), Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.tertiary)
        said.swaps.isEmpty() -> Text(stringResource(if (answer.settled) R.string.adapt_done else R.string.adapt_none), Modifier.padding(top = 8.dp))
        else -> for ((n, swap) in said.swaps.withIndex()) {
            if (n > 0) HorizontalDivider()
            Offer(swap, busy, actions)
        }
    }
}

@Composable
private fun Offer(swap: Swap, busy: Boolean, actions: TrainingActions) = Column(Modifier.padding(top = 8.dp)) {
    val to = swap.replacement
    Text(
        if (to != null) stringResource(R.string.adapt_replace, swap.exercise, to) else stringResource(R.string.adapt_drop, swap.exercise),
        fontWeight = FontWeight.SemiBold,
    )
    Small(swap.reason.ifEmpty { stringResource(R.string.adapt_no_other) })
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton({ actions.takeSwap(swap) }, enabled = !busy) { Text(stringResource(if (to != null) R.string.adapt_yes else R.string.adapt_yes_drop)) }
        TextButton({ actions.leaveSwap(swap) }) { Text(stringResource(R.string.adapt_no)) }
    }
}
