package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.StringRes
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.api.displaced
import com.xmglord.healthplanner.data.closing
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.uncounted
import java.time.LocalDate
import java.time.LocalTime
import kotlin.math.roundToInt

/** What the user opened over the day. */
sealed interface Open {
    data class Weigh(val meal: Meal) : Open
    data class Add(val meal: Meal?) : Open
    data class Change(val meal: Meal) : Open
    data class Edit(val entry: Entry) : Open
    data object NewWeighIn : Open
    data object TryCraving : Open
    /** Say that a planned meal will be eaten out, and see what fits. */
    data class Away(val meal: Meal) : Open
    data class FixWeighIn(val old: WeighIn) : Open
    data object Close : Open
    /** Change the type of the day, asking first about the training that does not go with it. */
    data class Retype(val type: DayTypeName) : Open
}

/**
 * Today is a ring that fills with its meals (requirements §9.6, TodayScreen.kt). Any other day is
 * read as a list. [ask] is what the button in the middle of the menu wants opened here.
 */
@Composable
fun DayScreen(
    snapshot: Snapshot,
    today: LocalDate,
    actions: PlannerActions,
    onAccount: () -> Unit,
    ask: Open? = null,
    onAsked: () -> Unit = {},
    eat: Eat = Eat(),
    diet: DietState = DietState(),
) {
    // Follows the clock while the user is on today, and stays put on a day they went to.
    var offset by rememberSaveable { mutableStateOf(0L) }
    var opened by remember { mutableStateOf<Open?>(null) }
    // What is being tried in the glass; null when nothing is.
    var craving by rememberSaveable(stateSaver = CravingSaver) { mutableStateOf<Craving?>(null) }
    BackHandler(offset != 0L) { offset = 0 }
    BackHandler(craving != null) { craving = null }
    val date = today.plusDays(offset)
    val day = snapshot.days.find { it.day == date }
    // Food has a screen of its own; the rest opens over the day.
    val open: (Open) -> Unit = { what ->
        when {
            what is Open.Add -> eat.start(date, what.meal)
            what is Open.Retype && snapshot.training?.displaced(date, today, what.type).isNullOrEmpty() -> actions.setDayType(date, what.type)
            what is Open.Edit && what.entry.correctable -> eat.correct(date, what.entry)
            else -> opened = what
        }
    }
    LaunchedEffect(ask) {
        if (ask == null) return@LaunchedEffect
        offset = 0
        if (ask == Open.TryCraving) craving = Craving() else open(ask)
        onAsked()
    }
    Column(Modifier.fillMaxSize()) {
        DayBar(
            date.relativeTo(today),
            onPrevious = { offset -= 1 }.takeIf { snapshot.days.any { it.day == date.minusDays(1) } },
            onNext = { offset += 1 }.takeIf { snapshot.days.any { it.day == date.plusDays(1) } },
            onToday = { offset = 0 }.takeIf { offset != 0L },
            onAccount,
        )
        if (day == null) return // the phone has been offline for longer than the snapshot covers
        LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (date == today) {
                todayItems(day, snapshot, actions, craving, { craving = it }, open)
            } else {
                item { Summary(day, future = date > today) { open(Open.Retype(it)) } }
                for (meal in Meal.entries) {
                    item(key = meal) {
                        Section {
                            MealTitle(meal, day.mealState(meal))
                            MealBody(meal, day, future = date > today, open)
                        }
                    }
                }
            }
            if (date <= today) {
                if (day.weighIns.isNotEmpty()) item { WeighInCard(day, { open(Open.FixWeighIn(it)) }) { actions.chooseWeighIn(date, it) } }
                item {
                    if (day.closed) {
                        Small(stringResource(R.string.day_closed), Modifier.padding(8.dp))
                    } else {
                        OutlinedButton({ open(Open.Close) }, Modifier.fillMaxWidth()) {
                            Text(stringResource(R.string.close_day))
                        }
                    }
                }
            }
        }
    }
    val close = { opened = null }
    if (day != null) {
        when (val now = opened) {
            null, Open.TryCraving, is Open.Add -> Unit
            is Open.Away -> AwaySheet(now.meal, day, snapshot.mealOrder(day), actions, close) { eat.look(date, now.meal) }
            is Open.Weigh -> WeighMealSheet(
                now.meal,
                day.pending(now.meal),
                close,
                onReady = { lines: List<ConfirmLine> -> actions.prepareMeal(date, now.meal, lines) }.takeIf { date == today },
            ) { actions.confirmMeal(date, now.meal, it) }
            is Open.Change -> ChangeMealSheet(now.meal, day, snapshot, diet, actions.diet, close) {
                actions.changeMeal(date, now.meal, it)
            }
            is Open.Edit -> EditEntrySheet(now.entry, snapshot.products, close, actions) { replacement ->
                actions.correctEntry(date, now.entry.id, replacement)
            }
            Open.NewWeighIn -> WeighInSheet(day.previousWeighIn?.weightKg, close, actions::weighIn)
            is Open.FixWeighIn -> CorrectWeighInSheet(now.old, day.previousWeighIn?.weightKg, close) {
                actions.correctWeighIn(date, now.old, it)
            }
            is Open.Retype -> snapshot.training?.let { RetypeSheet(it, date, today, now.type, actions, close) }
            Open.Close -> CloseDialog(day, close) { actions.closeDay(date) }
        }
    }
}

// What comes next ---------------------------------------------------------------------------------

enum class MealState(@param:StringRes val label: Int) {
    TO_WEIGH(R.string.state_to_weigh),
    READY(R.string.state_ready),
    /** Planned without numbers, such as eating out. */
    TO_LOG(R.string.state_to_log),
    DONE(R.string.state_done),
}

/** Null when there is nothing planned and nothing eaten. */
fun DayView.mealState(meal: Meal): MealState? {
    val waiting = pending(meal)
    return when {
        waiting.isNotEmpty() -> if (waiting.all { it.settled() }) MealState.READY else MealState.TO_WEIGH
        plan.any { it.meal == meal && it.status == PlanStatus.PENDING } -> MealState.TO_LOG
        entries.any { it.meal == meal } -> MealState.DONE
        else -> null
    }
}

/**
 * The meals as the day goes: by planned time, where the hours past midnight are the end of the day.
 * A meal without a time keeps its usual place among the others.
 */
fun Snapshot.mealOrder(day: DayView): List<Meal> {
    val start = LocalTime.parse(dayCutoff).toSecondOfDay()
    val usual = mapOf(Meal.BREAKFAST to 8, Meal.LUNCH to 14, Meal.SNACK to 18, Meal.DINNER to 21)
    return Meal.entries.sortedBy { meal ->
        val time = day.plan.filter { it.meal == meal }.firstNotNullOfOrNull { it.plannedTime }?.let(LocalTime::parse)
            ?: LocalTime.of(usual.getValue(meal), 0)
        Math.floorMod(time.toSecondOfDay() - start, LocalTime.MAX.toSecondOfDay() + 1)
    }
}

/**
 * A meal left ready comes first: it was weighed to be eaten next, whatever breakfast was skipped.
 * Then the first that still needs something. Food that never needs a scale is not "left ready".
 */
fun DayView.next(order: List<Meal>): Meal? {
    if (closed) return null
    val open = order.filter { mealState(it) !in setOf(null, MealState.DONE) }
    return open.find { m -> mealState(m) == MealState.READY && pending(m).any { it.preparedQuantity != null } }
        ?: open.firstOrNull()
}

@Composable
private fun MealTitle(meal: Meal, state: MealState?) = Row(verticalAlignment = Alignment.CenterVertically) {
    Text(stringResource(meal.label), Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
    if (state != null) {
        val colors = MaterialTheme.colorScheme
        val ready = state == MealState.READY
        Surface(
            shape = CircleShape,
            color = if (ready) colors.tertiaryContainer else Color.Transparent,
            contentColor = when (state) {
                MealState.READY -> colors.onTertiaryContainer
                MealState.DONE -> colors.primary
                else -> colors.onSurfaceVariant
            },
        ) {
            Text(
                stringResource(state.label),
                Modifier.padding(horizontal = if (ready) 10.dp else 0.dp, vertical = 4.dp),
                style = MaterialTheme.typography.labelLarge,
            )
        }
    }
}

/** The ways into the screen where food is written down. */
class Eat(
    val start: (LocalDate, Meal?) -> Unit = { _, _ -> },
    val correct: (LocalDate, Entry) -> Unit = { _, _ -> },
    /** Before eating it: does it fit? */
    val look: (LocalDate, Meal) -> Unit = { _, _ -> },
)

/** What was eaten and what is planned in a meal, with what can be done about it. */
@Composable
private fun MealBody(meal: Meal, day: DayView, future: Boolean, open: (Open) -> Unit) {
    val entries = day.entries.filter { it.meal == meal }
    val waiting = day.plan.filter { it.meal == meal && it.status == PlanStatus.PENDING }
    if (entries.isEmpty() && waiting.isEmpty()) Small(stringResource(R.string.nothing_logged), Modifier.padding(top = 4.dp))
    for (e in entries) EntryRow(e) { open(Open.Edit(e)) }
    if (entries.isNotEmpty() && waiting.isNotEmpty()) HorizontalDivider(Modifier.padding(vertical = 4.dp))
    for (p in waiting) PlanRow(p)
    AwayRoom(day, meal)
    if (future) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton({ open(Open.Change(meal)) }, enabled = !day.unsent(meal)) {
                Text(stringResource(if (waiting.isEmpty()) R.string.plan_something else R.string.change_plan))
            }
            TextButton({ open(Open.Away(meal)) }, enabled = !day.unsent(meal)) { Text(stringResource(day.awayLabel(meal))) }
        }
        if (day.unsent(meal)) Small(stringResource(R.string.change_unsent))
    } else if (day.unsent(meal)) {
        Small(stringResource(R.string.change_unsent))
    } else {
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), Arrangement.spacedBy(8.dp, Alignment.End)) {
            TextButton({ open(Open.Add(meal)) }) { Text(stringResource(R.string.add_food)) }
            if (waiting.any { it.productId != null }) {
                FilledTonalButton({ open(Open.Weigh(meal)) }) { Text(stringResource(R.string.weigh)) }
            }
        }
    }
}

@Composable
private fun DayBar(
    title: String,
    onPrevious: (() -> Unit)?,
    onNext: (() -> Unit)?,
    onToday: (() -> Unit)?,
    onAccount: () -> Unit,
) = Row(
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
    AccountButton(onAccount)
}

@Composable
private fun Summary(day: DayView, future: Boolean, onType: (DayTypeName) -> Unit) = Section {
    // Of a day ahead there is only its plan to add up.
    val figure = if (future) day::closing else day::total
    val kcal = figure("kcal")
    val target = day.target?.kcal
    TypeRow(day, onType)
    if (kcal != null && target != null) {
        val left = target - kcal
        val text = if (left >= 0) R.string.kcal_left else R.string.kcal_over
        Text(
            stringResource(text, kotlin.math.abs(left).shown()),
            style = MaterialTheme.typography.headlineMedium,
            fontWeight = FontWeight.SemiBold,
        )
        Meter(kcal, target, Modifier.padding(vertical = 8.dp), over = left < 0)
    } else {
        Text(stringResource(R.string.kcal, (kcal ?: 0.0).shown()), style = MaterialTheme.typography.headlineMedium)
    }
    Protein(day, figure("protein_g"))
    Figures(day, figure)
    val uncounted = day.uncounted()
    if (future && uncounted.isNotEmpty()) {
        Small(stringResource(R.string.uncounted, uncounted.map { stringResource(it.label) }.joinToString()), Modifier.padding(top = 8.dp))
    }
}

/** What the glass leaves out. */
@Composable
fun Details(day: DayView, onType: (DayTypeName) -> Unit) = Section {
    TypeRow(day, onType)
    Figures(day)
}

@Composable
private fun TypeRow(day: DayView, onType: (DayTypeName) -> Unit) = Row(verticalAlignment = Alignment.CenterVertically) {
    DayTypeChip(day.dayType.effective, onType)
    if (day.provisional) Small(stringResource(R.string.provisional), Modifier.padding(start = 12.dp))
}

@Composable
private fun Figures(day: DayView, figure: (String) -> Double? = day::total) {
    val kcal = figure("kcal")
    val target = day.target?.kcal
    val fat = figure("fat_g")
    val carbs = figure("carbs_g")
    val ceiling = day.target?.proteinGMax
    val lines = listOfNotNull(
        when {
            target == null -> stringResource(R.string.no_target)
            kcal != null -> stringResource(R.string.kcal_of, kcal.shown(), target.shown())
            else -> null
        },
        if (fat != null && carbs != null) stringResource(R.string.fat_and_carbs, fat.shown(), carbs.shown()) else null,
        ceiling?.takeIf { (figure("protein_g") ?: 0.0) > it }?.let { stringResource(R.string.protein_over, it.shown()) },
        day.energySplit.estimated.takeIf { it > 0 }?.let { stringResource(R.string.estimated_share, it.shown()) },
        stringResource(R.string.unknown_values)
            .takeIf { listOf("kcal", "protein_g").any { (day.totals[it]?.coveragePct ?: 100.0) < 100 } },
    )
    for (line in lines) Small(line, Modifier.padding(top = 4.dp))
}

@Composable
private fun Protein(day: DayView, eaten: Double?) {
    if (eaten == null) return
    val target = day.target?.proteinG
    val ceiling = day.target?.proteinGMax
    Row(Modifier.fillMaxWidth().padding(top = 16.dp, bottom = 6.dp), Arrangement.SpaceBetween) {
        // From the rounded figures beside it, so the three add up.
        val left = target?.let { it.roundToInt() - eaten.roundToInt() }
        val title = when {
            left == null -> stringResource(R.string.protein)
            left > 0 -> stringResource(R.string.protein_left, left.toDouble().shown())
            else -> stringResource(R.string.protein_reached)
        }
        Text(title, style = MaterialTheme.typography.titleSmall)
        val text = target?.let { stringResource(R.string.of_target, eaten.shown(), it.shown()) }
            ?: stringResource(R.string.grams, eaten.shown())
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
    if (target != null) {
        val over = ceiling != null && eaten > ceiling
        Meter(eaten, target, over = over)
    }
}

@Composable
internal fun DayTypeChip(type: DayTypeName?, onType: (DayTypeName) -> Unit) = Box {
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
private fun WeighInCard(day: DayView, onFix: (WeighIn) -> Unit, onChoose: (Int) -> Unit) {
    val counting = day.weighIns.find { it.countsForDay }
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
        if (counting != null) TextButton({ onFix(counting) }) { Text(stringResource(R.string.correct_weigh_in)) }
    }
}

@Composable
fun EntryRow(entry: Entry, onEdit: () -> Unit) = Row(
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
        val shown = item.preparedQuantity ?: item.quantity
        if (shown != null && item.unit != null) {
            Small(listOfNotNull(amount(shown, item.unit), item.preparedG?.let { amount(it, "g") }).joinToString(" · "))
        }
    }
    item.expected("kcal")?.let { Small(stringResource(R.string.kcal, it.shown())) }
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
