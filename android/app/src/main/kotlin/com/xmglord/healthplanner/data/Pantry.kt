package com.xmglord.healthplanner.data

import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.StockLevel
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.domain.DomainException
import com.xmglord.healthplanner.domain.MeasureUnit
import com.xmglord.healthplanner.domain.Need
import com.xmglord.healthplanner.domain.ProductConversions
import com.xmglord.healthplanner.domain.Quantity
import com.xmglord.healthplanner.domain.StockMove
import com.xmglord.healthplanner.domain.asStock
import com.xmglord.healthplanner.domain.convert
import com.xmglord.healthplanner.domain.convertMeasuredPieces
import com.xmglord.healthplanner.domain.eaten
import com.xmglord.healthplanner.domain.purchase
import com.xmglord.healthplanner.domain.recount
import com.xmglord.healthplanner.domain.shoppingList
import com.xmglord.healthplanner.domain.stockOut
import com.xmglord.healthplanner.domain.stockView

/*
 * The pantry as it will be once the outbox reaches the server, by the rules shared with it (suite
 * `stock`): what was bought, counted, thrown away and eaten, and what the plan is still short of.
 */

/** Under this, a stock is none. */
const val NOTHING = 0.05

enum class PantryMove { BUY, COUNT, OUT }

/** What a product's stock becomes; null while the amount makes no sense, which the server would refuse. */
fun Snapshot.stockAfter(product: Product, move: PantryMove, amount: Amount?): StockLevel? {
    val onHand = stock.find { it.productId == product.id }?.stock ?: 0.0
    val rules = product.conversions() ?: return null
    val quantity = amount?.let { it.quantity() ?: return null }
    val after = try {
        applied(rules, onHand, move, quantity)?.after ?: return null
    } catch (_: DomainException) {
        return null
    }
    return StockLevel(product.id, product.name, product.unit, after.stock, after.pieces, after.packages)
}

private fun applied(rules: ProductConversions, onHand: Double, move: PantryMove, quantity: Quantity?): StockMove? = when (move) {
    PantryMove.BUY -> quantity?.let { purchase(rules, onHand, it) }
    PantryMove.COUNT -> quantity?.let { recount(rules, onHand, it) }
    PantryMove.OUT -> stockOut(rules, onHand, quantity)
}

internal fun Snapshot.moved(productId: Int, move: PantryMove, amount: Amount?): Snapshot {
    val product = products.find { it.id == productId } ?: return this
    return stockAfter(product, move, amount)?.let(::holding) ?: this
}

private fun Snapshot.holding(level: StockLevel): Snapshot = copy(
    stock = if (stock.any { it.productId == level.productId }) {
        stock.map { if (it.productId == level.productId) level else it }
    } else {
        stock + level
    },
)

/** What was eaten leaves the pantry, and comes back when the entry is corrected or taken away. */
internal fun Snapshot.eatenSince(before: List<DayView>): Snapshot {
    val old = before.associateBy { it.day }
    return days.fold(this) { all, day ->
        val was = old[day.day]?.entries.orEmpty()
        if (was === day.entries) return@fold all
        val gone = day.entries.filter { it !in was }.map { it to -1 } + was.filter { it !in day.entries }.map { it to 1 }
        gone.fold(all) { s, (entry, sign) -> s.shifted(entry, sign) }
    }
}

private fun Snapshot.shifted(entry: Entry, sign: Int): Snapshot {
    val product = products.find { it.id == entry.productId } ?: return this
    val rules = product.conversions() ?: return this
    val amount = Amount(entry.quantity, entry.unit).quantity() ?: return this
    val taken = try {
        (entry.pieces?.let { convertMeasuredPieces(rules, amount, it) } ?: convert(rules, amount)).stockQuantity
    } catch (_: DomainException) {
        return this
    }
    val onHand = stock.find { it.productId == product.id }?.stock ?: 0.0
    val view = if (sign < 0) eaten(rules, onHand, taken).after else stockView(rules, onHand + taken)
    return holding(StockLevel(product.id, product.name, product.unit, view.stock, view.pieces, view.packages))
}

/** A product of which more is about to be eaten than there was. */
data class Shortage(val product: Product, val had: Double, val eats: Double)

/**
 * What [write] would leave below zero, beyond what a package can hold over what it prints. What was
 * never in the pantry is not asked about, nor what is below zero already and marked to be counted.
 */
fun Snapshot.shortFor(write: Write): List<Shortage> {
    val before = stock.associateBy { it.productId }
    return withPending(listOf(write)).stock.mapNotNull { after ->
        val had = before[after.productId]?.stock?.takeIf { it >= -NOTHING } ?: return@mapNotNull null
        if (after.stock >= -NOTHING) return@mapNotNull null
        products.find { it.id == after.productId }?.let { Shortage(it, maxOf(had, 0.0), had - after.stock) }
    }
}

/** The shopping list again, from the plan and the pantry as they are here. */
internal fun Snapshot.shoppingAgain(): Snapshot {
    val rows = shoppingList(needs() ?: return this)
    return copy(
        shopping = shopping.copy(items = rows.map { ShoppingItem(it.key.id, it.key.name, it.key.unit, it.short, it.packagesToBuy) }),
    )
}

/** What the pending plan uses of each product, with what there is. Null when it cannot be counted here. */
fun Snapshot.needs(): List<Need<Product>>? {
    val catalog = products.associateBy { it.id }
    val needed = sortedMapOf<String, Pair<Product, Double>>()
    for (line in days.filter { it.day in shopping.fromDay..shopping.toDay }.flatMap { it.plan }) {
        if (line.status != PlanStatus.PENDING || line.productId == null) continue
        // A line this phone cannot count: the server's list is the better one.
        val product = catalog[line.productId] ?: return null
        val rules = product.conversions() ?: return null
        val amount = Amount(line.preparedQuantity ?: line.quantity ?: return null, line.unit ?: return null)
        val need = try {
            asStock(rules, amount.quantity() ?: return null)
        } catch (_: DomainException) {
            return null
        }
        needed.merge(product.id.toString(), product to need) { a, b -> a.first to a.second + b.second }
    }
    return needed.values.map { (product, need) ->
        Need(product, need, stock.find { it.productId == product.id }?.stock ?: 0.0, product.packageQuantity)
    }
}

private fun Amount.quantity(): Quantity? = MeasureUnit.entries.find { it.key == unit }?.let { Quantity(value, it) }
