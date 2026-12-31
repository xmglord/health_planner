package com.xmglord.healthplanner.data

import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.domain.MeasureUnit
import com.xmglord.healthplanner.domain.PlanLine
import com.xmglord.healthplanner.domain.cutPlan

/*
 * What still fits in the day, and what the plan goes down to when something extra is eaten
 * (requirement R9.20). The rule itself is `cutPlan`, shared with the vectors.
 */

/** Planned food still to be confirmed; a placeholder has nothing to confirm. */
fun DayView.pending(meal: Meal): List<PlanItem> =
    plan.filter { it.meal == meal && it.status == PlanStatus.PENDING && it.productId != null }

/** Of what will be eaten: the weighed amount once there is one. The figures come for the planned one. */
fun PlanItem.expected(nutrient: String): Double? {
    val planned = nutrients?.get(nutrient) ?: return null
    val amount = quantity?.takeIf { it > 0 } ?: return null
    val grams = preparedG
    val piece = pieceWeightG
    if (grams != null && piece != null) return planned * grams / (amount * piece)
    return planned * (preparedQuantity ?: amount) / amount
}

fun DayView.eatenKcal(meal: Meal): Double = entries.filter { it.meal == meal }.sumOf { it.nutrients["kcal"] ?: 0.0 }

fun DayView.pendingKcal(meal: Meal): Double = pending(meal).sumOf { it.expected("kcal") ?: 0.0 }

/** Of a nutrient, once everything planned is eaten; null when what was eaten is unknown. */
fun DayView.closing(nutrient: String): Double? =
    total(nutrient)?.let { eaten -> eaten + Meal.entries.flatMap(::pending).sumOf { it.expected(nutrient) ?: 0.0 } }

/** Meals still ahead whose energy nobody knows, such as eating out: [room] does not count them. */
fun DayView.uncounted(): List<Meal> = Meal.entries.filter { meal ->
    plan.any { it.meal == meal && it.status == PlanStatus.PENDING && it.expected("kcal") == null }
}

/** What is left of the target once everything planned is eaten; negative when it does not fit. */
fun DayView.room(): Double? {
    val target = target?.kcal ?: return null
    return target - (total("kcal") ?: return null) - Meal.entries.sumOf(::pendingKcal)
}

/** One line of the plan going down [to] less. */
data class Change(val item: PlanItem, val to: Double)

data class Adjustment(val changes: List<Change>, val leftKcal: Double, val leftProteinG: Double = 0.0) {
    /** What goes down and stays. */
    val lines: List<AdjustLine>
        get() = changes.filter { it.to > 0 }.map { AdjustLine(it.item.id, Amount(it.to, it.item.unit.orEmpty())) }

    /** What leaves the plan, by its meal. */
    val removed: Map<Meal, List<Int>>
        get() = changes.filter { it.to <= 0 }.groupBy({ it.item.meal }) { it.item.id }
}

/** What the day would end above its protein ceiling by, once everything planned is eaten. */
fun DayView.overProteinG(): Double =
    target?.proteinGMax?.let { most -> closing("protein_g")?.minus(most) }?.coerceAtLeast(0.0) ?: 0.0

/**
 * How to take [excessKcal] and [excessProteinG] from the meals nobody has weighed; [order] is the
 * order of the day. A snack, or one of the [treats], may leave the plan.
 */
fun DayView.adjustment(
    excessKcal: Double,
    order: List<Meal>,
    treats: Set<Int> = emptySet(),
    excessProteinG: Double = 0.0,
): Adjustment {
    val meals = order.map(::pending).filter { lines -> lines.isNotEmpty() && lines.all { it.preparedQuantity == null } }
    val cut = cutPlan(excessKcal, meals.map { lines -> lines.map { planLine(it, treats) } }, excessProteinG)
    return Adjustment(cut.cuts.map { Change(meals[it.meal][it.line], it.quantity) }, cut.leftKcal, cut.leftProteinG)
}

/** Something bought once, such as a dessert. */
fun Snapshot.treats(): Set<Int> = products.filter { it.category == "one_off" }.map { it.id }.toSet()

private fun planLine(item: PlanItem, treats: Set<Int>): PlanLine {
    val quantity = item.quantity ?: 0.0
    fun perUnit(nutrient: String) = item.nutrients?.get(nutrient)?.takeIf { quantity > 0 }?.let { it / quantity }
    return PlanLine(
        MeasureUnit.entries.find { it.key == item.unit } ?: MeasureUnit.PACKAGE,
        quantity,
        item.adjustedFrom ?: quantity,
        perUnit("kcal"),
        perUnit("protein_g"),
        optional = item.meal == Meal.SNACK || item.productId in treats,
    )
}

/** The lines that put the first plan of a meal back; empty when it never changed. */
fun DayView.firstPlan(meal: Meal): List<AdjustLine> = pending(meal).mapNotNull { item ->
    if (item.preparedQuantity != null) return@mapNotNull null
    item.adjustedFrom?.let { AdjustLine(item.id, Amount(it, item.unit ?: return@mapNotNull null)) }
}
