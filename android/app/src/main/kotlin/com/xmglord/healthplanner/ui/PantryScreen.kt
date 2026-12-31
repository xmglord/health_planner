package com.xmglord.healthplanner.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.OutReason
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.StockLevel
import com.xmglord.healthplanner.data.NOTHING
import com.xmglord.healthplanner.data.PantryMove
import com.xmglord.healthplanner.data.stockAfter
import java.time.LocalDate

/** What there is, as bought and eaten say. Anything of the catalog can be found, had before or not. */
@Composable
fun PantryScreen(snapshot: Snapshot, today: LocalDate, actions: PlannerActions, onBack: () -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var chosen by rememberSaveable { mutableStateOf<Int?>(null) }
    val levels = snapshot.stock.associateBy { it.productId }
    val shown = if (query.isBlank()) {
        // Below zero first: a purchase was not logged, or a count is due.
        snapshot.products.filter { (levels[it.id]?.stock ?: 0.0) !in -NOTHING..NOTHING }
            .sortedWith(compareBy({ levels.getValue(it.id).stock > 0 }, { it.name.lowercase() }))
    } else {
        snapshot.products.search(query, snapshot.timesEaten())
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onBack) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
        Text(stringResource(R.string.pantry), Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge)
    }
    LazyColumn(contentPadding = ScreenPadding) {
        item {
            Small(stringResource(R.string.pantry_hint))
            OutlinedTextField(
                query,
                { query = it },
                Modifier.fillMaxWidth().padding(vertical = 8.dp),
                label = { Text(stringResource(R.string.search_food)) },
                singleLine = true,
            )
        }
        items(shown, key = { it.id }) { p -> PantryRow(p, levels[p.id]) { chosen = p.id } }
        if (shown.isEmpty()) {
            item { Small(stringResource(if (query.isBlank()) R.string.pantry_empty else R.string.no_results), Modifier.padding(vertical = 12.dp)) }
        }
        item { AiButton(stringResource(R.string.label_photo)) { actions.startLabel(today, null) } }
    }
    snapshot.products.find { it.id == chosen }?.let { product ->
        val close = { chosen = null }
        Sheet(product.name, close) { PantryForm(product, snapshot, actions, close) }
    }
}

@Composable
private fun PantryRow(product: Product, level: StockLevel?, onOpen: () -> Unit) {
    val below = (level?.stock ?: 0.0) < -NOTHING
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 56.dp).padding(vertical = 6.dp),
        Arrangement.spacedBy(12.dp),
        Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(product.name)
            if (below) Small(stringResource(R.string.stock_below), color = MaterialTheme.colorScheme.tertiary)
        }
        Text(level.shown(product.unit), color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    HorizontalDivider()
}

/** In its own unit, and in pieces when it is not sold by the piece but has them. */
@Composable
private fun StockLevel?.shown(unit: String): String {
    val own = amount(this?.stock ?: 0.0, unit)
    val pieces = this?.pieces?.takeIf { unit != "piece" } ?: return own
    return "$own · ${amount(pieces, "piece")}"
}

/** Bought, counted, or gone without being eaten. What will be left is shown before saving. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ColumnScope.PantryForm(product: Product, snapshot: Snapshot, actions: PlannerActions, onDone: () -> Unit) {
    var move by rememberSaveable { mutableStateOf(PantryMove.BUY) }
    var reason by rememberSaveable { mutableStateOf(OutReason.WASTE) }
    var all by rememberSaveable { mutableStateOf(true) }
    val level = snapshot.stock.find { it.productId == product.id }
    Small(stringResource(R.string.stock_now, level.shown(product.unit)))
    FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((m, label) in MOVES) FilterChip(m == move, { move = m }, { Text(stringResource(label)) })
    }
    if (move == PantryMove.OUT) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(reason == OutReason.WASTE, { reason = OutReason.WASTE }, { Text(stringResource(R.string.out_waste)) })
            FilterChip(reason == OutReason.OTHER_USE, { reason = OutReason.OTHER_USE }, { Text(stringResource(R.string.out_other_use)) })
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(all, { all = true }, { Text(stringResource(R.string.out_all)) })
            FilterChip(!all, { all = false }, { Text(stringResource(R.string.out_part)) })
        }
    }
    val everything = move == PantryMove.OUT && all
    val typed = if (everything) null else amountOf(product, product.pantryUnits(), zero = move == PantryMove.COUNT)
    val after = if (typed == null && !everything) null else snapshot.stockAfter(product, move, typed)
    if (after != null) {
        Small(stringResource(R.string.stock_after, after.shown(product.unit)), Modifier.padding(top = 8.dp))
    }
    SaveButton(enabled = after != null) {
        onDone()
        when (move) {
            PantryMove.BUY -> typed?.let { actions.buy(product.id, it) }
            PantryMove.COUNT -> typed?.let { actions.recount(product.id, it) }
            PantryMove.OUT -> actions.stockOut(product.id, reason, typed)
        }
    }
    ProductUse(product, snapshot, actions.diet)
    Retire(product, snapshot, actions, onDone)
}

/** Out of the catalog. A plan would lose it in silence, so it is taken off the plan first. */
@Composable
private fun Retire(product: Product, snapshot: Snapshot, actions: PlannerActions, onDone: () -> Unit) {
    var sure by rememberSaveable { mutableStateOf(false) }
    val planned = snapshot.days.filter { it.day >= snapshot.currentDay }
        .any { d -> d.plan.any { it.productId == product.id && it.status == PlanStatus.PENDING } }
    when {
        planned -> Small(stringResource(R.string.retire_planned), Modifier.padding(top = 16.dp))
        !sure -> TextButton({ sure = true }, Modifier.padding(top = 8.dp)) { Text(stringResource(R.string.retire)) }
        else -> {
            Text(stringResource(R.string.retire_sure), Modifier.padding(top = 16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton({
                    onDone()
                    actions.retire(product.id)
                }) { Text(stringResource(R.string.retire_yes)) }
                TextButton({ sure = false }) { Text(stringResource(R.string.cancel)) }
            }
        }
    }
}

private val MOVES = listOf(
    PantryMove.BUY to R.string.move_buy,
    PantryMove.COUNT to R.string.move_count,
    PantryMove.OUT to R.string.move_out,
)
