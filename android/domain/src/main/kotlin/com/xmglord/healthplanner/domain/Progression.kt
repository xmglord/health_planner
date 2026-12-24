package com.xmglord.healthplanner.domain

import java.time.LocalDate
import java.time.temporal.ChronoUnit
import kotlin.math.abs
import kotlin.math.ceil

/*
 * The next session of a strength exercise (requirements R8.5-R8.13; ADR 0007 as amended).
 * Specification: test_vectors/reference_training.py; suite `training_progression`.
 */

private const val DELOAD_LOAD = 0.90
private const val DELOAD_SETS = 0.5
private const val DELOAD_DAYS = 7
private const val CARRIED_LOAD = 0.5

public enum class Rule(public val key: String) {
    DOUBLE_PROGRESSION("double_progression"),
    LADDER("ladder"),
    NONE("none"),
}

public enum class SessionKind(public val key: String) {
    REGULAR("regular"),
    HOLD("hold"),
    OVERRIDE("override"),
    DELOAD("deload"),
}

public enum class Outcome(public val key: String, internal val sharedBySegments: Boolean = false) {
    FIRST_TIME("first_time"),
    PROGRESS_REPS("progress_reps"),
    PROGRESS_LOAD("progress_load", sharedBySegments = true),
    ADVANCE("advance"),
    HOLD("hold"),
    REVERT("revert", sharedBySegments = true),
    STEP_BACK("step_back"),
    DELOAD("deload", sharedBySegments = true),
    NONE("none"),
}

public enum class Flag(public val key: String) {
    LARGE_STEP("large_step"),
    EXHAUSTED("exhausted"),
    WAITS_FOR_SEGMENTS("waits_for_segments"),
}

/** [step] is one step of progress: a repetition, or five seconds of a hold. */
public enum class Measure(public val key: String, public val step: Int) { REPS("reps", 1), SECONDS("seconds", 5) }

public data class Exercise(
    val key: String,
    val measure: Measure,
    val rMin: Int,
    val rMax: Int,
    val slots: List<Slot> = emptyList(),
    val bodyweight: Boolean = true,
    /** Much harder than the variation before it: it starts without load. */
    val bigJump: Boolean = false,
) {
    public fun kg(load: Load): Double = totalKg(slots, load)
}

/** ADR 0007 decision 8: stored with each prescription. Margins are in steps of progress. */
public data class Params(
    val p: Double = 0.05,
    val sessionsToAdvance: Int = 2,
    val revertMargin: Int = 2,
    val jumpMargin: Int = 2,
    val stallExposures: Int = 3,
    val workingSets: Int = 3,
    /** Sets done beyond the plan can raise it this far. */
    val maxSets: Int = 6,
)

/** [load] is null when it is the session's. Both sides of a round are two sets of that round. */
public data class DoneSet(val round: Int, val value: Double, val load: Load? = null)

/** One past session of an exercise. */
public data class Exposure(
    val day: LocalDate,
    val exercise: Exercise,
    val kind: SessionKind,
    val load: Load,
    val sets: List<DoneSet>,
    val targets: List<Double> = emptyList(),
) {
    internal val kg: Double by lazy { exercise.kg(load) }

    internal val lastRound: Int get() = sets.maxOfOrNull { it.round } ?: 0

    /** The weaker side of each round; null when undone or done lighter than the session's load. */
    internal fun rounds(workingSets: Int): List<Double?> = (1..workingSets).map { n ->
        val sides = sets.filter { it.round == n }
        val lighter = sides.any { it.load != null && exercise.kg(it.load) < kg - EPSILON }
        if (lighter) null else sides.minOfOrNull { it.value }
    }
}

public data class Start(val exercise: Exercise, val load: Load)

/** [ladder] is easiest first, with one entry when there is no ladder; [exposures] in date order. */
public data class History(
    val rule: Rule,
    val ladder: List<Exercise>,
    val params: Params,
    val exposures: List<Exposure>,
    val held: Boolean = false,
    val start: Start? = null,
    /** The trend weight; null makes load steps stricter (R8.3). */
    val bodyKg: Double? = null,
)

public data class Prescription(
    val outcome: Outcome,
    val exercise: Exercise,
    val load: Load,
    val targets: List<Double>,
    val flags: List<Flag> = emptyList(),
) {
    val loadKg: Double get() = exercise.kg(load)
}

public fun nextPrescription(h: History, day: LocalDate): Prescription = Progression(h).next(day)

/** Each segment by its own repetitions; what they share changes only together (R8.13). */
public fun dropSetPrescription(segments: List<History>, day: LocalDate): List<Prescription> {
    val all = segments.map { nextPrescription(it, day) }
    if (all.map { it.outcome }.distinct().size == 1) return all
    return all.zip(segments) { p, h -> if (p.outcome.sharedBySegments) Progression(h).waiting() else p }
}

private class Progression(private val h: History) {
    private val q = h.params

    /** Sets asked of each past session, in order, and of the next one of each variation. */
    private val asked = mutableListOf<Int>()
    private val nextSets = mutableMapOf<String, Int>()

    init {
        // More sets than asked in enough regular sessions in a row add one. A session is judged on
        // what it was asked for, so a weak extra set costs nothing (R8.13a).
        val streaks = mutableMapOf<String, Int>()
        for (x in h.exposures) {
            val key = x.exercise.key
            val n = setsFor(x.exercise)
            asked += n
            if (x.kind != SessionKind.REGULAR) continue
            val valid = x.rounds(x.lastRound).count { it != null }
            val streak = if (valid > n) streaks.getOrDefault(key, 0) + 1 else 0
            val earned = streak == q.sessionsToAdvance
            if (earned) nextSets[key] = maxOf(n, minOf(n + 1, q.maxSets))
            streaks[key] = if (earned) 0 else streak
        }
    }

    private fun setsFor(e: Exercise) = nextSets[e.key] ?: q.workingSets

    private fun judged(x: Exposure) = x.rounds(asked[h.exposures.indexOfFirst { it === x }])

    /** The sessions a prescription can start from: one-offs and deloads are not. */
    private val base = h.exposures.filter { it.kind == SessionKind.REGULAR || it.kind == SessionKind.HOLD }
    private val regular = base.filter { it.kind == SessionKind.REGULAR }

    fun next(day: LocalDate): Prescription {
        checkLoadStep(q.p)
        if (h.exposures.any { x -> h.ladder.none { it.key == x.exercise.key } }) {
            refuse(ErrorCode.INVALID_ARGUMENT, "a session of an exercise outside the ladder")
        }
        val last = base.lastOrNull() ?: return first()
        return when {
            h.rule == Rule.NONE -> same(Outcome.NONE, last)
            h.held -> same(Outcome.HOLD, last)
            inDeloadWeek(last, day) -> deload(last)
            else -> revert(last) ?: stepBack(last) ?: atTop(last) ?: stall(last) ?: addReps(last)
        }
    }

    private fun uniform(outcome: Outcome, e: Exercise, load: Load, value: Int, vararg flags: Flag) =
        Prescription(outcome, e, load, List(setsFor(e)) { value.toDouble() }, flags.toList())

    private fun first(): Prescription {
        val start = h.start ?: Start(h.ladder.first(), emptyMap())
        return uniform(Outcome.FIRST_TIME, start.exercise, start.load, start.exercise.rMin)
    }

    private fun same(outcome: Outcome, last: Exposure): Prescription {
        val targets = last.targets
            .ifEmpty { judged(last).filterNotNull() }
            .ifEmpty { List(setsFor(last.exercise)) { last.exercise.rMin.toDouble() } }
        return Prescription(outcome, last.exercise, last.load, targets)
    }

    private fun inDeloadWeek(last: Exposure, day: LocalDate): Boolean {
        val first = h.exposures.drop(h.exposures.indexOfLast { it === last } + 1)
            .find { it.kind == SessionKind.DELOAD } ?: return false
        return ChronoUnit.DAYS.between(first.day, day) < DELOAD_DAYS
    }

    private fun deload(last: Exposure): Prescription {
        val e = last.exercise
        val targets = last.rounds(ceil(setsFor(e) * DELOAD_SETS).toInt()).map { it ?: e.rMin.toDouble() }
        return Prescription(Outcome.DELOAD, e, lighterLoad(e.slots, e.bodyweight, last.load, DELOAD_LOAD), targets)
    }

    /** The first session after a harder variation or a large step fell far short (R8.9). */
    private fun revert(last: Exposure): Prescription? {
        if (last.kind != SessionKind.REGULAR || base.size < 2) return null
        val before = base[base.size - 2]
        val climbed = rung(last.exercise) - rung(before.exercise)
        val harder = climbed > 0 || (climbed == 0 && isLarge(before.kg, last.kg, h.bodyKg.takeIf { last.exercise.bodyweight }))
        val floor = last.exercise.rMin - q.revertMargin * last.exercise.measure.step
        if (!harder || mean(last) >= floor) return null
        return uniform(Outcome.REVERT, before.exercise, before.load, before.exercise.rMax)
    }

    /** Two sessions in a row under the range on one variation (R8.10). */
    private fun stepBack(last: Exposure): Prescription? {
        val rung = rung(last.exercise)
        val pair = regular.takeLast(2)
        if (last.kind != SessionKind.REGULAR || h.rule != Rule.LADDER || rung == 0 || pair.size < 2) return null
        if (pair.any { it.exercise.key != last.exercise.key || mean(it) >= it.exercise.rMin }) return null
        val easier = h.ladder[rung - 1]
        val worn = base.findLast { it.exercise.key == easier.key }?.load.orEmpty()
        return uniform(Outcome.STEP_BACK, easier, worn, easier.rMax)
    }

    private fun up(last: Exposure) = nextLoad(last.exercise.slots, last.exercise.bodyweight, last.load, q.p, h.bodyKg)

    /** The repetitions to reach before the load rises: past the range when the step is large. */
    private fun cap(last: Exposure): Int {
        val over = if (up(last)?.large == true) q.jumpMargin * last.exercise.measure.step else 0
        return last.exercise.rMax + over
    }

    private fun reaches(x: Exposure, bound: Int) = judged(x).all { it != null && it >= bound }

    /** Load first, then the next variation, then nothing left to add (R8.7, R8.8). */
    private fun atTop(last: Exposure): Prescription? {
        if (!reaches(last, cap(last))) return null
        val e = last.exercise
        up(last)?.let { up ->
            val flags = if (up.large) arrayOf(Flag.LARGE_STEP) else emptyArray()
            return uniform(Outcome.PROGRESS_LOAD, e, up.load, e.rMin, *flags)
        }
        val harder = h.ladder.getOrNull(rung(e) + 1).takeIf { h.rule == Rule.LADDER }
            ?: return uniform(Outcome.HOLD, e, last.load, e.rMax, Flag.EXHAUSTED)
        val streak = regular.takeLastWhile {
            it.exercise.key == e.key && abs(it.kg - last.kg) <= EPSILON && reaches(it, e.rMax)
        }
        if (streak.size < q.sessionsToAdvance) return uniform(Outcome.HOLD, e, last.load, e.rMax)
        return uniform(Outcome.ADVANCE, harder, carried(harder, last.load), harder.rMin)
    }

    /** Half the load the harder variation can also take, at an available weight. */
    private fun carried(harder: Exercise, load: Load): Load {
        val kept = load.filterKeys { key -> harder.slots.any { it.key == key } }
        if (harder.bigJump || kept.isEmpty()) return emptyMap()
        val half = lighterLoad(harder.slots, harder.bodyweight, kept, CARRIED_LOAD)
        return if (half == kept) emptyMap() else half
    }

    /** None of the last sessions beat the first of them; a deload starts the count again (R8.11). */
    private fun stall(last: Exposure): Prescription? {
        val window = h.exposures.takeLastWhile { it.kind != SessionKind.DELOAD }
            .filter { it.kind == SessionKind.REGULAR }
            .takeLast(q.stallExposures)
        val flat = window.drop(1).all { KEY_MEASURE.compare(measure(it), measure(window.first())) <= 0 }
        val stalled = last.kind == SessionKind.REGULAR && window.size == q.stallExposures && flat
        return if (stalled) deload(last) else null
    }

    /** The repetitions are those of every set done, the ones beyond the plan included. */
    private fun measure(x: Exposure): Triple<Int, Double, Double> {
        return Triple(rung(x.exercise), x.kg, x.rounds(x.lastRound).sumOf { it ?: 0.0 })
    }

    /** One step more for each set that fell short, inside the range (R8.6). */
    private fun addReps(last: Exposure): Prescription {
        val e = last.exercise
        val low = e.rMin.toDouble()
        val high = cap(last).toDouble()
        val targets = last.rounds(setsFor(e)).map { v -> v?.let { minOf(high, maxOf(low, it + e.measure.step)) } }
        val lowest = targets.filterNotNull().minOrNull() ?: low
        return Prescription(Outcome.PROGRESS_REPS, e, last.load, targets.map { it ?: lowest })
    }

    /** A drop-set segment that asked for a shared change repeats what it did meanwhile. */
    fun waiting(): Prescription {
        val last = base.last()
        val low = last.exercise.rMin.toDouble()
        val targets = last.rounds(setsFor(last.exercise)).map { maxOf(low, it ?: low) }
        return Prescription(Outcome.HOLD, last.exercise, last.load, targets, listOf(Flag.WAITS_FOR_SEGMENTS))
    }

    private fun rung(e: Exercise) = h.ladder.indexOfFirst { it.key == e.key }

    private fun mean(x: Exposure): Double =
        judged(x).filterNotNull().let { if (it.isEmpty()) 0.0 else it.sum() / it.size }

    private companion object {
        /** Variation, then load, then repetitions. */
        val KEY_MEASURE: Comparator<Triple<Int, Double, Double>> = compareBy({ it.first }, { it.second }, { it.third })
    }
}
