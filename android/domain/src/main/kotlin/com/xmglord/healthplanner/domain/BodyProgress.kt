package com.xmglord.healthplanner.domain

import kotlin.math.min

/*
 * What a change of weight was made of, and its pace (requirement R9.23). Specification:
 * test_vectors/reference.py; suite `body_progress`. Every figure starts from moving averages,
 * because a bioimpedance scale is noisy from one morning to the next.
 */

private const val MIN_LOSS_KG = 1.0
private const val BLOCK_DAYS = 28
private const val MAX_BLOCKS = 4

public data class BodyMean(val weightKg: Double, val fatPct: Double) {
    val fatKg: Double get() = weightKg * fatPct / 100
    val leanKg: Double get() = weightKg - fatKg
}

/** Changes are end minus start. [fatSharePct] is null when too little was lost to say. */
public data class BodyChange(val weightKg: Double, val fatKg: Double, val leanKg: Double, val fatSharePct: Double?)

public fun bodyChange(start: BodyMean, end: BodyMean): BodyChange {
    val weight = end.weightKg - start.weightKg
    val fat = end.fatKg - start.fatKg
    val share = if (weight <= -MIN_LOSS_KG && fat < 0) min(100 * fat / weight, 100.0) else null
    return BodyChange(weight, fat, end.leanKg - start.leanKg, share)
}

/** The change per week between two days, by their position in the list. */
public data class Pace(val from: Int, val to: Int, val perWeek: Double)

/** The last blocks of four weeks of daily averages, the oldest first; one with a gap at an end is left out. */
public fun weeklyPace(averages: List<Double?>): List<Pace> {
    val ends = generateSequence(averages.lastIndex) { it - BLOCK_DAYS }.takeWhile { it - BLOCK_DAYS >= 0 }.take(MAX_BLOCKS)
    return ends.mapNotNull { to ->
        val from = to - BLOCK_DAYS
        val start = averages[from]
        val end = averages[to]
        if (start == null || end == null) null else Pace(from, to, (end - start) / BLOCK_DAYS * 7)
    }.toList().reversed()
}
