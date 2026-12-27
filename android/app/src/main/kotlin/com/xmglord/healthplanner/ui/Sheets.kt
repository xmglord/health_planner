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
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.domain.PIECE_RATIO
import kotlin.math.abs

private const val MAX_RESULTS = 8
private const val READ_CONFIDENCE = 0.9
internal const val GUESS_CONFIDENCE = 0.7

/** The server's own bounds (rule 4), so a slipped digit is caught here and not hours later. */
private val WEIGHT_KG = 30.0..300.0
/** From one weigh-in to the next, more than this is a slipped digit. */
private const val WEIGHT_JUMP = 0.05
private val PLAUSIBLE_SHARE = 0.2..3.0
internal val FIXED_PORTIONS = setOf("piece", "package")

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

    /** A slipped decimal point: said, not refused, since a plan can be off too. */
    fun far(item: PlanItem): Boolean {
        val planned = item.quantity?.takeIf { it > 0 && item.id !in skipped } ?: return false
        return typed[item.id].orEmpty().typedNumber()?.let { it / planned !in PLAUSIBLE_SHARE } ?: false
    }

    Small(stringResource(R.string.weigh_hint))
    for (item in planned) {
        val on = item.id !in skipped
        val name = item.productName.orEmpty()
        val eatenLabel = "$name: ${stringResource(R.string.eaten)}"
        // By their tops: a hint that takes more lines than its neighbour's would move the fields apart.
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.Top) {
            NumberField(
                value = if (on) typed[item.id].orEmpty() else "",
                onChange = { typed = typed + (item.id to it) },
                label = name,
                modifier = Modifier.weight(1f),
                suffix = item.unit?.let { stringResource(unitLabel(it)) },
                hint = if (item.quantity != null && item.unit != null) {
                    val now = amount(item.quantity, item.unit)
                    if (far(item)) stringResource(R.string.far_from_plan, now) else item.adjustedFrom?.let { stringResource(R.string.adjusted_amount, now, amount(it, item.unit)) }
                        ?: stringResource(R.string.planned_amount, now)
                } else {
                    null
                },
                enabled = on,
                last = item == planned.last() && item.pieceWeightG == null,
                wrong = far(item),
            )
            if (item.pieceWeightG != null) {
                val weight = if (on) grams[item.id].orEmpty() else ""
                val pieces = typed[item.id].orEmpty().typedNumber()?.takeIf { on && it > 0 }
                val each = weight.typedNumber()?.let { g -> pieces?.let { g / it } }
                val strange = on && each != null && each / item.pieceWeightG !in PIECE_RATIO
                NumberField(
                    weight,
                    { grams = grams + (item.id to it) },
                    stringResource(R.string.piece_grams),
                    Modifier.weight(0.8f).padding(start = 8.dp).semantics { contentDescription = "$name, g" },
                    suffix = "g",
                    hint = when {
                        strange -> stringResource(R.string.piece_grams_wrong)
                        weight.isNotBlank() || pieces == null -> stringResource(R.string.optional)
                        else -> stringResource(R.string.piece_grams_usual, (pieces * item.pieceWeightG).shown())
                    },
                    enabled = on,
                    last = item == planned.last(),
                    wrong = strange,
                )
            }
            Switch(
                on,
                { skipped = if (it) skipped - item.id else skipped + item.id },
                Modifier.padding(start = 12.dp, top = 12.dp).semantics { contentDescription = eatenLabel },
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
        var sure by remember { mutableStateOf(false) }
        if (sure) Text(stringResource(R.string.drop_meal_sure), Modifier.padding(top = 8.dp))
        Button({ if (sure) onEaten(lines.filterNotNull()) else sure = true }, big) {
            Text(stringResource(if (sure) R.string.drop_meal_yes else R.string.drop_meal))
        }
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
    onLabel: (Meal) -> Unit,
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
        AddFoodForm(products, past = past, onLabel = { onLabel(chosen) }) {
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
    onLabel: () -> Unit = {},
    onAdd: (IntakeItem) -> Unit,
) = FoodForm(products, past, initialQuery, onLabel, saving(onAdd))

/**
 * Search first. [past] is what was eaten before: it comes first, and brings its own figures. What
 * is not found has the same ways in wherever it is asked from: its label, or an estimate.
 */
@Composable
fun ColumnScope.FoodForm(
    products: List<Product>,
    past: List<Entry>,
    initialQuery: String,
    onLabel: () -> Unit,
    footer: DraftFooter,
) {
    // Saved, so that what was typed is still there after a look at another tab.
    var query by rememberSaveable { mutableStateOf(initialQuery) }
    var chosen by rememberSaveable { mutableStateOf<Int?>(null) }
    var before by rememberSaveable { mutableStateOf<String?>(null) }
    var outside by rememberSaveable { mutableStateOf(false) }
    val product = products.find { it.id == chosen }
    val again = before?.let { name -> past.find { it.productId == null && it.unit == "g" && it.name == name } }
    if (product == null && again == null) {
        AiButton(stringResource(R.string.label_photo), Modifier.padding(bottom = 8.dp), onClick = onLabel)
    }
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
                products.search(query, times)
            }
            val eaten = if (query.isBlank()) {
                emptyList()
            } else {
                past.filter { it.productId == null && it.unit == "g" && it.name.matches(query) }
                    .distinctBy { it.name.lowercase() }
                    .take(MAX_RESULTS / 2)
            }
            for (e in eaten) {
                FoodRow(e.name, amount(e.quantity, e.unit)) {
                    query = e.name
                    before = e.name
                    outside = true
                }
            }
            for (p in found) {
                FoodRow(p.name, p.brand) { chosen = p.id }
            }
            if (query.isNotBlank() && found.isEmpty() && eaten.isEmpty()) {
                Small(stringResource(R.string.no_results), Modifier.padding(vertical = 12.dp))
            }
            TextButton({ outside = true }) { Text(stringResource(R.string.not_in_catalog)) }
        }
    }
}

/** What was eaten before first, then what is bought regularly. */
fun List<Product>.search(query: String, times: Map<Int?, Int>): List<Product> =
    filter { "${it.name} ${it.brand.orEmpty()}".matches(query) }
        .sortedWith(compareBy({ -(times[it.id] ?: 0) }, { it.category == "one_off" }))
        .take(MAX_RESULTS)

/** How often each product was eaten in the days this phone has. */
fun Snapshot.timesEaten(): Map<Int?, Int> = days.flatMap { it.entries }.groupingBy { it.productId }.eachCount()

@Composable
internal fun FoodRow(name: String, detail: String?, onChoose: () -> Unit) {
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
    var unit by rememberSaveable { mutableStateOf(entry?.unit ?: units.first()) }
    var typed by rememberSaveable { mutableStateOf(entry?.quantity?.typed().orEmpty()) }
    var weighed by rememberSaveable { mutableStateOf(entry?.estimated != true) }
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
internal fun Product.units(): List<String> = buildList {
    add(unit)
    if (pieceWeightG != null) add("piece")
    if (unit != "piece" || pieceWeightG != null) add("g")
    if (packageQuantity != null) add("package")
    if (unit == "ml" || densityGPerMl != null) addAll(listOf("ml", "tbsp", "tsp", "cup"))
}.distinct()

@Composable
internal fun Preview(nutrients: Map<String, Double?>) {
    val parts = listOfNotNull(
        nutrients["kcal"]?.let { stringResource(R.string.kcal, it.shown()) },
        nutrients["protein_g"]?.let { "${stringResource(R.string.protein)} ${stringResource(R.string.grams, it.shown())}" },
    )
    Small(parts.joinToString(" · ").ifEmpty { " " }, Modifier.padding(top = 8.dp))
}

private val FREE_FIGURES = listOf(
    R.string.energy to "kcal",
    R.string.protein to "protein_g",
    R.string.fat to "fat_g",
    R.string.carbs to "carbs_g",
)

private fun round1(x: Double) = Math.round(x * 10) / 10.0

/** Food the catalog does not have: always an estimate, with whatever numbers are known. */
@Composable
private fun ColumnScope.EstimateForm(name: String, again: Entry?, footer: DraftFooter) {
    var what by rememberSaveable { mutableStateOf(name) }
    var read by rememberSaveable { mutableStateOf(false) }
    // The figures of last time, for the grams of this one, until the user writes their own.
    fun lastTime(grams: Double): Map<Int, String> = FREE_FIGURES.mapNotNull { (label, nutrient) ->
        again?.nutrients?.get(nutrient)?.let { label to round1(it * grams / again.quantity).typed() }
    }.toMap()
    var typed by rememberSaveable {
        mutableStateOf(again?.let { lastTime(it.quantity) + (R.string.free_grams to it.quantity.typed()) }.orEmpty())
    }
    var own by rememberSaveable { mutableStateOf(emptyList<Int>()) }
    fun change(label: Int, value: String) {
        val grams = value.typedNumber()?.takeIf { label == R.string.free_grams && it > 0 }
        typed = typed + grams?.let(::lastTime).orEmpty().filterKeys { it !in own } + (label to value)
        if (label != R.string.free_grams) own = own + label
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
        { change(label, it) },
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
internal fun SaveButton(enabled: Boolean, onSave: () -> Unit) = Button(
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
fun WeighInSheet(before: Double?, onClose: () -> Unit, onSave: (BodyFigures) -> Unit) =
    Sheet(stringResource(R.string.weigh_in), onClose) {
        WeighInForm(before = before) {
            onClose()
            onSave(it)
        }
    }

/** What was typed wrong is typed again; [onSave] without figures takes the weigh-in back. */
@Composable
fun CorrectWeighInSheet(old: WeighIn, before: Double?, onClose: () -> Unit, onSave: (BodyFigures?) -> Unit) =
    Sheet(stringResource(R.string.correct_weigh_in), onClose) {
        WeighInForm(old, before) {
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

@Composable
fun ColumnScope.WeighInForm(old: WeighIn? = null, before: Double? = null, onSave: (BodyFigures) -> Unit) {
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
    fun number(label: Int) = typed[label].orEmpty().typedNumber()
    val hint = number(R.string.weight)?.let {
        when {
            it !in WEIGHT_KG -> stringResource(R.string.weight_wrong)
            before != null && abs(it - before) / before > WEIGHT_JUMP ->
                stringResource(R.string.weight_jump, stringResource(R.string.weight_kg, before.shown(1)))
            else -> null
        }
    }
    for (label in fields) {
        NumberField(
            typed[label].orEmpty(),
            { typed[label] = it },
            stringResource(label),
            Modifier.fillMaxWidth().padding(top = 8.dp),
            hint = hint.takeIf { label == R.string.weight },
            last = label == fields.last(),
            wrong = hint != null && label == R.string.weight,
        )
    }
    val wrong = typed.values.any { it.isNotBlank() && it.typedNumber() == null }
    val weight = number(R.string.weight)?.takeIf { it in WEIGHT_KG }
    val fat = number(R.string.fat_pct)
    SaveButton(enabled = weight != null && !wrong && (fat == null || fat in 2.0..70.0)) {
        if (weight != null) {
            onSave(BodyFigures(weight, fat, number(R.string.muscle_pct), number(R.string.visceral_fat)))
        }
    }
}
