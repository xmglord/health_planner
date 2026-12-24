package com.xmglord.healthplanner.domain

import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max

/*
 * Eating more than planned: what the meals still to be weighed go down to (requirement R9.20).
 * Specification: test_vectors/reference.py; suite `plan_cut`.
 */

private const val MIN_SAVING_KCAL = 25.0
private const val ROUNDING = 1e-9

/** [quantity] is the plan as it stands and [planned] the first one; the figures are per [unit]. */
public data class PlanLine(
    val unit: MeasureUnit,
    val quantity: Double,
    val planned: Double,
    val kcalPerUnit: Double?,
    val proteinPerUnit: Double?,
)

/** Line [line] of meal [meal], by position, goes down to [quantity]. */
public data class Cut(val meal: Int, val line: Int, val quantity: Double)

/** [leftKcal] is what the day still ends above its target by. */
public data class PlanCut(val cuts: List<Cut>, val leftKcal: Double)

private fun step(unit: MeasureUnit): Double? = when (unit) {
    MeasureUnit.GRAM, MeasureUnit.MILLILITRE -> 5.0
    MeasureUnit.PIECE -> 1.0
    else -> null
}

private class Giver(val line: Int, val kcal: Double, val density: Double, val step: Double, val least: Double, val from: Double)

private fun giver(index: Int, line: PlanLine): Giver? {
    val step = step(line.unit) ?: return null
    val kcal = line.kcalPerUnit?.takeIf { it > 0 } ?: return null
    val protein = line.proteinPerUnit ?: return null
    val least = ceil(line.planned / 2 / step - ROUNDING) * step
    return Giver(index, kcal, protein / kcal, step, least, line.quantity)
        .takeIf { (line.quantity - least) * kcal >= MIN_SAVING_KCAL }
}

/**
 * [meals] are in the order they are eaten and the last one gives first; within a meal, the line
 * with the least protein per kcal. No line goes under half of what was first planned.
 */
public fun cutPlan(excessKcal: Double, meals: List<List<PlanLine>>): PlanCut {
    var left = excessKcal
    val cuts = mutableListOf<Cut>()
    for (m in meals.indices.reversed()) {
        for (g in meals[m].mapIndexedNotNull(::giver).sortedBy { it.density }) {
            if (left <= ROUNDING) break
            val wanted = floor((g.from - left / g.kcal) / g.step + ROUNDING) * g.step
            val to = max(wanted, g.least)
            left -= (g.from - to) * g.kcal
            cuts += Cut(m, g.line, to)
        }
    }
    return PlanCut(cuts, max(left, 0.0))
}
