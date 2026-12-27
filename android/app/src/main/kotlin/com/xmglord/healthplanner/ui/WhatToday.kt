package com.xmglord.healthplanner.ui

import androidx.annotation.StringRes
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.InputChip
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
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Advice
import com.xmglord.healthplanner.api.Reason
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunsHome
import com.xmglord.healthplanner.api.Suggestion
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.Why
import com.xmglord.healthplanner.api.sessionOf
import java.time.DayOfWeek
import java.time.format.TextStyle

private enum class Mood(@param:StringRes val label: Int) {
    WELL(R.string.mood_well),
    TIRED(R.string.mood_tired),
    ILL(R.string.mood_ill),
}

private fun Advice.by(mood: Mood) = when (mood) {
    Mood.WELL -> well
    Mood.TIRED -> tired
    Mood.ILL -> ill
}

/**
 * What to do today, by rule and with its reasons (R9.62). [onTake] gets what today becomes, and
 * tomorrow when it changes too; null leaves that day as it is.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WhatToday(
    advice: Advice,
    planned: List<WeekSession>,
    runs: RunsHome?,
    onTake: (today: List<WeekSession>?, tomorrow: List<WeekSession>?) -> Unit,
) {
    var asking by rememberSaveable { mutableStateOf(false) }
    var mood by rememberSaveable { mutableStateOf<Mood?>(null) }
    if (!asking) {
        val question = stringResource(R.string.what_today)
        if (planned.isEmpty()) {
            BigButton(question) { asking = true }
        } else {
            OutlinedButton({ asking = true }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) { Text(question) }
        }
        return
    }
    fun take(today: List<WeekSession>?, tomorrow: List<WeekSession>? = null) {
        asking = false
        mood = null
        val changed = today?.takeIf { t -> t.map { it.code } != planned.map { it.code } }
        if (changed != null || tomorrow != null) onTake(changed, tomorrow)
    }
    Section {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CardTitle(stringResource(R.string.how_do_you_feel), Modifier.weight(1f))
            TextButton({ take(null) }) { Text(stringResource(R.string.cancel)) }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (m in Mood.entries) FilterChip(m == mood, { mood = m }, { Text(stringResource(m.label)) })
        }
        mood?.let { Said(advice.by(it), planned, runs, ::take) }
    }
}

@Composable
private fun List<WeekSession>.names(): String =
    map { it.title() }.joinToString(" + ").ifEmpty { stringResource(R.string.type_rest) }

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Said(said: Suggestion, planned: List<WeekSession>, runs: RunsHome?, take: (List<WeekSession>?, List<WeekSession>?) -> Unit) {
    Small(stringResource(R.string.today_better), Modifier.padding(top = 12.dp))
    Text(said.sessions.names(), style = MaterialTheme.typography.headlineMedium)
    for (reason in said.reasons) {
        HorizontalDivider(Modifier.padding(top = 8.dp))
        Text(reason.shown(runs), Modifier.padding(top = 8.dp))
    }
    val tomorrow = said.tomorrow
    val same = said.sessions.map { it.code } == planned.map { it.code }
    when {
        tomorrow != null -> {
            BigButton(stringResource(R.string.soften_tomorrow, tomorrow.names())) { take(said.sessions, tomorrow) }
            TextButton({ take(said.sessions, null) }) { Text(stringResource(R.string.leave_tomorrow)) }
        }
        same -> BigButton(stringResource(R.string.training_ready)) { take(null, null) }
        else -> BigButton(stringResource(if (said.sessions.isEmpty()) R.string.rest_today else R.string.put_today)) { take(said.sessions, null) }
    }
    if (said.others.isNotEmpty()) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (s in said.others) TextButton({ take(listOf(s), null) }) { Text(stringResource(R.string.rather, s.title())) }
        }
    }
}

@Composable
private fun Reason.shown(runs: RunsHome?): String {
    val name = session?.title().orEmpty()
    val n = days ?: 0
    return when (why) {
        Why.IN_WEEK -> stringResource(R.string.why_in_week)
        Why.MISSED -> stringResource(R.string.why_missed, name, day?.within().orEmpty())
        Why.SINCE -> pluralStringResource(R.plurals.why_since, n, name, n, day?.within().orEmpty())
        Why.NEVER -> stringResource(R.string.why_never, name)
        Why.TOMORROW -> stringResource(R.string.why_tomorrow, name)
        Why.DISTANCE -> stringResource(R.string.why_distance, km(runs?.distance?.doneM ?: 0.0), km(runs?.distance?.limitM ?: 0.0))
        Why.IN_A_ROW -> pluralStringResource(R.plurals.why_in_a_row, n, n)
        Why.GAP -> pluralStringResource(R.plurals.why_gap, n, n)
        Why.ENOUGH -> stringResource(R.string.why_enough)
        Why.TIRED -> stringResource(R.string.why_tired)
        Why.ILL -> stringResource(R.string.why_ill)
        Why.SOFTER -> stringResource(R.string.why_softer, name)
    }
}

// The usual week -----------------------------------------------------------------------------------

/** What each weekday has until it is changed by hand (R9.63). Nothing is saved until the button. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun UsualWeek(home: TrainingHome, busy: Boolean, onSave: (List<List<String>>) -> Unit, onClose: () -> Unit) {
    val before = home.usual.map { d -> d.map { it.code } }
    var days by rememberSaveable { mutableStateOf(before) }
    var adding by rememberSaveable { mutableStateOf<Int?>(null) }
    val all = RunKind.entries.filter { home.runs != null }.map { it.code } + home.outlines.map { "strength:${it.name}" } + home.outlines.map { "light:${it.name}" }
    fun change(weekday: Int, codes: List<String>) {
        days = days.mapIndexed { i, d -> if (i == weekday) codes else d }
        adding = null
    }
    Column {
        Row(Modifier.fillMaxWidth().padding(end = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClose) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
            CardTitle(stringResource(R.string.usual_week), Modifier.weight(1f))
        }
        LazyColumn(Modifier.weight(1f), contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            item { Small(stringResource(R.string.usual_week_body), Modifier.padding(horizontal = 8.dp)) }
            item {
                Section {
                    for ((i, codes) in days.withIndex()) {
                        if (i > 0) HorizontalDivider()
                        val weekday = DayOfWeek.of(i + 1).getDisplayName(TextStyle.FULL, locale()).replaceFirstChar { it.titlecase(locale()) }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(weekday, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                            TextButton({ adding = if (adding == i) null else i }) { Text(stringResource(if (adding == i) R.string.cancel else R.string.add_short)) }
                        }
                        if (codes.isEmpty()) Small(stringResource(R.string.type_rest), Modifier.padding(bottom = 12.dp))
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            for (code in codes) {
                                val name = sessionOf(code).title()
                                InputChip(false, { change(i, codes - code) }, { Text(name) }, trailingIcon = {
                                    Icon(painterResource(R.drawable.ic_close), stringResource(R.string.take_off, name))
                                })
                            }
                        }
                        if (adding == i) {
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                val there = codes.map(::sessionOf)
                                for (s in all.map(::sessionOf).filter { s -> there.none { it.code == s.code || (it.name != null && it.name == s.name) } }) {
                                    FilterChip(false, { change(i, codes + s.code) }, { Text(s.title()) })
                                }
                            }
                        }
                    }
                }
            }
        }
        Box(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
            FilledTonalButton({ onSave(days) }, Modifier.fillMaxWidth().heightIn(min = 52.dp), enabled = !busy && days != before && days.any { it.isNotEmpty() }) {
                Text(stringResource(R.string.save))
            }
        }
    }
}
