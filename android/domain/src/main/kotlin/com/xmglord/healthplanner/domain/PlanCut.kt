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
    /** A snack or a treat: it gives before the rest, and may leave the plan whole. */
    val optional: Boolean = false,
)

/** Line [line] of meal [meal], by position, goes down to [quantity]; at 0 it leaves the plan. */
public data class Cut(val meal: Int, val line: Int, val quantity: Double)

/** What the day still ends above its target by, and above its protein ceiling. */
public data class PlanCut(val cuts: List<Cut>, val leftKcal: Double, val leftProteinG: Double = 0.0)

private fun step(unit: MeasureUnit): Double? = when (unit) {
    MeasureUnit.GRAM, MeasureUnit.MILLILITRE -> 5.0
    MeasureUnit.PIECE -> 1.0
    else -> null
}

private class Giver(
    val meal: Int,
    val line: Int,
    val kcal: Double,
    val protein: Double,
    val step: Double,
    val half: Double,
    var now: Double,
    val optional: Boolean,
) {
    val density get() = protein / kcal
    val least get() = if (optional) 0.0 else half
}

private fun giver(meal: Int, index: Int, line: PlanLine): Giver? {
    val step = step(line.unit) ?: return null
    val kcal = line.kcalPerUnit?.takeIf { it > 0 } ?: return null
    val protein = line.proteinPerUnit ?: return null
    val half = ceil(line.planned / 2 / step - ROUNDING) * step
    return Giver(meal, index, kcal, protein, step, half, line.quantity, line.optional)
}

/**
 * [meals] are in the order they are eaten. Protein over its ceiling goes first, from the lines with
 * the most of it per kcal. Then the energy: the last meal gives first and, within a meal, the line
 * with the least protein per kcal. No line goes under half of what was first planned, except an
 * optional one: that goes before the rest, and past its half it leaves.
 */
public fun cutPlan(excessKcal: Double, meals: List<List<PlanLine>>, excessProteinG: Double = 0.0): PlanCut {
    var leftKcal = excessKcal
    var leftProtein = excessProteinG
    val cuts = linkedMapOf<Pair<Int, Int>, Double>()
    val givers = meals.flatMapIndexed { m, lines -> lines.mapIndexedNotNull { n, line -> giver(m, n, line) } }

    fun give(g: Giver, left: Double, perUnit: Double) {
        if (left <= ROUNDING || (g.now - g.least) * g.kcal < MIN_SAVING_KCAL) return
        val wanted = floor((g.now - left / perUnit) / g.step + ROUNDING) * g.step
        val to = if (wanted < g.half) g.least else wanted
        leftKcal -= (g.now - to) * g.kcal
        leftProtein -= (g.now - to) * g.protein
        g.now = to
        cuts[g.meal to g.line] = to
    }
    for (g in givers.sortedWith(compareBy({ !it.optional }, { -it.density }))) {
        if (g.protein > 0) give(g, leftProtein, g.protein)
    }
    for (g in givers.sortedWith(compareBy({ !it.optional }, { -it.meal }, { it.density }))) give(g, leftKcal, g.kcal)
    return PlanCut(cuts.map { (at, to) -> Cut(at.first, at.second, to) }, max(leftKcal, 0.0), max(leftProtein, 0.0))
}
