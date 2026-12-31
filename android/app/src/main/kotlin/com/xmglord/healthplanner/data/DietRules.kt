package com.xmglord.healthplanner.data

import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.DietKind
import com.xmglord.healthplanner.api.DietRule
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.Snapshot

/* The rules of the diet plan as the phone uses them (requirement R9.68): to warn, never to forbid. */

val USES = setOf(DietKind.ALWAYS, DietKind.HOME, DietKind.UNUSED)

/** The rules a meal of these foods would break. */
fun List<DietRule>.broken(foods: Set<Int>): List<DietRule> = filter { r ->
    fun some(ids: List<Int>) = ids.any { it in foods }
    r.enabled && some(r.productIds) && when (r.kind) {
        DietKind.NEEDS -> !some(r.withIds)
        DietKind.APART -> some(r.withIds)
        DietKind.UNUSED -> true
        else -> false
    }
}

/** How the plan treats a product: the user's word or, without it, what its category says. */
fun Snapshot.useOf(product: Product): DietKind =
    rules.lastOrNull { it.enabled && it.kind in USES && product.id in it.productIds }?.kind
        ?: if (product.category == "staple" || product.category == "occasional") DietKind.ALWAYS else DietKind.HOME

/** As the server keeps it: the last word on a food is the one that counts. */
internal fun List<DietRule>.plus(rule: RuleFields, id: Int): List<DietRule> {
    if (rule.kind !in USES) return if (any { it.enabled && it.fields.sense() == rule.sense() }) this else this + DietRule(id, rule)
    val left = mapNotNull { old ->
        if (old.kind !in USES) return@mapNotNull old
        old.copy(productIds = old.productIds - rule.productIds.toSet()).takeIf { it.productIds.isNotEmpty() }
    }
    return left + DietRule(id, rule)
}

private fun RuleFields.sense() = copy(words = "", withWords = "", productIds = productIds.sorted(), withIds = withIds.sorted())

/** What the user eats out every week, that day. */
fun Snapshot.usuallyOut(day: java.time.LocalDate): Set<Meal> =
    rules.filter { it.enabled && it.kind == DietKind.EAT_OUT && day.dayOfWeek.value - 1 in it.weekdays }.flatMap { it.meals }.toSet()

/** What a meal has room for with the rest of the day as it is planned. */
fun DayView.kcalFor(meal: Meal): Double? = room()?.plus(pendingKcal(meal))

/** What the rest of the day has: eaten, or still to be. */
fun DayView.besides(meal: Meal): List<Int> =
    (entries.filter { it.meal != meal }.mapNotNull { it.productId } +
        plan.filter { it.meal != meal && it.status == PlanStatus.PENDING }.mapNotNull { it.productId }).distinct()
