package com.xmglord.healthplanner.ui

import androidx.annotation.StringRes
import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.AskIdea
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MealSlot
import com.xmglord.healthplanner.api.NoteRule
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.ProposeWeek
import com.xmglord.healthplanner.api.ProposedDay
import com.xmglord.healthplanner.api.ProposedWeek
import com.xmglord.healthplanner.api.ReadNote
import com.xmglord.healthplanner.api.RuleKind
import com.xmglord.healthplanner.api.SaveWeek
import com.xmglord.healthplanner.api.SavedDay
import com.xmglord.healthplanner.api.SavedMeal
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.Wanted
import com.xmglord.healthplanner.api.WeekCall
import com.xmglord.healthplanner.api.WeekDay
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.api.WeekResult
import com.xmglord.healthplanner.auth.SignedOutException
import com.xmglord.healthplanner.data.usuallyOut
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

const val WEEK_DAYS = 7L
private const val LEAST_KCAL = 100.0

enum class WeekStep { DAYS, WEEK, HAVE }

enum class WeekWait { WEEK, NOTE, IDEA }

enum class WeekProblem(@param:StringRes val text: Int) {
    OFFLINE(R.string.week_offline),
    NO_TARGET(R.string.week_no_target),
    BUDGET(R.string.week_budget),
    MODEL(R.string.week_model),
    REFUSED(R.string.week_refused),
    ;

    companion object {
        fun of(code: String) = when (code) {
            "not_found" -> NO_TARGET
            "budget_reached" -> BUDGET
            "reader_unavailable" -> MODEL
            else -> REFUSED
        }
    }
}

/** What the user says of a day before it is planned. */
data class DayChoice(val day: LocalDate, val type: DayTypeName, val out: Set<Meal> = emptySet(), val included: Boolean = true)

/** The week being planned. It lives until it is accepted or left. */
data class WeekState(
    val days: List<DayChoice>,
    val step: WeekStep = WeekStep.DAYS,
    val rules: List<NoteRule> = emptyList(),
    val notUnderstood: List<String> = emptyList(),
    val readNote: String = "",
    val week: ProposedWeek? = null,
    /** What a model proposed for a meal, until the week is accepted. */
    val ideas: Map<Pair<LocalDate, Meal>, List<WeekMeal>> = emptyMap(),
    val waiting: WeekWait? = null,
    val problem: WeekProblem? = null,
) {
    /** The days as the note left them: a rule taken off no longer counts. */
    fun asked(): List<WeekDay> = days.filter { it.included }.map { d ->
        val about = rules.filter { d.day in it.days }
        WeekDay(
            d.day,
            about.lastOrNull { it.kind == RuleKind.DAY_TYPE }?.dayType ?: d.type,
            (d.out + about.filter { it.kind == RuleKind.EAT_OUT }.flatMap { it.meals }).sorted(),
        )
    }

    fun request(only: LocalDate? = null) = ProposeWeek(
        asked().filter { only == null || it.day == only },
        wants = rules.filter { it.kind == RuleKind.WANT && only == null }.map { Wanted(it.productIds, it.times, it.days) },
        avoid = rules.filter { it.kind == RuleKind.AVOID }.flatMap { it.productIds }.distinct(),
    )
}

/** Neither what the day already has nor what the user asked to avoid is an idea. */
fun WeekState.ideaCall(day: LocalDate, meal: Meal): AskIdea? {
    val d = week?.days?.find { it.day == day } ?: return null
    val had = d.meals.filter { it.meal != meal }.flatMap { it.chosen?.lines.orEmpty() }.map { it.productId }
    return AskIdea(meal, d.room(meal).coerceAtLeast(LEAST_KCAL), (had + request().avoid).distinct())
}

fun ProposedDay.kcal(): Double = freeKcal + meals.sumOf { it.chosen?.kcal ?: 0.0 }

fun ProposedDay.proteinG(): Double = meals.sumOf { it.chosen?.proteinG ?: 0.0 }

/** What one meal has room for with the rest of the day as it is. */
fun ProposedDay.room(meal: Meal): Double =
    (target.kcal ?: 0.0) - freeKcal - meals.filter { it.meal != meal }.sumOf { it.chosen?.kcal ?: 0.0 }

/** Days already planned are left alone unless the user asks. */
fun Snapshot.weekChoices(today: LocalDate): List<DayChoice> = (1..WEEK_DAYS).mapNotNull { n ->
    val day = days.find { it.day == today.plusDays(n) } ?: return@mapNotNull null
    val before = days.find { it.day == day.day.minusDays(WEEK_DAYS) }?.dayType?.effective
    DayChoice(
        day.day,
        day.dayType.effective ?: before ?: DayTypeName.REST,
        out = usuallyOut(day.day),
        included = day.plan.none { it.status == PlanStatus.PENDING },
    )
}

fun ProposedWeek.saved(): List<SavedDay> = days.map { d ->
    SavedDay(
        d.day,
        d.type,
        d.meals.map { m ->
            SavedMeal(m.meal, m.out, m.chosen?.lines.orEmpty().map { AddedLine(it.productId, Amount(it.quantity, it.unit)) })
        },
    )
}

fun ProposedWeek.asWrite(outText: String, key: String = UUID.randomUUID().toString(), at: Instant = Instant.now()) =
    SaveWeek(key, at.truncatedTo(ChronoUnit.SECONDS), saved(), outText)

interface WeekActions {
    /** With [only], those days are planned again and the rest are left alone. */
    fun begin(snapshot: Snapshot, today: LocalDate, only: Set<LocalDate> = emptySet()) {}
    fun leave() {}
    fun goTo(step: WeekStep) {}
    fun choose(choice: DayChoice) {}

    /** Asks a model. */
    fun readNote(text: String) {}
    fun dropRule(rule: NoteRule) {}
    fun propose() {}
    fun swap(day: LocalDate, meal: Meal, to: WeekMeal, fromAi: Boolean) {}
    fun eatOut(day: LocalDate, meal: Meal) {}

    /** After all: that day is computed again. */
    fun eatIn(day: LocalDate, meal: Meal) {}

    /** Asks a model. */
    fun idea(day: LocalDate, meal: Meal) {}
    fun accept(outText: String) {}
}

object NoWeek : WeekActions

class WeekDesk(private val container: Container, private val scope: CoroutineScope) : WeekActions {
    private val current = MutableStateFlow<WeekState?>(null)
    val state: StateFlow<WeekState?> = current

    private fun change(by: (WeekState) -> WeekState) = current.update { it?.let(by) }

    private fun <R> ask(call: WeekCall<R>, wait: WeekWait, then: (R) -> Unit) {
        if (current.value?.waiting != null) return
        change { it.copy(waiting = wait, problem = null) }
        scope.launch {
            val problem = try {
                when (val r = container.api.week(call)) {
                    is WeekResult.Done -> {
                        then(r.value)
                        null
                    }
                    is WeekResult.Refused -> WeekProblem.of(r.error.code)
                }
            } catch (_: SignedOutException) {
                WeekProblem.OFFLINE
            } catch (_: IOException) {
                WeekProblem.OFFLINE
            }
            change { it.copy(waiting = null, problem = problem) }
        }
    }

    override fun begin(snapshot: Snapshot, today: LocalDate, only: Set<LocalDate>) {
        val choices = snapshot.weekChoices(today)
        current.value = WeekState(if (only.isEmpty()) choices else choices.map { it.copy(included = it.day in only) })
    }

    override fun leave() {
        current.value = null
    }

    override fun goTo(step: WeekStep) = change { it.copy(step = step, problem = null) }

    override fun choose(choice: DayChoice) = change { s -> s.copy(days = s.days.map { if (it.day == choice.day) choice else it }) }

    override fun readNote(text: String) {
        val s = current.value ?: return
        ask(ReadNote(text, s.asked()), WeekWait.NOTE) { answer ->
            change { it.copy(rules = answer.rules, notUnderstood = answer.notUnderstood, readNote = text) }
        }
    }

    override fun dropRule(rule: NoteRule) = change { it.copy(rules = it.rules - rule) }

    override fun propose() {
        val s = current.value ?: return
        ask(s.request(), WeekWait.WEEK) { week ->
            change { it.copy(week = week, step = WeekStep.WEEK, ideas = emptyMap()) }
        }
    }

    private fun slot(day: LocalDate, meal: Meal, by: (ProposedDay, MealSlot) -> Pair<ProposedDay, MealSlot>) = change { s ->
        val week = s.week ?: return@change s
        s.copy(
            week = week.copy(
                days = week.days.map { d ->
                    val old = d.meals.find { it.meal == meal }
                    if (d.day != day || old == null) return@map d
                    val (changed, new) = by(d, old)
                    changed.copy(meals = changed.meals.map { if (it.meal == meal) new else it })
                },
            ),
        )
    }

    override fun swap(day: LocalDate, meal: Meal, to: WeekMeal, fromAi: Boolean) = slot(day, meal) { d, m ->
        // What was there stays among the options, to go back to it.
        val others = (listOfNotNull(m.chosen?.takeIf { !m.fromAi }) + m.options).filter { it != to }
        d to m.copy(chosen = to, options = others, fromAi = fromAi)
    }

    override fun eatOut(day: LocalDate, meal: Meal) = slot(day, meal) { d, m ->
        d.copy(freeKcal = d.freeKcal + (m.chosen?.kcal ?: 0.0)) to MealSlot(meal, out = true)
    }

    override fun eatIn(day: LocalDate, meal: Meal) {
        val s = current.value ?: return
        val now = s.week?.days?.find { it.day == day } ?: return
        val out = now.meals.filter { it.out && it.meal != meal }.map { it.meal }
        val call = s.request(day).let { r -> r.copy(days = r.days.map { it.copy(out = out) }) }
        ask(call, WeekWait.WEEK) { answer ->
            change { old -> old.copy(week = old.week?.copy(days = old.week.days.map { d -> answer.days.find { it.day == d.day } ?: d })) }
        }
    }

    override fun idea(day: LocalDate, meal: Meal) {
        val call = current.value?.ideaCall(day, meal) ?: return
        ask(call, WeekWait.IDEA) { answer ->
            change { it.copy(ideas = it.ideas + ((day to meal) to answer.options)) }
        }
    }

    override fun accept(outText: String) {
        val write = current.value?.week?.asWrite(outText) ?: return
        leave()
        scope.launch { container.repository.add(write) }
    }
}
