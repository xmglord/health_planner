package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.DayWay
import com.xmglord.healthplanner.api.FilledMeal
import com.xmglord.healthplanner.data.closing
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.uncounted
import java.time.LocalDate

/** Ways to end a day nearer its target; null while they are computed. */
data class FillState(val day: LocalDate, val ways: List<DayWay>? = null, val problem: WeekProblem? = null)

private const val SHORT_KCAL = 0.07
private const val SHORT_PROTEIN_G = 10.0

/** The plan leaves the day well under. With a meal nobody can count, such as eating out, it cannot be said. */
fun DayView.fallsShort(): Boolean {
    if (closed || uncounted().isNotEmpty()) return false
    val kcal = target?.kcal ?: return false
    val lacksEnergy = (closing("kcal") ?: return false) < kcal * (1 - SHORT_KCAL)
    val lacksProtein = target.proteinG?.let { (closing("protein_g") ?: it) < it - SHORT_PROTEIN_G } ?: false
    return lacksEnergy || lacksProtein
}

/** What has to change in the plan of a meal to be as proposed. The lines that stay keep their id. */
fun DayView.changeTo(filled: FilledMeal): MealChange {
    val wanted = filled.lines.associateBy { it.productId to it.unit }
    val now = pending(filled.meal).associateBy { it.productId to it.unit }
    return MealChange(
        removed = now.filter { it.key !in wanted }.map { it.value.id },
        changed = now.mapNotNull { (key, item) ->
            wanted[key]?.takeIf { it.quantity != item.quantity }?.let { AdjustLine(item.id, Amount(it.quantity, it.unit)) }
        },
        added = wanted.filter { it.key !in now }.map { AddedLine(it.value.productId, Amount(it.value.quantity, it.value.unit)) },
    )
}

@Composable
fun FillButton(day: DayView, onFill: () -> Unit) {
    if (!day.fallsShort()) return
    OutlinedButton(onFill, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp)) { Text(stringResource(R.string.fill_day)) }
}

@Composable
fun FillSheet(state: FillState, day: DayView, actions: PlannerActions) = Sheet(stringResource(R.string.fill_day), actions::closeFill) {
    FillWays(state, day, actions)
}

@Composable
fun ColumnScope.FillWays(state: FillState, day: DayView, actions: PlannerActions) {
    val target = day.target
    val ways = state.ways
    when {
        state.problem != null -> Text(stringResource(state.problem.text), color = MaterialTheme.colorScheme.tertiary)
        ways == null -> LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 24.dp))
        ways.isEmpty() -> Text(stringResource(R.string.fill_none))
        else -> for (way in ways) {
            for (meal in way.meals.filter { it.changed }) {
                Small(stringResource(meal.meal.label), Modifier.padding(top = 8.dp), meal.meal.color)
                Changes(day, meal)
            }
            Text(
                stringResource(R.string.fill_ends, way.kcal.shown(), target?.kcal?.shown().orEmpty(), way.proteinG.shown()),
                Modifier.padding(top = 8.dp),
                style = MaterialTheme.typography.titleSmall,
            )
            Button(
                {
                    actions.closeFill()
                    for (m in way.meals.filter { it.changed }) actions.changeMeal(day.day, m.meal, day.changeTo(m))
                },
                Modifier.fillMaxWidth().padding(vertical = 8.dp).heightIn(min = 48.dp),
            ) { Text(stringResource(R.string.fill_use)) }
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
        }
    }
}

/** Only what is different: more of something, something new, something out. */
@Composable
private fun Changes(day: DayView, meal: FilledMeal) {
    val change = day.changeTo(meal)
    val now = day.pending(meal.meal)
    for (line in change.changed) {
        val item = now.single { it.id == line.planItemId }
        val from = amount(item.quantity ?: 0.0, line.quantity.unit)
        Text(stringResource(R.string.fill_changed, item.productName.orEmpty(), from, amount(line.quantity.value, line.quantity.unit)))
    }
    for (line in change.added) {
        val name = meal.lines.first { it.productId == line.productId }.name
        Text(stringResource(R.string.fill_added, name, amount(line.quantity.value, line.quantity.unit)))
    }
    for (id in change.removed) Text(stringResource(R.string.fill_removed, now.single { it.id == id }.productName.orEmpty()))
}
