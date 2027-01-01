package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.displaced
import com.xmglord.healthplanner.api.without
import java.time.LocalDate

/** How far ahead a session can be put from here. */
private const val DAYS_AHEAD = 7L

/** The day changes its type and training still has something else for it: only the user knows what happens with that. */
@Composable
fun RetypeSheet(home: TrainingHome, day: LocalDate, today: LocalDate, type: DayTypeName, actions: PlannerActions, onClose: () -> Unit) {
    val out = remember(home, day, type) { home.displaced(day, today, type) }
    var choosing by remember { mutableStateOf(false) }
    fun settle(sessions: Map<LocalDate, List<WeekSession>> = emptyMap()) {
        onClose()
        actions.setDayType(day, type, sessions)
    }
    val names = out.map { it.title() }.joinToString(" + ")
    Sheet(stringResource(if (choosing) R.string.retype_where else R.string.retype_title, names), onClose) {
        if (choosing) {
            val days = (0..DAYS_AHEAD).map { today.plusDays(it) }.filter { it != day }
            for (to in days) {
                val there = home.week.find { it.day == to }?.sessions.orEmpty().map { it.title() }
                val has = if (there.isEmpty()) stringResource(R.string.type_rest) else there.joinToString(" + ")
                Choice("${to.relativeTo(today)} · $has") { settle(home.without(out, day, today, to)) }
            }
        } else {
            Text(stringResource(R.string.retype_body, day.relativeTo(today), stringResource(type.label)))
            BigButton(stringResource(R.string.retype_move)) { choosing = true }
            Choice(stringResource(R.string.retype_remove)) { settle(home.without(out, day, today)) }
            Choice(stringResource(R.string.retype_leave)) { settle() }
        }
    }
}

@Composable
private fun Choice(text: String, onClick: () -> Unit) =
    OutlinedButton(onClick, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 52.dp)) { Text(text) }
