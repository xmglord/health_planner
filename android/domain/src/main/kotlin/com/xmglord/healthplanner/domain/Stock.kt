package com.xmglord.healthplanner.domain

import kotlin.math.abs
import kotlin.math.ceil

/*
 * Stock from movements (requirements §2.6, R1.3-R1.5, R3.14, R3.15). Specification: `stock_move` and
 * `shopping_list` in test_vectors/reference.py; suite `stock`. Stock is in the product's unit, as
 * sold. The phone computes it only until the server answers.
 */

private const val MAX_MOVEMENT_G = 50_000.0
private const val RECOUNT_SHARE = 0.10
private const val SETTLED_SHARE = 0.10
private const val STATED_PIECE_TOLERANCE = 0.5

public enum class StockWarning(public val code: String) {
    RECOUNT_DIFFERENCE("recount_difference"),
    STATED_TOTAL_MISMATCH("stated_total_mismatch"),
    NEGATIVE_STOCK("negative_stock"),
}

public data class StockView(val stock: Double, val pieces: Double?, val packages: Double?)

public data class StockMove(val movement: Double, val after: StockView, val warnings: List<StockWarning>)

public fun stockView(p: ProductConversions, onHand: Double): StockView {
    val piece = p.pieceInStock()
    return StockView(onHand, piece?.let { onHand / it }, p.packageQuantity?.let { onHand / it })
}

/** Without a state it is as sold: a purchase says what the package says (R3.16). */
public fun asStock(p: ProductConversions, q: Quantity): Double =
    convert(p, q.copy(state = q.state ?: FoodState.AS_SOLD), MAX_MOVEMENT_G).stockQuantity

/** One piece in the product's unit. */
private fun ProductConversions.pieceInStock(): Double? = when (unit) {
    MeasureUnit.PIECE -> 1.0
    MeasureUnit.GRAM -> pieceWeightG
    else -> pieceWeightG?.let { it / (densityGPerMl ?: 1.0) }
}

private fun moved(p: ProductConversions, onHand: Double, movement: Double, warning: StockWarning? = null): StockMove {
    val after = onHand + movement
    return StockMove(movement, stockView(p, after), listOfNotNull(warning, StockWarning.NEGATIVE_STOCK.takeIf { after < 0 }))
}

public fun purchase(p: ProductConversions, onHand: Double, quantity: Quantity, statedTotal: Quantity? = null): StockMove {
    val movement = asStock(p, quantity)
    val mismatch = statedTotal != null && run {
        val stated = asStock(p, statedTotal.copy(state = FoodState.AS_SOLD))
        val piece = p.pieceInStock().takeIf { statedTotal.unit == MeasureUnit.PIECE }
        val tolerance = if (piece != null) STATED_PIECE_TOLERANCE * piece else RECOUNT_SHARE * abs(stated)
        abs(stated - (onHand + movement)) > tolerance + EPSILON
    }
    return moved(p, onHand, movement, StockWarning.STATED_TOTAL_MISMATCH.takeIf { mismatch })
}

/** Zero is a real count, "none left" (R1.5). */
public fun recount(p: ProductConversions, onHand: Double, counted: Quantity): StockMove {
    if (counted.value < 0) refuse(ErrorCode.INVALID_ARGUMENT, "a count cannot be negative")
    val found = if (counted.value == 0.0) 0.0 else asStock(p, counted.copy(state = FoodState.AS_SOLD))
    val movement = found - onHand
    val piece = p.pieceInStock().takeIf { MeasureUnit.PIECE in setOf(counted.unit, p.unit) }
    val off = abs(movement) > (piece ?: (RECOUNT_SHARE * abs(onHand))) + EPSILON
    return moved(p, onHand, movement, StockWarning.RECOUNT_DIFFERENCE.takeIf { off })
}

/** Out without being eaten. A null [quantity] is all of it. */
public fun stockOut(p: ProductConversions, onHand: Double, quantity: Quantity?): StockMove {
    if (quantity == null && onHand <= 0) refuse(ErrorCode.INVALID_ARGUMENT, "nothing on hand to take out")
    return moved(p, onHand, if (quantity == null) -onHand else -asStock(p, quantity))
}

/** What eating leaves; [taken] is in the product's unit. A little over the stock leaves zero: the package held more (R9.48). */
public fun eaten(p: ProductConversions, onHand: Double, taken: Double): StockMove {
    val over = taken - onHand
    val settled = onHand > 0 && over > 0 && over <= SETTLED_SHARE * taken + EPSILON
    return moved(p, onHand, if (settled) -onHand else -taken)
}

/** What the pending plan needs of a product and what there is, in its unit. */
public data class Need<K>(val key: K, val planned: Double, val onHand: Double, val packageQuantity: Double?)

public data class ShoppingRow<K>(val key: K, val planned: Double, val onHand: Double, val short: Double, val packagesToBuy: Int?)

/** Planned minus stock; what is enough is left out, and negative stock counts as none (R1.3). */
public fun <K> shoppingList(needs: List<Need<K>>): List<ShoppingRow<K>> = needs.mapNotNull { n ->
    val short = n.planned - maxOf(n.onHand, 0.0)
    if (short <= EPSILON) return@mapNotNull null
    ShoppingRow(n.key, n.planned, n.onHand, short, n.packageQuantity?.let { ceil(short / it - EPSILON).toInt() })
}
