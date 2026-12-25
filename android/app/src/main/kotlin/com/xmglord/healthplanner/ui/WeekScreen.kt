package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.Snapshot
import java.time.LocalDate

@Composable
fun WeekScreen(snapshot: Snapshot, today: LocalDate, actions: PlannerActions, hidden: Int = 0) {
    var buying by remember { mutableStateOf<ShoppingItem?>(null) }
    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { Title(stringResource(R.string.shopping)) }
        item { Shopping(snapshot.shopping.items, hidden, actions) { buying = it } }
        item { Title(stringResource(R.string.week_title)) }
        items(snapshot.days.filter { it.day > today }, key = { it.day.toString() }) { PlannedDay(it, today) }
    }
    buying?.let { item ->
        Sheet(stringResource(R.string.bought_title), { buying = null }) {
            PurchaseForm(item) {
                buying = null
                actions.buy(item.productId, it)
            }
        }
    }
}

@Composable
fun Title(text: String) =
    Text(text, Modifier.padding(top = 4.dp).semantics { heading() }, style = MaterialTheme.typography.titleLarge)

@Composable
private fun Shopping(
    items: List<ShoppingItem>,
    hidden: Int,
    actions: PlannerActions,
    onBought: (ShoppingItem) -> Unit,
) = Section {
    if (items.isEmpty() && hidden == 0) Text(stringResource(R.string.shopping_none))
    for (item in items) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(item.name)
                Small(
                    listOfNotNull(
                        item.packagesToBuy?.let { amount(it.toDouble(), "package") },
                        stringResource(R.string.short_by, amount(item.short, item.unit)),
                    ).joinToString(" · "),
                )
            }
            TextButton({ onBought(item) }) { Text(stringResource(R.string.bought)) }
            IconButton({ actions.hide(item) }) {
                Icon(painterResource(R.drawable.ic_close), stringResource(R.string.hide_item, item.name))
            }
        }
    }
    if (hidden > 0) TextButton(actions::showHidden) { Text(pluralStringResource(R.plurals.hidden_items, hidden, hidden)) }
}

@Composable
private fun ColumnScope.PurchaseForm(item: ShoppingItem, onBuy: (Amount) -> Unit) {
    val unit = if (item.packagesToBuy != null) "package" else item.unit
    var typed by remember { mutableStateOf((item.packagesToBuy?.toDouble() ?: item.short).typed()) }
    Text(item.name)
    NumberField(
        typed,
        { typed = it },
        stringResource(R.string.amount),
        Modifier.fillMaxWidth().padding(top = 8.dp),
        suffix = stringResource(unitLabel(unit)),
        last = true,
    )
    val value = typed.typedNumber()?.takeIf { it > 0 }
    Button(
        { value?.let { onBuy(Amount(it, unit)) } },
        Modifier.fillMaxWidth().padding(top = 16.dp).heightIn(min = 52.dp),
        enabled = value != null,
    ) { Text(stringResource(R.string.save)) }
}

@Composable
private fun PlannedDay(day: DayView, today: LocalDate) = Section {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(day.day.relativeTo(today), style = MaterialTheme.typography.titleMedium)
            Small(stringResource(day.dayType.effective.label))
        }
        val planned = day.plan.mapNotNull { it.nutrients?.get("kcal") }
        val target = day.target?.kcal
        if (planned.isNotEmpty() && target != null) {
            Small(stringResource(R.string.kcal_of, planned.sum().shown(), target.shown()))
        }
    }
    if (day.plan.isEmpty()) Small(stringResource(R.string.nothing_planned), Modifier.padding(top = 8.dp))
    for ((meal, items) in day.plan.groupBy { it.meal }.toSortedMap()) {
        Small(stringResource(meal.label), Modifier.padding(top = 8.dp), MaterialTheme.colorScheme.primary)
        for (item in items) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
                Text(
                    item.productName ?: item.placeholderText.orEmpty(),
                    Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium,
                )
                if (item.quantity != null && item.unit != null) Small(amount(item.quantity, item.unit))
            }
        }
    }
}
