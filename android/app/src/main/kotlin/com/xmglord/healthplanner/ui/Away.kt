package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.data.adjustment
import com.xmglord.healthplanner.data.closing
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.uncounted

/* A meal that will be eaten out (requirement R9.67): how much fits with the rest of the day as it is. */

private val SAVED_ROOM = listOf(0.0 to R.string.room_as_is, 150.0 to R.string.room_some, 300.0 to R.string.room_more)

/** The line of the plan that says the meal is eaten out. */
private fun DayView.away(meal: Meal): PlanItem? =
    plan.find { it.meal == meal && it.status == PlanStatus.PENDING && it.placeholderText != null }

fun DayView.awayLabel(meal: Meal): Int = if (away(meal) == null) R.string.will_eat_out else R.string.see_what_fits

/** The protein still missing for the day, without what the meal had planned at home. */
fun DayView.proteinFor(meal: Meal): Double? = target?.proteinG?.let { goal ->
    closing("protein_g")?.let { goal - it + pending(meal).sumOf { p -> p.expected("protein_g") ?: 0.0 } }?.coerceAtLeast(0.0)
}

/** Under a meal eaten out: what is left for it. */
@Composable
fun AwayRoom(day: DayView, meal: Meal) {
    if (day.away(meal) == null) return
    val room = day.roomFor(meal, true) ?: return
    val shared = day.uncounted().size > 1
    Small(stringResource(if (shared) R.string.away_fits_shared else R.string.away_fits, room.shown()), color = MaterialTheme.colorScheme.onSurface)
    if (!shared) day.proteinFor(meal)?.let { Small(stringResource(R.string.away_protein, it.shown())) }
}

@Composable
fun AwaySheet(meal: Meal, day: DayView, order: List<Meal>, actions: PlannerActions, onClose: () -> Unit, onLook: () -> Unit) =
    Sheet(stringResource(R.string.away_title, stringResource(meal.label)), onClose) { AwayForm(meal, day, order, actions, onClose, onLook) }

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ColumnScope.AwayForm(meal: Meal, day: DayView, order: List<Meal>, actions: PlannerActions, onClose: () -> Unit, onLook: () -> Unit) {
    var saved by rememberSaveable { mutableStateOf(0.0) }
    val away = day.away(meal)
    val adjustment = day.adjustment(saved, order - meal)
    // Only what the other meals can really give up.
    val room = day.roomFor(meal, true)?.plus(saved - adjustment.leftKcal)
    if (room != null) {
        Small(stringResource(R.string.meal_has_room))
        Text(stringResource(R.string.kcal, room.shown()), style = MaterialTheme.typography.displayMedium)
    }
    day.proteinFor(meal)?.let { Small(stringResource(R.string.away_protein, it.shown())) }
    CardTitle(stringResource(R.string.save_room), Modifier.padding(top = 12.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((kcal, label) in SAVED_ROOM) FilterChip(kcal == saved, { saved = kcal }, { Text(stringResource(label)) })
    }
    if (saved == 0.0) Small(stringResource(R.string.rest_as_is)) else AdjustmentLines(adjustment)
    AiButton(stringResource(R.string.say_or_menu)) {
        onClose()
        onLook()
    }
    val text = stringResource(R.string.week_eat_out)
    BigButton(stringResource(R.string.save_in_plan), enabled = away == null || adjustment.changes.isNotEmpty()) {
        onClose()
        if (away == null) actions.changeMeal(day.day, meal, MealChange(outText = text))
        if (adjustment.changes.isNotEmpty()) actions.adjustPlan(day.day, adjustment.lines)
    }
    if (away != null) {
        TextButton(
            {
                onClose()
                actions.changeMeal(day.day, meal, MealChange(removed = listOf(away.id)))
            },
        ) { Text(stringResource(R.string.better_at_home)) }
    }
}
