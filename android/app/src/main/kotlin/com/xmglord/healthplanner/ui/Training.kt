package com.xmglord.healthplanner.ui

import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.Adapt
import com.xmglord.healthplanner.api.Adapted
import com.xmglord.healthplanner.api.Change
import com.xmglord.healthplanner.api.ConfirmRun
import com.xmglord.healthplanner.api.ConfirmSession
import com.xmglord.healthplanner.api.DaySessions
import com.xmglord.healthplanner.api.ExerciseOption
import com.xmglord.healthplanner.api.Line
import com.xmglord.healthplanner.api.Load
import com.xmglord.healthplanner.api.Outline
import com.xmglord.healthplanner.api.OutlinedExercise
import com.xmglord.healthplanner.api.PastWeek
import com.xmglord.healthplanner.api.Proposal
import com.xmglord.healthplanner.api.Propose
import com.xmglord.healthplanner.api.ReadPast
import com.xmglord.healthplanner.api.ReadRun
import com.xmglord.healthplanner.api.ReadSession
import com.xmglord.healthplanner.api.RunDay
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunReading
import com.xmglord.healthplanner.api.SaveRun
import com.xmglord.healthplanner.api.SaveSession
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.SaveUsual
import com.xmglord.healthplanner.api.SessionDone
import com.xmglord.healthplanner.api.SetAnswer
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.Swap
import com.xmglord.healthplanner.api.TrainingCall
import com.xmglord.healthplanner.api.TrainingDay
import com.xmglord.healthplanner.api.TrainingResult
import com.xmglord.healthplanner.api.WatchReading
import com.xmglord.healthplanner.api.WatchSet
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.auth.SignedOutException
import com.xmglord.healthplanner.data.Notes
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlin.math.abs
import kotlin.math.floor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** The [Line.measure] of a hold. */
const val SECONDS = "seconds"

/** One stop of a session: a set, or a whole round of a drop set. */
data class Stop(val lines: List<Line>, val number: Int) {
    val line: Line get() = lines.last() // a drop set is asked about once, after its last segment
    /** Repetitions in reserve say nothing of a hold, which ends when its time does. */
    val asks get() = line.setType != SetType.SKILL && line.measure != SECONDS
    val last get() = number == line.targets.size
}

/** The exercises as they are shown: the segments of a drop set are one. */
fun List<Line>.cards(): List<List<Line>> = groupBy { it.position }.toSortedMap().values.toList()

fun List<Line>.stops(): List<Stop> =
    cards().flatMap { lines -> lines.last().targets.indices.map { Stop(lines, it + 1) } }

/** Every part of what is worn in several, as a vest and its bags: what takes one at a time has none. */
fun List<ExerciseOption>.wholes(): Load =
    flatMap { e -> e.loads.flatMap { it.load.entries } }
        .groupBy({ it.key }, { it.value })
        .mapValues { (_, used) -> used.maxBy { it.size } }
        .filterValues { it.size > 1 }

/** One line for each implement, so that what to put on is read at a glance. */
fun Load.lines(wholes: Load, whole: String): List<String> = map { (what, parts) ->
    val all = wholes[what]?.let { it.size == parts.size && it.containsAll(parts) } == true
    "$what: ${if (all) whole else parts.joinToString(" + ")}"
}

/** What an exercise could carry when the watch shows [kg]: it rounds to half a kilogram. */
fun ExerciseOption.shownAs(kg: Double): List<Load> =
    loads.filter { abs(floor(it.loadKg / 0.5 + 0.5) * 0.5 - kg) < 0.01 }.map { it.load }

/** The loads a set may have had once the user says what it was. One is no question. */
fun WatchSet.loadsFor(name: String, exercises: List<ExerciseOption>, session: List<Line>): List<Load> {
    if (name == exercise && loadOptions.isNotEmpty()) return loadOptions
    val option = exercises.find { it.name == name } ?: return listOf(emptyMap())
    val planned = session.find { it.exercise == name }?.load.orEmpty()
    return when {
        watchKg > 0 -> option.shownAs(watchKg)
        planned.isNotEmpty() -> listOf(planned, emptyMap()) // the watch may not have been told
        else -> option.loads.map { it.load }.filter { it.isEmpty() }
    }.ifEmpty { option.loads.map { it.load } }
}

/** What is still to be asked of a set, with what was answered so far. */
fun WatchSet.open(answer: SetAnswer?, exercises: List<ExerciseOption>, session: List<Line>): List<String> {
    if (answer?.discard == true) return emptyList()
    val said = answer?.exercise
    val option = said?.let { name -> exercises.find { it.name == name } }
    val other = said != null && said != exercise
    return buildList {
        if (("which_exercise" in questions || "other_name" in questions) && said == null) add("which_exercise")
        if (other && option?.perSide == true && side == null && answer.side == null) add("which_side")
        val loadAsked = if (other) loadsFor(said, exercises, session).size != 1 else "which_load" in questions
        if (loadAsked && answer?.load == null) add("which_load")
        if ("how_many" in questions && answer?.value == null) add("how_many")
    }
}

/** What to be careful with: it marks exercises, and the user decides. */
data class Care(val sore: Set<String> = emptySet(), val missing: Set<String> = emptySet(), val missingOn: LocalDate? = null) {
    fun missingOn(day: LocalDate): Set<String> = if (missingOn == null || missingOn == day) missing else emptySet()

    /** The exercises of a session it touches that day. */
    fun touches(outline: Outline?, day: LocalDate): List<OutlinedExercise> = outline?.exercises.orEmpty().filter { e ->
        e.regions.any { it.region() in sore } || e.equipment.any { it in missingOn(day) }
    }
}

/** Left and right are one thing to ask about. */
fun String.region(): String = removeSuffix("_left").removeSuffix("_right")

enum class TrainingProblem { OFFLINE, GARMIN, NOT_ON_WATCH, NOTHING_YET, CHANGED, REFUSED, NOT_STORED, MODEL, BUDGET }

/** What the model proposed for a session, without what was already answered. */
data class AdaptedSession(val day: LocalDate, val sessionType: String, val said: Adapted, val settled: Boolean = false)

data class TrainingState(
    val busy: Boolean = false,
    val problem: TrainingProblem? = null,
    val proposal: Proposal? = null,
    val changes: List<Change> = emptyList(),
    /** A day as the server just answered it, until the next snapshot has it. */
    val fresh: TrainingDay? = null,
    val freshSince: Instant? = null,
    val reading: WatchReading? = null,
    val answers: Map<Int, SetAnswer> = emptyMap(),
    val finished: SessionDone? = null,
    val notes: Notes? = null,
    val care: Care = Care(),
    /** What the proposal was asked with, to ask again with other changes. */
    val asked: Propose? = null,
    /** The runs of a day as the server just answered them, until the next snapshot has them. */
    val freshRun: RunDay? = null,
    val runAsks: List<RunReading> = emptyList(),
    /** Weeks that passed, by their Monday, for as long as the app is open. */
    val past: Map<LocalDate, PastWeek> = emptyMap(),
    val looking: LocalDate? = null,
    val pastFailed: Boolean = false,
    val adapted: AdaptedSession? = null,
) {
    /** The two arrive apart: the answer counts until a snapshot read after it does. */
    fun against(fetchedAt: Instant?): TrainingState =
        if (fetchedAt != null && freshSince != null && fetchedAt >= freshSince) copy(fresh = null, freshRun = null) else this
}

interface TrainingActions {
    fun propose(day: LocalDate, type: String?, light: Boolean = false) {}
    fun careFor(care: Care) {}

    /** Ask a model which exercises to change for what hurts or is missing. */
    fun adapt(day: LocalDate, type: String, light: Boolean, note: String, language: String) {}
    fun takeSwap(swap: Swap) {}
    fun leaveSwap(swap: Swap) {}

    /** The sessions of each weekday, Monday first. */
    fun saveUsual(days: List<List<String>>, then: () -> Unit) {}

    /** Each day with its sessions, saved at once. */
    fun plan(days: Map<LocalDate, List<WeekSession>>) {}
    fun sendRun(day: LocalDate, kind: RunKind, name: String) {}
    fun readRun(day: LocalDate) {}

    /** What the watch recorded in the week of a Monday. */
    fun look(monday: LocalDate) {}

    /** Null: none of the three. */
    fun sayRun(day: LocalDate, activityId: Long, kind: RunKind?) {}
    fun change(changes: List<Change>) {}
    fun undoChanges() {}
    fun closeProposal() {}
    fun closeProblem() {}

    /** Null: what is stored for the day, which did not reach the watch. */
    fun send(day: LocalDate, proposal: Proposal?) {}
    fun begin(sessionId: Int) {}
    fun goTo(stop: Int, finished: Boolean = false) {}

    /** Null takes back what was said of the set. */
    fun note(stop: Stop, rir: Double?) {}
    fun read(day: LocalDate) {}
    fun answer(answer: SetAnswer) {}
    fun confirm(day: LocalDate) {}
    fun closeReading() {}
    fun closeFinished() {}
}

object NoTraining : TrainingActions

private val BOTH_SIDES = setOf("shoulder", "elbow", "wrist", "hip", "knee", "ankle")

/** The training tab. Computing and Garmin need the connection; following the session does not. */
class TrainingDesk(private val container: Container, private val scope: CoroutineScope) : TrainingActions {
    private val current = MutableStateFlow(TrainingState())
    private val saved = container.trainingNotes
    val state: StateFlow<TrainingState> = current
    val notes: StateFlow<Notes?> = saved.notes

    private fun <R> ask(call: TrainingCall<R>, onRefused: (String) -> TrainingProblem = ::problem, then: suspend (R) -> Unit) {
        if (current.value.busy) return
        current.update { it.copy(busy = true, problem = null) }
        scope.launch {
            try {
                when (val r = container.api.training(call)) {
                    is TrainingResult.Done -> then(r.value)
                    is TrainingResult.Refused -> fail(onRefused(r.error.code))
                }
            } catch (_: SignedOutException) {
                fail(TrainingProblem.OFFLINE)
            } catch (_: IOException) {
                fail(TrainingProblem.OFFLINE)
            } finally {
                current.update { it.copy(busy = false) }
            }
        }
    }

    private fun problem(code: String) = when (code) {
        "garmin_unavailable" -> TrainingProblem.GARMIN
        "plan_changed" -> TrainingProblem.CHANGED
        "reader_unavailable" -> TrainingProblem.MODEL
        "budget_reached" -> TrainingProblem.BUDGET
        else -> TrainingProblem.REFUSED
    }

    private fun fail(why: TrainingProblem) = current.update { it.copy(problem = why) }

    /** The snapshot with what was just stored. */
    private suspend fun refresh() {
        try {
            container.repository.sync()
        } catch (_: SignedOutException) {
            container.requestSync()
        } catch (_: IOException) {
            container.requestSync()
        }
    }

    private fun Care.regions() = sore.flatMap { r -> if (r in BOTH_SIDES) listOf("${r}_left", "${r}_right") else listOf(r) }

    private fun proposing(day: LocalDate, type: String?, light: Boolean): Propose {
        val care = current.value.care
        return Propose(day, type, light = light, unavailable = care.missingOn(day).toList(), sore = care.regions())
    }

    override fun propose(day: LocalDate, type: String?, light: Boolean) {
        val call = proposing(day, type, light)
        ask(call) { p -> current.update { it.copy(proposal = p, changes = emptyList(), asked = call) } }
    }

    override fun adapt(day: LocalDate, type: String, light: Boolean, note: String, language: String) {
        val now = current.value
        val open = now.proposal?.takeIf { it.day == day && it.sessionType == type }
        val changes = now.changes.takeIf { open != null }.orEmpty()
        val call = Adapt(day, type, note, now.care.regions(), now.care.missingOn(day).toList(), changes, if (language == "es") "es" else "en")
        ask(call) { said ->
            current.update { it.copy(adapted = AdaptedSession(day, type, said)) }
            if (open == null && said.swaps.isNotEmpty()) {
                // A session already sent has to be computed again for its exercises to change.
                val again = proposing(day, type, light)
                when (val r = container.api.training(again)) {
                    is TrainingResult.Done -> current.update { it.copy(proposal = r.value, changes = emptyList(), asked = again) }
                    is TrainingResult.Refused -> fail(problem(r.error.code))
                }
            }
        }
    }

    override fun takeSwap(swap: Swap) {
        if (current.value.busy || current.value.proposal == null) return
        change(swap.tracks.map { Change(it, swap.action, swap.replacement, reason = swap.reason) })
        leaveSwap(swap)
    }

    override fun leaveSwap(swap: Swap) = current.update {
        val now = it.adapted ?: return@update it
        it.copy(adapted = now.copy(said = now.said.copy(swaps = now.said.swaps - swap), settled = true))
    }

    override fun saveUsual(days: List<List<String>>, then: () -> Unit) = ask(SaveUsual(days)) {
        refresh()
        then()
    }

    override fun careFor(care: Care) = current.update { it.copy(care = care) }

    override fun plan(days: Map<LocalDate, List<WeekSession>>) = plan(days, null)

    /** [then] is written after it. */
    fun plan(days: Map<LocalDate, List<WeekSession>>, then: ((key: String, at: Instant) -> Write)?) {
        val write = SaveTrainingWeek(
            UUID.randomUUID().toString(),
            Instant.now().truncatedTo(ChronoUnit.SECONDS),
            days.map { (day, sessions) -> DaySessions(day, sessions.map { it.code }) },
        )
        current.update {
            it.copy(
                fresh = it.fresh?.takeIf { d -> d.day !in days },
                freshRun = it.freshRun?.takeIf { d -> d.day !in days },
                proposal = it.proposal?.takeIf { p -> p.day !in days },
                adapted = it.adapted?.takeIf { a -> a.day !in days },
            )
        }
        scope.launch {
            container.repository.add(write)
            then?.let { container.repository.add(it(UUID.randomUUID().toString(), write.occurredAt)) }
        }
    }

    private fun showRun(day: RunDay, asks: List<RunReading> = emptyList()) = current.update {
        it.copy(freshRun = day, runAsks = asks, freshSince = Instant.now().truncatedTo(ChronoUnit.MILLIS))
    }

    /** Apart from the other calls: looking at a week does not hold back a session. */
    override fun look(monday: LocalDate) {
        if (current.value.looking == monday) return
        current.update { it.copy(looking = monday, pastFailed = false) }
        scope.launch {
            val week = try {
                (container.api.training(ReadPast(monday)) as? TrainingResult.Done)?.value
            } catch (_: SignedOutException) {
                null
            } catch (_: IOException) {
                null
            }
            current.update {
                val here = it.looking == monday // another week may have been asked for since
                it.copy(
                    past = if (week == null) it.past else it.past + (monday to week),
                    looking = it.looking.takeUnless { here },
                    pastFailed = if (here) week == null else it.pastFailed,
                )
            }
        }
    }

    override fun sendRun(day: LocalDate, kind: RunKind, name: String) = ask(SaveRun(day, kind, name)) { r ->
        showRun(r.day)
        if (!r.onWatch) fail(TrainingProblem.NOT_ON_WATCH)
        refresh()
    }

    override fun readRun(day: LocalDate) = ask(ReadRun(day)) { r ->
        showRun(r.day, r.asks)
        if (r.day.done.isEmpty() && r.asks.isEmpty()) fail(TrainingProblem.NOTHING_YET)
        refresh()
    }

    override fun sayRun(day: LocalDate, activityId: Long, kind: RunKind?) = ask(ConfirmRun(day, activityId, kind)) { r ->
        showRun(r.day, current.value.runAsks.filter { it.activityId != activityId })
        refresh()
    }

    override fun change(changes: List<Change>) {
        val about = changes.map { it.exercise }
        // The last word about an exercise is the one that counts.
        apply(current.value.changes.filterNot { it.exercise in about } + changes)
    }

    override fun closeProposal() = current.update { it.copy(proposal = null, changes = emptyList(), problem = null, adapted = null) }

    override fun closeProblem() = current.update { it.copy(problem = null) }

    override fun undoChanges() = apply(emptyList())

    private fun apply(changes: List<Change>) {
        val p = current.value.proposal ?: return
        val asked = current.value.asked ?: Propose(p.day, p.sessionType)
        ask(asked.copy(changes = changes)) { new ->
            current.update { it.copy(proposal = new, changes = changes) }
        }
    }

    override fun send(day: LocalDate, proposal: Proposal?) {
        // One key for each proposal: sent twice, it is stored once.
        val key = proposal?.let { "training-save-${it.proposalId}" } ?: UUID.randomUUID().toString()
        ask(SaveSession(key, day, proposal?.proposalId)) { r ->
            current.update {
                it.copy(
                    proposal = null,
                    changes = emptyList(),
                    adapted = null,
                    fresh = r.trainingDay,
                    freshSince = Instant.now().truncatedTo(ChronoUnit.MILLIS),
                    problem = TrainingProblem.NOT_ON_WATCH.takeUnless { r.onWatch },
                )
            }
            refresh()
        }
    }

    override fun begin(sessionId: Int) = write { old -> old?.takeIf { it.sessionId == sessionId } ?: Notes(sessionId) }

    override fun goTo(stop: Int, finished: Boolean) = write { it?.copy(at = stop, finished = finished) }

    override fun note(stop: Stop, rir: Double?) = write { it?.with(stop.line.track, stop.number, rir) }

    private fun write(change: (Notes?) -> Notes?) {
        val next = change(saved.notes.value)
        scope.launch { saved.set(next) }
    }

    override fun read(day: LocalDate) = ask(ReadSession(day, saved.notes.value?.rir.orEmpty())) { r ->
        val stored = r.readings.firstNotNullOfOrNull { it.stored }
        val asked = r.readings.firstOrNull { it.stored == null }
        when {
            stored != null -> finish(stored)
            asked != null -> current.update { it.copy(reading = asked, answers = emptyMap()) }
            else -> {
                fail(TrainingProblem.NOTHING_YET)
                refresh() // it may be stored already, by the chat or by a call whose answer was lost
            }
        }
    }

    override fun answer(answer: SetAnswer) = current.update { it.copy(answers = it.answers + (answer.index to answer)) }

    override fun confirm(day: LocalDate) {
        val reading = current.value.reading ?: return
        val answers = current.value.answers.values.sortedBy { it.index }
        val key = "training-confirm-${reading.activityId}"
        val call = ConfirmSession(key, day, reading.activityId, answers, saved.notes.value?.rir.orEmpty())
        ask(call, onRefused = { TrainingProblem.NOT_STORED }) { finish(it.session) }
    }

    private suspend fun finish(session: SessionDone) {
        current.update { it.copy(finished = session, reading = null, answers = emptyMap()) }
        saved.set(null)
        look(session.day.monday())
        refresh()
    }

    override fun closeReading() = current.update { it.copy(reading = null, answers = emptyMap()) }

    override fun closeFinished() = current.update { it.copy(finished = null) }
}
