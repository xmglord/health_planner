package com.xmglord.healthplanner.domain

/*
 * Training loads made of parts (requirements R8.1-R8.4). Specification:
 * test_vectors/reference_training.py; suite `training_loads`.
 */

private const val KG_PER_LB = 0.45359237
private const val WATCH_STEP_KG = 0.5
private const val LARGE_STEP = 0.10
internal const val EPSILON: Double = 1e-9
private val LOAD_STEP = 0.02..0.10

/** Implement key to the labels of the parts used. An implement not used is absent. */
public typealias Load = Map<String, List<String>>

/** [load] is in the implement's unit. A configurable implement is never used without its [base]. */
public data class Part(val label: String, val load: Double, val base: Boolean = false)

public enum class ImplementKind(public val key: String) { FIXED_SET("fixed_set"), CONFIGURABLE("configurable") }

public enum class LoadUnit(public val key: String, internal val kg: Double) { KG("kg", 1.0), LB("lb", KG_PER_LB) }

public data class Implement(val kind: ImplementKind, val unit: LoadUnit, val parts: List<Part>)

/** An implement an exercise can carry, and how many of it: two dumbbells of a pair. */
public data class Slot(val key: String, val implement: Implement, val count: Int = 1) {
    /** What the slot can carry, lightest first; equal weights keep the one with fewest parts. */
    internal val options: List<Option> by lazy {
        val picks = when (implement.kind) {
            ImplementKind.FIXED_SET -> implement.parts.map(::listOf)
            ImplementKind.CONFIGURABLE -> {
                val (base, extra) = implement.parts.partition { it.base }
                subsets(extra).map { base + it }
            }
        }
        (listOf(emptyList<Part>()) + picks)
            .map { pick -> Option(pick.sumOf { it.load } * count * implement.unit.kg, pick.map { it.label }) }
            .sortedWith(compareBy({ it.kg }, { it.labels.size }))
            .fold(emptyList()) { kept, o -> if (kept.isEmpty() || o.kg > kept.last().kg + EPSILON) kept + o else kept }
    }
}

internal data class Option(val kg: Double, val labels: List<String>)

/** Every subset, the last parts varying fastest, so ties resolve as in the reference. */
private fun subsets(parts: List<Part>): List<List<Part>> =
    if (parts.isEmpty()) {
        listOf(emptyList())
    } else {
        val rest = subsets(parts.drop(1))
        rest + rest.map { listOf(parts.first()) + it }
    }

public data class NextLoad(val load: Load, val kg: Double, val large: Boolean)

private class Combination(val options: List<Option>) {
    val kg = options.sumOf { it.kg }
    val parts = options.sumOf { it.labels.size }

    fun load(slots: List<Slot>): Load =
        slots.zip(options).filter { (_, o) -> o.labels.isNotEmpty() }.associate { (s, o) -> s.key to o.labels }
}

public fun checkLoadStep(p: Double) {
    if (p !in LOAD_STEP) refuse(ErrorCode.OUT_OF_RANGE, "a load step is between 2% and 10%")
}

public fun watchKg(kg: Double): Double = roundHalfUp(kg, WATCH_STEP_KG)

/**
 * Above 10% of what is moved: the load, plus the body when it is part of it (R8.3). With neither
 * there is nothing to compare, so the step is not large.
 */
internal fun isLarge(beforeKg: Double, afterKg: Double, bodyKg: Double?): Boolean {
    val moved = beforeKg + (bodyKg ?: 0.0)
    return moved > EPSILON && (afterKg - beforeKg) / moved > LARGE_STEP + EPSILON
}

/** Kilograms per slot, refusing an implement or a part the exercise does not have. */
private fun worn(slots: List<Slot>, load: Load): List<Double> {
    if (!slots.map { it.key }.containsAll(load.keys)) {
        refuse(ErrorCode.INVALID_ARGUMENT, "the exercise does not take that implement")
    }
    return slots.map { slot ->
        val labels = load[slot.key].orEmpty()
        slot.options.find { it.labels == labels }?.kg
            ?: refuse(ErrorCode.INVALID_ARGUMENT, "${slot.key} has no such load")
    }
}

public fun totalKg(slots: List<Slot>, load: Load): Double = worn(slots, load).sum()

private fun combinations(slots: List<Slot>, bodyweight: Boolean): List<Combination> =
    slots.fold(listOf(emptyList<Option>())) { all, slot -> all.flatMap { c -> slot.options.map { c + it } } }
        .map(::Combination)
        .filter { bodyweight || it.kg > EPSILON } // without the body, the implement is the whole load
        .sortedWith(compareBy({ it.kg }, { it.parts }))

/** The next load up, or null at the top (R8.2, R8.3). No slot gets lighter on the way. */
public fun nextLoad(
    slots: List<Slot>,
    bodyweight: Boolean,
    load: Load,
    p: Double,
    bodyKg: Double? = null,
): NextLoad? {
    val worn = worn(slots, load)
    val now = worn.sum()
    val heavier = combinations(slots, bodyweight).filter { c ->
        c.kg > now + EPSILON && c.options.zip(worn).all { (o, w) -> o.kg >= w - EPSILON }
    }
    if (heavier.isEmpty()) return null
    val kg = heavier.map { it.kg }.filter { it <= now * (1 + p) + EPSILON }.maxOrNull() ?: heavier.first().kg
    val chosen = heavier.first { kotlin.math.abs(it.kg - kg) <= EPSILON }
    return NextLoad(chosen.load(slots), chosen.kg, isLarge(now, chosen.kg, bodyKg.takeIf { bodyweight }))
}

/** The heaviest load at or under a share of this one, or the same load when there is none (R8.4). */
public fun lighterLoad(slots: List<Slot>, bodyweight: Boolean, load: Load, share: Double): Load {
    val worn = worn(slots, load)
    val limit = worn.sum() * share
    val lighter = combinations(slots, bodyweight).filter { c ->
        c.kg <= limit + EPSILON && c.options.zip(worn).all { (o, w) -> o.kg <= w + EPSILON }
    }
    val kg = lighter.maxOfOrNull { it.kg } ?: return load
    return lighter.first { kotlin.math.abs(it.kg - kg) <= EPSILON }.load(slots)
}
