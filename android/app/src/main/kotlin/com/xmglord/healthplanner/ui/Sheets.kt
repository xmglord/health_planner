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
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.CoreNutrients
import com.xmglord.healthplanner.api.ESTIMATED_DESCRIPTION
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.domain.PIECE_RATIO

private const val MAX_RESULTS = 8
private const val READ_CONFIDENCE = 0.9
private const val GUESS_CONFIDENCE = 0.7

/** The server's own bounds (rule 4), so a slipped digit is caught here and not hours later. */
private val WEIGHT_KG = 30.0..300.0
private val FIXED_PORTIONS = setOf("piece", "package")

// Weigh a meal ------------------------------------------------------------------------------------

/** [onReady] is null where leaving the meal for later makes no sense, such as a past day. */
@Composable
fun WeighMealSheet(
    meal: Meal,
    planned: List<PlanItem>,
    onClose: () -> Unit,
    onReady: ((List<ConfirmLine>) -> Unit)?,
    onEaten: (List<ConfirmLine>) -> Unit,
) = Sheet(stringResource(meal.label), onClose) {
    WeighMealForm(
        planned,
        onReady?.let { ready ->
            {
                onClose()
                ready(it)
            }
        },
    ) {
        onClose()
        onEaten(it)
    }
}

/**
 * Grams start empty on purpose: a planned amount is not a measured one (R2.10), so the user writes
 * what the scale said or states that everything was weighed as planned. A portion that comes in
 * pieces needs no scale, and what was weighed before is already there. What is typed survives
 * scrolling away and leaving the app: weighing takes a while.
 */
@Composable
fun ColumnScope.WeighMealForm(
    planned: List<PlanItem>,
    onReady: ((List<ConfirmLine>) -> Unit)?,
    onEaten: (List<ConfirmLine>) -> Unit,
) {
    var typed by rememberSaveable(planned) {
        mutableStateOf(planned.associate { it.id to it.known()?.typed().orEmpty() })
    }
    // Of the pieces that can go on the scale: a second field, and an optional one.
    var grams by rememberSaveable(planned) {
        mutableStateOf(planned.associate { it.id to it.preparedG?.typed().orEmpty() })
    }
    var skipped by rememberSaveable(planned) { mutableStateOf(emptyList<Int>()) }

    fun line(item: PlanItem): ConfirmLine? {
        if (item.id in skipped) return ConfirmLine(item.id, removed = true)
        val value = typed[item.id].orEmpty().typedNumber()?.takeIf { it > 0 } ?: return null
        val weight = grams[item.id].orEmpty()
        if (item.pieceWeightG == null || weight.isBlank()) return ConfirmLine(item.id, Amount(value, item.unit ?: return null))
        val total = weight.typedNumber()?.takeIf { it / value / item.pieceWeightG in PIECE_RATIO } ?: return null
        return ConfirmLine(item.id, Amount(total, "g"), pieces = value)
    }

    Small(stringResource(R.string.weigh_hint))
    for (item in planned) {
        val on = item.id !in skipped
        val name = item.productName.orEmpty()
        val eatenLabel = "$name: ${stringResource(R.string.eaten)}"
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            NumberField(
                value = if (on) typed[item.id].orEmpty() else "",
                onChange = { typed = typed + (item.id to it) },
                label = name,
                modifier = Modifier.weight(1f),
                suffix = item.unit?.let { stringResource(unitLabel(it)) },
                hint = if (item.quantity != null && item.unit != null) {
                    val now = amount(item.quantity, item.unit)
                    item.adjustedFrom?.let { stringResource(R.string.adjusted_amount, now, amount(it, item.unit)) }
                        ?: stringResource(R.string.planned_amount, now)
                } else {
                    null
                },
                enabled = on,
                last = item == planned.last() && item.pieceWeightG == null,
            )
            if (item.pieceWeightG != null) {
                val weight = if (on) grams[item.id].orEmpty() else ""
                val each = weight.typedNumber()?.let { g -> typed[item.id].orEmpty().typedNumber()?.let { g / it } }
                val strange = on && each != null && each / item.pieceWeightG !in PIECE_RATIO
                NumberField(
                    weight,
                    { grams = grams + (item.id to it) },
                    stringResource(R.string.piece_grams),
                    Modifier.weight(0.8f).padding(start = 8.dp).semantics { contentDescription = "$name, g" },
                    suffix = "g",
                    hint = stringResource(if (strange) R.string.piece_grams_wrong else R.string.optional),
                    enabled = on,
                    last = item == planned.last(),
                )
            }
            Switch(
                on,
                { skipped = if (it) skipped - item.id else skipped + item.id },
                Modifier.padding(start = 12.dp).semantics { contentDescription = eatenLabel },
            )
        }
    }
    if (planned.any { it.unit !in FIXED_PORTIONS }) {
        TextButton({ typed = typed + planned.filter { it.pieceWeightG == null }.associate { it.id to it.quantity?.typed().orEmpty() } }) {
            Text(stringResource(R.string.weighed_as_planned))
        }
    }
    val lines = planned.map(::line)
    val complete = lines.none { it == null }
    val big = Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 52.dp)
    if (skipped.size == planned.size) {
        Button({ onEaten(lines.filterNotNull()) }, big) { Text(stringResource(R.string.drop_meal)) }
        return
    }
    val eat = { onEaten(planned.zip(lines.filterNotNull()).map { (item, line) -> line.asEaten(item) }) }
    Button(eat, big, enabled = complete) { Text(stringResource(R.string.weighed_and_eaten)) }
    if (onReady != null) {
        OutlinedButton({ onReady(lines.filterNotNull()) }, big, enabled = complete) {
            Text(stringResource(R.string.leave_ready))
        }
    }
}

/** What is known without asking: what the scale said before, or a portion that comes in pieces. */
fun PlanItem.known(): Double? = preparedQuantity ?: quantity.takeIf { unit in FIXED_PORTIONS }

/** Nothing to do before eating it: weighed, or a portion that never goes on the scale. */
fun PlanItem.settled(): Boolean = preparedQuantity != null || (unit in FIXED_PORTIONS && pieceWeightG == null)

/** A planned portion eaten whole is a label portion, not a weight. */
private fun ConfirmLine.asEaten(item: PlanItem): ConfirmLine =
    if (item.unit in FIXED_PORTIONS && pieces == null && quantity?.value == item.quantity) copy(quantity = null) else this

/** The lines of a meal that is ready, with the amounts the screen shows; null if one is unknown. */
fun List<PlanItem>.eatenAsReady(): List<ConfirmLine>? = map { item ->
    val amount = item.known() ?: return null
    item.preparedG?.let { return@map ConfirmLine(item.id, Amount(it, "g"), pieces = amount) }
    ConfirmLine(item.id, Amount(amount, item.unit ?: return null)).asEaten(item)
}

// Add food ----------------------------------------------------------------------------------------

/** Without a [meal] it asks which one, and assumes a snack. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AddFoodSheet(
    meal: Meal?,
    products: List<Product>,
    past: List<Entry>,
    onClose: () -> Unit,
    onAdd: (Meal, IntakeItem) -> Unit,
) =
    Sheet(stringResource(R.string.add_food), onClose) {
        var chosen by remember { mutableStateOf(meal ?: Meal.SNACK) }
        if (meal == null) {
            Small(stringResource(R.string.which_meal))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (m in Meal.entries) FilterChip(m == chosen, { chosen = m }, { Text(stringResource(m.label)) })
            }
        }
        AddFoodForm(products, past = past) {
            onClose()
            onAdd(chosen, it)
        }
    }

/** Food as it is being typed: [item] is null until it can be saved. */
class Draft(val item: IntakeItem?, val kcal: Double?, val unit: String, val kcalPerUnit: Double?)

/** What goes under the form: saving it, unless the caller has something else to say about it. */
typealias DraftFooter = @Composable ColumnScope.(Draft) -> Unit

private fun saving(onSave: (IntakeItem) -> Unit): DraftFooter =
    { draft -> SaveButton(enabled = draft.item != null) { draft.item?.let(onSave) } }

@Composable
fun ColumnScope.AddFoodForm(
    products: List<Product>,
    initialQuery: String = "",
    past: List<Entry> = emptyList(),
    onAdd: (IntakeItem) -> Unit,
) = FoodForm(products, past, initialQuery, saving(onAdd))

/** Search first. [past] is what was eaten before: it comes first, and brings its own figures. */
@Composable
fun ColumnScope.FoodForm(products: List<Product>, past: List<Entry>, initialQuery: String, footer: DraftFooter) {
    var query by remember { mutableStateOf(initialQuery) }
    var chosen by remember { mutableStateOf<Product?>(null) }
    var again by remember { mutableStateOf<Entry?>(null) }
    var outside by remember { mutableStateOf(false) }
    val product = chosen
    when {
        outside -> EstimateForm(query, again, footer)
        product != null -> {
            Text(product.name, style = MaterialTheme.typography.titleMedium)
            AmountForm(product, null, footer)
        }
        else -> {
            OutlinedTextField(
                query,
                { query = it },
                Modifier.fillMaxWidth(),
                label = { Text(stringResource(R.string.search_food)) },
                singleLine = true,
            )
            val times = past.groupingBy { it.productId }.eachCount()
            val found = if (query.isBlank()) {
                emptyList()
            } else {
                products.filter { "${it.name} ${it.brand.orEmpty()}".matches(query) }
                    // What was eaten before, then what is bought regularly.
                    .sortedWith(compareBy({ -(times[it.id] ?: 0) }, { it.category == "one_off" }))
                    .take(MAX_RESULTS)
            }
            val before = if (query.isBlank()) {
                emptyList()
            } else {
                past.filter { it.productId == null && it.unit == "g" && it.name.matches(query) }
                    .distinctBy { it.name.lowercase() }
                    .take(MAX_RESULTS / 2)
            }
            for (e in before) {
                FoodRow(e.name, amount(e.quantity, e.unit)) {
                    query = e.name
                    again = e
                    outside = true
                }
            }
            for (p in found) {
                FoodRow(p.name, p.brand) { chosen = p }
            }
            if (query.isNotBlank() && found.isEmpty() && before.isEmpty()) {
                Small(stringResource(R.string.no_results), Modifier.padding(vertical = 12.dp))
            }
            TextButton({ outside = true }) { Text(stringResource(R.string.not_in_catalog)) }
        }
    }
}

@Composable
private fun FoodRow(name: String, detail: String?, onChoose: () -> Unit) {
    Column(
        Modifier.fillMaxWidth().clickable(onClick = onChoose).heightIn(min = 48.dp).padding(vertical = 8.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Text(name)
        detail?.let { Small(it) }
    }
    HorizontalDivider()
}

/** How much of a catalog product, with the energy and protein it adds before saving. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ColumnScope.AmountForm(product: Product, entry: Entry?, footer: DraftFooter) {
    val units = product.units()
    var unit by remember { mutableStateOf(entry?.unit ?: units.first()) }
    var typed by remember { mutableStateOf(entry?.quantity?.typed().orEmpty()) }
    var weighed by remember { mutableStateOf(entry?.estimated != true) }
    NumberField(
        typed,
        { typed = it },
        stringResource(R.string.amount),
        Modifier.fillMaxWidth().padding(top = 8.dp),
        suffix = stringResource(unitLabel(unit)),
        last = true,
    )
    FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (u in units) FilterChip(u == unit, { unit = u }, { Text(stringResource(unitLabel(u))) })
    }
    // A weighed entry is corrected with another weight, so there is nothing to choose.
    if (unit !in FIXED_PORTIONS && (entry == null || entry.estimated)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(weighed, { weighed = true }, { Text(stringResource(R.string.weighed)) })
            FilterChip(!weighed, { weighed = false }, { Text(stringResource(R.string.estimated)) })
        }
    }
    val value = typed.typedNumber()?.takeIf { it > 0 }
    fun item(value: Double): IntakeItem {
        val estimate = unit !in FIXED_PORTIONS && !weighed
        val provenance = when {
            estimate -> ESTIMATED_DESCRIPTION
            unit in FIXED_PORTIONS -> LABEL_PORTION
            else -> WEIGHED
        }
        return CatalogItem(product.id, Amount(value, unit), provenance, if (estimate) GUESS_CONFIDENCE else null)
    }
    val item = value?.let(::item)
    val nutrients = item?.let { nutrientsOf(it, product) }.orEmpty()
    Preview(nutrients)
    footer(Draft(item, nutrients["kcal"], unit, nutrientsOf(item(1.0), product)["kcal"]))
}

/** The units this product can be measured in, its own first. */
private fun Product.units(): List<String> = buildList {
    add(unit)
    if (pieceWeightG != null) add("piece")
    if (unit != "piece" || pieceWeightG != null) add("g")
    if (packageQuantity != null) add("package")
    if (unit == "ml" || densityGPerMl != null) addAll(listOf("ml", "tbsp", "tsp", "cup"))
}.distinct()

@Composable
private fun Preview(nutrients: Map<String, Double?>) {
    val parts = listOfNotNull(
        nutrients["kcal"]?.let { stringResource(R.string.kcal, it.shown()) },
        nutrients["protein_g"]?.let { "${stringResource(R.string.protein)} ${stringResource(R.string.grams, it.shown())}" },
    )
    Small(parts.joinToString(" · ").ifEmpty { " " }, Modifier.padding(top = 8.dp))
}

/** Food the catalog does not have: always an estimate, with whatever numbers are known. */
@Composable
private fun ColumnScope.EstimateForm(name: String, again: Entry?, footer: DraftFooter) {
    var what by remember { mutableStateOf(name) }
    var read by remember { mutableStateOf(false) }
    val typed = remember {
        mutableStateMapOf<Int, String>().apply {
            if (again == null) return@apply
            put(R.string.free_grams, again.quantity.typed())
            val figures = listOf(
                R.string.energy to "kcal",
                R.string.protein to "protein_g",
                R.string.fat to "fat_g",
                R.string.carbs to "carbs_g",
            )
            for ((label, nutrient) in figures) again.nutrients[nutrient]?.let { put(label, it.typed()) }
        }
    }
    Small(stringResource(R.string.free_hint))
    OutlinedTextField(
        what,
        { what = it },
        Modifier.fillMaxWidth().padding(top = 8.dp),
        label = { Text(stringResource(R.string.free_name)) },
        singleLine = true,
    )
    @Composable
    fun Field(label: Int, suffix: String, modifier: Modifier, last: Boolean = false) = NumberField(
        typed[label].orEmpty(),
        { typed[label] = it },
        stringResource(label),
        modifier,
        suffix,
        last = last,
    )
    Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
        Field(R.string.free_grams, "g", Modifier.weight(1f))
        Field(R.string.energy, "kcal", Modifier.weight(1f))
    }
    Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
        Field(R.string.protein, "g", Modifier.weight(1f))
        Field(R.string.fat, "g", Modifier.weight(1f))
        Field(R.string.carbs, "g", Modifier.weight(1f), last = true)
    }
    Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
        FilterChip(!read, { read = false }, { Text(stringResource(R.string.free_source_guess)) })
        FilterChip(read, { read = true }, { Text(stringResource(R.string.free_source_read)) })
    }
    fun number(label: Int) = typed[label].orEmpty().typedNumber()
    val wrong = typed.values.any { it.isNotBlank() && it.typedNumber() == null }
    val grams = number(R.string.free_grams)?.takeIf { it > 0 }
    val item = grams?.takeIf { what.isNotBlank() && !wrong }?.let {
        EstimatedItem(
            what.trim(),
            Amount(it, "g"),
            CoreNutrients(
                number(R.string.energy),
                number(R.string.protein),
                number(R.string.fat),
                number(R.string.carbs),
            ),
            confidence = if (read) READ_CONFIDENCE else GUESS_CONFIDENCE,
        )
    }
    val kcal = item?.nutrients?.kcal
    footer(Draft(item, kcal, "g", kcal?.let { it / item.quantity.value }))
}

@Composable
private fun SaveButton(enabled: Boolean, onSave: () -> Unit) = Button(
    onSave,
    Modifier.fillMaxWidth().padding(top = 16.dp).heightIn(min = 52.dp),
    enabled = enabled,
) { Text(stringResource(R.string.save)) }

// Correct an entry --------------------------------------------------------------------------------

@Composable
fun EditEntrySheet(
    entry: Entry,
    products: List<Product>,
    onClose: () -> Unit,
    actions: PlannerActions,
    onCorrect: (IntakeItem?) -> Unit,
) = Sheet(entry.name, onClose) {
    val key = entry.pendingKey
    if (key != null) {
        // The server has not seen it, so there is nothing to correct there: it is just dropped.
        Small(stringResource(R.string.pending_entry_hint))
        OutlinedButton(
            {
                onClose()
                actions.discard(key)
            },
            Modifier.fillMaxWidth().padding(top = 16.dp),
        ) { Text(stringResource(R.string.discard)) }
    } else {
        products.find { it.id == entry.productId }?.let { product ->
            AmountForm(
                product,
                entry,
                saving {
                    onClose()
                    onCorrect(it)
                },
            )
        }
        OutlinedButton(
            {
                onClose()
                onCorrect(null)
            },
            Modifier.fillMaxWidth().padding(top = 8.dp),
        ) { Text(stringResource(R.string.remove)) }
    }
}

// Weigh-in ----------------------------------------------------------------------------------------

@Composable
fun WeighInSheet(onClose: () -> Unit, onSave: (BodyFigures) -> Unit) =
    Sheet(stringResource(R.string.weigh_in), onClose) {
        WeighInForm {
            onClose()
            onSave(it)
        }
    }

/** What was typed wrong is typed again; [onSave] without figures takes the weigh-in back. */
@Composable
fun CorrectWeighInSheet(old: WeighIn, onClose: () -> Unit, onSave: (BodyFigures?) -> Unit) =
    Sheet(stringResource(R.string.correct_weigh_in), onClose) {
        WeighInForm(old) {
            onClose()
            onSave(it)
        }
        OutlinedButton(
            {
                onClose()
                onSave(null)
            },
            Modifier.fillMaxWidth().padding(top = 8.dp),
        ) { Text(stringResource(R.string.remove)) }
    }

/** The weight alone, on the first screen; [onMore] opens the form with the other figures. */
@Composable
fun ColumnScope.QuickWeighIn(onMore: () -> Unit, onSave: (BodyFigures) -> Unit) {
    var typed by rememberSaveable { mutableStateOf("") }
    val weight = typed.typedNumber()?.takeIf { it in WEIGHT_KG }
    Row(verticalAlignment = Alignment.CenterVertically) {
        NumberField(typed, { typed = it }, stringResource(R.string.weight_today), Modifier.weight(1f), last = true)
        Button(
            { weight?.let { onSave(BodyFigures(it, null, null, null)) } },
            Modifier.padding(start = 12.dp).heightIn(min = 52.dp),
            enabled = weight != null,
        ) { Text(stringResource(R.string.save)) }
    }
    TextButton(onMore) { Text(stringResource(R.string.more_figures)) }
}

@Composable
fun ColumnScope.WeighInForm(old: WeighIn? = null, onSave: (BodyFigures) -> Unit) {
    val typed = remember {
        mutableStateMapOf<Int, String>().apply {
            old ?: return@apply
            put(R.string.weight, old.weightKg.typed())
            old.fatPct?.let { put(R.string.fat_pct, it.typed()) }
            old.musclePct?.let { put(R.string.muscle_pct, it.typed()) }
            old.visceralFat?.let { put(R.string.visceral_fat, it.typed()) }
        }
    }
    val fields = listOf(R.string.weight, R.string.fat_pct, R.string.muscle_pct, R.string.visceral_fat)
    for (label in fields) {
        NumberField(
            typed[label].orEmpty(),
            { typed[label] = it },
            stringResource(label),
            Modifier.fillMaxWidth().padding(top = 8.dp),
            last = label == fields.last(),
        )
    }
    fun number(label: Int) = typed[label].orEmpty().typedNumber()
    val wrong = typed.values.any { it.isNotBlank() && it.typedNumber() == null }
    val weight = number(R.string.weight)?.takeIf { it in WEIGHT_KG }
    val fat = number(R.string.fat_pct)
    SaveButton(enabled = weight != null && !wrong && (fat == null || fat in 2.0..70.0)) {
        if (weight != null) {
            onSave(BodyFigures(weight, fat, number(R.string.muscle_pct), number(R.string.visceral_fat)))
        }
    }
}
