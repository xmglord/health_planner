package com.xmglord.healthplanner.domain

import kotlin.math.abs
import kotlin.math.max

/*
 * What a label's figures cannot be (requirement R9.27). Specification: test_vectors/reference.py;
 * suite `label_check`. A photo read wrong or a slipped digit is caught before it is saved.
 */

private val MAX_PER_100 =
    mapOf(Nutrient.KCAL to 900.0, Nutrient.PROTEIN to 100.0, Nutrient.FAT to 100.0, Nutrient.CARBS to 100.0)
private const val ENERGY_TOLERANCE = 0.15

/** [over] is what no food reaches per 100 g. [energyFromMacros] is null unless all four are known. */
public data class LabelCheck(val over: List<Nutrient>, val energyFromMacros: Double?, val mismatch: Boolean)

/** [basisG] is the mass the figures are on; an unknown figure is never judged. */
public fun labelCheck(basisG: Double, figures: Map<Nutrient, Double?>): LabelCheck {
    val over = MAX_PER_100.filter { (n, limit) -> figures[n]?.let { 100 * it / basisG > limit } == true }.keys.toList()
    val (kcal, protein, fat, carbs) = MAX_PER_100.keys.map { figures[it] ?: return LabelCheck(over, null, false) }
    val energy = 4 * protein + 9 * fat + 4 * carbs
    return LabelCheck(over, energy, abs(kcal - energy) > ENERGY_TOLERANCE * max(kcal, energy))
}
