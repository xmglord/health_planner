package com.xmglord.healthplanner.ui

import android.net.Uri
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.FoodRef
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.MealLine
import com.xmglord.healthplanner.api.MealReading
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.ReadMeal
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.CoreNutrients
import com.xmglord.healthplanner.api.Dish
import com.xmglord.healthplanner.api.DishSize
import com.xmglord.healthplanner.api.ESTIMATED_DESCRIPTION
import com.xmglord.healthplanner.api.ESTIMATED_PHOTO
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MenuDish
import com.xmglord.healthplanner.api.MenuReading
import com.xmglord.healthplanner.api.PhotoResult
import com.xmglord.healthplanner.auth.SignedOutException
import java.io.IOException
import java.util.Base64
import java.util.Locale
import java.time.Instant
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val WHOLE = 100.0

/** One thing on the plate. [amount] is the grams or millilitres of one; the user can correct both. */
data class PlateLine(
    val name: String,
    val unit: String,
    val per100: CoreNutrients,
    /** Small, normal and large; empty for something written down before, which has its own amount. */
    val sizes: List<Double>,
    val count: Int,
    val amount: Double,
    val fromPhoto: Boolean = false,
    val smallPer100: CoreNutrients? = null,
    /** Of the catalog: it leaves the pantry. */
    val productId: Int? = null,
    val weighed: Boolean = false,
    /** The amount is the one of last time, because nobody said another. */
    val asLast: Boolean = false,
    /** What the user called it: the food found for it may be another. */
    val said: String = "",
) {
    /** At the grams of a small one or under them, it is made as a small one. */
    val asSmall: Boolean get() = smallPer100 != null && amount <= sizes.first()

    fun total(share: Double): Double = amount * count * share

    fun nutrients(share: Double): CoreNutrients = (smallPer100?.takeIf { asSmall } ?: per100).times(total(share) / WHOLE)
}

fun CoreNutrients.times(by: Double) = CoreNutrients(kcal?.times(by), proteinG?.times(by), fatG?.times(by), carbsG?.times(by))

fun Dish.line(count: Int = 1, size: DishSize = DishSize.NORMAL, fromPhoto: Boolean = false) =
    PlateLine(name, unit, per100, sizes, count, sizes[size.ordinal], fromPhoto, smallPer100)

/** One of [amount] of a product; zero is an amount still to be said. */
private fun Product.line(unit: String, amount: Double, count: Int = 1, asLast: Boolean = false): PlateLine {
    val each = nutrientsOf(CatalogItem(id, Amount(WHOLE, unit), WEIGHED), this)
    return PlateLine(
        name,
        unit,
        CoreNutrients(each["kcal"], each["protein_g"], each["fat_g"], each["carbs_g"]),
        emptyList(),
        count,
        amount,
        productId = id,
        asLast = asLast,
    )
}

/** By the piece when it comes in pieces; otherwise as much as the last time, or an amount to be said. */
fun Product.line(past: List<Entry>): PlateLine {
    if (unit == "piece" || pieceWeightG != null) return line("piece", 1.0)
    val last = past.find { it.productId == id && it.unit in SCALE }
    return line(last?.unit ?: unit.takeIf { it in SCALE } ?: "g", last?.quantity ?: 0.0, asLast = last != null)
}

/** The same again, whatever it was: from the catalog or not. */
fun Entry.again(products: List<Product>): PlateLine? =
    if (productId == null) asLine() else products.find { it.id == productId }?.line(unit, quantity)?.takeIf { it.per100.kcal != null }

/** Everything that can be named: what was eaten before, the catalog and the table. */
class Foods(snapshot: Snapshot) {
    val products = snapshot.products
    val past = snapshot.past()
    val dishes = snapshot.dishes
    private val byKey = dishes.associateBy { it.key }

    /** What was written down without a product, once each. */
    val before: List<Entry> = past.filter { it.asLine() != null }.distinctBy { it.name.lowercase() }.let { all ->
        val known = dishes.flatMap { listOf(it.es, it.en) }.toSet()
        all.filter { it.name !in known } // the table has it, and counts it by the piece
    }.take(MOST_BEFORE)

    /** Null for something that is no longer there. */
    fun line(food: FoodRef, said: MealLine): PlateLine? {
        val each = said.each
        val line = when {
            food.dish != null -> byKey[food.dish]?.line(1, said.size)?.let { if (each != null) it.copy(amount = each) else it }
            food.before != null -> before.getOrNull(food.before)?.asLine()?.let { if (each != null) it.copy(amount = each) else it.copy(asLast = true) }
            else -> products.find { it.id == food.productId }?.let { p ->
                if (each == null) p.line(past) else p.line(if (p.unit == "ml") "ml" else "g", each)
            }
        }
        return line?.copy(fromPhoto = said.fromPhoto)
    }
}

/** Something said that is not settled yet: which food it was, or how many. */
data class Unclear(val words: String, val options: List<PlateLine>, val line: PlateLine?, val count: Int?) {
    /** Its amount is a whole serving of another day, and "three" of it may not mean three of those. */
    val times: Boolean get() = line?.asLast == true

    /** Null while there is something to ask. */
    val settled: PlateLine? get() = line?.let { l -> count?.let { n -> l.copy(count = n, said = words) } }
}

fun MealLine.unclear(foods: Foods): Unclear {
    val known = food?.let { foods.line(it, this) }
    val n = count.takeUnless { known?.asLast == true && it != 1 }
    return Unclear(words, options.mapNotNull { foods.line(it, this) }, known, n)
}

private val SCALE = setOf("g", "ml")
private const val MOST_BEFORE = 60

/** Whether it can be opened again to change what it was, and not only how much. */
val Entry.correctable: Boolean get() = pendingKey == null && asLine() != null

/** What was written down before, with the figures it had. Null when it had no energy or no amount. */
fun Entry.asLine(): PlateLine? {
    if (productId != null || unit !in SCALE || quantity <= 0 || nutrients["kcal"] == null) return null
    val each = CoreNutrients(nutrients["kcal"], nutrients["protein_g"], nutrients["fat_g"], nutrients["carbs_g"])
    return PlateLine(name, unit, each.times(WHOLE / quantity), emptyList(), 1, quantity)
}

/** The lines of a dish of a menu; the energy it prints is shared out as the table's was. */
fun MenuDish.lines(dishes: Map<String, Dish>): List<PlateLine> {
    val lines = madeOf.mapNotNull { dishes[it.dish]?.line(it.count, it.size, fromPhoto = true) }
    val estimated = lines.kcal()
    val by = kcal?.takeIf { estimated > 0 }?.let { it / estimated } ?: return lines
    return lines.map { it.copy(per100 = it.per100.times(by), smallPer100 = it.smallPer100?.times(by)) }
}

fun List<PlateLine>.kcal(share: Double = 1.0): Double = sumOf { it.nutrients(share).kcal ?: 0.0 }
fun List<PlateLine>.protein(share: Double = 1.0): Double = sumOf { it.nutrients(share).proteinG ?: 0.0 }

/** A photo of the meal, only in memory: it goes when the meal is saved. */
class Shot(val jpeg: ByteArray)

enum class EatingStep { START, READING, ASK, PLATE, MENU, SEARCH, DONE }

data class EatingState(
    val day: LocalDate,
    val meal: Meal,
    val step: EatingStep = EatingStep.START,
    val lines: List<PlateLine> = emptyList(),
    /** As the user says it; it wins over the photos. */
    val text: String = "",
    val photos: List<Shot> = emptyList(),
    /** Still to be asked, the first one now. */
    val asked: List<Unclear> = emptyList(),
    /** The line being changed for another food. */
    val swapping: Int? = null,
    /** The entry being corrected, already saved. */
    val correcting: Entry? = null,
    /** Before eating it: nothing is written down, only whether it fits. */
    val ahead: Boolean = false,
    /** What saving took off the plan. */
    val removed: List<PlanItem> = emptyList(),
    /** How much of it the user ate. */
    val share: Double = 1.0,
    val menu: MenuReading? = null,
    /** Whether it was eaten in place of what was planned for the meal; null until the user says. */
    val replaces: Boolean? = null,
    val problem: LabelFailure? = null,
)

private val EatingState.begun: Boolean
    get() = correcting == null && step != EatingStep.DONE &&
        (text.isNotBlank() || photos.isNotEmpty() || lines.isNotEmpty() || menu != null)

/** What was read, beside what was already there. */
fun EatingState.with(reading: MealReading, foods: Foods): EatingState =
    copy(asked = reading.lines.map { it.unclear(foods) }, text = "", photos = emptyList()).next()

/** On to the first question left, or to what there is. */
fun EatingState.next(): EatingState {
    val left = asked.filter { it.settled == null }
    return copy(
        lines = lines + asked.mapNotNull { it.settled },
        asked = left,
        swapping = null,
        step = if (left.isEmpty()) EatingStep.PLATE else EatingStep.ASK,
    )
}

/** The answer to the first question; null is that it does not count. */
fun EatingState.answer(change: (Unclear) -> Unclear?): EatingState = copy(asked = listOfNotNull(change(asked.first())) + asked.drop(1)).next()

/** What was looked for: an answer, another food for a line, or one more. */
fun EatingState.chosen(line: PlateLine): EatingState = when {
    asked.isNotEmpty() -> answer { it.copy(line = line) }
    swapping != null -> copy(
        lines = lines.mapIndexed { i, old -> if (i == swapping) line.copy(count = old.count) else old },
        swapping = null,
        step = EatingStep.PLATE,
    )
    else -> copy(lines = lines + line, step = EatingStep.PLATE)
}

/** Each food is its own entry; outside the catalog it is always an estimate (R2.12). */
fun EatingState.items(): List<IntakeItem> = lines.map { line ->
    val amount = Amount(line.total(share), line.unit)
    val source = when {
        line.productId != null && line.unit == "piece" -> LABEL_PORTION
        line.productId != null && line.weighed -> WEIGHED
        line.fromPhoto -> ESTIMATED_PHOTO
        else -> ESTIMATED_DESCRIPTION
    }
    if (line.productId == null) {
        EstimatedItem(line.name, amount, line.nutrients(share), source, GUESS_CONFIDENCE)
    } else {
        CatalogItem(line.productId, amount, source, GUESS_CONFIDENCE.takeIf { source.startsWith("estimated") })
    }
}

interface EatingActions {
    /** What was half done for the day is still there. */
    fun start(day: LocalDate, meal: Meal) {}
    fun correct(day: LocalDate, entry: Entry) {}

    /** Something not eaten yet: does it fit? */
    fun look(day: LocalDate, meal: Meal) {}
    fun change(state: EatingState) {}

    /** Kept with the meal until it is read. */
    fun addPhotos(photos: List<Uri>) {}
    fun menu(photo: Uri) {}

    /** What was written, with its photos. */
    fun read() {}

    /** Whatever could not be read, again. */
    fun retry() {}

    /** [planned] are the lines of the plan that go. */
    fun save(planned: List<PlanItem>) {}

    /** What saving took off the plan, back on it. */
    fun undo() {}
    fun close() {}
}

object NoEating : EatingActions

/** The meal being written down. It survives leaving the screen, not closing the app. */
class EatingDesk(
    private val container: Container,
    private val scope: CoroutineScope,
    private val today: () -> LocalDate?,
    private val snapshot: () -> Snapshot?,
) : EatingActions {
    private val current = MutableStateFlow<EatingState?>(null)
    val state: StateFlow<EatingState?> = current
    private var reading: Job? = null
    private var menu: ByteArray? = null

    override fun start(day: LocalDate, meal: Meal) = open(EatingState(day, meal))

    override fun look(day: LocalDate, meal: Meal) = open(EatingState(day, meal, ahead = true))

    private fun open(new: EatingState) {
        val same = current.value?.takeIf { it.begun && it.day == new.day && it.ahead == new.ahead }
        if (same == null) close()
        current.value = same ?: new
    }

    override fun correct(day: LocalDate, entry: Entry) {
        close()
        current.value = EatingState(day, entry.meal, EatingStep.PLATE, listOfNotNull(entry.asLine()), correcting = entry)
    }

    override fun change(state: EatingState) {
        if (state.step != EatingStep.READING) reading?.cancel()
        current.value = state
    }

    /** Android may have closed the app behind the camera: then the photo is for today. */
    private fun now(): EatingState? = current.value ?: today()?.let { EatingState(it, Meal.LUNCH) }

    override fun addPhotos(photos: List<Uri>) {
        current.value = now() ?: return
        scope.launch {
            for (photo in photos) {
                val shot = try {
                    Shot(container.labelPhotos.jpeg(photo, MEAL_EDGE))
                } catch (_: IOException) { // not a picture Android can open
                    fail(LabelFailure.UNREADABLE)
                    continue
                }
                current.update { it?.copy(photos = (it.photos + shot).take(MOST_PHOTOS), problem = null) }
            }
        }
    }

    override fun menu(photo: Uri) {
        current.value = now()?.copy(step = EatingStep.READING, problem = null) ?: return
        reading = scope.launch {
            try {
                menu = container.labelPhotos.jpeg(photo)
                readMenu()
            } catch (_: IOException) {
                fail(LabelFailure.UNREADABLE)
            }
        }
    }

    override fun retry() {
        if (menu == null) return read()
        current.update { it?.copy(step = EatingStep.READING, problem = null) }
        reading = scope.launch { readMenu() }
    }

    override fun read() {
        val now = current.value ?: return
        val foods = Foods(snapshot() ?: return)
        menu = null
        current.value = now.copy(step = EatingStep.READING, problem = null)
        reading = scope.launch {
            val meal = ReadMeal(
                now.text.trim(),
                now.photos.map { Base64.getEncoder().encodeToString(it.jpeg) },
                foods.before.map { it.name },
                if (Locale.getDefault().language == "es") "es" else "en",
            )
            answer({ container.api.readMeal(meal) }) { it.with(this, foods) }
        }
    }

    private suspend fun readMenu() {
        val jpeg = menu ?: return
        answer({ container.api.readMenu(jpeg) }) {
            menu = null
            it.copy(step = EatingStep.MENU, menu = this)
        }
    }

    private fun fail(why: LabelFailure) = current.update { it?.copy(step = EatingStep.START, problem = why) }

    private suspend fun <R> answer(ask: suspend () -> PhotoResult<R>, use: R.(EatingState) -> EatingState) = try {
        when (val result = ask()) {
            is PhotoResult.Refused -> fail(LabelFailure.of(result.code))
            is PhotoResult.Read -> current.update { now -> now?.let { result.reading.use(it) } }
        }
    } catch (_: SignedOutException) {
        fail(LabelFailure.SIGNED_OUT)
    } catch (_: IOException) {
        fail(LabelFailure.OFFLINE)
    }

    override fun save(planned: List<PlanItem>) {
        val done = current.value?.takeIf { it.lines.isNotEmpty() && !it.ahead } ?: return
        val now = Instant.now().truncatedTo(ChronoUnit.SECONDS)
        val items = done.items()
        val old = done.correcting
        val extra = if (old == null) items else items.drop(1)
        reading?.cancel()
        current.value = done.copy(step = EatingStep.DONE, removed = planned)
        scope.launch {
            if (old != null) container.repository.add(CorrectEntry(key(), now, done.day, old.id, items.first()))
            if (extra.isNotEmpty()) container.repository.add(LogIntake(key(), now, done.day, done.meal, extra))
            if (planned.isNotEmpty()) {
                container.repository.add(ChangeMeal(key(), now, done.day, done.meal, planned.map { it.id }))
            }
        }
    }

    override fun undo() {
        val done = current.value?.takeIf { it.removed.isNotEmpty() } ?: return
        val back = done.removed.mapNotNull { AddedLine(it.productId ?: return@mapNotNull null, Amount(it.quantity ?: return@mapNotNull null, it.unit ?: return@mapNotNull null)) }
        current.value = done.copy(removed = emptyList())
        val now = Instant.now().truncatedTo(ChronoUnit.SECONDS)
        scope.launch { container.repository.add(ChangeMeal(key(), now, done.day, done.meal, added = back)) }
    }

    private fun key() = UUID.randomUUID().toString()

    override fun close() {
        reading?.cancel()
        menu = null
        current.value = null
    }

    private companion object {
        /** Enough to tell a dish; the small print of a menu goes whole. */
        const val MEAL_EDGE = 1400
    }
}

const val MOST_PHOTOS = 6
