package com.xmglord.healthplanner.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.data.Adjustment
import com.xmglord.healthplanner.data.adjustment
import com.xmglord.healthplanner.data.eatenKcal
import com.xmglord.healthplanner.data.firstPlan
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.pendingKcal
import com.xmglord.healthplanner.data.room
import com.xmglord.healthplanner.data.uncounted
import kotlin.math.abs
import kotlin.math.floor

/** Under this, going over the target is rounding and not worth a question. */
private const val WORTH_ADJUSTING_KCAL = 50.0

/** What is being tried in the glass; its energy is null while nothing is typed. */
data class Craving(val kcal: Double? = null)

/** What was eaten lately, the last first: extras are often the same ones. */
fun Snapshot.past(): List<Entry> = days.flatMap { it.entries }.sortedByDescending { it.loggedAt }

/** Today, around one question: does a craving fit? (requirements §9.6). */
fun LazyListScope.todayItems(
    day: DayView,
    snapshot: Snapshot,
    actions: PlannerActions,
    craving: Craving?,
    onCraving: (Craving?) -> Unit,
    open: (Open) -> Unit,
) {
    val order = snapshot.mealOrder(day)
    val room = day.room()
    item(key = "hero") {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Hero(day, order, craving, onCraving)
            if (craving == null && room != null && !day.closed) AdjustCard(day, order, -room, actions)
        }
    }
    if (craving != null && room != null) {
        item(key = "craving") {
            CravingCard(day, snapshot, order, room, actions, { onCraving(Craving(it)) }) { onCraving(null) }
        }
    }
    if (day.weighIns.isEmpty() && !day.closed) {
        item(key = "weigh_in") { Section { QuickWeighIn({ open(Open.NewWeighIn) }, actions::weighIn) } }
    }
    item(key = "meals") { Meals(day, order, actions, open) }
    item(key = "details") { Details(day) { actions.setDayType(day.day, it) } }
}

// The glass ---------------------------------------------------------------------------------------

@Composable
private fun Hero(day: DayView, order: List<Meal>, craving: Craving?, onCraving: (Craving?) -> Unit) {
    val hero = if (MaterialTheme.colorScheme.surface.luminance() > 0.5f) HeroLight else HeroDark
    val layers = day.layers(order, craving?.kcal)
    val eaten = day.total("kcal") ?: 0.0
    val target = day.target?.kcal
    Surface(Modifier.fillMaxWidth(), RoundedCornerShape(28.dp), color = hero, contentColor = Color.White) {
        Row(Modifier.padding(16.dp), Arrangement.spacedBy(16.dp), Alignment.Bottom) {
            Glass(layers, target ?: maxOf(layers.sumOf { it.kcal }, 1.0), hero, Modifier.width(128.dp))
            Column(Modifier.weight(1f)) {
                val left = target?.minus(eaten)
                val title = when {
                    left == null -> R.string.eaten_now
                    left >= 0 -> R.string.left_now
                    else -> R.string.over_now
                }
                Text(stringResource(title))
                Text(
                    abs(left ?: eaten).shown(),
                    autoSize = TextAutoSize.StepBased(28.sp, 58.sp),
                    fontWeight = FontWeight.Black,
                    maxLines = 1,
                )
                Text(stringResource(R.string.unit_kcal))
                val room = day.room()
                if (room != null && !day.closed) FitBox(room, day.uncounted(), craving != null) { onCraving(if (craving == null) Craving() else null) }
                HeroProtein(day)
            }
        }
    }
}

@Composable
private fun FitBox(room: Double, uncounted: List<Meal>, trying: Boolean, onTry: () -> Unit) = Surface(
    onTry,
    Modifier.fillMaxWidth().padding(top = 12.dp),
    shape = RoundedCornerShape(16.dp),
    color = Meal.SNACK.color,
    contentColor = MealInk,
) {
    Column(Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
        val fits = room >= 0
        val style = MaterialTheme.typography.bodyMedium
        Text(stringResource(if (fits) R.string.fits else R.string.fits_not), style = style)
        Text(
            stringResource(R.string.kcal, abs(room).shown()),
            style = MaterialTheme.typography.titleLarge,
            fontWeight = FontWeight.Black,
        )
        if (fits) Text(stringResource(R.string.fits_after), style = style)
        if (uncounted.isNotEmpty()) {
            val meals = uncounted.map { stringResource(it.label) }.joinToString()
            Text(stringResource(R.string.uncounted, meals), style = style, fontWeight = FontWeight.Bold)
        }
        Text(
            stringResource(if (trying) R.string.close else R.string.try_one),
            Modifier.padding(top = 6.dp),
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.Bold,
            textDecoration = TextDecoration.Underline,
        )
    }
}

@Composable
private fun HeroProtein(day: DayView) {
    val eaten = day.total("protein_g") ?: return
    val target = day.target?.proteinG ?: return
    Text(
        stringResource(R.string.protein_of, eaten.shown(), target.shown()),
        Modifier.padding(top = 12.dp, bottom = 6.dp),
        style = MaterialTheme.typography.bodyMedium,
    )
    LinearProgressIndicator(
        { if (target > 0) (eaten / target).coerceIn(0.0, 1.0).toFloat() else 0f },
        Modifier.fillMaxWidth(),
        color = Color.White,
        trackColor = Color.White.copy(alpha = 0.2f),
        drawStopIndicator = {},
    )
}

// A craving ---------------------------------------------------------------------------------------

@Composable
private fun CravingCard(
    day: DayView,
    snapshot: Snapshot,
    order: List<Meal>,
    room: Double,
    actions: PlannerActions,
    onTry: (Double?) -> Unit,
    onClose: () -> Unit,
) = Surface(
    Modifier.fillMaxWidth(),
    shape = RoundedCornerShape(22.dp),
    color = MaterialTheme.colorScheme.surfaceContainerLow,
    border = BorderStroke(3.dp, Meal.SNACK.color),
) {
    Column(Modifier.padding(16.dp)) {
        CardTitle(stringResource(R.string.craving_title))
        fun eat(item: IntakeItem, adjustment: Adjustment?) {
            onClose()
            actions.logFood(day.day, Meal.SNACK, item)
            adjustment?.let { actions.adjustPlan(day.day, it.lines) }
        }
        FoodForm(snapshot.products, snapshot.past().filter { it.meal == Meal.SNACK }, "") { draft ->
            LaunchedEffect(draft.kcal) { onTry(draft.kcal) }
            verdict(draft, room) { day.adjustment(it, order) }?.let { over ->
                CravingOver(over, { draft.item?.let { eat(it, over) } }) { draft.item?.let { eat(it, null) } }
            } ?: BigButton(stringResource(R.string.craving_eat), enabled = draft.item != null) {
                draft.item?.let { eat(it, null) }
            }
        }
        TextButton(onClose, Modifier.fillMaxWidth()) { Text(stringResource(R.string.close)) }
    }
}

/** Says whether it fits. When it does not, returns what the plan would go down to. */
@Composable
private fun ColumnScope.verdict(draft: Draft, room: Double, adjust: (Double) -> Adjustment): Adjustment? {
    val kcal = draft.kcal
    val most = draft.kcalPerUnit?.takeIf { it > 0 }?.let { floor(room / it + 1e-9) }
    val upTo = when {
        most == null -> null
        most >= 1 -> stringResource(R.string.craving_up_to, amount(most, draft.unit))
        else -> stringResource(R.string.craving_none)
    }
    val text = when {
        draft.item == null -> upTo
        kcal == null -> stringResource(R.string.craving_unknown)
        kcal <= room -> stringResource(R.string.craving_fits, (room - kcal).shown())
        else -> listOfNotNull(
            stringResource(R.string.craving_over, (kcal - room).shown()),
            upTo.takeIf { most != null && most >= 1 },
        ).joinToString(" ")
    }
    if (text != null) {
        Text(
            text,
            Modifier.padding(top = 12.dp),
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.Bold,
        )
    }
    return if (draft.item != null && kcal != null && kcal > room) adjust(kcal - room) else null
}

@Composable
private fun ColumnScope.CravingOver(over: Adjustment, onAdjust: () -> Unit, onAnyway: () -> Unit) {
    if (over.changes.isEmpty()) {
        Text(stringResource(R.string.adjust_nothing), Modifier.padding(top = 8.dp))
        BigButton(stringResource(R.string.craving_eat), onClick = onAnyway)
        return
    }
    Text(stringResource(R.string.adjust_if), Modifier.padding(top = 8.dp))
    Changes(over)
    BigButton(stringResource(R.string.craving_eat_adjust), onClick = onAdjust)
    OutlinedButton(onAnyway, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp)) {
        Text(stringResource(R.string.craving_eat_anyway))
    }
}

// The plan after eating more ----------------------------------------------------------------------

/** Asks once per amount: leaving it as it is holds until the day goes further over. */
@Composable
private fun AdjustCard(day: DayView, order: List<Meal>, excess: Double, actions: PlannerActions) {
    var accepted by rememberSaveable(day.day.toString()) { mutableStateOf(0.0) }
    if (excess < accepted + WORTH_ADJUSTING_KCAL) return
    val adjustment = day.adjustment(excess, order)
    if (adjustment.changes.isEmpty()) return
    Section {
        CardTitle(stringResource(R.string.adjust_title, excess.shown()))
        Text(stringResource(R.string.adjust_to))
        Changes(adjustment)
        BigButton(stringResource(R.string.adjust)) { actions.adjustPlan(day.day, adjustment.lines) }
        TextButton({ accepted = excess }, Modifier.fillMaxWidth()) { Text(stringResource(R.string.leave_it)) }
    }
}

@Composable
private fun Changes(adjustment: Adjustment) {
    for ((meal, changes) in adjustment.changes.groupBy { it.item.meal }) {
        Text(
            stringResource(meal.label),
            Modifier.padding(top = 8.dp),
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.Bold,
        )
        for (c in changes) {
            val unit = c.item.unit.orEmpty()
            Text(
                stringResource(
                    R.string.adjust_line,
                    c.item.productName.orEmpty(),
                    amount(c.item.quantity ?: 0.0, unit),
                    amount(c.to, unit),
                ),
            )
        }
    }
    if (adjustment.leftKcal >= 1) {
        Text(stringResource(R.string.adjust_left, adjustment.leftKcal.shown()), Modifier.padding(top = 8.dp))
    }
}

// The meals ---------------------------------------------------------------------------------------

/** One meal open at a time. The day starts with the first one open, ready to be weighed. */
@Composable
private fun Meals(day: DayView, order: List<Meal>, actions: PlannerActions, open: (Open) -> Unit) {
    val first = order.firstOrNull { day.mealState(it) != null }
        ?.takeIf { day.entries.isEmpty() && !day.closed && day.mealState(it) == MealState.TO_WEIGH }
    var opened by rememberSaveable(day.day.toString()) { mutableStateOf(first) }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        val shown = order.filter { day.mealState(it) != null }
        if (shown.isEmpty()) {
            Section {
                CardTitle(stringResource(R.string.no_plan))
                Small(stringResource(R.string.no_plan_body))
            }
        }
        for (meal in shown) {
            MealCard(meal, day, meal == opened, { opened = if (opened == meal) null else meal }, actions, open)
        }
        OutlinedButton({ open(Open.Add(null)) }, Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
            Text(stringResource(R.string.something_else))
        }
    }
}

@Composable
private fun MealCard(
    meal: Meal,
    day: DayView,
    expanded: Boolean,
    onToggle: () -> Unit,
    actions: PlannerActions,
    open: (Open) -> Unit,
) {
    val state = day.mealState(meal) ?: return
    val solid = state == MealState.DONE || state == MealState.READY
    val colors = MaterialTheme.colorScheme
    val card = @Composable {
        Surface(
            Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(22.dp),
            color = if (solid) meal.color else meal.color.copy(alpha = 0.28f).compositeOver(colors.surfaceContainerLow),
            contentColor = if (solid) MealInk else colors.onSurface,
        ) {
            Column(Modifier.padding(horizontal = 16.dp)) {
                Row(
                    Modifier.fillMaxWidth().clickable(onClick = onToggle).heightIn(min = 64.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                        CardTitle(stringResource(meal.label))
                        Text(stringResource(state.label), style = MaterialTheme.typography.bodyMedium)
                    }
                    val kcal = day.eatenKcal(meal) + day.pendingKcal(meal)
                    if (kcal > 0) Text(stringResource(R.string.kcal, kcal.shown()), fontWeight = FontWeight.Bold)
                }
                val ready = day.pending(meal).takeIf { state == MealState.READY }?.eatenAsReady()
                if (ready != null && !day.closed) {
                    BigButton(stringResource(R.string.eat_ready), Modifier.padding(bottom = 12.dp)) {
                        actions.confirmMeal(day.day, meal, ready)
                    }
                }
                if (expanded) {
                    Column(Modifier.padding(bottom = 12.dp)) { MealInside(meal, day, state, onToggle, actions, open) }
                }
            }
        }
    }
    if (solid) {
        OnMeal(card)
    } else {
        MaterialTheme(colors.copy(primary = colors.onSurface, onPrimary = colors.surface), content = card)
    }
}

@Composable
private fun ColumnScope.MealInside(
    meal: Meal,
    day: DayView,
    state: MealState,
    onDone: () -> Unit,
    actions: PlannerActions,
    open: (Open) -> Unit,
) {
    val waiting = day.pending(meal)
    val entries = day.entries.filter { it.meal == meal }
    for (e in entries) EntryRow(e) { open(Open.Edit(e)) }
    when (state) {
        MealState.TO_WEIGH -> {
            WeighMealForm(
                waiting,
                { lines ->
                    onDone()
                    actions.prepareMeal(day.day, meal, lines)
                },
            ) { lines ->
                onDone()
                actions.confirmMeal(day.day, meal, lines)
            }
            val first = day.firstPlan(meal)
            if (first.isNotEmpty()) {
                TextButton({ actions.adjustPlan(day.day, first) }) { Text(stringResource(R.string.first_plan)) }
            }
        }
        MealState.READY -> {
            for (item in waiting) PlanRow(item)
            TextButton({ open(Open.Weigh(meal)) }) { Text(stringResource(R.string.weigh_again)) }
        }
        MealState.TO_LOG -> {
            for (item in day.plan.filter { it.meal == meal && it.status == PlanStatus.PENDING }) PlanRow(item)
            BigButton(stringResource(R.string.log_what)) { open(Open.Add(meal)) }
        }
        MealState.DONE -> {
            val planned = entries.filter { it.planItemId != null }
            if (planned.isNotEmpty() && !day.closed) {
                TextButton(
                    {
                        onDone()
                        actions.notEatenYet(day.day, planned)
                    },
                ) { Text(stringResource(R.string.not_eaten_yet)) }
            }
        }
    }
    if (state != MealState.TO_LOG) {
        TextButton({ open(Open.Add(meal)) }) { Text(stringResource(R.string.add_food)) }
    }
}

@Composable
private fun CardTitle(text: String) = Text(
    text,
    Modifier.semantics { heading() },
    style = MaterialTheme.typography.titleLarge,
    fontWeight = FontWeight.ExtraBold,
)

@Composable
private fun BigButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) =
    Button(onClick, modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 54.dp), enabled) {
        Text(text, style = MaterialTheme.typography.titleMedium)
    }
