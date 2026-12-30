package com.xmglord.healthplanner.ui

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.TakePicture
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Dish
import com.xmglord.healthplanner.api.DishSize
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MenuDish
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.pendingKcal
import com.xmglord.healthplanner.data.room
import kotlin.math.abs

private const val BEFORE = 6
private const val FOUND = 30
private const val MOST = 30
private val SHARES = listOf(1.0 to R.string.share_all, 0.5 to R.string.share_half, 1.0 / 3 to R.string.share_third)

/** What asks Android for a picture. It stays on screen always, so the answer arrives if the app was rebuilt behind the camera. */
@Composable
fun rememberFoodCamera(actions: PlannerActions): (menu: Boolean, camera: Boolean) -> Unit {
    var menu by rememberSaveable { mutableStateOf(false) }
    val camera = rememberLauncherForActivityResult(TakePicture()) { taken ->
        if (taken) actions.photoTarget()?.let { actions.eating.photo(it, menu) }
    }
    val gallery = rememberLauncherForActivityResult(PickVisualMedia()) { photo: Uri? ->
        photo?.let { actions.eating.photo(it, menu) }
    }
    return { ofMenu, withCamera ->
        menu = ofMenu
        if (withCamera) {
            actions.photoTarget()?.let(camera::launch)
        } else {
            gallery.launch(PickVisualMediaRequest(PickVisualMedia.ImageOnly))
        }
    }
}

/** What the meal has room for: the day, less what was eaten and what is planned for the others, and for it if both are eaten. */
fun DayView.roomFor(meal: Meal, replaces: Boolean?): Double? = room()?.let { if (replaces == false) it else it + pendingKcal(meal) }

/** A meal eaten out: from a photo, from a menu, by its name or as it was before (§9.10). */
@Composable
fun EatingOutScreen(
    state: EatingState,
    day: DayView?,
    dishes: List<Dish>,
    past: List<Entry>,
    actions: EatingActions,
    onPhoto: (menu: Boolean, camera: Boolean) -> Unit,
    onLeave: () -> Unit,
) {
    val room = day?.roomFor(state.meal, state.replaces)
    val back = {
        when (state.step) {
            EatingStep.START -> onLeave()
            EatingStep.SEARCH -> actions.change(state.copy(step = if (state.lines.isEmpty()) EatingStep.START else EatingStep.PLATE))
            else -> actions.change(state.copy(step = EatingStep.START))
        }
    }
    BackHandler(onBack = back)
    Column {
        Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(back) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
            val title = when (state.step) {
                EatingStep.START, EatingStep.READING -> R.string.ate_out
                EatingStep.PLATE -> R.string.your_plate
                EatingStep.MENU -> R.string.from_the_menu
                EatingStep.SEARCH -> R.string.search_dish
            }
            Text(stringResource(title), Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge)
        }
        if (state.step == EatingStep.READING) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(stringResource(R.string.reading_photo), Modifier.padding(24.dp))
            return@Column
        }
        if (state.step == EatingStep.SEARCH) {
            Search(dishes) { actions.change(state.copy(step = EatingStep.PLATE, lines = state.lines + it)) }
            return@Column
        }
        LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            when (state.step) {
                EatingStep.MENU -> menu(state, dishes.associateBy { it.key }, room, actions)
                EatingStep.PLATE -> plate(state, day, room, actions)
                else -> start(state, room, past, actions, onPhoto)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.start(
    state: EatingState,
    room: Double?,
    past: List<Entry>,
    actions: EatingActions,
    onPhoto: (Boolean, Boolean) -> Unit,
) {
    item {
        Section {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (m in Meal.entries) FilterChip(m == state.meal, { actions.change(state.copy(meal = m, replaces = null)) }, { Text(stringResource(m.label)) })
            }
            if (room != null) {
                Small(stringResource(R.string.meal_has_room), Modifier.padding(top = 8.dp))
                Text(stringResource(R.string.kcal, room.shown()), style = MaterialTheme.typography.displayMedium)
            }
        }
    }
    state.problem?.let { why ->
        item {
            Section {
                val text = if (why == LabelFailure.UNREADABLE) R.string.photo_unreadable else if (why == LabelFailure.OFFLINE) R.string.photo_offline else why.text
                Text(stringResource(text), color = MaterialTheme.colorScheme.tertiary)
                if (why != LabelFailure.UNREADABLE) AiButton(stringResource(R.string.retry), onClick = actions::retry)
            }
        }
    }
    if (state.lines.isNotEmpty()) {
        item { BigButton(stringResource(R.string.back_to_plate)) { actions.change(state.copy(step = EatingStep.PLATE)) } }
    }
    item {
        AiButton(stringResource(R.string.photo_of_plate)) { onPhoto(false, true) }
        AiButton(stringResource(R.string.photo_of_menu)) { onPhoto(true, true) }
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally), Alignment.CenterVertically) {
            Small(stringResource(R.string.from_gallery))
            TextButton({ onPhoto(false, false) }) { Text(stringResource(R.string.plate)) }
            TextButton({ onPhoto(true, false) }) { Text(stringResource(R.string.menu)) }
        }
        OutlinedButton({ actions.change(state.copy(step = EatingStep.SEARCH)) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
            Text(stringResource(R.string.search_dish))
        }
    }
    val before = past.mapNotNull { it.asLine() }.distinctBy { it.name.lowercase() }.take(BEFORE)
    if (before.isNotEmpty()) {
        item {
            Section {
                CardTitle(stringResource(R.string.eaten_before))
                for (line in before) {
                    Offered(line.name, stringResource(R.string.as_last_time, amount(line.amount, line.unit)), line.nutrients(1.0).kcal) {
                        actions.change(state.copy(step = EatingStep.PLATE, lines = state.lines + line))
                    }
                }
            }
        }
    }
}

@Composable
private fun Offered(name: String, detail: String, kcal: Double?, warning: String? = null, onChoose: (() -> Unit)?) {
    val row = Modifier.fillMaxWidth().then(if (onChoose != null) Modifier.clickable(onClick = onChoose) else Modifier)
    Row(row.heightIn(min = 52.dp).padding(vertical = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(name)
            Small(detail)
            warning?.let { Small(it, color = MaterialTheme.colorScheme.tertiary) }
        }
        if (kcal != null) Text(stringResource(R.string.kcal, kcal.shown()))
    }
    HorizontalDivider()
}

@Composable
private fun Search(dishes: List<Dish>, onChoose: (PlateLine) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    OutlinedTextField(
        query,
        { query = it },
        Modifier.fillMaxWidth().padding(horizontal = 16.dp),
        label = { Text(stringResource(R.string.search_dish_hint)) },
        singleLine = true,
    )
    val found = dishes.filter { "${it.es} ${it.en}".matches(query) }.take(FOUND)
    LazyColumn(contentPadding = ScreenPadding) {
        if (found.isEmpty()) item { Small(stringResource(R.string.no_dish)) }
        for (dish in found) {
            item(key = dish.key) {
                val line = dish.line()
                Offered(dish.name, stringResource(R.string.normal_one, amount(line.amount, line.unit)), line.nutrients(1.0).kcal) { onChoose(line) }
            }
        }
    }
}

// The plate ----------------------------------------------------------------------------------------

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.plate(state: EatingState, day: DayView?, room: Double?, actions: EatingActions) {
    if (state.lines.any { it.fromPhoto }) item { AiTag(stringResource(R.string.check_the_plate)) }
    for ((i, line) in state.lines.withIndex()) {
        item {
            LineCard(line, { new -> actions.change(state.copy(lines = state.lines.mapIndexed { j, l -> if (j == i) new else l })) }) {
                actions.change(state.copy(lines = state.lines.filterIndexed { j, _ -> j != i }))
            }
        }
    }
    for (what in state.unknown) {
        item(key = "unknown $what") {
            Section {
                val without = state.copy(unknown = state.unknown - what)
                Text(stringResource(R.string.not_known, what))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton({ actions.change(without) }) { Text(stringResource(R.string.does_not_count)) }
                    TextButton({ actions.change(without.copy(step = EatingStep.SEARCH)) }) { Text(stringResource(R.string.search_it)) }
                }
            }
        }
    }
    item {
        OutlinedButton({ actions.change(state.copy(step = EatingStep.SEARCH)) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
            Text(stringResource(R.string.add_dish))
        }
    }
    if (state.lines.isEmpty()) return
    item {
        Section {
            CardTitle(stringResource(R.string.how_much_of_it))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for ((share, label) in SHARES) {
                    FilterChip(state.share == share, { actions.change(state.copy(share = share)) }, { Text(stringResource(label)) })
                }
            }
        }
    }
    val planned = day?.pending(state.meal).orEmpty()
    if (planned.isNotEmpty()) {
        item {
            Section {
                CardTitle(stringResource(R.string.instead_of_planned, stringResource(state.meal.label)))
                Small(planned.mapNotNull { it.productName }.joinToString(", "))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for ((answer, label) in listOf(true to R.string.instead_yes, false to R.string.instead_no)) {
                        FilterChip(state.replaces == answer, { actions.change(state.copy(replaces = answer)) }, { Text(stringResource(label)) })
                    }
                }
            }
        }
    }
    item {
        Section {
            val kcal = state.lines.kcal(state.share)
            Small(stringResource(R.string.estimated))
            Text(stringResource(R.string.kcal, kcal.shown()), style = MaterialTheme.typography.displayMedium)
            Small("${stringResource(R.string.protein)} ${stringResource(R.string.grams, state.lines.protein(state.share).shown())}")
            if (room != null) Text(fits(room - kcal), style = MaterialTheme.typography.titleMedium, color = over(room - kcal))
        }
        // The meal may be the wrong one, and then its plan would be lost: it goes only when the user says so.
        BigButton(stringResource(R.string.save), enabled = planned.isEmpty() || state.replaces != null) {
            actions.save(if (state.replaces == true) planned.map { it.id } else emptyList())
        }
    }
}

@Composable
private fun fits(left: Double): String = stringResource(if (left < 0) R.string.over_by else R.string.leaves, abs(left).shown())

@Composable
private fun over(left: Double) = if (left < 0) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurface

/** How many, and how big one was: as the photo proposed, by size, or the grams the user knows. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LineCard(line: PlateLine, onChange: (PlateLine) -> Unit, onDrop: () -> Unit) = Section {
    var typing by remember(line.name) { mutableStateOf(false) }
    var typed by remember(line.name) { mutableStateOf("") }
    Row(verticalAlignment = Alignment.CenterVertically) {
        CardTitle(line.name, Modifier.weight(1f))
        val fewer = stringResource(R.string.one_less, line.name)
        val more = stringResource(R.string.one_more, line.name)
        FilledTonalIconButton({ onChange(line.copy(count = line.count - 1)) }, Modifier.semantics { contentDescription = fewer }, enabled = line.count > 1) { Text("−") }
        Text("${line.count}", Modifier.width(36.dp), textAlign = TextAlign.Center, style = MaterialTheme.typography.titleMedium)
        FilledTonalIconButton({ onChange(line.copy(count = line.count + 1)) }, Modifier.semantics { contentDescription = more }, enabled = line.count < MOST) { Text("+") }
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (size in DishSize.entries.take(line.sizes.size)) {
            val grams = line.sizes[size.ordinal]
            FilterChip(
                !typing && line.amount == grams,
                {
                    typing = false
                    onChange(line.copy(amount = grams))
                },
                { Text(stringResource(size.label)) },
            )
        }
        FilterChip(typing, { typing = !typing }, { Text(stringResource(R.string.size_other)) })
    }
    if (typing) {
        NumberField(
            typed,
            { text ->
                typed = text
                text.typedNumber()?.takeIf { it > 0 }?.let { onChange(line.copy(amount = it)) }
            },
            stringResource(R.string.size_of_one),
            Modifier.fillMaxWidth(),
            suffix = stringResource(unitLabel(line.unit)),
            last = true,
        )
    }
    if (line.asSmall) Small(stringResource(R.string.two_tortillas))
    val figures = line.nutrients(1.0)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(stringResource(R.string.kcal, (figures.kcal ?: 0.0).shown()), style = MaterialTheme.typography.titleMedium)
            Small("${amount(line.total(1.0), line.unit)} · ${stringResource(R.string.protein)} ${stringResource(R.string.grams, (figures.proteinG ?: 0.0).shown())}")
        }
        TextButton(onDrop) { Text(stringResource(R.string.off_the_plate)) }
    }
}

private val DishSize.label: Int
    get() = when (this) {
        DishSize.SMALL -> R.string.size_small
        DishSize.NORMAL -> R.string.size_normal
        DishSize.LARGE -> R.string.size_large
    }

// The menu -----------------------------------------------------------------------------------------

private enum class Order(val label: Int) {
    PRINTED(R.string.order_printed),
    PROTEIN(R.string.order_protein),
    ENERGY(R.string.order_energy),
    PRICE(R.string.order_price),
}

/** In the order of the menu until the user asks for another: choosing between money and protein is theirs (R1.6). */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.menu(state: EatingState, dishes: Map<String, Dish>, room: Double?, actions: EatingActions) {
    item {
        var order by rememberSaveable { mutableStateOf(Order.PRINTED) }
        val all: List<Pair<MenuDish, List<PlateLine>>> = state.menu?.dishes.orEmpty().map { it to it.lines(dishes) }
        val known = all.filter { it.second.isNotEmpty() }
        val shown = when (order) {
            Order.PRINTED -> known
            Order.PROTEIN -> known.sortedByDescending { it.second.protein() }
            Order.ENERGY -> known.sortedBy { it.second.kcal() }
            Order.PRICE -> known.sortedBy { it.first.price ?: Double.MAX_VALUE }
        }
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            AiTag(stringResource(R.string.read_by_ai))
            if (room != null) Text(stringResource(R.string.room_now, room.shown()), style = MaterialTheme.typography.titleMedium)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (o in Order.entries) FilterChip(o == order, { order = o }, { Text(stringResource(o.label)) })
            }
            Section {
                for ((dish, lines) in shown) {
                    val kcal = lines.kcal()
                    val details = listOfNotNull(
                        "${stringResource(R.string.protein)} ${stringResource(R.string.grams, lines.protein().shown())}",
                        dish.price?.let { stringResource(R.string.price, it.shown(2)) },
                        room?.takeIf { it >= kcal }?.let { stringResource(R.string.leaves, (it - kcal).shown()) },
                    )
                    Offered(dish.name, details.joinToString(" · "), kcal, room?.takeIf { it < kcal }?.let { fits(it - kcal) }) {
                        actions.change(state.copy(step = EatingStep.PLATE, lines = lines, unknown = emptyList()))
                    }
                }
                for ((dish) in all.filter { it.second.isEmpty() }) Offered(dish.name, stringResource(R.string.no_estimate), dish.kcal, onChoose = null)
            }
            Small(stringResource(R.string.menu_note))
        }
    }
}
