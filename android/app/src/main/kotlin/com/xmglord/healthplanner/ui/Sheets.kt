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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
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
import com.xmglord.healthplanner.data.nutrientsOf

private const val MAX_RESULTS = 8
private const val READ_CONFIDENCE = 0.9
private const val GUESS_CONFIDENCE = 0.7
private val FIXED_PORTIONS = setOf("piece", "package")

// Confirm a meal ----------------------------------------------------------------------------------

@Composable
fun ConfirmMealSheet(meal: Meal, planned: List<PlanItem>, onClose: () -> Unit, onConfirm: (List<ConfirmLine>) -> Unit) =
    Sheet(stringResource(R.string.confirm_meal_title, stringResource(meal.label).lowercase(locale())), onClose) {
        ConfirmMealForm(planned) {
            onClose()
            onConfirm(it)
        }
    }

/**
 * Grams start empty on purpose: a planned amount is not a measured one (R2.10), so the user writes
 * what the scale said or states that everything was weighed as planned. A portion that comes in
 * pieces needs no scale.
 */
@Composable
fun ColumnScope.ConfirmMealForm(planned: List<PlanItem>, onConfirm: (List<ConfirmLine>) -> Unit) {
    val typed = remember(planned) {
        mutableStateMapOf<Int, String>().apply {
            planned.filter { it.unit in FIXED_PORTIONS }.forEach { put(it.id, it.quantity?.typed().orEmpty()) }
        }
    }
    val eaten = remember(planned) { mutableStateMapOf<Int, Boolean>().apply { planned.forEach { put(it.id, true) } } }

    fun line(item: PlanItem): ConfirmLine? {
        if (eaten[item.id] == false) return ConfirmLine(item.id, removed = true)
        val unit = item.unit ?: return null
        val value = typed[item.id].orEmpty().typedNumber()?.takeIf { it > 0 } ?: return null
        val asPlanned = unit in FIXED_PORTIONS && value == item.quantity
        return ConfirmLine(item.id, if (asPlanned) null else Amount(value, unit))
    }

    Small(stringResource(R.string.confirm_meal_hint))
    for (item in planned) {
        val on = eaten[item.id] != false
        val name = item.productName.orEmpty()
        val eatenLabel = "$name: ${stringResource(R.string.eaten)}"
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            NumberField(
                value = if (on) typed[item.id].orEmpty() else "",
                onChange = { typed[item.id] = it },
                label = name,
                modifier = Modifier.weight(1f),
                suffix = item.unit?.let { stringResource(unitLabel(it)) },
                hint = if (item.quantity != null && item.unit != null) {
                    stringResource(R.string.planned_amount, amount(item.quantity, item.unit))
                } else {
                    null
                },
                enabled = on,
                last = item == planned.last(),
            )
            Switch(
                on,
                { eaten[item.id] = it },
                Modifier.padding(start = 12.dp).semantics { contentDescription = eatenLabel },
            )
        }
    }
    if (planned.any { it.unit !in FIXED_PORTIONS }) {
        TextButton({ planned.forEach { item -> item.quantity?.let { typed[item.id] = it.typed() } } }) {
            Text(stringResource(R.string.weighed_as_planned))
        }
    }
    val lines = planned.map(::line)
    Button(
        { onConfirm(lines.filterNotNull()) },
        Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 52.dp),
        enabled = lines.none { it == null },
    ) { Text(stringResource(R.string.confirm)) }
}

// Add food ----------------------------------------------------------------------------------------

@Composable
fun AddFoodSheet(products: List<Product>, onClose: () -> Unit, onAdd: (IntakeItem) -> Unit) =
    Sheet(stringResource(R.string.add_food), onClose) {
        AddFoodForm(products) {
            onClose()
            onAdd(it)
        }
    }

@Composable
fun ColumnScope.AddFoodForm(products: List<Product>, initialQuery: String = "", onAdd: (IntakeItem) -> Unit) {
    var query by remember { mutableStateOf(initialQuery) }
    var chosen by remember { mutableStateOf<Product?>(null) }
    var outside by remember { mutableStateOf(false) }
    val product = chosen
    when {
        outside -> EstimateForm(query, onAdd)
        product != null -> {
            Text(product.name)
            AmountForm(product, null, onAdd)
        }
        else -> {
            OutlinedTextField(
                query,
                { query = it },
                Modifier.fillMaxWidth(),
                label = { Text(stringResource(R.string.search_food)) },
                singleLine = true,
            )
            val found = if (query.isBlank()) {
                emptyList()
            } else {
                products.filter { "${it.name} ${it.brand.orEmpty()}".matches(query) }
                    .sortedBy { it.category == "one_off" } // what is bought regularly comes first
                    .take(MAX_RESULTS)
            }
            for (p in found) {
                Column(
                    Modifier.fillMaxWidth().clickable { chosen = p }.heightIn(min = 48.dp).padding(vertical = 8.dp),
                    verticalArrangement = Arrangement.Center,
                ) {
                    Text(p.name)
                    p.brand?.let { Small(it) }
                }
                HorizontalDivider()
            }
            if (query.isNotBlank() && found.isEmpty()) {
                Small(stringResource(R.string.no_results), Modifier.padding(vertical = 12.dp))
            }
            TextButton({ outside = true }) { Text(stringResource(R.string.not_in_catalog)) }
        }
    }
}

/** How much of a catalog product, with the energy and protein it adds before saving. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ColumnScope.AmountForm(product: Product, entry: Entry?, onSave: (IntakeItem) -> Unit) {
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
    if (unit !in FIXED_PORTIONS) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(weighed, { weighed = true }, { Text(stringResource(R.string.weighed)) })
            FilterChip(!weighed, { weighed = false }, { Text(stringResource(R.string.estimated)) })
        }
    }
    val value = typed.typedNumber()?.takeIf { it > 0 }
    val item = value?.let {
        val estimate = unit !in FIXED_PORTIONS && !weighed
        val provenance = when {
            estimate -> ESTIMATED_DESCRIPTION
            unit in FIXED_PORTIONS -> LABEL_PORTION
            else -> WEIGHED
        }
        CatalogItem(product.id, Amount(it, unit), provenance, if (estimate) GUESS_CONFIDENCE else null)
    }
    Preview(item?.let { nutrientsOf(it, product) }.orEmpty())
    SaveButton(enabled = item != null) { item?.let(onSave) }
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
private fun ColumnScope.EstimateForm(name: String, onAdd: (IntakeItem) -> Unit) {
    var what by remember { mutableStateOf(name) }
    var read by remember { mutableStateOf(false) }
    val typed = remember { mutableStateMapOf<Int, String>() }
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
    SaveButton(enabled = what.isNotBlank() && grams != null && !wrong) {
        if (grams != null) {
            onAdd(
                EstimatedItem(
                    what.trim(),
                    Amount(grams, "g"),
                    CoreNutrients(
                        number(R.string.energy),
                        number(R.string.protein),
                        number(R.string.fat),
                        number(R.string.carbs),
                    ),
                    confidence = if (read) READ_CONFIDENCE else GUESS_CONFIDENCE,
                ),
            )
        }
    }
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
            AmountForm(product, entry) {
                onClose()
                onCorrect(it)
            }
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

@Composable
fun ColumnScope.WeighInForm(onSave: (BodyFigures) -> Unit) {
    val typed = remember { mutableStateMapOf<Int, String>() }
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
    // The server's own bounds (rule 4), so a slipped digit is caught here and not hours later.
    val weight = number(R.string.weight)?.takeIf { it in 30.0..300.0 }
    val fat = number(R.string.fat_pct)
    SaveButton(enabled = weight != null && !wrong && (fat == null || fat in 2.0..70.0)) {
        if (weight != null) {
            onSave(BodyFigures(weight, fat, number(R.string.muscle_pct), number(R.string.visceral_fat)))
        }
    }
}
