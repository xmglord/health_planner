package com.xmglord.healthplanner.ui

import android.net.Uri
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
import com.xmglord.healthplanner.api.PlateReading
import com.xmglord.healthplanner.auth.SignedOutException
import java.io.IOException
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
) {
    /** At the grams of a small one or under them, it is made as a small one. */
    val asSmall: Boolean get() = smallPer100 != null && amount <= sizes.first()

    fun total(share: Double): Double = amount * count * share

    fun nutrients(share: Double): CoreNutrients = (smallPer100?.takeIf { asSmall } ?: per100).times(total(share) / WHOLE)
}

fun CoreNutrients.times(by: Double) = CoreNutrients(kcal?.times(by), proteinG?.times(by), fatG?.times(by), carbsG?.times(by))

fun Dish.line(count: Int = 1, size: DishSize = DishSize.NORMAL, fromPhoto: Boolean = false) =
    PlateLine(name, unit, per100, sizes, count, sizes[size.ordinal], fromPhoto, smallPer100)

/** What was written down before, with the figures it had. Null when it had no energy or no amount. */
fun Entry.asLine(): PlateLine? {
    if (productId != null || unit !in setOf("g", "ml") || quantity <= 0 || nutrients["kcal"] == null) return null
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

enum class EatingStep { START, READING, PLATE, MENU, SEARCH }

data class EatingState(
    val day: LocalDate,
    val meal: Meal,
    val step: EatingStep = EatingStep.START,
    val lines: List<PlateLine> = emptyList(),
    /** Seen in the photo, and not in the table. */
    val unknown: List<String> = emptyList(),
    /** How much of it the user ate. */
    val share: Double = 1.0,
    val menu: MenuReading? = null,
    /** Whether it was eaten in place of what was planned for the meal; null until the user says. */
    val replaces: Boolean? = null,
    val problem: LabelFailure? = null,
)

/** What the photo showed, beside what was already there. */
fun EatingState.withPlate(seen: PlateReading, dishes: List<Dish>): EatingState {
    val known = dishes.associateBy { it.key }
    val found = seen.dishes.mapNotNull { known[it.dish]?.line(it.count, it.size, fromPhoto = true) }
    return copy(step = EatingStep.PLATE, lines = lines + found, unknown = seen.unknown)
}

/** Each dish is its own entry, always an estimate (R2.12). */
fun EatingState.items(): List<EstimatedItem> = lines.map { line ->
    EstimatedItem(
        line.name,
        Amount(line.total(share), line.unit),
        line.nutrients(share),
        if (line.fromPhoto) ESTIMATED_PHOTO else ESTIMATED_DESCRIPTION,
        GUESS_CONFIDENCE,
    )
}

interface EatingActions {
    /** What was half done for the day is still there. */
    fun start(day: LocalDate, meal: Meal) {}
    fun change(state: EatingState) {}
    fun photo(photo: Uri, menu: Boolean) {}

    /** The last photo again. */
    fun retry() {}

    /** [planned] are the lines of the plan that go. */
    fun save(planned: List<Int>) {}
    fun close() {}
}

object NoEating : EatingActions

/** The meal being written down. It survives leaving the screen, not closing the app. */
class EatingDesk(
    private val container: Container,
    private val scope: CoroutineScope,
    private val today: () -> LocalDate?,
    private val dishes: () -> List<Dish>,
) : EatingActions {
    private val current = MutableStateFlow<EatingState?>(null)
    val state: StateFlow<EatingState?> = current
    private var reading: Job? = null
    private var last: Pair<ByteArray, Boolean>? = null

    override fun start(day: LocalDate, meal: Meal) = current.update { now ->
        now?.takeIf { it.day == day && (it.lines.isNotEmpty() || it.menu != null) } ?: EatingState(day, meal)
    }

    override fun change(state: EatingState) {
        if (state.step != EatingStep.READING) reading?.cancel()
        current.value = state
    }

    override fun photo(photo: Uri, menu: Boolean) {
        // Android may have closed the app behind the camera: then the photo is for today.
        val at = current.value ?: EatingState(today() ?: return, Meal.LUNCH)
        current.value = at.copy(step = EatingStep.READING, problem = null)
        reading = scope.launch {
            try {
                last = container.labelPhotos.jpeg(photo) to menu
                read()
            } catch (_: IOException) { // not a picture Android can open
                fail(LabelFailure.UNREADABLE)
            }
        }
    }

    override fun retry() {
        if (last == null) return
        current.update { it?.copy(step = EatingStep.READING, problem = null) }
        reading = scope.launch { read() }
    }

    private fun fail(why: LabelFailure) = current.update { it?.copy(step = EatingStep.START, problem = why) }

    private suspend fun read() {
        val (jpeg, menu) = last ?: return
        try {
            val result = if (menu) container.api.readMenu(jpeg) else container.api.readPlate(jpeg)
            when (result) {
                is PhotoResult.Refused -> fail(LabelFailure.of(result.code))
                is PhotoResult.Read -> current.update {
                    when (val seen = result.reading) {
                        is PlateReading -> it?.withPlate(seen, dishes())
                        is MenuReading -> it?.copy(step = EatingStep.MENU, menu = seen)
                        else -> it
                    }
                }
            }
        } catch (_: SignedOutException) {
            fail(LabelFailure.UNAVAILABLE)
        } catch (_: IOException) {
            fail(LabelFailure.OFFLINE)
        }
    }

    override fun save(planned: List<Int>) {
        val done = current.value?.takeIf { it.lines.isNotEmpty() } ?: return
        val now = Instant.now().truncatedTo(ChronoUnit.SECONDS)
        val items = done.items()
        close()
        scope.launch {
            container.repository.add(LogIntake(UUID.randomUUID().toString(), now, done.day, done.meal, items))
            if (planned.isNotEmpty()) {
                container.repository.add(ChangeMeal(UUID.randomUUID().toString(), now, done.day, done.meal, planned, emptyList(), emptyList()))
            }
        }
    }

    override fun close() {
        reading?.cancel()
        last = null
        current.value = null
    }
}
