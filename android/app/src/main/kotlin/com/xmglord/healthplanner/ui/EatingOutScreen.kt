package com.xmglord.healthplanner.ui

import android.net.Uri
import android.graphics.BitmapFactory
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Surface
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import java.time.LocalDate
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
import com.xmglord.healthplanner.api.Snapshot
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

/** What the camera or the gallery is asked for. */
enum class Picture { MEAL_CAMERA, MEAL_GALLERY, MENU_CAMERA, MENU_GALLERY }

/** What asks Android for a picture. It stays on screen always, so the answer arrives if the app was rebuilt behind the camera. */
@Composable
fun rememberFoodCamera(actions: PlannerActions): (Picture) -> Unit {
    var menu by rememberSaveable { mutableStateOf(false) }
    val camera = rememberLauncherForActivityResult(TakePicture()) { taken ->
        if (taken) actions.photoTarget()?.let { if (menu) actions.eating.menu(it) else actions.eating.addPhotos(listOf(it)) }
    }
    val one = rememberLauncherForActivityResult(PickVisualMedia()) { photo: Uri? -> photo?.let(actions.eating::menu) }
    val many = rememberLauncherForActivityResult(PickMultipleVisualMedia(MOST_PHOTOS)) { photos ->
        if (photos.isNotEmpty()) actions.eating.addPhotos(photos)
    }
    val images = PickVisualMediaRequest(PickVisualMedia.ImageOnly)
    return { what ->
        when (what) {
            Picture.MEAL_GALLERY -> many.launch(images)
            Picture.MENU_GALLERY -> one.launch(images)
            else -> {
                menu = what == Picture.MENU_CAMERA
                actions.photoTarget()?.let(camera::launch)
            }
        }
    }
}

/** What the meal has room for: the day, less what was eaten and what is planned for the others, and for it if both are eaten. */
fun DayView.roomFor(meal: Meal, replaces: Boolean?): Double? = room()?.let { if (replaces == false) it else it + pendingKcal(meal) }

/** One way in for any food: as the user says it, by its photos, from a menu, by its name or as it was before (§9.10). */
@Composable
fun EatingScreen(
    state: EatingState,
    snapshot: Snapshot,
    today: LocalDate,
    all: PlannerActions,
    onPhoto: (Picture) -> Unit,
    onType: () -> Unit,
    onLeave: () -> Unit,
) {
    val actions = all.eating
    val foods = remember(snapshot) { Foods(snapshot) }
    val day = snapshot.days.find { it.day == state.day }
    val room = day?.roomFor(state.meal, if (state.correcting == null) state.replaces else false)
        ?.plus(state.correcting?.nutrients?.get("kcal") ?: 0.0)
    val leave = {
        actions.close()
        onLeave()
    }
    val back = {
        when (state.step) {
            EatingStep.START -> if (state.lines.isEmpty()) onLeave() else actions.change(state.copy(step = EatingStep.PLATE))
            EatingStep.DONE -> leave()
            EatingStep.PLATE -> if (state.correcting != null) leave() else actions.change(state.copy(step = EatingStep.START))
            EatingStep.SEARCH -> {
                val step = if (state.asked.isNotEmpty()) EatingStep.ASK else if (state.lines.isEmpty()) EatingStep.START else EatingStep.PLATE
                actions.change(state.copy(step = step, swapping = null))
            }
            else -> actions.change(state.copy(step = EatingStep.START, asked = emptyList()))
        }
    }
    BackHandler(onBack = back)
    Column {
        Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(back) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
            val title = when (state.step) {
                EatingStep.START, EatingStep.READING -> stringResource(if (state.ahead) R.string.does_it_fit else R.string.what_did_you_eat)
                EatingStep.ASK -> stringResource(R.string.one_question)
                EatingStep.PLATE, EatingStep.DONE -> "${state.day.relativeTo(today)}, ${stringResource(state.meal.label).lowercase()}"
                EatingStep.MENU -> stringResource(R.string.from_the_menu)
                EatingStep.SEARCH -> stringResource(R.string.search_food_any)
            }
            Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge)
        }
        if (state.step == EatingStep.READING) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(stringResource(R.string.reading_meal), Modifier.padding(24.dp))
            return@Column
        }
        if (state.step == EatingStep.SEARCH) {
            Search(foods, state.asked.firstOrNull()?.words.orEmpty()) { actions.change(state.chosen(it)) }
            return@Column
        }
        LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            when (state.step) {
                EatingStep.MENU -> menu(state, foods.dishes.associateBy { it.key }, room, actions)
                EatingStep.PLATE -> plate(state, day, room, actions)
                EatingStep.ASK -> ask(state, actions)
                EatingStep.DONE -> done(state, actions, leave)
                else -> start(state, snapshot, foods, today, room, actions, onPhoto, onType)
            }
        }
    }
}

private val EATEN_AGO = 0L..2L

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.start(
    state: EatingState,
    snapshot: Snapshot,
    foods: Foods,
    today: LocalDate,
    room: Double?,
    actions: EatingActions,
    onPhoto: (Picture) -> Unit,
    onType: () -> Unit,
) {
    state.problem?.let { why ->
        item(key = "problem") {
            Section {
                val text = when (why) {
                    LabelFailure.UNREADABLE -> R.string.meal_unreadable
                    LabelFailure.OFFLINE -> R.string.photo_offline
                    LabelFailure.UNAVAILABLE -> R.string.meal_unavailable
                    else -> why.text
                }
                Text(stringResource(text), color = MaterialTheme.colorScheme.tertiary)
                if (why != LabelFailure.UNREADABLE) AiButton(stringResource(R.string.retry), onClick = actions::retry)
            }
        }
    }
    item(key = "words") {
        Section {
            OutlinedTextField(
                state.text,
                { actions.change(state.copy(text = it.take(MOST_WORDS))) },
                Modifier.fillMaxWidth(),
                label = { Text(stringResource(if (state.ahead) R.string.what_will_you_order else R.string.in_your_words)) },
                placeholder = { Text(stringResource(R.string.say_it_example)) },
                minLines = 3,
            )
            Photos(state, actions, onPhoto)
            AiButton(stringResource(R.string.read_it), enabled = state.text.isNotBlank() || state.photos.isNotEmpty(), onClick = actions::read)
        }
    }
    item(key = "when") {
        Section {
            if (!state.ahead) {
                val days = EATEN_AGO.map { today.minusDays(it) }.filter { d -> snapshot.days.any { it.day == d } }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (d in days) FilterChip(d == state.day, { actions.change(state.copy(day = d, replaces = null)) }, { Text(d.relativeTo(today)) })
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (m in Meal.entries) FilterChip(m == state.meal, { actions.change(state.copy(meal = m, replaces = null)) }, { Text(stringResource(m.label)) })
                }
            }
            if (room != null) {
                Small(stringResource(R.string.meal_has_room), Modifier.padding(top = 8.dp))
                Text(stringResource(R.string.kcal, room.shown()), style = MaterialTheme.typography.displayMedium)
            }
        }
    }
    val before = foods.past.distinctBy { it.name.lowercase() }.mapNotNull { it.again(foods.products) }.take(BEFORE)
    if (before.isNotEmpty() && !state.ahead) {
        item(key = "again") {
            Section {
                CardTitle(stringResource(R.string.again))
                Small(stringResource(R.string.again_hint))
                for (line in before) {
                    Offered(line.name, stringResource(R.string.as_last_time, amount(line.amount, line.unit)), line.nutrients(1.0).kcal) {
                        actions.change(state.copy(step = EatingStep.PLATE, lines = state.lines + line))
                    }
                }
            }
        }
    }
    item(key = "others") {
        OutlinedButton({ actions.change(state.copy(step = EatingStep.SEARCH)) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
            Text(stringResource(R.string.search_food_any))
        }
        AiButton(stringResource(R.string.photo_of_menu)) { onPhoto(Picture.MENU_CAMERA) }
        TextButton({ onPhoto(Picture.MENU_GALLERY) }, Modifier.fillMaxWidth()) { Text(stringResource(R.string.menu_from_gallery)) }
        if (!state.ahead) TextButton(onType, Modifier.fillMaxWidth()) { Text(stringResource(R.string.label_or_figures)) }
    }
}

private const val MOST_WORDS = 600
private const val THUMB = 200

/** As many as the meal needs: several plates, or one from two sides. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Photos(state: EatingState, actions: EatingActions, onPhoto: (Picture) -> Unit) {
    if (state.photos.isNotEmpty()) {
        FlowRow(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp), Arrangement.spacedBy(8.dp)) {
            for ((i, shot) in state.photos.withIndex()) {
                val drop = stringResource(R.string.drop_meal_photo, i + 1)
                val picture = remember(shot) { shot.thumbnail() }
                Box(
                    Modifier.size(72.dp).clip(RoundedCornerShape(12.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest)
                        .clickable(onClickLabel = drop) { actions.change(state.copy(photos = state.photos - shot)) }
                        .semantics { contentDescription = drop },
                    Alignment.TopEnd,
                ) {
                    picture?.let { Image(it, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
                    Surface(shape = CircleShape) { Icon(painterResource(R.drawable.ic_close), null, Modifier.padding(2.dp).size(16.dp)) }
                }
            }
        }
    }
    val more = state.photos.size < MOST_PHOTOS
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton({ onPhoto(Picture.MEAL_CAMERA) }, enabled = more) { Text(stringResource(R.string.take_photo)) }
        TextButton({ onPhoto(Picture.MEAL_GALLERY) }, enabled = more) { Text(stringResource(R.string.pick_photos)) }
    }
    Small(stringResource(R.string.photos_optional))
}

private fun Shot.thumbnail(): ImageBitmap? {
    val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, size)
    val options = BitmapFactory.Options().apply { inSampleSize = maxOf(1, minOf(size.outWidth, size.outHeight) / THUMB) }
    return BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, options)?.asImageBitmap()
}

/** What was not clear, one thing at a time. Nothing is guessed. */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.ask(state: EatingState, actions: EatingActions) = item {
    val now = state.asked.first()
    val line = now.line
    Section {
        Small(stringResource(R.string.you_said))
        CardTitle(now.words)
    }
    Section(Modifier.padding(top = 12.dp)) {
        val question = when {
            line == null && now.options.isEmpty() -> stringResource(R.string.not_known, now.words)
            line == null -> stringResource(R.string.which_was_it)
            now.times -> stringResource(R.string.how_much_again, line.name, amount(line.amount, line.unit))
            else -> stringResource(R.string.how_many, line.name)
        }
        Text(question, style = MaterialTheme.typography.titleMedium)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (line == null) {
                for (o in now.options) FilterChip(false, { actions.change(state.answer { it.copy(line = o) }) }, { Text(o.name) })
            } else {
                for (n in 1..if (now.times) 4 else 8) {
                    val label = if (!now.times) "$n" else if (n == 1) stringResource(R.string.the_same) else stringResource(R.string.times_that, n)
                    FilterChip(false, { actions.change(state.answer { it.copy(count = n) }) }, { Text(label) })
                }
            }
        }
        if (line == null) {
            OutlinedButton({ actions.change(state.copy(step = EatingStep.SEARCH)) }, Modifier.fillMaxWidth().padding(top = 8.dp)) {
                Text(stringResource(if (now.options.isEmpty()) R.string.search_it else R.string.another_one))
            }
        }
        TextButton({ actions.change(state.answer { null }) }) { Text(stringResource(R.string.does_not_count)) }
    }
    if (state.asked.size > 1) Small(stringResource(R.string.more_questions), Modifier.padding(top = 12.dp))
}

private fun LazyListScope.done(state: EatingState, actions: EatingActions, onLeave: () -> Unit) = item {
    Section {
        AnnouncedTitle(stringResource(R.string.written_down))
        Text(stringResource(R.string.kcal, state.lines.kcal(state.share).shown()), style = MaterialTheme.typography.displayMedium)
        for (line in state.lines) Text(listOfNotNull("${line.count} ×".takeIf { line.count > 1 }, line.name).joinToString(" "))
        Small(stringResource(R.string.correct_later), Modifier.padding(top = 8.dp))
    }
    if (state.removed.isNotEmpty()) {
        Section(Modifier.padding(top = 12.dp)) {
            Text(stringResource(R.string.off_the_plan, state.removed.mapNotNull { it.productName }.joinToString(", ")))
            TextButton(actions::undo) { Text(stringResource(R.string.back_on_the_plan)) }
        }
    }
    BigButton(stringResource(R.string.finished), onClick = onLeave)
    TextButton({ actions.change(EatingState(state.day, state.meal)) }, Modifier.fillMaxWidth()) { Text(stringResource(R.string.write_another)) }
}

@Composable
private fun AnnouncedTitle(text: String) = CardTitle(text, Modifier.semantics { liveRegion = LiveRegionMode.Polite })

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

/** What was eaten before, the catalog and the table, all together. */
@Composable
private fun Search(foods: Foods, words: String, onChoose: (PlateLine) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    OutlinedTextField(
        query,
        { query = it },
        Modifier.fillMaxWidth().padding(horizontal = 16.dp),
        label = { Text(stringResource(R.string.search_dish_hint)) },
        supportingText = if (words.isBlank()) null else ({ Text("${stringResource(R.string.you_said)}: $words") }),
        singleLine = true,
    )
    val times = remember(foods) { foods.past.groupingBy { it.productId }.eachCount() }
    val before = foods.before.filter { it.name.matches(query) }.take(BEFORE).mapNotNull { it.asLine() }
    val products = if (query.isBlank()) emptyList() else foods.products.search(query, times)
    val dishes = foods.dishes.filter { "${it.es} ${it.en}".matches(query) }.take(FOUND)
    LazyColumn(contentPadding = ScreenPadding) {
        if (before.isEmpty() && products.isEmpty() && dishes.isEmpty()) item { Small(stringResource(R.string.no_dish)) }
        items(before) { line ->
            Offered(line.name, stringResource(R.string.as_last_time, amount(line.amount, line.unit)), line.nutrients(1.0).kcal) { onChoose(line) }
        }
        items(products) { product ->
            val line = product.line(foods.past)
            val detail = stringResource(R.string.from_your_pantry)
            Offered(line.name, detail, line.nutrients(1.0).kcal.takeIf { line.amount > 0 }) { onChoose(line) }
        }
        items(dishes) { dish ->
            val line = dish.line()
            Offered(dish.name, stringResource(R.string.normal_one, amount(line.amount, line.unit)), line.nutrients(1.0).kcal) { onChoose(line) }
        }
    }
}

// The plate ----------------------------------------------------------------------------------------

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.plate(state: EatingState, day: DayView?, room: Double?, actions: EatingActions) {
    if (state.lines.any { it.fromPhoto }) item(key = "tag") { AiTag(stringResource(R.string.check_the_plate)) }
    for ((i, line) in state.lines.withIndex()) {
        item {
            val set = { new: PlateLine -> actions.change(state.copy(lines = state.lines.mapIndexed { j, l -> if (j == i) new else l })) }
            LineCard(line, set, { actions.change(state.copy(step = EatingStep.SEARCH, swapping = i)) }) {
                actions.change(state.copy(lines = state.lines.filterIndexed { j, _ -> j != i }))
            }
        }
    }
    item {
        // More of a meal is said like the rest of it; one entry is corrected on its own.
        val more = if (state.correcting == null) EatingStep.START else EatingStep.SEARCH
        OutlinedButton({ actions.change(state.copy(step = more)) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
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
    val asks = !state.ahead && state.correcting == null
    val planned = if (asks) day?.pending(state.meal).orEmpty() else emptyList()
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
        if (state.ahead) {
            Small(stringResource(R.string.only_looking), Modifier.padding(top = 8.dp))
            return@item
        }
        // The meal may be the wrong one, and then its plan would be lost: it goes only when the user says so.
        val open = planned.isNotEmpty() && state.replaces == null
        val amounts = state.lines.all { it.amount > 0 }
        val text = if (!amounts) R.string.say_how_much else if (open) R.string.answer_the_plan else R.string.save
        BigButton(stringResource(text), enabled = amounts && !open) {
            actions.save(if (state.replaces == true) planned else emptyList())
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
private fun LineCard(line: PlateLine, onChange: (PlateLine) -> Unit, onSwap: () -> Unit, onDrop: () -> Unit) = Section {
    var typing by remember(line.name) { mutableStateOf(line.amount <= 0) }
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
                text.typedNumber()?.takeIf { it > 0 }?.let { onChange(line.copy(amount = it, asLast = false)) }
            },
            stringResource(R.string.size_of_one),
            Modifier.fillMaxWidth(),
            suffix = stringResource(unitLabel(line.unit)),
            last = true,
        )
        if (line.productId != null && line.unit !in FIXED_PORTIONS) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(line.weighed, { onChange(line.copy(weighed = true)) }, { Text(stringResource(R.string.weighed)) })
                FilterChip(!line.weighed, { onChange(line.copy(weighed = false)) }, { Text(stringResource(R.string.estimated)) })
            }
        }
    }
    if (line.said.isNotBlank()) Small("${stringResource(R.string.you_said)}: ${line.said}")
    if (line.productId != null) Small(stringResource(R.string.from_your_pantry))
    if (line.asLast) Small(stringResource(R.string.amount_of_last_time))
    if (line.asSmall) Small(stringResource(R.string.two_tortillas))
    val figures = line.nutrients(1.0)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(stringResource(R.string.kcal, (figures.kcal ?: 0.0).shown()), style = MaterialTheme.typography.titleMedium)
            Small("${amount(line.total(1.0), line.unit)} · ${stringResource(R.string.protein)} ${stringResource(R.string.grams, (figures.proteinG ?: 0.0).shown())}")
        }
        TextButton(onSwap) { Text(stringResource(R.string.swap_food)) }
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
                        actions.change(state.copy(step = EatingStep.PLATE, lines = state.lines + lines))
                    }
                }
                for ((dish) in all.filter { it.second.isEmpty() }) Offered(dish.name, stringResource(R.string.no_estimate), dish.kcal, onChoose = null)
            }
            Small(stringResource(R.string.menu_note))
        }
    }
}
