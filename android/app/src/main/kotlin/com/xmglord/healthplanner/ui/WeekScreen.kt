package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MealSlot
import com.xmglord.healthplanner.api.NoteRule
import com.xmglord.healthplanner.api.ProposedDay
import com.xmglord.healthplanner.api.RuleKind
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.data.needs
import com.xmglord.healthplanner.data.withPending
import com.xmglord.healthplanner.domain.shoppingList
import java.time.LocalDate

private const val NOTE_LENGTH = 500
private val OUTSIDE = listOf(Meal.BREAKFAST, Meal.LUNCH, Meal.DINNER)

/** Three steps: how the week comes, the week itself, and what of it is in the pantry. */
@Composable
fun WeekScreen(state: WeekState, snapshot: Snapshot, today: LocalDate, actions: PlannerActions, diet: DietState = DietState()) {
    val week = actions.week
    val back = { if (state.step == WeekStep.DAYS) week.leave() else week.goTo(WeekStep.entries[state.step.ordinal - 1]) }
    BackHandler(onBack = back)
    var open by remember { mutableStateOf<Pair<LocalDate, Meal>?>(null) }
    val title = when (state.step) {
        WeekStep.DAYS -> R.string.week_days_title
        WeekStep.WEEK -> R.string.week_yours
        WeekStep.HAVE -> R.string.week_have_title
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(back) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
        Text(stringResource(title), Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge)
    }
    Steps(state.step.ordinal + 1)
    if (state.waiting != null) LinearProgressIndicator(Modifier.fillMaxWidth())
    state.problem?.let {
        Text(stringResource(it.text), Modifier.padding(horizontal = 20.dp, vertical = 8.dp), color = MaterialTheme.colorScheme.tertiary)
    }
    // Each step starts at its top, and keeps its own place while it is open.
    val place = key(state.step) { rememberLazyListState() }
    LazyColumn(state = place, contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        when (state.step) {
            WeekStep.DAYS -> daysStep(state, today, week)
            WeekStep.WEEK -> weekStep(state, today, week) { day, meal -> open = day to meal }
            WeekStep.HAVE -> haveStep(state, snapshot, actions)
        }
    }
    val (day, meal) = open ?: return
    val shown = state.week?.days?.find { it.day == day } ?: return
    Sheet("${stringResource(meal.label)}, ${day.relativeTo(today)}", { open = null }) {
        val slot = shown.meals.single { it.meal == meal }
        val done = { open = null }
        SwapMeal(shown, slot, state, week, done)
        if (!slot.out) {
            DisposableEffect(Unit) { onDispose { actions.diet.leaveMeal() } }
            val others = shown.meals.filter { it.meal != meal }.flatMap { it.chosen?.lines.orEmpty() }.map { it.productId }.distinct()
            val foods = slot.chosen?.lines.orEmpty().map { Food(it.productId, it.name) }
            MealChoices(Slot(day, meal, shown.room(meal), others), foods, snapshot, diet, actions.diet, past = false) { chosen, fromAi ->
                week.swap(day, meal, chosen, fromAi)
                done()
            }
        }
    }
}

@Composable
private fun Steps(now: Int) {
    val said = stringResource(R.string.week_step, now)
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 4.dp).semantics { contentDescription = said },
        Arrangement.spacedBy(6.dp),
    ) {
        for (n in 1..WeekStep.entries.size) {
            val colors = MaterialTheme.colorScheme
            Box(Modifier.weight(1f).height(5.dp).clip(CircleShape).background(if (n <= now) colors.primary else colors.surfaceContainerHighest))
        }
    }
}

// How the week comes ------------------------------------------------------------------------------

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.daysStep(state: WeekState, today: LocalDate, week: WeekActions) {
    item { Small(stringResource(R.string.week_days_hint)) }
    items(state.days, key = { it.day.toString() }) { choice ->
        DayChoiceCard(choice, state.asked().find { it.day == choice.day }?.type ?: choice.type, today, week)
    }
    item { NoteCard(state, today, week) }
    item {
        val any = state.days.any { it.included }
        if (!any) Small(stringResource(R.string.week_pick_days))
        BigButton(stringResource(R.string.week_build), enabled = any && state.waiting == null, onClick = week::propose)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DayChoiceCard(choice: DayChoice, type: DayTypeName, today: LocalDate, week: WeekActions) = Section {
    val name = choice.day.relativeTo(today)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(name, style = MaterialTheme.typography.titleMedium)
            if (!choice.included) Small(stringResource(R.string.week_already))
        }
        val label = stringResource(R.string.week_include, name)
        Switch(choice.included, { week.choose(choice.copy(included = it)) }, Modifier.semantics { contentDescription = label })
    }
    if (!choice.included) return@Section
    DayTypeChip(type) { week.choose(choice.copy(type = it)) }
    Small(stringResource(R.string.week_out), Modifier.padding(top = 8.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (m in OUTSIDE) {
            val on = m in choice.out
            FilterChip(on, { week.choose(choice.copy(out = if (on) choice.out - m else choice.out + m)) }, { Text(stringResource(m.label)) })
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NoteCard(state: WeekState, today: LocalDate, week: WeekActions) = Section {
    var note by rememberSaveable { mutableStateOf(state.readNote) }
    CardTitle(stringResource(R.string.week_note))
    OutlinedTextField(
        note,
        { note = it.take(NOTE_LENGTH) },
        Modifier.fillMaxWidth().padding(top = 8.dp),
        placeholder = { Text(stringResource(R.string.week_note_example)) },
    )
    val unread = note.isNotBlank() && note.trim() != state.readNote
    if (unread) {
        AiButton(stringResource(R.string.week_read_note), enabled = state.waiting == null && state.days.any { it.included }) { week.readNote(note.trim()) }
        Small(stringResource(R.string.week_note_unread), Modifier.padding(top = 4.dp))
    }
    if (state.rules.isNotEmpty()) {
        AiTag(stringResource(R.string.week_understood), Modifier.padding(top = 12.dp))
        for (rule in state.rules) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                val text = rule.shown(today)
                Text(text, Modifier.weight(1f))
                IconButton({ week.dropRule(rule) }) {
                    Icon(painterResource(R.drawable.ic_close), stringResource(R.string.take_off, text))
                }
            }
        }
    }
    if (state.notUnderstood.isNotEmpty()) {
        Small(
            stringResource(R.string.week_not_understood, state.notUnderstood.joinToString("; ")),
            Modifier.padding(top = 8.dp),
            MaterialTheme.colorScheme.tertiary,
        )
    }
}

@Composable
private fun NoteRule.shown(today: LocalDate): String {
    val on = days.map { it.relativeTo(today) }.joinToString(", ")
    return when (kind) {
        RuleKind.EAT_OUT -> stringResource(R.string.rule_out, meals.map { stringResource(it.label) }.joinToString(", "), on)
        RuleKind.DAY_TYPE -> stringResource(R.string.rule_type, on, stringResource(dayType.label))
        RuleKind.WANT -> if (days.isNotEmpty()) stringResource(R.string.rule_type, on, words) else if (times == 1) stringResource(R.string.rule_want_once, words) else stringResource(R.string.rule_want, words, times)
        RuleKind.AVOID -> stringResource(R.string.rule_avoid, words)
    }
}

// The week ----------------------------------------------------------------------------------------

private fun LazyListScope.weekStep(state: WeekState, today: LocalDate, week: WeekActions, open: (LocalDate, Meal) -> Unit) {
    item { Small(stringResource(R.string.week_tap)) }
    items(state.week?.days.orEmpty(), key = { it.day.toString() }) { ProposedDayCard(it, today, open) }
    item { BigButton(stringResource(R.string.week_like), enabled = state.waiting == null) { week.goTo(WeekStep.HAVE) } }
}

@Composable
private fun ProposedDayCard(day: ProposedDay, today: LocalDate, open: (LocalDate, Meal) -> Unit) = Section {
    Text(day.day.relativeTo(today), style = MaterialTheme.typography.titleMedium)
    val target = day.target.kcal ?: 0.0
    Small(
        "${stringResource(day.type.label)} · ${stringResource(R.string.kcal_of, day.kcal().shown(), target.shown())} · " +
            stringResource(R.string.week_protein, day.proteinG().shown()),
    )
    for (slot in day.meals) {
        HorizontalDivider(Modifier.padding(top = 8.dp))
        Row(
            Modifier.fillMaxWidth().clickable { open(day.day, slot.meal) }.heightIn(min = 56.dp).padding(top = 8.dp),
            Arrangement.spacedBy(10.dp),
            Alignment.CenterVertically,
        ) {
            Box(Modifier.width(6.dp).height(36.dp).clip(RoundedCornerShape(3.dp)).background(slot.meal.color))
            Column(Modifier.weight(1f)) {
                Small(stringResource(slot.meal.label), color = slot.meal.color)
                Text(
                    when {
                        slot.out -> stringResource(R.string.week_eat_out)
                        slot.chosen == null -> stringResource(R.string.week_nothing_fits)
                        else -> slot.chosen.lines.joinToString(", ") { it.name }
                    },
                )
                if (slot.fromAi) AiTag(stringResource(R.string.ai_idea), Modifier.padding(top = 4.dp))
            }
            slot.chosen?.let { Small(stringResource(R.string.kcal, it.kcal.shown())) }
        }
    }
}

/** Other ways to fill a meal: what code found first, and a model only if it is asked. */
@Composable
fun ColumnScope.SwapMeal(day: ProposedDay, slot: MealSlot, state: WeekState, week: WeekActions, onDone: () -> Unit) {
    if (slot.out) {
        Text(stringResource(R.string.week_eat_out))
        Small(stringResource(R.string.week_free, day.freeKcal.shown()))
        BigButton(stringResource(R.string.week_eat_in), enabled = state.waiting == null) {
            week.eatIn(day.day, slot.meal)
            onDone()
        }
        return
    }
    slot.chosen?.let {
        Composition(it)
        HorizontalDivider(Modifier.padding(vertical = 12.dp))
    }
    val others = day.kcal() - (slot.chosen?.kcal ?: 0.0)

    @Composable
    fun Option(meal: WeekMeal, fromAi: Boolean) {
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable {
                week.swap(day.day, slot.meal, meal, fromAi)
                onDone()
            }.padding(vertical = 10.dp),
        ) {
            if (fromAi) AiTag(stringResource(R.string.ai_idea), Modifier.padding(bottom = 4.dp))
            Text(meal.lines.joinToString(", ") { it.name })
            Small(stringResource(R.string.week_option, meal.kcal.shown(), (others + meal.kcal).shown()))
        }
        HorizontalDivider()
    }
    if (slot.options.isNotEmpty()) CardTitle(stringResource(R.string.week_change_for))
    for (o in slot.options) Option(o, fromAi = false)
    for (o in state.ideas[day.day to slot.meal].orEmpty()) if (o != slot.chosen) Option(o, fromAi = true)
    if (state.waiting == WeekWait.IDEA) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
    state.problem?.let { Text(stringResource(it.text), Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.tertiary) }
    AiButton(stringResource(R.string.week_new_idea), enabled = state.waiting == null) { week.idea(day.day, slot.meal) }
    if (slot.meal in OUTSIDE) {
        OutlinedButton(
            {
                week.eatOut(day.day, slot.meal)
                onDone()
            },
            Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp),
        ) { Text(stringResource(R.string.week_eat_out)) }
    }
}

@Composable
private fun Composition(meal: WeekMeal) {
    for (line in meal.lines) {
        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), Arrangement.spacedBy(12.dp)) {
            Text(line.name, Modifier.weight(1f))
            Small(amount(line.quantity, line.unit))
        }
    }
}

// What there is -----------------------------------------------------------------------------------

private fun LazyListScope.haveStep(state: WeekState, snapshot: Snapshot, actions: PlannerActions) = item {
    val out = stringResource(R.string.week_eat_out)
    val week = state.week ?: return@item
    val used = week.days.flatMap { d -> d.meals.flatMap { it.chosen?.lines.orEmpty() } }.map { it.productId }.toSet()
    // The plan with this week in it: what the other days need of the same food counts too.
    val needs = remember(snapshot, week) { snapshot.withPending(listOf(week.asWrite(out, key = "draft"))).needs().orEmpty() }
        .filter { it.key.id in used }.sortedBy { it.key.name.lowercase() }
    val short = shoppingList(needs).associateBy { it.key.id }
    var chosen by rememberSaveable { mutableStateOf<Int?>(null) }
    var more by rememberSaveable { mutableStateOf(false) }
    var added by rememberSaveable { mutableStateOf(false) }
    val before = remember { snapshot.stock }
    LaunchedEffect(snapshot.stock) { if (snapshot.stock != before) added = true }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Small(stringResource(R.string.week_have_hint))
        Section {
            for (n in needs) {
                Column(Modifier.fillMaxWidth().clickable { chosen = n.key.id }.heightIn(min = 56.dp).padding(vertical = 8.dp)) {
                    Text(n.key.name)
                    Small(stringResource(R.string.week_uses, amount(n.planned, n.key.unit), amount(n.onHand, n.key.unit)))
                    short[n.key.id]?.let {
                        Small(
                            listOfNotNull(
                                stringResource(R.string.week_to_buy, amount(it.short, n.key.unit)),
                                it.packagesToBuy?.let { p -> amount(p.toDouble(), "package") },
                            ).joinToString(" · "),
                            color = MaterialTheme.colorScheme.tertiary,
                        )
                    }
                }
                HorizontalDivider()
            }
        }
        OutlinedButton({ more = true }, Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text(stringResource(R.string.week_have_more)) }
        if (added) {
            TextButton(actions.week::propose, enabled = state.waiting == null) { Text(stringResource(R.string.week_build_again)) }
        }
        BigButton(stringResource(R.string.week_accept), enabled = state.waiting == null) { actions.week.accept(out) }
    }
    if (more || chosen != null) {
        val product = snapshot.products.find { it.id == chosen }
        val close = {
            more = false
            chosen = null
        }
        Sheet(product?.name ?: stringResource(R.string.week_have_more), close) {
            if (product == null) ProductSearch(snapshot.products, snapshot.timesEaten()) { chosen = it.id } else PantryForm(product, snapshot, actions, close)
        }
    }
}
