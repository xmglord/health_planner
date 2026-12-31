package com.xmglord.healthplanner.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DietKind
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.data.broken

/*
 * Another meal in place of the planned one (requirements R9.69, R9.70): what the user asks for in
 * their words, what they put together, what they ate before, and why the planned one will not do.
 */

private const val ASK_LENGTH = 300
private const val MOST_FOODS = 8
private const val USUAL_FOODS = 8

private enum class Why { ASKING, PAIR, STOP, TODAY }

/** A food of the meal as it is. */
data class Food(val id: Int, val name: String)

/**
 * [slot] is the meal and its room; [now] what it has. With [past], what was eaten before is asked
 * for too. [onPick] says whether a model chose the foods.
 */
@Composable
fun ColumnScope.MealChoices(
    slot: Slot,
    now: List<Food>,
    snapshot: Snapshot,
    state: DietState,
    diet: DietActions,
    past: Boolean = true,
    onPick: (WeekMeal, fromAi: Boolean) -> Unit,
) {
    val mine = state.takeIf { it.slot == slot } ?: DietState()
    if (past) LaunchedEffect(slot) { diet.options(slot) }
    if (now.isNotEmpty()) WhyNot(now, diet)
    HorizontalDivider(Modifier.padding(vertical = 16.dp))
    var building by rememberSaveable { mutableStateOf(false) }
    if (building) {
        Build(slot, snapshot, mine, diet, { building = false }) { onPick(it, false) }
        return
    }
    var text by rememberSaveable { mutableStateOf("") }
    CardTitle(stringResource(R.string.want_title))
    OutlinedTextField(
        text,
        { text = it.take(ASK_LENGTH) },
        Modifier.fillMaxWidth().padding(top = 8.dp),
        label = { Text(stringResource(R.string.want_label)) },
        placeholder = { Text(stringResource(R.string.want_example)) },
    )
    AiButton(stringResource(R.string.want_find), enabled = text.isNotBlank() && mine.waiting != DietWait.ASKED) { diet.ask(slot, text.trim()) }
    if (mine.waiting == DietWait.ASKED) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
    if (mine.waiting == null) mine.problem?.let { Text(stringResource(it.text), Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.tertiary) }
    for (meal in mine.asked) Choice(meal, snapshot, fromAi = true) { onPick(meal, true) }
    if (mine.notFound.isNotEmpty()) {
        Small(
            stringResource(R.string.want_not_found, mine.notFound.joinToString(", ")),
            Modifier.padding(top = 8.dp),
            MaterialTheme.colorScheme.tertiary,
        )
    }
    OutlinedButton({ building = true }, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp)) { Text(stringResource(R.string.build_mine)) }
    if (!past) return
    CardTitle(stringResource(R.string.eaten_before), Modifier.padding(top = 20.dp))
    when {
        mine.past != null -> {
            val others = mine.past.filter { m -> m.lines.map { it.productId }.toSet() != now.map { it.id }.toSet() }
            for (meal in others) Choice(meal, snapshot) { onPick(meal, false) }
            if (others.isEmpty()) Small(stringResource(R.string.eaten_none))
        }
        mine.waiting == DietWait.OPTIONS -> LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
        else -> TextButton({ diet.options(slot) }) { Text(stringResource(R.string.retry)) }
    }
}

@Composable
private fun Choice(meal: WeekMeal, snapshot: Snapshot, fromAi: Boolean = false, onPick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onPick).heightIn(min = 56.dp).padding(vertical = 10.dp)) {
        if (fromAi) AiTag(stringResource(R.string.ai_idea), Modifier.padding(bottom = 4.dp))
        Text(meal.lines.map { "${it.name} ${amount(it.quantity, it.unit)}" }.joinToString(", "))
        Small("${stringResource(R.string.kcal, meal.kcal.shown())} · ${stringResource(R.string.week_protein, meal.proteinG.shown())}")
        Notes(meal, snapshot)
    }
    HorizontalDivider()
}

/** What would have to be bought, and the user's own rules it does not keep. They decide. */
@Composable
private fun Notes(meal: WeekMeal, snapshot: Snapshot) {
    val stock = snapshot.stock.associate { it.productId to it.stock }
    val gone = meal.lines.filter { (stock[it.productId] ?: 0.0) <= 0 }.map { it.name }
    if (gone.isNotEmpty()) Small(stringResource(R.string.not_at_home, gone.joinToString(", ")))
    for (rule in snapshot.rules.broken(meal.lines.map { it.productId }.toSet())) {
        Small(stringResource(R.string.against_rule, rule.fields.shown()), color = MaterialTheme.colorScheme.tertiary)
    }
}

/** The user chooses the foods, and the server says how much of each. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ColumnScope.Build(slot: Slot, snapshot: Snapshot, state: DietState, diet: DietActions, onBack: () -> Unit, onPick: (WeekMeal) -> Unit) {
    var foods by rememberSaveable { mutableStateOf(emptyList<Int>()) }
    val eaten = snapshot.timesEaten()
    val usual = snapshot.products.filter { it.id in eaten }.sortedByDescending { eaten[it.id] }.take(USUAL_FOODS)
    val shown = (usual + snapshot.products.filter { it.id in foods }).distinctBy { it.id }
    CardTitle(stringResource(R.string.build_mine))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (p in shown) {
            val on = p.id in foods
            FilterChip(on, { foods = if (on) foods - p.id else foods + p.id }, { Text(p.name) }, enabled = on || foods.size < MOST_FOODS)
        }
    }
    // Each food added starts the search again.
    key(foods.size) {
        ProductSearch(snapshot.products, eaten) { if (it.id !in foods && foods.size < MOST_FOODS) foods = foods + it.id }
    }
    val built = state.built?.takeIf { b -> b.lines.map { it.productId }.toSet() == foods.toSet() }
    if (built == null) {
        BigButton(stringResource(R.string.build_amounts), enabled = foods.isNotEmpty() && state.waiting != DietWait.BUILT) { diet.build(slot, foods) }
        if (state.waiting == DietWait.BUILT) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
        if (state.waiting == null) state.problem?.let { Text(stringResource(it.text), Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.tertiary) }
    } else {
        for (line in built.lines) {
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(12.dp)) {
                Text(line.name, Modifier.weight(1f))
                Text(amount(line.quantity, line.unit))
            }
        }
        Small("${stringResource(R.string.kcal, built.kcal.shown())} · ${stringResource(R.string.week_protein, built.proteinG.shown())}", Modifier.padding(top = 8.dp))
        Notes(built, snapshot)
        Small(stringResource(R.string.build_hint))
        BigButton(stringResource(R.string.build_use)) { onPick(built) }
    }
    TextButton(onBack) { Text(stringResource(R.string.cancel)) }
}

/** Why the meal will not do. What holds for every day becomes a rule. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ColumnScope.WhyNot(now: List<Food>, diet: DietActions) {
    var why by rememberSaveable { mutableStateOf<Why?>(null) }
    var chosen by rememberSaveable { mutableStateOf(emptyList<Int>()) }
    var kept by rememberSaveable { mutableStateOf(false) }

    fun keep(kind: DietKind, foods: List<Food>) {
        val (first, second) = foods.first() to foods.getOrNull(1)
        diet.saveRule(RuleFields(kind, first.name, listOf(first.id), second?.name.orEmpty(), listOfNotNull(second?.id)))
        kept = true
    }

    /** With only that many foods there is nothing to choose. */
    fun ask(reason: Why, kind: DietKind, needed: Int) {
        why = reason
        if (now.size == needed) keep(kind, now)
    }
    when {
        kept -> Small(stringResource(R.string.why_kept), Modifier.padding(top = 8.dp), MaterialTheme.colorScheme.primary)
        why == null -> TextButton({ why = Why.ASKING }) { Text(stringResource(R.string.why_not)) }
        why == Why.TODAY -> Small(stringResource(R.string.why_only_today), Modifier.padding(top = 8.dp), MaterialTheme.colorScheme.primary)
        why == Why.ASKING -> FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (now.size > 1) FilterChip(false, { ask(Why.PAIR, DietKind.APART, 2) }, { Text(stringResource(R.string.why_pair)) })
            FilterChip(false, { why = Why.TODAY }, { Text(stringResource(R.string.why_today)) })
            FilterChip(false, { ask(Why.STOP, DietKind.UNUSED, 1) }, { Text(stringResource(R.string.why_stop)) })
        }
        else -> {
            val pair = why == Why.PAIR
            Small(stringResource(if (pair) R.string.why_which_two else R.string.why_which), Modifier.padding(top = 8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (food in now) {
                    FilterChip(
                        food.id in chosen,
                        {
                            chosen = if (food.id in chosen) chosen - food.id else chosen + food.id
                            if (chosen.size == (if (pair) 2 else 1)) keep(if (pair) DietKind.APART else DietKind.UNUSED, now.filter { it.id in chosen })
                        },
                        { Text(food.name) },
                    )
                }
            }
        }
    }
}
