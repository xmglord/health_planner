package com.xmglord.healthplanner.ui

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.TakePicture
import androidx.annotation.StringRes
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
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ESTIMATED_DESCRIPTION
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.LabelReading
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.data.alike
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.domain.LabelCheck
import com.xmglord.healthplanner.domain.Nutrient
import com.xmglord.healthplanner.domain.labelCheck
import java.time.LocalDate
import kotlin.math.abs

/*
 * Something new from its label (requirements R9.25-R9.28): a photo fills the form, the user checks
 * it, and saving is what confirms it. The form works the same typed by hand.
 */

data class LabelState(val day: LocalDate, val meal: Meal?, val step: LabelStep)

sealed interface LabelStep {
    data object Choose : LabelStep
    data object Reading : LabelStep

    /** Null when it is typed by hand. */
    data class Form(val reading: LabelReading?) : LabelStep
    data class Failed(val why: LabelFailure) : LabelStep
}

enum class LabelFailure(@param:StringRes val text: Int) {
    OFFLINE(R.string.label_offline),
    UNREADABLE(R.string.label_unreadable),
    BUDGET(R.string.label_budget),
    UNAVAILABLE(R.string.label_unavailable),
    SIGNED_OUT(R.string.label_signed_out),
    ;

    companion object {
        fun of(code: String) = when (code) {
            "label_unreadable", "invalid_argument" -> UNREADABLE
            "budget_reached" -> BUDGET
            else -> UNAVAILABLE
        }
    }
}

/** [room] is what still fits today. Always present, so the camera's answer arrives even if Android rebuilt the screen behind it. */
@Composable
fun LabelSheet(label: LabelState?, actions: PlannerActions, products: List<Product>, room: Double? = null) {
    val camera = rememberLauncherForActivityResult(TakePicture()) { taken ->
        if (taken) actions.photoTarget()?.let(actions::labelPhoto)
    }
    val gallery = rememberLauncherForActivityResult(PickVisualMedia()) { photo: Uri? ->
        photo?.let(actions::labelPhoto)
    }
    if (label == null) return
    Sheet(stringResource(R.string.label_title), actions::closeLabel) {
        LabelSteps(
            label,
            actions,
            products,
            room,
            onCamera = { actions.photoTarget()?.let(camera::launch) },
            onGallery = { gallery.launch(PickVisualMediaRequest(PickVisualMedia.ImageOnly)) },
        )
    }
}

@Composable
fun ColumnScope.LabelSteps(
    label: LabelState,
    actions: PlannerActions,
    products: List<Product>,
    room: Double?,
    onCamera: () -> Unit,
    onGallery: () -> Unit,
) {
    when (val step = label.step) {
        LabelStep.Choose -> {
            Small(stringResource(R.string.label_hint))
            PhotoButtons(onCamera, onGallery, actions::typeLabel)
        }
        LabelStep.Reading -> Row(
            Modifier.padding(vertical = 24.dp),
            Arrangement.spacedBy(16.dp),
            Alignment.CenterVertically,
        ) {
            CircularProgressIndicator()
            Text(stringResource(R.string.reading_label))
        }
        is LabelStep.Failed -> {
            Text(stringResource(step.why.text))
            if (step.why == LabelFailure.UNREADABLE) {
                PhotoButtons(onCamera, onGallery, actions::typeLabel)
            } else {
                AiButton(stringResource(R.string.retry), onClick = actions::readLabel)
                TextButton(actions::typeLabel) { Text(stringResource(R.string.type_label)) }
                TextButton(actions::dropLabelPhoto) { Text(stringResource(R.string.drop_photo)) }
            }
        }
        is LabelStep.Form -> {
            if (step.reading != null) AiTag(stringResource(R.string.read_by_ai), Modifier.padding(bottom = 8.dp))
            LabelForm(label.day, label.meal, step.reading, room, products, actions::useProduct, actions::addProduct)
            if (step.reading != null) TextButton(actions::dropLabelPhoto) { Text(stringResource(R.string.drop_photo)) }
        }
    }
}

@Composable
private fun PhotoButtons(onCamera: () -> Unit, onGallery: () -> Unit, onType: () -> Unit) {
    AiButton(stringResource(R.string.take_photo), onClick = onCamera)
    AiButton(stringResource(R.string.pick_photo), onClick = onGallery)
    TextButton(onType) { Text(stringResource(R.string.type_label)) }
}

private fun LabelReading.typedFigures(): Map<Int, String> = listOf(
    R.string.per_amount to basisQuantity,
    R.string.energy to kcal,
    R.string.protein to proteinG,
    R.string.fat to fatG,
    R.string.carbs to carbsG,
    R.string.saturated_fat to saturatedFatG,
    R.string.trans_fat to transFatG?.let { Math.round(it * 10_000) / 10.0 },
    R.string.sugars to sugarsG,
    R.string.added_sugars to addedSugarsG,
    R.string.fiber to fiberG,
    R.string.sodium to sodiumMg,
    R.string.package_size to packageQuantity,
    R.string.piece_weight to pieceWeightG,
).mapNotNull { (label, value) -> value?.let { label to it.typed() } }.toMap()

/** Every figure read is on screen: nothing is saved that the user could not check. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ColumnScope.LabelForm(
    day: LocalDate,
    meal: Meal?,
    reading: LabelReading?,
    room: Double?,
    products: List<Product>,
    onExisting: (Int, Amount?, Eaten?) -> Unit,
    onSave: (NewProduct, purchased: Amount?, Eaten?) -> Unit,
) {
    var name by remember { mutableStateOf(reading?.name.orEmpty()) }
    var brand by remember { mutableStateOf(reading?.brand.orEmpty()) }
    var unit by remember { mutableStateOf(reading?.basisUnit ?: "g") }
    val typed = remember { mutableStateMapOf<Int, String>().apply { reading?.let { putAll(it.typedFigures()) } } }
    var once by remember { mutableStateOf(true) }
    var transInMg by remember { mutableStateOf(true) }
    var same by remember { mutableStateOf<Product?>(null) }
    var others by remember { mutableStateOf(emptySet<Int>()) }
    fun number(label: Int) = typed[label].orEmpty().typedNumber()

    @Composable
    fun Field(label: Int, suffix: String, modifier: Modifier = Modifier.fillMaxWidth(), last: Boolean = false) =
        NumberField(typed[label].orEmpty(), { typed[label] = it }, stringResource(label), modifier, suffix, last = last)

    @Composable
    fun Pair(first: Int, second: Int, suffix: String, other: String = suffix) =
        Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
            Field(first, suffix, Modifier.weight(1f))
            Field(second, other, Modifier.weight(1f))
        }

    same?.let { return ExistingForm(it, day, meal, onExisting) }
    if (reading != null) Small(stringResource(R.string.label_check), color = MaterialTheme.colorScheme.onSurface)
    OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth().padding(top = 8.dp), label = { Text(stringResource(R.string.free_name)) }, singleLine = true)
    OutlinedTextField(brand, { brand = it }, Modifier.fillMaxWidth().padding(top = 8.dp), label = { Text(stringResource(R.string.brand)) }, singleLine = true)
    Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Field(R.string.per_amount, stringResource(unitLabel(unit)), Modifier.weight(1f))
        for (u in listOf("g", "ml")) FilterChip(u == unit, { unit = u }, { Text(stringResource(unitLabel(u))) })
    }
    Pair(R.string.energy, R.string.protein, "kcal", "g")
    Pair(R.string.fat, R.string.carbs, "g")

    val product = NewProduct(
        name = name.trim(),
        brand = brand.trim().ifEmpty { null },
        category = if (once) "one_off" else "occasional",
        unit = unit,
        basisQuantity = number(R.string.per_amount) ?: 0.0,
        basisUnit = unit,
        kcal = number(R.string.energy),
        proteinG = number(R.string.protein),
        fatG = number(R.string.fat),
        carbsG = number(R.string.carbs),
        saturatedFatG = number(R.string.saturated_fat),
        transFatG = number(R.string.trans_fat)?.let { if (transInMg) it / 1000 else it },
        sugarsG = number(R.string.sugars),
        addedSugarsG = number(R.string.added_sugars),
        fiberG = number(R.string.fiber),
        sodiumMg = number(R.string.sodium),
        packageQuantity = number(R.string.package_size)?.takeIf { it > 0 },
        pieceWeightG = number(R.string.piece_weight)?.takeIf { it > 0 },
    )
    products.filter { it.id !in others }.alike(product)?.let { known ->
        SameProduct(known, { same = known }) { others = others + known.id }
    }
    val check = product.check()
    if (check?.over?.isNotEmpty() == true) {
        Small(stringResource(R.string.label_impossible), Modifier.padding(top = 8.dp), MaterialTheme.colorScheme.error)
    } else if (check?.mismatch == true) {
        val macros = check.energyFromMacros?.shown().orEmpty()
        Small(
            stringResource(R.string.label_mismatch, macros, product.kcal?.shown().orEmpty()),
            Modifier.padding(top = 8.dp),
            MaterialTheme.colorScheme.tertiary,
        )
    }
    CardTitle(stringResource(R.string.more_from_label), Modifier.padding(top = 16.dp))
    Pair(R.string.saturated_fat, R.string.trans_fat, "g", if (transInMg) "mg" else "g")
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Small(stringResource(R.string.trans_unit))
        for (mg in listOf(true, false)) FilterChip(transInMg == mg, { transInMg = mg }, { Text(if (mg) "mg" else "g") })
    }
    Pair(R.string.sugars, R.string.added_sugars, "g")
    Pair(R.string.fiber, R.string.sodium, "g", "mg")
    Pair(R.string.package_size, R.string.piece_weight, stringResource(unitLabel(unit)), "g")

    FlowRow(Modifier.padding(top = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(once, { once = true }, { Text(stringResource(R.string.only_once)) })
        FilterChip(!once, { once = false }, { Text(stringResource(R.string.to_catalog)) })
    }
    val units = listOfNotNull(
        unit,
        "piece".takeIf { product.pieceWeightG != null },
        "package".takeIf { product.packageQuantity != null },
    )
    val (bought, eaten, wrong) = boughtAndEaten(day, meal, units, once)
    val counted = eaten?.takeIf { check != null }
        ?.let { nutrientsOf(CatalogItem(0, it.quantity, it.provenance, it.confidence), product.asProduct(0)) }
    Preview(counted.orEmpty())
    val kcal = counted?.get("kcal")
    if (room != null && kcal != null) {
        val fits = if (kcal <= room) R.string.craving_fits else R.string.craving_over
        Text(stringResource(fits, abs(room - kcal).shown()), style = MaterialTheme.typography.titleMedium)
    }
    val figures = typed.values.all { it.isBlank() || (it.typedNumber() ?: -1.0) >= 0 }
    val ready = figures && product.name.isNotEmpty() && product.kcal != null && check?.over?.isEmpty() == true &&
        !wrong && (eaten != null || !once)
    SaveButton(ready) { onSave(product, if (once) eaten?.quantity else bought, eaten) }
}

/** Null until it says what its figures are for. A millilitre is taken as a gram, as the server does. */
private fun NewProduct.check(): LabelCheck? = basisQuantity.takeIf { it > 0 }?.let {
    labelCheck(
        it,
        mapOf(Nutrient.KCAL to kcal, Nutrient.PROTEIN to proteinG, Nutrient.FAT to fatG, Nutrient.CARBS to carbsG),
    )
}

private data class Amounts(val bought: Amount?, val eaten: Eaten?, val wrong: Boolean)

/** What was bought and eaten of a product; of something eaten once, only what was eaten. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ColumnScope.boughtAndEaten(day: LocalDate, meal: Meal?, units: List<String>, once: Boolean): Amounts {
    var chosen by remember { mutableStateOf(meal ?: Meal.SNACK) }
    val bought = if (once) null else amountField(stringResource(R.string.how_much_bought), units)
    val ate = amountField(stringResource(if (once) R.string.how_much_eaten else R.string.how_much_eaten_optional), units)
    var weighed by remember { mutableStateOf(true) }
    if (ate.unit !in FIXED_PORTIONS) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(weighed, { weighed = true }, { Text(stringResource(R.string.weighed)) })
            FilterChip(!weighed, { weighed = false }, { Text(stringResource(R.string.estimated)) })
        }
    }
    if (meal == null) {
        FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (m in Meal.entries) FilterChip(m == chosen, { chosen = m }, { Text(stringResource(m.label)) })
        }
    }
    val eaten = ate.amount?.let {
        val fixed = it.unit in FIXED_PORTIONS
        val provenance = if (fixed) LABEL_PORTION else if (weighed) WEIGHED else ESTIMATED_DESCRIPTION
        Eaten(day, chosen, it, provenance, GUESS_CONFIDENCE.takeIf { !fixed && !weighed })
    }
    return Amounts(bought?.amount, eaten, ate.wrong || bought?.wrong == true)
}

/** The label is of [product]: nothing is created, and what was bought or eaten goes to it. */
@Composable
private fun ColumnScope.ExistingForm(product: Product, day: LocalDate, meal: Meal?, onSave: (Int, Amount?, Eaten?) -> Unit) {
    Text(product.name, style = MaterialTheme.typography.titleMedium)
    val (bought, eaten, wrong) = boughtAndEaten(day, meal, product.pantryUnits(), once = false)
    Preview(eaten?.let { nutrientsOf(CatalogItem(product.id, it.quantity, it.provenance, it.confidence), product) }.orEmpty())
    SaveButton(!wrong && (bought != null || eaten != null)) { onSave(product.id, bought, eaten) }
}

/** The figures are of something that is there already, or nearly. */
@Composable
private fun SameProduct(product: Product, onSame: () -> Unit, onOther: () -> Unit) = Section(Modifier.padding(top = 12.dp)) {
    CardTitle(stringResource(R.string.same_title))
    Text(listOfNotNull(product.name, product.brand).joinToString(" · "))
    Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(8.dp)) {
        Button(onSame) { Text(stringResource(R.string.same_yes)) }
        TextButton(onOther) { Text(stringResource(R.string.same_no)) }
    }
}

private class TypedAmount(val amount: Amount?, val unit: String, val wrong: Boolean)

@Composable
private fun amountField(label: String, units: List<String>): TypedAmount {
    var typed by remember { mutableStateOf("") }
    var picked by remember { mutableStateOf<String?>(null) }
    val unit = picked?.takeIf { it in units } ?: units.first()
    Column(Modifier.padding(top = 8.dp)) {
        NumberField(typed, { typed = it }, label, Modifier.fillMaxWidth(), stringResource(unitLabel(unit)), last = true)
        if (units.size > 1) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (u in units) FilterChip(u == unit, { picked = u }, { Text(stringResource(unitLabel(u))) })
            }
        }
    }
    val value = typed.typedNumber()?.takeIf { it > 0 }
    return TypedAmount(value?.let { Amount(it, unit) }, unit, typed.isNotBlank() && value == null)
}
