package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.data.besides
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.kcalFor
import com.xmglord.healthplanner.data.nutrientsOf

/** What was changed of a planned meal, all of it saved at once. */
data class MealChange(
    val removed: List<Int> = emptyList(),
    val changed: List<AdjustLine> = emptyList(),
    val added: List<AddedLine> = emptyList(),
    /** Set when the meal will be eaten out; its lines go. */
    val outText: String? = null,
)

/** Lines added on this phone have no id on the server yet, so nothing can be said about them. */
fun DayView.unsent(meal: Meal): Boolean = plan.any { it.meal == meal && it.id < 0 }

private val AddedSaver = listSaver<List<AddedLine>, Any>(
    save = { lines -> lines.flatMap { listOf(it.productId, it.quantity.value, it.quantity.unit) } },
    restore = { saved -> saved.chunked(3).map { (id, value, unit) -> AddedLine(id as Int, Amount(value as Double, unit as String)) } },
)

@Composable
fun ChangeMealSheet(
    meal: Meal,
    day: DayView,
    snapshot: Snapshot,
    state: DietState,
    diet: DietActions,
    onClose: () -> Unit,
    onSave: (MealChange) -> Unit,
) = Sheet(stringResource(R.string.change_meal_title, stringResource(meal.label)), onClose) {
    // The words are of this meal: opened again, it starts over.
    DisposableEffect(Unit) { onDispose { diet.leaveMeal() } }
    val done = { change: MealChange ->
        onClose()
        onSave(change)
    }
    ChangeMealForm(meal, day, snapshot.products, snapshot.timesEaten(), done)
    OtherMeal(meal, day, snapshot, state, diet, done)
}

/** Another meal takes the place of all that was planned for this one. */
@Composable
fun ColumnScope.OtherMeal(meal: Meal, day: DayView, snapshot: Snapshot, state: DietState, diet: DietActions, onSave: (MealChange) -> Unit) {
    val room = day.kcalFor(meal) ?: return
    val lines = day.plan.filter { it.meal == meal && it.status == PlanStatus.PENDING }
    val foods = lines.mapNotNull { item -> item.productId?.let { Food(it, item.productName.orEmpty()) } }.distinct()
    MealChoices(Slot(day.day, meal, room, day.besides(meal)), foods, snapshot, state, diet) { chosen, _ ->
        onSave(MealChange(removed = lines.map { it.id }, added = chosen.asLines()))
    }
}

fun WeekMeal.asLines(): List<AddedLine> = lines.map { AddedLine(it.productId, Amount(it.quantity, it.unit)) }

/** The figures move while it is edited, and nothing is saved until the end. */
@Composable
fun ColumnScope.ChangeMealForm(
    meal: Meal,
    day: DayView,
    products: List<Product>,
    eaten: Map<Int?, Int>,
    onSave: (MealChange) -> Unit,
) {
    val lines = day.plan.filter { it.meal == meal && it.status == PlanStatus.PENDING }
    var typed by rememberSaveable { mutableStateOf(emptyMap<Int, String>()) }
    var removed by rememberSaveable { mutableStateOf(emptyList<Int>()) }
    var added by rememberSaveable(stateSaver = AddedSaver) { mutableStateOf(emptyList<AddedLine>()) }
    var adding by rememberSaveable { mutableStateOf(lines.isEmpty()) }

    fun amountOf(item: PlanItem): Double? = typed[item.id]?.let { t -> t.typedNumber()?.takeIf { it > 0 } } ?: item.quantity.takeIf { item.id !in typed }

    for (item in lines) {
        PlannedLine(
            item,
            item.id in removed,
            typed[item.id],
            { typed = typed + (item.id to it) },
        ) { removed = if (item.id in removed) removed - item.id else removed + item.id }
    }
    for (line in added) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
            val name = products.find { it.id == line.productId }?.name.orEmpty()
            Column(Modifier.weight(1f)) {
                Text(name)
                Small(amount(line.quantity.value, line.quantity.unit))
            }
            IconButton({ added = added - line }) {
                Icon(painterResource(R.drawable.ic_close), stringResource(R.string.take_off, name))
            }
        }
    }
    if (adding) {
        HorizontalDivider(Modifier.padding(vertical = 8.dp))
        ProductPicker(products, eaten) {
            added = added + it
            adding = false
        }
        // Until it is added or left, there is nothing to save: a half-chosen food would be lost.
        if (lines.isNotEmpty() || added.isNotEmpty()) {
            TextButton({ adding = false }) { Text(stringResource(R.string.cancel)) }
        }
    } else {
        OutlinedButton({ adding = true }, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp)) {
            Text(stringResource(R.string.add_to_meal))
        }
    }

    fun brings(item: PlanItem, nutrient: String): Double {
        val each = item.nutrients?.get(nutrient) ?: return 0.0
        val was = item.quantity ?: return each
        return if (was > 0) each * (amountOf(item) ?: 0.0) / was else 0.0
    }
    fun meal(nutrient: String) = lines.filter { it.id !in removed }.sumOf { brings(it, nutrient) } +
        added.sumOf { line -> brought(line, products, nutrient) }
    fun day(nutrient: String) = meal(nutrient) + day.entries.sumOf { it.nutrients[nutrient] ?: 0.0 } +
        day.plan.filter { it.status == PlanStatus.PENDING && it.meal != meal }.sumOf { it.expected(nutrient) ?: 0.0 }
    Text(stringResource(R.string.meal_adds_up, meal("kcal").shown()), Modifier.padding(top = 12.dp), style = MaterialTheme.typography.titleMedium)
    val target = day.target?.kcal
    Small(
        if (target != null) {
            stringResource(R.string.day_would_be, day("kcal").shown(), target.shown())
        } else {
            stringResource(R.string.day_would_be_alone, day("kcal").shown())
        },
    )
    day.target?.proteinG?.let { Small(stringResource(R.string.protein_of, day("protein_g").shown(), it.shown())) }

    val changed = lines.filter { it.id !in removed && it.id in typed && amountOf(it) != it.quantity }
    val valid = lines.all { it.id in removed || it.quantity == null || amountOf(it) != null }
    val any = removed.isNotEmpty() || changed.isNotEmpty() || added.isNotEmpty()
    if (!adding) SaveButton(enabled = valid && any) {
        onSave(MealChange(removed, changed.map { AdjustLine(it.id, Amount(amountOf(it)!!, it.unit!!)) }, added))
    }
}

private fun brought(line: AddedLine, products: List<Product>, nutrient: String): Double =
    nutrientsOf(CatalogItem(line.productId, line.quantity, WEIGHED), products.find { it.id == line.productId })[nutrient] ?: 0.0

@Composable
private fun PlannedLine(item: PlanItem, off: Boolean, typed: String?, onType: (String) -> Unit, onToggle: () -> Unit) {
    val name = item.productName ?: item.placeholderText.orEmpty()
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        // What the scale already said is changed by weighing again, not here.
        if (off || item.quantity == null || item.unit == null || item.preparedQuantity != null) {
            Column(Modifier.weight(1f).heightIn(min = 48.dp), verticalArrangement = Arrangement.Center) {
                Text(name, textDecoration = if (off) TextDecoration.LineThrough else null)
                if (!off && item.preparedQuantity != null && item.unit != null) {
                    Small(stringResource(R.string.already_weighed, amount(item.preparedQuantity, item.unit)))
                }
            }
        } else {
            NumberField(
                typed ?: item.quantity.typed(),
                onType,
                name,
                Modifier.weight(1f),
                suffix = stringResource(unitLabel(item.unit)),
            )
        }
        if (off) {
            TextButton(onToggle) { Text(stringResource(R.string.put_back)) }
        } else {
            IconButton(onToggle) { Icon(painterResource(R.drawable.ic_close), stringResource(R.string.take_off, name)) }
        }
    }
}

@Composable
fun ColumnScope.ProductSearch(products: List<Product>, eaten: Map<Int?, Int>, onChoose: (Product) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    OutlinedTextField(
        query,
        { query = it },
        Modifier.fillMaxWidth(),
        label = { Text(stringResource(R.string.search_food)) },
        singleLine = true,
    )
    if (query.isBlank()) return
    val found = products.search(query, eaten)
    for (p in found) FoodRow(p.name, p.brand) { onChoose(p) }
    if (found.isEmpty()) Small(stringResource(R.string.no_results), Modifier.padding(vertical = 12.dp))
}

/** A catalog product and how much of it. [eaten] says how often each was, to put the usual first. */
@Composable
fun ColumnScope.ProductPicker(products: List<Product>, eaten: Map<Int?, Int>, onPick: (AddedLine) -> Unit) {
    var chosen by rememberSaveable { mutableStateOf<Int?>(null) }
    val product = products.find { it.id == chosen }
    if (product == null) {
        ProductSearch(products, eaten) { chosen = it.id }
        return
    }
    Text(product.name, style = MaterialTheme.typography.titleMedium)
    val picked = amountOf(product, product.pantryUnits())
    Preview(picked?.let { nutrientsOf(CatalogItem(product.id, it, WEIGHED), product) }.orEmpty())
    Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
        TextButton({ chosen = null }) { Text(stringResource(R.string.another_product)) }
        FilledTonalButton({ picked?.let { onPick(AddedLine(product.id, it)) } }, enabled = picked != null) {
            Text(stringResource(R.string.add_this))
        }
    }
}

/** An amount in one of [units], typed; null until it is one. [zero] is accepted only by a count. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ColumnScope.amountOf(product: Product, units: List<String>, zero: Boolean = false): Amount? {
    var typed by rememberSaveable(product.id) { mutableStateOf("") }
    var unit by rememberSaveable(product.id) { mutableStateOf(units.first()) }
    NumberField(
        typed,
        { typed = it },
        stringResource(R.string.amount),
        Modifier.fillMaxWidth().padding(top = 8.dp),
        suffix = stringResource(unitLabel(unit)),
        last = true,
    )
    if (units.size > 1) {
        FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (u in units) FilterChip(u == unit, { unit = u }, { Text(stringResource(unitLabel(u))) })
        }
    }
    return typed.typedNumber()?.takeIf { it > 0 || zero }?.let { Amount(it, unit) }
}

/** How a product is bought, counted and planned: never by the spoon. */
fun Product.pantryUnits(): List<String> = units().filter { it in setOf("g", "ml", "piece", "package") }
