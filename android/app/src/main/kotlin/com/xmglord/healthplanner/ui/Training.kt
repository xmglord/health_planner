package com.xmglord.healthplanner.ui

import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.Change
import com.xmglord.healthplanner.api.ConfirmSession
import com.xmglord.healthplanner.api.ExerciseOption
import com.xmglord.healthplanner.api.Line
import com.xmglord.healthplanner.api.Load
import com.xmglord.healthplanner.api.Proposal
import com.xmglord.healthplanner.api.Propose
import com.xmglord.healthplanner.api.ReadSession
import com.xmglord.healthplanner.api.SaveSession
import com.xmglord.healthplanner.api.SessionDone
import com.xmglord.healthplanner.api.SetAnswer
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.TrainingCall
import com.xmglord.healthplanner.api.TrainingDay
import com.xmglord.healthplanner.api.TrainingResult
import com.xmglord.healthplanner.api.WatchReading
import com.xmglord.healthplanner.api.WatchSet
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

/** One stop of a session: a set, or a whole round of a drop set. */
data class Stop(val lines: List<Line>, val number: Int) {
    val line: Line get() = lines.last() // a drop set is asked about once, after its last segment
    val asks get() = line.setType != SetType.SKILL
    val last get() = number == line.targets.size
}

/** The exercises as they are shown: the segments of a drop set are one. */
fun List<Line>.cards(): List<List<Line>> = groupBy { it.position }.toSortedMap().values.toList()

fun List<Line>.stops(): List<Stop> =
    cards().flatMap { lines -> lines.last().targets.indices.map { Stop(lines, it + 1) } }

fun Load.parts(): String = entries.joinToString("; ") { (what, parts) -> "$what: ${parts.joinToString(" + ")}" }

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

enum class TrainingProblem { OFFLINE, GARMIN, NOT_ON_WATCH, NOTHING_YET, CHANGED, REFUSED, NOT_STORED }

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
) {
    /** The two arrive apart: the answer counts until a snapshot read after it does. */
    fun against(fetchedAt: Instant?): TrainingState =
        if (fetchedAt != null && freshSince != null && fetchedAt >= freshSince) copy(fresh = null) else this
}

interface TrainingActions {
    fun propose(day: LocalDate, type: String?) {}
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

    override fun propose(day: LocalDate, type: String?) = ask(Propose(day, type)) { p ->
        current.update { it.copy(proposal = p, changes = emptyList()) }
    }

    override fun change(changes: List<Change>) {
        val about = changes.map { it.exercise }
        // The last word about an exercise is the one that counts.
        apply(current.value.changes.filterNot { it.exercise in about } + changes)
    }

    override fun closeProposal() = current.update { it.copy(proposal = null, changes = emptyList(), problem = null) }

    override fun closeProblem() = current.update { it.copy(problem = null) }

    override fun undoChanges() = apply(emptyList())

    private fun apply(changes: List<Change>) {
        val p = current.value.proposal ?: return
        ask(Propose(p.day, p.sessionType, changes)) { new ->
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
        refresh()
    }

    override fun closeReading() = current.update { it.copy(reading = null, answers = emptyMap()) }

    override fun closeFinished() = current.update { it.copy(finished = null) }
}
