package com.xmglord.healthplanner.ui

import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.AskIdea
import com.xmglord.healthplanner.api.ChangeRule
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MealOptions
import com.xmglord.healthplanner.api.ReadRule
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.RuleReading
import com.xmglord.healthplanner.api.SaveRule
import com.xmglord.healthplanner.api.WeekCall
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.api.WeekResult
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.auth.SignedOutException
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val LEAST_KCAL = 100.0

/** The meal being changed: which, and what it has room for with the rest of its day. */
data class Slot(val day: LocalDate, val meal: Meal, val kcal: Double, val others: List<Int>)

enum class DietWait { OPTIONS, ASKED, BUILT, RULE }

/** What the server found for a meal, and what it understood of a rule. Only while it is on screen. */
data class DietState(
    val slot: Slot? = null,
    /** What was eaten before and fits; null until it answers. */
    val past: List<WeekMeal>? = null,
    val asked: List<WeekMeal> = emptyList(),
    val notFound: List<String> = emptyList(),
    /** The foods the user put together, with their amounts. */
    val built: WeekMeal? = null,
    val reading: RuleReading? = null,
    val waiting: DietWait? = null,
    val problem: WeekProblem? = null,
)

interface DietActions {
    /** What was eaten before, for a meal of a plan already saved. */
    fun options(slot: Slot) {}

    /** Asks a model for foods, in the user's words; the amounts come from the server's rules. */
    fun ask(slot: Slot, text: String) {}
    fun build(slot: Slot, products: List<Int>) {}
    fun leaveMeal() {}

    /** Asks a model what rule the user means. */
    fun readRule(text: String) {}

    /** What was read is kept, or was not it. */
    fun answered(rule: RuleFields, keep: Boolean) {}
    fun saveRule(rule: RuleFields) {}
    fun switchRule(id: Int, on: Boolean) {}
    fun removeRule(id: Int) {}
}

object NoDiet : DietActions

class DietDesk(private val container: Container, private val scope: CoroutineScope) : DietActions {
    private val current = MutableStateFlow(DietState())
    val state: StateFlow<DietState> = current

    private fun <R> ask(call: WeekCall<R>, wait: DietWait, sync: Boolean = false, then: DietState.(R) -> DietState) {
        val slot = current.value.slot
        current.update { it.copy(waiting = wait, problem = null) }
        scope.launch {
            var found: R? = null
            val problem = try {
                // The server is the one that computes: what was just changed has to be there.
                if (sync) container.repository.sync()
                when (val r = container.api.week(call)) {
                    is WeekResult.Done -> {
                        found = r.value
                        null
                    }
                    is WeekResult.Refused -> WeekProblem.of(r.error.code)
                }
            } catch (_: SignedOutException) {
                WeekProblem.OFFLINE
            } catch (_: IOException) {
                WeekProblem.OFFLINE
            }
            current.update { now ->
                if (now.slot != slot) return@update now // another meal is open
                val answered = found?.let { now.then(it) } ?: now
                answered.copy(waiting = now.waiting.takeIf { it != wait }, problem = problem)
            }
        }
    }

    /** Another meal starts empty. */
    private fun at(slot: Slot) = current.update { if (it.slot == slot) it else DietState(slot, reading = it.reading) }

    override fun options(slot: Slot) {
        at(slot)
        if (current.value.past != null) return
        ask(MealOptions(slot.day, slot.meal, slot.kcal.coerceAtLeast(LEAST_KCAL), slot.others), DietWait.OPTIONS, sync = true) { copy(past = it.options) }
    }

    override fun ask(slot: Slot, text: String) {
        at(slot)
        ask(AskIdea(slot.meal, slot.kcal.coerceAtLeast(LEAST_KCAL), slot.others, text), DietWait.ASKED) {
            copy(asked = it.options, notFound = it.notFound)
        }
    }

    override fun build(slot: Slot, products: List<Int>) {
        at(slot)
        ask(MealOptions(slot.day, slot.meal, slot.kcal.coerceAtLeast(LEAST_KCAL), productIds = products), DietWait.BUILT) {
            copy(built = it.options.firstOrNull())
        }
    }

    override fun leaveMeal() = current.update { DietState(reading = it.reading) }

    override fun readRule(text: String) = ask(ReadRule(text), DietWait.RULE) { copy(reading = it) }

    override fun answered(rule: RuleFields, keep: Boolean) {
        if (keep) saveRule(rule)
        current.update { s -> s.copy(reading = s.reading?.copy(rules = s.reading.rules - rule)) }
    }

    override fun saveRule(rule: RuleFields) = add { key, at -> SaveRule(key, at, rule) }

    override fun switchRule(id: Int, on: Boolean) = add { key, at -> ChangeRule(key, at, id, enabled = on) }

    override fun removeRule(id: Int) = add { key, at -> ChangeRule(key, at, id, remove = true) }

    private fun add(write: (String, Instant) -> Write) {
        scope.launch {
            container.repository.add(write(UUID.randomUUID().toString(), Instant.now().truncatedTo(ChronoUnit.SECONDS)))
        }
    }
}
