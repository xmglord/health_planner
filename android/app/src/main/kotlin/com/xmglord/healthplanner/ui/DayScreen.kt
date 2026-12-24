package com.xmglord.healthplanner.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Snapshot
import java.time.LocalDate

/** What the user opened over the day. */
private sealed interface Open {
    data class Confirm(val meal: Meal) : Open
    data class Add(val meal: Meal) : Open
    data class Edit(val entry: Entry) : Open
    data object WeighIn : Open
    data object Close : Open
}

@Composable
fun DayScreen(snapshot: Snapshot, today: LocalDate, actions: PlannerActions) {
    // Follows the clock while the user is on today, and stays put on a day they went to.
    var offset by rememberSaveable { mutableStateOf(0L) }
    var open by remember { mutableStateOf<Open?>(null) }
    val date = today.plusDays(offset)
    val day = snapshot.days.find { it.day == date }
    Column(Modifier.fillMaxSize()) {
        DayBar(
            date.relativeTo(today),
            onPrevious = { offset -= 1 }.takeIf { snapshot.days.any { it.day == date.minusDays(1) } },
            onNext = { offset += 1 }.takeIf { snapshot.days.any { it.day == date.plusDays(1) } },
            onToday = { offset = 0 }.takeIf { offset != 0L },
        )
        if (day == null) return // the phone has been offline for longer than the snapshot covers
        LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            item { Summary(day) { actions.setDayType(date, it) } }
            if (date <= today) {
                item {
                    WeighInCard(day, canLog = offset == 0L, { open = Open.WeighIn }) { actions.chooseWeighIn(date, it) }
                }
            }
            for (meal in Meal.entries) {
                item(key = meal) {
                    MealCard(
                        meal,
                        day,
                        future = date > today,
                        onConfirm = { open = Open.Confirm(meal) },
                        onAdd = { open = Open.Add(meal) },
                        onEdit = { open = Open.Edit(it) },
                    )
                }
            }
            if (date <= today) {
                item {
                    if (day.closed) {
                        Small(stringResource(R.string.day_closed), Modifier.padding(8.dp))
                    } else {
                        OutlinedButton({ open = Open.Close }, Modifier.fillMaxWidth()) {
                            Text(stringResource(R.string.close_day))
                        }
                    }
                }
            }
        }
    }
    val close = { open = null }
    if (day != null) {
        when (val now = open) {
            null -> Unit
            is Open.Confirm -> ConfirmMealSheet(now.meal, day.pending(now.meal), close) { lines ->
                actions.confirmMeal(date, now.meal, lines)
            }
            is Open.Add -> AddFoodSheet(snapshot.products, close) { actions.logFood(date, now.meal, it) }
            is Open.Edit -> EditEntrySheet(now.entry, snapshot.products, close, actions) { replacement ->
                actions.correctEntry(date, now.entry.id, replacement)
            }
            Open.WeighIn -> WeighInSheet(close, actions::weighIn)
            Open.Close -> CloseDialog(day, close) { actions.closeDay(date) }
        }
    }
}

/** Planned food still to be confirmed; a placeholder has nothing to confirm. */
fun DayView.pending(meal: Meal): List<PlanItem> =
    plan.filter { it.meal == meal && it.status == PlanStatus.PENDING && it.productId != null }

@Composable
private fun DayBar(title: String, onPrevious: (() -> Unit)?, onNext: (() -> Unit)?, onToday: (() -> Unit)?) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 4.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    IconButton(onPrevious ?: {}, enabled = onPrevious != null) {
        Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.previous_day))
    }
    Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge)
    if (onToday != null) TextButton(onToday) { Text(stringResource(R.string.back_to_today)) }
    IconButton(onNext ?: {}, enabled = onNext != null) {
        Icon(painterResource(R.drawable.ic_next), stringResource(R.string.next_day))
    }
}

@Composable
private fun Summary(day: DayView, onType: (DayTypeName) -> Unit) = Section {
    val kcal = day.total("kcal")
    val target = day.target?.kcal
    Row(verticalAlignment = Alignment.CenterVertically) {
        DayTypeChip(day.dayType.effective, onType)
        if (day.provisional) Small(stringResource(R.string.provisional), Modifier.padding(start = 12.dp))
    }
    if (kcal != null && target != null) {
        val left = target - kcal
        val text = if (left >= 0) R.string.kcal_left else R.string.kcal_over
        Text(
            stringResource(text, kotlin.math.abs(left).shown()),
            style = MaterialTheme.typography.headlineMedium,
            fontWeight = FontWeight.SemiBold,
        )
        Meter(kcal, target, Modifier.padding(vertical = 8.dp), over = left < 0)
        Small(stringResource(R.string.kcal_of, kcal.shown(), target.shown()))
    } else {
        Text(stringResource(R.string.kcal, (kcal ?: 0.0).shown()), style = MaterialTheme.typography.headlineMedium)
        if (target == null) Small(stringResource(R.string.no_target))
    }
    Protein(day)
    Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(24.dp)) {
        Figure(stringResource(R.string.fat), day.total("fat_g"))
        Figure(stringResource(R.string.carbs), day.total("carbs_g"))
    }
    if (day.energySplit.estimated > 0) {
        Small(
            stringResource(R.string.estimated_share, day.energySplit.estimated.shown()),
            Modifier.padding(top = 8.dp),
        )
    }
    if (listOf("kcal", "protein_g").any { (day.totals[it]?.coveragePct ?: 100.0) < 100 }) {
        Small(stringResource(R.string.unknown_values), Modifier.padding(top = 4.dp))
    }
}

@Composable
private fun Protein(day: DayView) {
    val eaten = day.total("protein_g") ?: return
    val target = day.target?.proteinG
    val ceiling = day.target?.proteinGMax
    Row(Modifier.fillMaxWidth().padding(top = 16.dp, bottom = 6.dp), Arrangement.SpaceBetween) {
        Text(stringResource(R.string.protein), style = MaterialTheme.typography.titleSmall)
        val text = target?.let { stringResource(R.string.of_target, eaten.shown(), it.shown()) }
            ?: stringResource(R.string.grams, eaten.shown())
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
    if (target != null) {
        val over = ceiling != null && eaten > ceiling
        Meter(eaten, target, over = over)
        if (over) Small(stringResource(R.string.protein_over, ceiling.shown()), Modifier.padding(top = 4.dp))
    }
}

@Composable
private fun Figure(label: String, grams: Double?) = Column {
    Small(label)
    Text(grams?.let { stringResource(R.string.grams, it.shown()) } ?: "–", style = MaterialTheme.typography.bodyLarge)
}

@Composable
private fun DayTypeChip(type: DayTypeName?, onType: (DayTypeName) -> Unit) = Box {
    var choosing by remember { mutableStateOf(false) }
    val change = stringResource(R.string.change_type)
    AssistChip(
        { choosing = true },
        label = { Text(stringResource(type.label)) },
        modifier = Modifier.semantics { onClick(change, null) },
    )
    DropdownMenu(choosing, { choosing = false }) {
        for (option in DayTypeName.entries) {
            DropdownMenuItem(
                { Text(stringResource(option.label)) },
                onClick = {
                    choosing = false
                    if (option != type) onType(option)
                },
            )
        }
    }
}

@Composable
private fun WeighInCard(day: DayView, canLog: Boolean, onLog: () -> Unit, onChoose: (Int) -> Unit) {
    val counting = day.weighIns.find { it.countsForDay }
    if (counting == null && !canLog) return
    Section {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.weigh_in), style = MaterialTheme.typography.titleMedium)
                val before = day.previousWeighIn
                if (counting != null && before != null) {
                    Small(
                        stringResource(
                            R.string.since_day,
                            (counting.weightKg - before.weightKg).change(),
                            before.day.short(),
                        ),
                    )
                }
            }
            if (counting != null) {
                Text(
                    stringResource(R.string.weight_kg, counting.weightKg.shown(1)),
                    style = MaterialTheme.typography.titleLarge,
                )
            } else {
                Button(onLog) { Text(stringResource(R.string.log_weigh_in)) }
            }
        }
        if (day.weighIns.size > 1) {
            Small(stringResource(R.string.two_weigh_ins), Modifier.padding(top = 8.dp))
            for (w in day.weighIns) {
                // One that is still on the phone has no number to choose it by yet.
                val choose = { onChoose(w.id) }.takeIf { w.id > 0 && !w.countsForDay }
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        .clickable(enabled = choose != null) { choose?.invoke() },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RadioButton(w.countsForDay, onClick = null, Modifier.padding(horizontal = 12.dp))
                    Text(stringResource(R.string.weight_kg, w.weightKg.shown(1)))
                }
            }
        }
    }
}

@Composable
private fun MealCard(
    meal: Meal,
    day: DayView,
    future: Boolean,
    onConfirm: () -> Unit,
    onAdd: () -> Unit,
    onEdit: (Entry) -> Unit,
) = Section {
    val entries = day.entries.filter { it.meal == meal }
    val waiting = day.plan.filter { it.meal == meal && it.status == PlanStatus.PENDING }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(stringResource(meal.label), Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
        waiting.firstNotNullOfOrNull { it.plannedTime }?.let { Small(it) }
    }
    if (entries.isEmpty() && waiting.isEmpty()) Small(stringResource(R.string.nothing_logged), Modifier.padding(top = 4.dp))
    for (e in entries) EntryRow(e) { onEdit(e) }
    if (entries.isNotEmpty() && waiting.isNotEmpty()) HorizontalDivider(Modifier.padding(vertical = 4.dp))
    for (p in waiting) PlanRow(p)
    if (!future) {
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(8.dp, Alignment.End)) {
            TextButton(onAdd) { Text(stringResource(R.string.add_food)) }
            if (waiting.any { it.productId != null }) {
                FilledTonalButton(onConfirm) { Text(stringResource(R.string.confirm)) }
            }
        }
    }
}

@Composable
private fun EntryRow(entry: Entry, onEdit: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 48.dp)
        .clickable(onClickLabel = stringResource(R.string.edit_entry), onClick = onEdit),
    verticalAlignment = Alignment.CenterVertically,
) {
    Icon(
        painterResource(R.drawable.ic_check),
        contentDescription = null,
        Modifier.padding(end = 12.dp),
        tint = MaterialTheme.colorScheme.primary,
    )
    Column(Modifier.weight(1f).padding(vertical = 4.dp)) {
        Text(entry.name)
        val notes = listOfNotNull(
            amount(entry.quantity, entry.unit),
            stringResource(R.string.estimated).takeIf { entry.estimated },
            stringResource(R.string.provisional).takeIf { entry.pendingKey != null },
        )
        Small(notes.joinToString(" · "))
    }
    Small(entry.nutrients["kcal"]?.let { stringResource(R.string.kcal, it.shown()) } ?: "–")
}

@Composable
fun PlanRow(item: PlanItem) = Row(
    Modifier.fillMaxWidth().heightIn(min = 40.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f).padding(vertical = 4.dp)) {
        Text(
            item.productName ?: item.placeholderText.orEmpty(),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (item.quantity != null && item.unit != null) Small(amount(item.quantity, item.unit))
    }
    item.nutrients?.get("kcal")?.let { Small(stringResource(R.string.kcal, it.shown())) }
}

@Composable
private fun CloseDialog(day: DayView, onDismiss: () -> Unit, onClose: () -> Unit) {
    val pending = Meal.entries.filter { day.pending(it).isNotEmpty() }
    val confirm = {
        onDismiss()
        onClose()
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.close_day)) },
        text = if (pending.isEmpty()) {
            null
        } else {
            { Text(stringResource(R.string.close_with_pending, pending.map { stringResource(it.label) }.joinToString())) }
        },
        confirmButton = { TextButton(confirm) { Text(stringResource(R.string.close_day)) } },
        dismissButton = { TextButton(onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}
