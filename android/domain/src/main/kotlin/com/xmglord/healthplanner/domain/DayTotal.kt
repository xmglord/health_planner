package com.xmglord.healthplanner.domain

/*
 * What a day's total is (requirements R1.1, R3.7, R4.12; I1, I4, I5). Specification:
 * test_vectors/reference.py; suite `day_total`.
 */

public enum class Nutrient(public val key: String, internal val core: Boolean = false) {
    KCAL("kcal", core = true),
    PROTEIN("protein_g", core = true),
    FAT("fat_g", core = true),
    CARBS("carbs_g", core = true),
    SATURATED_FAT("saturated_fat_g"),
    TRANS_FAT("trans_fat_g"),
    SUGARS("sugars_g"),
    ADDED_SUGARS("added_sugars_g"),
    FIBER("fiber_g"),
    SODIUM("sodium_mg"),
}

public enum class Provenance(public val key: String, public val measured: Boolean) {
    WEIGHED("weighed", true),
    LABEL_PORTION("label_portion", true),
    ESTIMATED_PHOTO("estimated_photo", false),
    ESTIMATED_DESCRIPTION("estimated_description", false),
}

public sealed interface Item {
    public val quantity: Quantity
    public val provenance: Provenance
}

/** [nutrients] are per basis; a missing one is unknown (I4). */
public data class ProductItem(
    val conversions: ProductConversions,
    val nutrients: Map<Nutrient, Double>,
    override val quantity: Quantity,
    override val provenance: Provenance,
) : Item

public data class FreeItem(
    val nutrients: Map<Nutrient, Double>,
    override val quantity: Quantity,
    override val provenance: Provenance,
) : Item

public data class Target(val kcal: Double, val proteinG: Double, val proteinGMax: Double)

public data class NutrientTotal(val value: Double?, val coveragePct: Double?)

/** A default the computation used, and the index of the entry it applies to (R3.4). */
public data class EntryAssumption(val code: Assumption, val entry: Int)

public data class DayTotal(
    val totals: Map<Nutrient, NutrientTotal>,
    val measuredKcal: Double,
    val estimatedKcal: Double,
    val remainingKcal: Double?,
    val remainingProteinG: Double?,
    val remainingProteinGToMax: Double?,
    val assumptions: List<EntryAssumption>,
)

private class Valued(val values: Map<Nutrient, Double>, val massG: Double, val notes: List<Assumption>)

private fun value(item: Item): Valued = when (item) {
    is ProductItem -> {
        val c = convert(item.conversions, item.quantity)
        val scale = c.basisQuantity / item.conversions.basisQuantity
        Valued(item.nutrients.mapValues { it.value * scale }, c.massG, c.assumptions)
    }
    is FreeItem -> {
        if (item.provenance.measured) refuse(ErrorCode.INVALID_ARGUMENT, "a free item is always an estimate")
        if (item.nutrients.keys.any { !it.core }) {
            refuse(ErrorCode.INVALID_ARGUMENT, "a free item estimates the core nutrients only")
        }
        val (mass, notes) = freeItemMassG(item.quantity)
        Valued(item.nutrients, mass, notes)
    }
}

/** Totals, coverage, measured against estimated energy, and what remains, all unrounded. */
public fun dayTotal(items: List<Item>, target: Target?): DayTotal {
    val valued = items.map(::value)
    val mass = valued.sumOf { it.massG }
    val totals = Nutrient.entries.associateWith { n ->
        val known = valued.filter { n in it.values }
        // Nothing eaten is 0 with undefined coverage; eaten but unknown is null, never 0 (R3.7).
        NutrientTotal(
            value = if (items.isEmpty() || known.isNotEmpty()) known.sumOf { it.values.getValue(n) } else null,
            coveragePct = if (mass > 0) 100 * known.sumOf { it.massG } / mass else null,
        )
    }
    fun energy(measured: Boolean) = items.zip(valued)
        .filter { (item, _) -> item.provenance.measured == measured }
        .sumOf { (_, v) -> v.values[Nutrient.KCAL] ?: 0.0 }

    val kcal = totals.getValue(Nutrient.KCAL).value
    val protein = totals.getValue(Nutrient.PROTEIN).value
    return DayTotal(
        totals = totals,
        measuredKcal = energy(measured = true),
        estimatedKcal = energy(measured = false),
        remainingKcal = if (target != null && kcal != null) target.kcal - kcal else null,
        remainingProteinG = if (target != null && protein != null) target.proteinG - protein else null,
        remainingProteinGToMax = if (target != null && protein != null) target.proteinGMax - protein else null,
        assumptions = valued.flatMapIndexed { i, v -> v.notes.map { EntryAssumption(it, i) } },
    )
}
