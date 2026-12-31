@file:OptIn(ExperimentalSerializationApi::class)

package com.xmglord.healthplanner.api

import java.time.Instant
import java.time.LocalDate
import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonContentPolymorphicSerializer
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNamingStrategy
import kotlinx.serialization.json.jsonObject

/*
 * The server's contract (android/contract/schema.json), with the fields the app reads. The tests
 * parse the server's own sample snapshot, and the server validates the requests these types write.
 */

val ServerJson: Json = Json {
    ignoreUnknownKeys = true // a newer server may say more
    explicitNulls = false
    namingStrategy = JsonNamingStrategy.SnakeCase
}

object DateSerializer : KSerializer<LocalDate> {
    override val descriptor = PrimitiveSerialDescriptor("LocalDate", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: LocalDate) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): LocalDate = LocalDate.parse(decoder.decodeString())
}

object InstantSerializer : KSerializer<Instant> {
    override val descriptor = PrimitiveSerialDescriptor("Instant", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: Instant) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): Instant = Instant.parse(decoder.decodeString())
}

typealias Day = @Serializable(DateSerializer::class) LocalDate
typealias Moment = @Serializable(InstantSerializer::class) Instant

@Serializable
enum class Meal {
    @SerialName("breakfast") BREAKFAST,
    @SerialName("lunch") LUNCH,
    @SerialName("dinner") DINNER,
    @SerialName("snack") SNACK,
}

@Serializable
enum class DayTypeName {
    @SerialName("rest") REST,
    @SerialName("strength") STRENGTH,
    @SerialName("cardio") CARDIO,
    @SerialName("strength_cardio") STRENGTH_CARDIO,
}

@Serializable
enum class PlanStatus {
    @SerialName("pending") PENDING,
    @SerialName("confirmed") CONFIRMED,
    @SerialName("replaced") REPLACED,
}

// What the server sends ---------------------------------------------------------------------------

@Serializable
data class Snapshot(
    val apiVersion: Int,
    val currentDay: Day,
    val timeZone: String,
    val dayCutoff: String,
    val days: List<DayView>,
    val products: List<Product>,
    val stock: List<StockLevel>,
    val shopping: ShoppingList,
    val weight: WeightTrend,
    /** Null while the server has no training. */
    val training: TrainingHome? = null,
    /** What can be eaten out, with its figures. */
    val dishes: List<Dish> = emptyList(),
    val rules: List<DietRule> = emptyList(),
)

@Serializable
data class DayView(
    val day: Day,
    val closed: Boolean,
    val dayType: DayType,
    val target: Target? = null,
    val totals: Map<String, NutrientTotal>,
    val energySplit: EnergySplit,
    val plan: List<PlanItem>,
    val entries: List<Entry>,
    val weighIns: List<WeighIn>,
    val previousWeighIn: PreviousWeighIn? = null,
    /** Some of it is on this phone only: writes that have not reached the server yet. */
    @Transient val provisional: Boolean = false,
) {
    fun total(nutrient: String): Double? = totals[nutrient]?.value
}

@Serializable
data class DayType(val planned: DayTypeName? = null, val actual: DayTypeName? = null) {
    val effective: DayTypeName? get() = actual ?: planned
}

@Serializable
data class Target(
    val kcal: Double? = null,
    val proteinG: Double? = null,
    val proteinGMax: Double? = null,
    val fatGMin: Double? = null,
)

@Serializable
data class NutrientTotal(val value: Double? = null, val coveragePct: Double? = null)

@Serializable
data class EnergySplit(val measured: Double, val estimated: Double)

@Serializable
data class PlanItem(
    val id: Int,
    val meal: Meal,
    val plannedTime: String? = null,
    val productId: Int? = null,
    val productName: String? = null,
    val quantity: Double? = null,
    val unit: String? = null,
    val placeholderText: String? = null,
    val status: PlanStatus,
    /** Weighed and waiting to be eaten, in [unit]. */
    val preparedQuantity: Double? = null,
    /** What those pieces weighed, for a line planned in pieces. */
    val preparedG: Double? = null,
    /** What one piece usually weighs; only for lines in pieces that can go on the scale. */
    val pieceWeightG: Double? = null,
    /** What was first planned, when [quantity] was changed after eating more. */
    val adjustedFrom: Double? = null,
    val nutrients: Map<String, Double?>? = null,
)

@Serializable
data class Entry(
    val id: Int,
    val meal: Meal,
    val loggedAt: Moment,
    val productId: Int? = null,
    val name: String,
    val quantity: Double,
    val unit: String,
    val provenance: String,
    val nutrients: Map<String, Double?>,
    val planItemId: Int? = null,
    val pieces: Double? = null,
    /** The outbox key of an entry that is only on this phone. */
    @Transient val pendingKey: String? = null,
) {
    val estimated: Boolean get() = provenance.startsWith("estimated")
}

@Serializable
data class WeighIn(
    val id: Int,
    val measuredAt: Moment? = null,
    val weightKg: Double,
    val fatPct: Double? = null,
    val musclePct: Double? = null,
    val visceralFat: Double? = null,
    val countsForDay: Boolean,
    /** The outbox key of a weigh-in that is only on this phone. */
    @Transient val pendingKey: String? = null,
)

@Serializable
data class PreviousWeighIn(val day: Day, val weightKg: Double)

@Serializable
data class Product(
    val id: Int,
    val name: String,
    val brand: String? = null,
    val category: String,
    val unit: String,
    val basisQuantity: Double,
    val basisUnit: String,
    val basisState: String,
    val kcal: Double? = null,
    val proteinG: Double? = null,
    val fatG: Double? = null,
    val carbsG: Double? = null,
    val packageQuantity: Double? = null,
    val yieldRatio: Double? = null,
    val densityGPerMl: Double? = null,
    val pieceWeightG: Double? = null,
)

@Serializable
data class StockLevel(
    val productId: Int,
    val name: String,
    val unit: String,
    val stock: Double,
    val pieces: Double? = null,
    val packages: Double? = null,
)

@Serializable
data class ShoppingList(val fromDay: Day, val toDay: Day, val items: List<ShoppingItem>)

@Serializable
data class ShoppingItem(
    val productId: Int,
    val name: String,
    val unit: String,
    val short: Double,
    val packagesToBuy: Int? = null,
)

@Serializable
data class WeightTrend(val windowDays: Int, val days: List<TrendDay>, val summary: WindowComparison)

@Serializable
data class TrendDay(
    val day: Day,
    val weighIn: Map<String, Double?>? = null,
    val movingAverage: Map<String, MetricMean>,
)

@Serializable
data class MetricMean(val mean: Double? = null, val n: Int)

@Serializable
data class WindowComparison(val difference: Map<String, Double?>, val weightKgPerWeek: Double? = null)

@Serializable
data class Notice(val code: String, val message: String)

@Serializable
data class ServerError(val code: String, val message: String)

// What the app sends ------------------------------------------------------------------------------

/** A write as it waits in the outbox. [key] makes a retry harmless: the server applies it once. */
@Serializable
sealed interface Write {
    val key: String
    val occurredAt: Instant
}

@Serializable
@SerialName("confirm_meal")
data class ConfirmMeal(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val meal: Meal,
    val lines: List<ConfirmLine>,
) : Write

/** Weighed and left for later: it counts when it is confirmed. */
@Serializable
@SerialName("prepare_meal")
data class PrepareMeal(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val meal: Meal,
    val lines: List<ConfirmLine>,
) : Write

/** New amounts for lines still to be weighed, after eating more than planned. */
@Serializable
@SerialName("adjust_plan")
data class AdjustPlan(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val lines: List<AdjustLine>,
) : Write

@Serializable
data class AdjustLine(val planItemId: Int, val quantity: Amount)

/** A planned meal edited by hand: amounts keep their line, and the rest comes or goes. */
@Serializable
@SerialName("change_meal")
data class ChangeMeal(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val meal: Meal,
    val removed: List<Int> = emptyList(),
    val changed: List<AdjustLine> = emptyList(),
    val added: List<AddedLine> = emptyList(),
    /** The meal will be eaten out: this takes the place of its lines. */
    val outText: String? = null,
) : Write

@Serializable
data class AddedLine(val productId: Int, val quantity: Amount)

/** Which session goes on which day. The type of each day, and its targets, follow. */
@Serializable
@SerialName("save_training_week")
data class SaveTrainingWeek(
    override val key: String,
    override val occurredAt: Moment,
    val days: List<DaySessions>,
) : Write

/** The week the user accepted, in place of what was pending on its days. */
@Serializable
@SerialName("save_week")
data class SaveWeek(
    override val key: String,
    override val occurredAt: Moment,
    val days: List<SavedDay>,
    /** What the plan says of a meal eaten out. */
    val outText: String,
) : Write

/** Without a quantity, the line was eaten as planned. */
@Serializable
data class ConfirmLine(
    val planItemId: Int,
    val quantity: Amount? = null,
    val pieces: Double? = null,
    val removed: Boolean = false,
)

@Serializable
@SerialName("log_intake")
data class LogIntake(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val meal: Meal,
    val items: List<@Serializable(IntakeItemSerializer::class) IntakeItem>,
    val acceptLowConfidence: Boolean = false,
) : Write

@Serializable
@SerialName("correct_entry")
data class CorrectEntry(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val entryId: Int,
    val replacement: @Serializable(IntakeItemSerializer::class) IntakeItem? = null,
    val remove: Boolean = false,
    /** With [remove]: not eaten yet, so its plan line waits again. */
    val stillPlanned: Boolean = false,
) : Write

@Serializable
@SerialName("weigh_in")
data class LogWeighIn(
    override val key: String,
    override val occurredAt: Moment,
    val weightKg: Double,
    val fatPct: Double? = null,
    val musclePct: Double? = null,
    val visceralFat: Double? = null,
) : Write

/** Without a replacement, the weigh-in is taken back. */
@Serializable
@SerialName("correct_weigh_in")
data class CorrectWeighIn(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val weighInId: Int,
    val replacement: BodyFigures? = null,
) : Write

@Serializable
data class BodyFigures(
    val weightKg: Double,
    val fatPct: Double? = null,
    val musclePct: Double? = null,
    val visceralFat: Double? = null,
)

@Serializable
@SerialName("update_day")
data class UpdateDay(
    override val key: String,
    override val occurredAt: Moment,
    val day: Day,
    val plannedType: DayTypeName? = null,
    val actualType: DayTypeName? = null,
    val close: Boolean = false,
    val countingWeighIn: Int? = null,
) : Write

@Serializable
@SerialName("purchase")
data class Purchase(
    override val key: String,
    override val occurredAt: Moment,
    val productId: Int,
    val quantity: Amount,
) : Write

/** What is really there. Zero is a real count. */
@Serializable
@SerialName("recount")
data class Recount(
    override val key: String,
    override val occurredAt: Moment,
    val productId: Int,
    val counted: Amount,
) : Write

/** Gone without being eaten; without a quantity, all of it. */
@Serializable
@SerialName("stock_out")
data class StockOut(
    override val key: String,
    override val occurredAt: Moment,
    val productId: Int,
    val reason: OutReason,
    val quantity: Amount? = null,
) : Write

/** Out of the catalog and the pantry; past days keep it. */
@Serializable
@SerialName("retire_product")
data class RetireProduct(
    override val key: String,
    override val occurredAt: Moment,
    val productId: Int,
) : Write

/** A rule of the diet plan the user made or accepted. */
@Serializable
@SerialName("save_rule")
data class SaveRule(
    override val key: String,
    override val occurredAt: Moment,
    val rule: RuleFields,
) : Write

/** Switched on or off, or taken away. */
@Serializable
@SerialName("change_rule")
data class ChangeRule(
    override val key: String,
    override val occurredAt: Moment,
    val ruleId: Int,
    val enabled: Boolean? = null,
    val remove: Boolean = false,
) : Write

@Serializable
enum class OutReason {
    @SerialName("waste") WASTE,
    @SerialName("other_use") OTHER_USE,
}

/** A product checked against its label, and what was eaten of it. Bought and eaten at once, it leaves no stock. */
@Serializable
@SerialName("add_product")
data class AddProduct(
    override val key: String,
    override val occurredAt: Moment,
    val product: NewProduct,
    val purchased: Amount? = null,
    val eaten: Eaten? = null,
) : Write

/** The label as printed: the server rescales it to 100. */
@Serializable
data class NewProduct(
    val name: String,
    val brand: String? = null,
    val category: String,
    val unit: String,
    val basisQuantity: Double,
    val basisUnit: String,
    val kcal: Double? = null,
    val proteinG: Double? = null,
    val fatG: Double? = null,
    val carbsG: Double? = null,
    val saturatedFatG: Double? = null,
    val transFatG: Double? = null,
    val sugarsG: Double? = null,
    val addedSugarsG: Double? = null,
    val fiberG: Double? = null,
    val sodiumMg: Double? = null,
    val packageQuantity: Double? = null,
    val pieceWeightG: Double? = null,
) {
    /** As the catalog will hold it, for what is computed before the server has it. */
    fun asProduct(id: Int) = Product(
        id = id,
        name = name,
        brand = brand,
        category = category,
        unit = unit,
        basisQuantity = basisQuantity,
        basisUnit = basisUnit,
        basisState = "as_sold",
        kcal = kcal,
        proteinG = proteinG,
        fatG = fatG,
        carbsG = carbsG,
        packageQuantity = packageQuantity,
        pieceWeightG = pieceWeightG,
    )
}

@Serializable
data class Eaten(
    val day: Day,
    val meal: Meal,
    val quantity: Amount,
    val provenance: String,
    val confidence: Double? = null,
)

/** What a photo of a label said. Null was not read. Nothing is saved until the user checks it. */
@Serializable
data class LabelReading(
    val name: String? = null,
    val brand: String? = null,
    val basisQuantity: Double? = null,
    val basisUnit: String = "g",
    val kcal: Double? = null,
    val proteinG: Double? = null,
    val fatG: Double? = null,
    val carbsG: Double? = null,
    val saturatedFatG: Double? = null,
    val transFatG: Double? = null,
    val sugarsG: Double? = null,
    val addedSugarsG: Double? = null,
    val fiberG: Double? = null,
    val sodiumMg: Double? = null,
    val packageQuantity: Double? = null,
    val pieceWeightG: Double? = null,
)

@Serializable
data class Amount(val value: Double, val unit: String)

@Serializable
sealed interface IntakeItem {
    val quantity: Amount
    val provenance: String
}

@Serializable
data class CatalogItem(
    val productId: Int,
    override val quantity: Amount,
    override val provenance: String,
    val confidence: Double? = null,
    /** With [quantity] in grams: how many pieces were weighed. */
    val pieces: Double? = null,
) : IntakeItem

/** Food that is not in the catalog: an estimate, with the numbers the user read or was told. */
@Serializable
data class EstimatedItem(
    val name: String,
    override val quantity: Amount,
    val nutrients: CoreNutrients,
    @EncodeDefault override val provenance: String = ESTIMATED_DESCRIPTION,
    val confidence: Double,
) : IntakeItem

@Serializable
data class CoreNutrients(
    val kcal: Double? = null,
    val proteinG: Double? = null,
    val fatG: Double? = null,
    val carbsG: Double? = null,
)

const val WEIGHED = "weighed"
const val LABEL_PORTION = "label_portion"
const val ESTIMATED_DESCRIPTION = "estimated_description"
const val ESTIMATED_PHOTO = "estimated_photo"

/** The server tells the two apart by their fields, so no type marker is written. */
object IntakeItemSerializer : JsonContentPolymorphicSerializer<IntakeItem>(IntakeItem::class) {
    override fun selectDeserializer(element: JsonElement): DeserializationStrategy<IntakeItem> =
        if ("product_id" in element.jsonObject) CatalogItem.serializer() else EstimatedItem.serializer()
}

/** The endpoint of a write and its body, without the marker the outbox keeps. */
fun Write.request(): Pair<String, String> = when (this) {
    is ConfirmMeal -> "confirm_meal" to ServerJson.encodeToString(ConfirmMeal.serializer(), this)
    is PrepareMeal -> "prepare_meal" to ServerJson.encodeToString(PrepareMeal.serializer(), this)
    is AdjustPlan -> "adjust_plan" to ServerJson.encodeToString(AdjustPlan.serializer(), this)
    is LogIntake -> "log_intake" to ServerJson.encodeToString(LogIntake.serializer(), this)
    is CorrectEntry -> "correct_entry" to ServerJson.encodeToString(CorrectEntry.serializer(), this)
    is LogWeighIn -> "weigh_in" to ServerJson.encodeToString(LogWeighIn.serializer(), this)
    is CorrectWeighIn -> "correct_weigh_in" to ServerJson.encodeToString(CorrectWeighIn.serializer(), this)
    is UpdateDay -> "update_day" to ServerJson.encodeToString(UpdateDay.serializer(), this)
    is Purchase -> "purchase" to ServerJson.encodeToString(Purchase.serializer(), this)
    is ChangeMeal -> "change_meal" to ServerJson.encodeToString(ChangeMeal.serializer(), this)
    is RetireProduct -> "retire_product" to ServerJson.encodeToString(RetireProduct.serializer(), this)
    is SaveTrainingWeek -> "save_training_week" to ServerJson.encodeToString(SaveTrainingWeek.serializer(), this)
    is SaveRule -> "save_rule" to ServerJson.encodeToString(SaveRule.serializer(), this)
    is ChangeRule -> "change_rule" to ServerJson.encodeToString(ChangeRule.serializer(), this)
    is SaveWeek -> "save_week" to ServerJson.encodeToString(SaveWeek.serializer(), this)
    is Recount -> "recount" to ServerJson.encodeToString(Recount.serializer(), this)
    is StockOut -> "stock_out" to ServerJson.encodeToString(StockOut.serializer(), this)
    is AddProduct -> "add_product" to ServerJson.encodeToString(AddProduct.serializer(), this)
}
