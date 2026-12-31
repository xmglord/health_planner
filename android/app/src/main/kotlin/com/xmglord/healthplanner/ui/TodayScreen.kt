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
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.data.Adjustment
import com.xmglord.healthplanner.data.adjustment
import com.xmglord.healthplanner.data.closing
import com.xmglord.healthplanner.data.eatenKcal
import com.xmglord.healthplanner.data.firstPlan
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.pendingKcal
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.data.overProteinG
import com.xmglord.healthplanner.data.room
import com.xmglord.healthplanner.data.treats
import com.xmglord.healthplanner.data.uncounted
import java.util.UUID
import kotlin.math.abs
import kotlin.math.floor

/** Under this, going over the target is rounding and not worth a question. */
private const val WORTH_ADJUSTING_KCAL = 50.0
private const val WORTH_ADJUSTING_PROTEIN_G = 10.0

/** What is being tried in the glass; its energy is null while nothing is typed. */
data class Craving(val kcal: Double? = null, val id: String = UUID.randomUUID().toString())

/** Each try has its own [Craving.id], so a new one does not start with what was typed in the last. */
val CravingSaver: Saver<Craving?, Any> =
    listSaver({ c -> if (c == null) emptyList() else listOf(c.id, c.kcal) }, { Craving(it[1] as Double?, it[0] as String) })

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
            Hero(day, order, craving, { actions.fillDay(day.day) }, onCraving)
            if (craving == null && room != null && !day.closed) AdjustCard(day, order, -room, snapshot.treats(), actions)
        }
    }
    if (craving != null && room != null) {
        item(key = "craving ${craving.id}") {
            CravingCard(day, snapshot, order, room, actions, { onCraving(craving.copy(kcal = it)) }) { onCraving(null) }
        }
    }
    if (day.weighIns.isEmpty() && !day.closed) {
        item(key = "weigh_in") {
            OutlinedButton({ open(Open.NewWeighIn) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                Text(stringResource(R.string.log_weight))
            }
        }
    }
    item(key = "meals") { Meals(day, order, actions, open) }
    item(key = "details") { Details(day) { actions.setDayType(day.day, it) } }
}

// The ring ----------------------------------------------------------------------------------------

@Composable
private fun Hero(day: DayView, order: List<Meal>, craving: Craving?, onFill: () -> Unit, onCraving: (Craving?) -> Unit) = Section {
    val layers = day.layers(order, craving?.kcal)
    val eaten = day.total("kcal") ?: 0.0
    val target = day.target?.kcal
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
        Ring(layers, target, target?.minus(eaten), eaten)
        Column(Modifier.weight(1f)) {
            if (target != null) {
                Small(stringResource(R.string.goal))
                Text(stringResource(R.string.kcal, target.shown()), style = MaterialTheme.typography.titleLarge)
            }
            HeroProtein(day)
        }
    }
    MealKey(layers, Modifier.padding(top = 12.dp))
    val room = day.room()
    val closing = day.closing("kcal")
    if (closing != null && closing > eaten && !day.closed) {
        Text(stringResource(R.string.kcal_closing, closing.shown()), Modifier.padding(top = 12.dp), style = MaterialTheme.typography.bodyMedium)
    }
    if (craving == null) FillButton(day, onFill)
    if (room != null && !day.closed) {
        FitButton(room, craving != null) { onCraving(if (craving == null) Craving() else null) }
        val uncounted = day.uncounted()
        if (uncounted.isNotEmpty()) {
            val meals = uncounted.map { stringResource(it.label) }.joinToString()
            Small(stringResource(R.string.uncounted, meals), Modifier.padding(top = 8.dp), MaterialTheme.colorScheme.onSurface)
        }
    }
}

/** The answer to the question of the afternoon; touching it tries one. */
@Composable
private fun FitButton(room: Double, trying: Boolean, onTry: () -> Unit) {
    val action = stringResource(if (trying) R.string.close else R.string.try_one)
    Surface(
        Modifier.fillMaxWidth().padding(top = 14.dp).clip(RoundedCornerShape(17.dp))
            .clickable(onClickLabel = action, role = Role.Button, onClick = onTry),
        color = MaterialTheme.colorScheme.primary,
        contentColor = MaterialTheme.colorScheme.onPrimary,
    ) {
        Row(
            Modifier.heightIn(min = 54.dp).padding(horizontal = 16.dp, vertical = 8.dp),
            Arrangement.spacedBy(10.dp),
            Alignment.CenterVertically,
        ) {
            val text = if (room >= 0) R.string.fits else R.string.fits_not
            Text(stringResource(text), Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
            Text(
                stringResource(R.string.kcal, abs(room).shown()),
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
            )
        }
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
    val closing = day.closing("protein_g") ?: eaten
    Meter(eaten, target, height = 8.dp, planned = closing)
    if (!day.closed && closing > eaten) Small(stringResource(R.string.protein_closing, closing.shown()), Modifier.padding(top = 6.dp))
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
            adjustment?.let { actions.adjustPlan(day.day, it) }
        }
        val label = {
            onClose()
            actions.startLabel(day.day, Meal.SNACK)
        }
        FoodForm(snapshot.products, snapshot.past().filter { it.meal == Meal.SNACK }, "", label) { draft ->
            LaunchedEffect(draft.kcal) { onTry(draft.kcal) }
            verdict(draft, room) {
                val brings = draft.item?.let { item -> nutrientsOf(item, snapshot.products.find { p -> p.id == (item as? CatalogItem)?.productId })["protein_g"] } ?: 0.0
                val over = day.target?.proteinGMax?.let { most -> (day.closing("protein_g") ?: 0.0) + brings - most } ?: 0.0
                day.adjustment(it, order, snapshot.treats(), over.coerceAtLeast(0.0))
            }?.let { over ->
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
    AdjustmentLines(over)
    BigButton(stringResource(R.string.craving_eat_adjust), onClick = onAdjust)
    OutlinedButton(onAnyway, Modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 48.dp)) {
        Text(stringResource(R.string.craving_eat_anyway))
    }
}

// The plan after eating more ----------------------------------------------------------------------

/** Asks once per amount: leaving it as it is holds until the day goes further over. */
@Composable
private fun AdjustCard(day: DayView, order: List<Meal>, excess: Double, treats: Set<Int>, actions: PlannerActions) {
    var accepted by rememberSaveable(day.day.toString()) { mutableStateOf(0.0) }
    var acceptedProtein by rememberSaveable(day.day.toString()) { mutableStateOf(0.0) }
    val protein = day.overProteinG()
    val energy = excess >= accepted + WORTH_ADJUSTING_KCAL
    if (!energy && protein < acceptedProtein + WORTH_ADJUSTING_PROTEIN_G) return
    val adjustment = day.adjustment(if (energy) excess else 0.0, order, treats, protein)
    if (adjustment.changes.isEmpty()) return
    Section {
        CardTitle(
            if (energy) {
                stringResource(R.string.adjust_title, excess.shown())
            } else {
                stringResource(R.string.adjust_title_protein, protein.shown())
            },
        )
        Text(stringResource(R.string.adjust_to))
        AdjustmentLines(adjustment)
        BigButton(stringResource(R.string.adjust)) { actions.adjustPlan(day.day, adjustment) }
        TextButton({
            accepted = maxOf(excess, 0.0)
            acceptedProtein = protein
        }, Modifier.fillMaxWidth()) { Text(stringResource(R.string.leave_it)) }
    }
}

@Composable
fun AdjustmentLines(adjustment: Adjustment) {
    for ((meal, changes) in adjustment.changes.groupBy { it.item.meal }) {
        Text(
            stringResource(meal.label),
            Modifier.padding(top = 8.dp),
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.Bold,
        )
        for (c in changes) {
            val unit = c.item.unit.orEmpty()
            if (c.to <= 0) {
                Text(stringResource(R.string.fill_removed, c.item.productName.orEmpty()))
                continue
            }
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
    if (adjustment.leftProteinG >= 1) {
        Text(stringResource(R.string.adjust_left_protein, adjustment.leftProteinG.shown()), Modifier.padding(top = 8.dp))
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
    Section(edge = meal.color) {
        Row(
            Modifier.fillMaxWidth().clickable(onClick = onToggle).heightIn(min = 48.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                CardTitle(stringResource(meal.label))
                Small(stringResource(state.label))
            }
            val kcal = day.eatenKcal(meal) + day.pendingKcal(meal)
            if (kcal > 0) Text(stringResource(R.string.kcal, kcal.shown()), style = MaterialTheme.typography.titleMedium)
        }
        val ready = day.pending(meal).takeIf { state == MealState.READY && !day.unsent(meal) }?.eatenAsReady()
        if (ready != null && !day.closed) {
            BigButton(stringResource(R.string.eat_ready)) { actions.confirmMeal(day.day, meal, ready) }
        }
        if (expanded) {
            Column(Modifier.padding(top = 8.dp)) { MealInside(meal, day, state, onToggle, actions, open) }
        }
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
    if (day.unsent(meal)) {
        for (item in waiting) PlanRow(item)
        Small(stringResource(R.string.change_unsent))
        return
    }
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
            AwayRoom(day, meal)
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
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (state != MealState.TO_LOG) TextButton({ open(Open.Add(meal)) }) { Text(stringResource(R.string.add_food)) }
        if (state != MealState.DONE && !day.closed) {
            TextButton({ open(Open.Change(meal)) }) { Text(stringResource(R.string.change_plan)) }
            TextButton({ open(Open.Away(meal)) }) { Text(stringResource(day.awayLabel(meal))) }
        }
    }
}
