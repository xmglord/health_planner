package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.data.Shortage
import com.xmglord.healthplanner.data.shortFor
import java.time.Instant
import java.time.LocalDate

/** Something eaten of which there was not enough: [save] is what the user was doing. */
class ShortStock(val short: List<Shortage>, val save: () -> Unit)

/**
 * Asks before the pantry goes below zero (requirements R9.48): eating more than there was means that
 * a purchase or a count is missing, and the moment to say it is with the food in front.
 */
class PantryGuard(
    private val real: PlannerActions,
    private val snapshot: Snapshot,
    private val eatingNow: () -> EatingState?,
    private val ask: (ShortStock) -> Unit,
) : PlannerActions by real {
    override val eating: EatingActions = object : EatingActions by real.eating {
        override fun save(planned: List<PlanItem>) {
            val now = eatingNow() ?: return
            check(LogIntake(DRAFT, Instant.EPOCH, now.day, now.meal, now.items())) { real.eating.save(planned) }
        }
    }

    override fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) =
        check(ConfirmMeal(DRAFT, Instant.EPOCH, day, meal, lines)) { real.confirmMeal(day, meal, lines) }

    override fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) =
        check(LogIntake(DRAFT, Instant.EPOCH, day, meal, listOf(item))) { real.logFood(day, meal, item) }

    private fun check(write: Write, save: () -> Unit) {
        val short = snapshot.shortFor(write)
        if (short.isEmpty()) save() else ask(ShortStock(short, save))
    }

    private companion object {
        const val DRAFT = "draft"
    }
}

/** Closing it saves the food all the same: only the count is left for later. */
@Composable
fun ShortStockSheet(asked: ShortStock, actions: PlannerActions, onDone: () -> Unit) = Sheet(
    stringResource(R.string.short_title),
    {
        onDone()
        asked.save()
    },
) {
    ShortStockForm(asked, actions, onDone)
}

@Composable
fun ColumnScope.ShortStockForm(asked: ShortStock, actions: PlannerActions, onDone: () -> Unit) {
    var left by rememberSaveable { mutableStateOf(asked.short.associate { it.product.id to "0" }) }
    for (s in asked.short) {
        val unit = s.product.unit
        Text(stringResource(R.string.short_body, s.product.name, amount(s.had, unit), amount(s.eats, unit)), Modifier.padding(top = 12.dp))
        NumberField(
            left.getValue(s.product.id),
            { left = left + (s.product.id to it) },
            stringResource(R.string.short_left),
            Modifier.fillMaxWidth().padding(top = 8.dp),
            suffix = stringResource(unitLabel(unit)),
            last = s == asked.short.last(),
        )
    }
    val counts = asked.short.map { s -> left.getValue(s.product.id).typedNumber()?.let { s.product.id to Amount(it, s.product.unit) } }
    SaveButton(enabled = counts.none { it == null }) {
        onDone()
        asked.save()
        for ((id, count) in counts.filterNotNull()) actions.recount(id, count)
    }
    Small(stringResource(R.string.short_later), Modifier.padding(top = 8.dp))
}
