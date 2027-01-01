package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.displaced
import java.time.LocalDate
import java.time.format.TextStyle

/** The week ahead, what is missing for it, and one of its days. */
@Composable
fun PlanScreen(snapshot: Snapshot, today: LocalDate, actions: PlannerActions, hidden: Int = 0, planning: WeekState? = null, eat: Eat = Eat(), diet: DietState = DietState()) {
    if (planning != null) return WeekScreen(planning, snapshot, today, actions, diet)
    var pantry by rememberSaveable { mutableStateOf(false) }
    if (pantry) {
        BackHandler { pantry = false }
        PantryScreen(snapshot, today, actions) { pantry = false }
        return
    }
    var rules by rememberSaveable { mutableStateOf(false) }
    if (rules) {
        BackHandler { rules = false }
        RulesScreen(snapshot, diet, actions.diet) { rules = false }
        return
    }
    var changing by rememberSaveable { mutableStateOf<Meal?>(null) }
    var away by rememberSaveable { mutableStateOf<Meal?>(null) }
    var retyping by remember { mutableStateOf<DayTypeName?>(null) }
    var buying by remember { mutableStateOf<ShoppingItem?>(null) }
    val week = snapshot.days.filter { it.day > today }
    var chosen by rememberSaveable { mutableStateOf<Long?>(null) }
    val day = week.find { it.day.toEpochDay() == chosen } ?: week.firstOrNull()
    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (day != null) {
            item { WeekCard(week, day) { chosen = it.toEpochDay() } }
            item { BigButton(stringResource(R.string.plan_week)) { actions.week.begin(snapshot, today) } }
        }
        item { Shopping(snapshot.shopping.items, hidden, actions) { buying = it } }
        item {
            OutlinedButton({ pantry = true }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                Text(stringResource(R.string.pantry))
            }
            OutlinedButton({ rules = true }, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 52.dp)) {
                Text(stringResource(R.string.my_rules))
            }
        }
        if (day != null) item { PlannedDay(day, today, { actions.fillDay(day.day) }, { if (snapshot.training?.displaced(day.day, today, it).isNullOrEmpty()) actions.setDayType(day.day, it) else retyping = it }, { away = it }) { changing = it } }
    }
    changing?.let { meal ->
        val close = { changing = null }
        if (day == null) return@let
        ChangeMealSheet(meal, day, snapshot, diet, actions.diet, close) { actions.changeMeal(day.day, meal, it) }
    }
    away?.let { meal ->
        if (day != null) AwaySheet(meal, day, snapshot.mealOrder(day), actions, { away = null }) { eat.look(day.day, meal) }
    }
    retyping?.let { type ->
        if (day != null) snapshot.training?.let { RetypeSheet(it, day.day, today, type, actions) { retyping = null } }
    }
    buying?.let { item ->
        Sheet(stringResource(R.string.bought_title), { buying = null }) {
            PurchaseForm(item) {
                buying = null
                actions.buy(item.productId, it)
            }
        }
    }
}

/** Each day's target as a column, filled by what is already planned for it. */
@Composable
private fun WeekCard(week: List<DayView>, chosen: DayView, onChoose: (LocalDate) -> Unit) = Section {
    CardTitle(stringResource(R.string.week_title))
    val colors = MaterialTheme.colorScheme
    val most = week.maxOf { maxOf(it.target?.kcal ?: 0.0, it.plannedKcal(), 1.0) }
    Row(Modifier.fillMaxWidth().padding(top = 12.dp), Arrangement.spacedBy(6.dp), Alignment.Bottom) {
        for (day in week) {
            val on = day.day == chosen.day
            val name = day.day.long()
            Column(
                Modifier.weight(1f).clip(RoundedCornerShape(10.dp)).selectable(on, role = Role.Tab) { onChoose(day.day) }
                    .semantics { contentDescription = name },
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                val tall = maxOf(day.target?.kcal ?: 0.0, day.plannedKcal())
                Box(
                    Modifier.fillMaxWidth().height((96 * tall / most).dp).clip(RoundedCornerShape(10.dp))
                        .background(colors.surfaceContainerHighest),
                    contentAlignment = Alignment.BottomCenter,
                ) {
                    val share = if (tall > 0) (day.plannedKcal() / tall).toFloat() else 0f
                    Box(
                        Modifier.fillMaxWidth().fillMaxHeight(share)
                            .background(colors.primary.copy(alpha = if (on) 1f else 0.45f)),
                    )
                }
                Text(
                    day.day.dayOfWeek.getDisplayName(TextStyle.NARROW_STANDALONE, locale()).uppercase(locale()),
                    Modifier.padding(vertical = 6.dp),
                    fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                )
            }
        }
    }
    Small(stringResource(R.string.week_hint))
}

private fun DayView.plannedKcal(): Double = plan.sumOf { it.nutrients?.get("kcal") ?: 0.0 }

@Composable
fun Title(text: String) =
    Text(text, Modifier.padding(top = 4.dp).semantics { heading() }, style = MaterialTheme.typography.titleMedium)

@Composable
private fun Shopping(
    items: List<ShoppingItem>,
    hidden: Int,
    actions: PlannerActions,
    onBought: (ShoppingItem) -> Unit,
) = Section {
    CardTitle(stringResource(R.string.shopping))
    if (items.isEmpty() && hidden == 0) Text(stringResource(R.string.shopping_none))
    for (item in items) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(item.name)
                Small(
                    listOfNotNull(
                        item.packagesToBuy?.let { amount(it.toDouble(), "package") },
                        stringResource(R.string.short_by, amount(item.short, item.unit)),
                    ).joinToString(" · "),
                )
            }
            TextButton({ onBought(item) }) { Text(stringResource(R.string.bought)) }
            IconButton({ actions.hide(item) }) {
                Icon(painterResource(R.drawable.ic_close), stringResource(R.string.hide_item, item.name))
            }
        }
    }
    if (hidden > 0) TextButton(actions::showHidden) { Text(pluralStringResource(R.plurals.hidden_items, hidden, hidden)) }
}

@Composable
private fun ColumnScope.PurchaseForm(item: ShoppingItem, onBuy: (Amount) -> Unit) {
    val unit = if (item.packagesToBuy != null) "package" else item.unit
    var typed by remember { mutableStateOf((item.packagesToBuy?.toDouble() ?: item.short).typed()) }
    Text(item.name)
    NumberField(
        typed,
        { typed = it },
        stringResource(R.string.amount),
        Modifier.fillMaxWidth().padding(top = 8.dp),
        suffix = stringResource(unitLabel(unit)),
        last = true,
    )
    val value = typed.typedNumber()?.takeIf { it > 0 }
    Button(
        { value?.let { onBuy(Amount(it, unit)) } },
        Modifier.fillMaxWidth().padding(top = 16.dp).heightIn(min = 52.dp),
        enabled = value != null,
    ) { Text(stringResource(R.string.save)) }
}

@Composable
private fun PlannedDay(day: DayView, today: LocalDate, onFill: () -> Unit, onType: (DayTypeName) -> Unit, onAway: (Meal) -> Unit, onChange: (Meal) -> Unit) = Section {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(day.day.relativeTo(today), style = MaterialTheme.typography.titleMedium)
            DayTypeChip(day.dayType.effective, onType)
        }
        val planned = day.plan.mapNotNull { it.nutrients?.get("kcal") }
        val target = day.target?.kcal
        if (planned.isNotEmpty() && target != null) {
            Column(horizontalAlignment = Alignment.End) {
                Small(stringResource(R.string.kcal_of, planned.sum().shown(), target.shown()))
                val protein = day.plan.sumOf { it.nutrients?.get("protein_g") ?: 0.0 }
                day.target.proteinG?.let { Small(stringResource(R.string.protein_of, protein.shown(), it.shown())) }
            }
        }
    }
    if (day.plan.isNotEmpty()) FillButton(day, onFill)
    for (meal in Meal.entries) {
        val items = day.plan.filter { it.meal == meal }
        val waiting = day.unsent(meal)
        Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            val name = stringResource(meal.label)
            Small(name, Modifier.weight(1f), meal.color)
            val label = stringResource(if (items.isEmpty()) R.string.plan_something else R.string.change_plan)
            val out = stringResource(day.awayLabel(meal))
            TextButton({ onAway(meal) }, Modifier.semantics { contentDescription = "$out: $name" }, enabled = !waiting) { Text(out) }
            TextButton({ onChange(meal) }, Modifier.semantics { contentDescription = "$label: $name" }, enabled = !waiting) { Text(label) }
        }
        if (waiting) Small(stringResource(R.string.change_unsent))
        for (item in items) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
                Text(
                    item.productName ?: item.placeholderText.orEmpty(),
                    Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium,
                )
                if (item.quantity != null && item.unit != null) Small(amount(item.quantity, item.unit))
            }
        }
        AwayRoom(day, meal)
    }
}
