package com.xmglord.healthplanner.domain

import kotlin.math.floor

/*
 * Quantities, units and states (requirements R1.15, R1.16, R3.5, R3.6, R2.18). Specification:
 * test_vectors/reference.py; suites `unit_conversion` and `measured_pieces`.
 */

public enum class MeasureUnit(public val key: String, internal val millilitres: Double? = null) {
    GRAM("g"),
    MILLILITRE("ml"),
    PIECE("piece"),
    PACKAGE("package"),
    TABLESPOON("tbsp", 15.0),
    TEASPOON("tsp", 5.0),
    CUP("cup", 240.0),
}

public enum class FoodState(public val key: String) {
    AS_SOLD("as_sold"),
    THAWED("thawed"),
    PREPARED("prepared"),
}

public enum class Assumption(public val code: String) {
    DENSITY_DEFAULTED("density_defaulted"),
    YIELD_DEFAULTED("yield_defaulted"),
}

public const val MAX_ITEM_G: Double = 5000.0
private const val DEFAULT_DENSITY_G_PER_ML = 1.0
private const val DEFAULT_YIELD = 1.0
/** Grams a piece, as multiples of the piece weight (R2.18). */
public val PIECE_RATIO: ClosedFloatingPointRange<Double> = 0.5..2.0

/**
 * Half up to a multiple of [step]: floor(x / step + 0.5) * step. Kotlin's `round` sends ties to the
 * even neighbour, so it is not used (R3.2).
 */
public fun roundHalfUp(x: Double, step: Double = 1.0): Double = floor(x / step + 0.5) * step

/** A null [state] is the product's basis state (R1.16). */
public data class Quantity(val value: Double, val unit: MeasureUnit, val state: FoodState? = null)

/** The fields of a product that conversions read. [unit] and [basisUnit] are g, ml or piece. */
public data class ProductConversions(
    val unit: MeasureUnit,
    val basisQuantity: Double,
    val basisUnit: MeasureUnit,
    val basisState: FoodState,
    val pieceWeightG: Double? = null,
    val densityGPerMl: Double? = null,
    val yieldRatio: Double? = null,
    val packageQuantity: Double? = null,
)

public data class Conversion(
    /** In the basis unit and state: what nutrients scale by. */
    val basisQuantity: Double,
    /** Grams as measured: what coverage counts. */
    val massG: Double,
    /** In the product's unit, as sold: what leaves the pantry. */
    val stockQuantity: Double,
    val stockPieces: Double?,
    val assumptions: List<Assumption>,
)

/** Converts amounts of one product, or of a free item when there is none, noting each default. */
private class Converter(private val product: ProductConversions?) {
    val notes = linkedSetOf<Assumption>()

    private val density: Double
        get() = product?.densityGPerMl ?: DEFAULT_DENSITY_G_PER_ML.also { notes += Assumption.DENSITY_DEFAULTED }

    private val pieceWeight: Double
        get() = product?.pieceWeightG ?: refuse(ErrorCode.UNIT_NOT_CONVERTIBLE, "pieces without a piece weight")

    val yieldRatio: Double
        get() = product?.yieldRatio ?: DEFAULT_YIELD.also { notes += Assumption.YIELD_DEFAULTED }

    /** Household measures become millilitres; packages become the product's unit. */
    fun normalize(q: Quantity): Pair<Double, MeasureUnit> = when {
        q.unit.millilitres != null -> q.value * q.unit.millilitres to MeasureUnit.MILLILITRE
        q.unit == MeasureUnit.PACKAGE -> {
            val size = product?.packageQuantity
                ?: refuse(ErrorCode.UNIT_NOT_CONVERTIBLE, "package without a package size")
            q.value * size to product.unit
        }
        else -> q.value to q.unit
    }

    fun toGrams(value: Double, unit: MeasureUnit): Double = when (unit) {
        MeasureUnit.GRAM -> value
        MeasureUnit.MILLILITRE -> value * density
        MeasureUnit.PIECE -> value * pieceWeight
        else -> refuse(ErrorCode.INVALID_ARGUMENT, "unknown unit ${unit.key}")
    }

    private fun fromGrams(grams: Double, unit: MeasureUnit): Double = when (unit) {
        MeasureUnit.GRAM -> grams
        MeasureUnit.MILLILITRE -> grams / density
        MeasureUnit.PIECE -> grams / pieceWeight
        else -> refuse(ErrorCode.INVALID_ARGUMENT, "unknown unit ${unit.key}")
    }

    fun between(value: Double, from: MeasureUnit, to: MeasureUnit): Double =
        if (from == to) value else fromGrams(toGrams(value, from), to)
}

private fun requirePositive(q: Quantity) {
    if (!(q.value > 0)) refuse(ErrorCode.INVALID_ARGUMENT, "a quantity must be positive")
}

/** One logged quantity of a product, in the three forms the system needs (R3.5). */
public fun convert(p: ProductConversions, q: Quantity, maxG: Double = MAX_ITEM_G): Conversion {
    requirePositive(q)
    val state = q.state ?: p.basisState
    if (state != p.basisState && FoodState.AS_SOLD != state && FoodState.AS_SOLD != p.basisState) {
        refuse(ErrorCode.UNIT_NOT_CONVERTIBLE, "no conversion from ${state.key} to ${p.basisState.key}")
    }
    val c = Converter(p)
    val (value, unit) = c.normalize(q)
    val mass = c.toGrams(value, unit)
    if (mass > maxG) refuse(ErrorCode.OUT_OF_RANGE, "at most $maxG g or ml")

    val measured = c.between(value, unit, p.basisUnit)
    val basis = if (state == p.basisState) measured else measured * c.yieldRatio
    val asSold = if (state == FoodState.AS_SOLD) measured else measured / c.yieldRatio
    val stock = c.between(asSold, p.basisUnit, p.unit)
    val pieces = when {
        p.unit == MeasureUnit.PIECE -> stock
        p.pieceWeightG != null -> c.toGrams(stock, p.unit) / p.pieceWeightG
        else -> null
    }
    return Conversion(basis, mass, stock, pieces, c.notes.toList())
}

/** Whole pieces eaten and weighed (R2.18): nutrients follow the weight, the pantry the pieces. */
public fun convertMeasuredPieces(p: ProductConversions, q: Quantity, pieces: Double): Conversion {
    if (p.unit != MeasureUnit.PIECE || p.pieceWeightG == null) {
        refuse(ErrorCode.INVALID_ARGUMENT, "pieces go only with a product counted in pieces")
    }
    if (!(pieces > 0)) refuse(ErrorCode.INVALID_ARGUMENT, "pieces must be positive")
    if (q.unit != MeasureUnit.GRAM) {
        refuse(ErrorCode.INVALID_ARGUMENT, "pieces go with the measured weight in grams")
    }
    val c = convert(p, q)
    val perPiece = c.massG / pieces
    if (perPiece < PIECE_RATIO.start * p.pieceWeightG || perPiece > PIECE_RATIO.endInclusive * p.pieceWeightG) {
        refuse(ErrorCode.OUT_OF_RANGE, "$perPiece g a piece; check the pieces and the grams")
    }
    return c.copy(stockQuantity = pieces, stockPieces = pieces)
}

/** A free item has no product: grams, millilitres at 1 g/ml, or a household measure (R3.6). */
internal fun freeItemMassG(q: Quantity): Pair<Double, List<Assumption>> {
    requirePositive(q)
    if (q.unit == MeasureUnit.PIECE || q.unit == MeasureUnit.PACKAGE) {
        refuse(ErrorCode.INVALID_ARGUMENT, "a free item is measured in g, ml or a household measure")
    }
    val c = Converter(null)
    val (value, unit) = c.normalize(q)
    val mass = c.toGrams(value, unit)
    if (mass > MAX_ITEM_G) refuse(ErrorCode.OUT_OF_RANGE, "one item is at most $MAX_ITEM_G g or ml")
    return mass to c.notes.toList()
}
