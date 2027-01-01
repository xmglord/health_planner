package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.StringRes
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.Change
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.ExerciseDone
import com.xmglord.healthplanner.api.ExerciseOption
import com.xmglord.healthplanner.api.Line
import com.xmglord.healthplanner.api.Load
import com.xmglord.healthplanner.api.PlannedSession
import com.xmglord.healthplanner.api.SessionDone
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.SetAnswer
import com.xmglord.healthplanner.api.SetDone
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.Side
import com.xmglord.healthplanner.api.TrainingDay
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WatchReading
import com.xmglord.healthplanner.api.WatchSet
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.data.Notes
import java.time.LocalDate

private const val REASON = "asked for in the app"
private const val MOST_RIR = 4
private const val MOST_TARGET = 600

/** The week on top and one of its days in full below it; a session under way takes the screen (§9.9). */
@Composable
fun TrainingScreen(
    home: TrainingHome?,
    today: LocalDate,
    state: TrainingState,
    actions: TrainingActions,
    diet: List<DayView> = emptyList(),
    onMeals: (Set<LocalDate>) -> Unit = {},
) {
    if (home == null) {
        Section(Modifier.padding(16.dp)) {
            CardTitle(stringResource(R.string.training_soon))
            Small(stringResource(R.string.training_soon_body), Modifier.padding(top = 4.dp))
        }
        return
    }
    var chosen by rememberSaveable(today.toEpochDay()) { mutableStateOf(today.toEpochDay()) }
    var following by rememberSaveable { mutableStateOf(false) }
    var usual by rememberSaveable { mutableStateOf(false) }
    val on = LocalDate.ofEpochDay(chosen)
    val day = state.fresh?.takeIf { it.day == on } ?: (home.days + home.earlier).find { it.day == on } ?: home.empty(on)
    val planned = day.waiting
    val notes = state.notes?.takeIf { it.sessionId == planned?.id }
    val reading = state.reading
    val finished = state.finished
    DisposableEffect(on) { onDispose { actions.closeProblem() } }
    Column {
        if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.problem?.let { Problem(it) } // out of the list: the button may be far down
        when {
            reading != null -> {
                BackHandler { actions.closeReading() }
                Reading(reading, day, home.exercises, state, actions)
            }
            finished != null -> {
                BackHandler { actions.closeFinished() }
                LazyScreen {
                    item { DoneHeader(finished) }
                    for (e in finished.exercises) item(key = e.track) { DoneCard(e) }
                    item { BigButton(stringResource(R.string.training_ready), onClick = actions::closeFinished) }
                }
            }
            following && planned != null && notes != null && state.proposal?.day != on -> {
                BackHandler { following = false }
                Following(planned, notes, on, state, actions) { following = false }
            }
            usual -> {
                BackHandler { usual = false }
                UsualWeek(home, state.busy, { days -> actions.saveUsual(days) { usual = false } }) { usual = false }
            }
            else -> TrainingWeek(home, day, today, state, actions, diet, onMeals, { usual = true }, {
                if (state.proposal != null && it != on) actions.closeProposal()
                chosen = it.toEpochDay()
            }) {
                actions.begin(it.id)
                following = true
            }
        }
    }
}

/** A day the snapshot says nothing of: nothing stored, so nothing done and nothing waiting. */
private fun TrainingHome.empty(on: LocalDate) =
    TrainingDay(day = on, sessionTypes = outlines.map { it.name }, planned = emptyList(), done = emptyList(), holds = emptyList())

@Composable
private fun LazyScreen(content: LazyListScope.() -> Unit) =
    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp), content = content)

// Before -------------------------------------------------------------------------------------------

@Composable
fun SessionTitle(name: String, status: String?) = Row(
    Modifier.fillMaxWidth(),
    Arrangement.spacedBy(12.dp),
    Alignment.CenterVertically,
) {
    CardTitle(name, Modifier.weight(1f))
    status?.let { Text(it, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary) }
}

/** A strength session of a day, from how it would go to how it went. [touched] are the exercises to look after. */
@Composable
fun StrengthCard(
    session: WeekSession,
    day: TrainingDay,
    today: LocalDate,
    home: TrainingHome,
    state: TrainingState,
    actions: TrainingActions,
    touched: Set<String>,
    onBegin: (PlannedSession) -> Unit,
    foot: @Composable () -> Unit,
) {
    val name = session.name.orEmpty()
    val proposal = state.proposal?.takeIf { it.day == day.day && it.sessionType == name }
    val planned = day.planned.firstOrNull { it.status == "saved" && it.sessionType == name }
    val done = day.done.filter { it.sessionType == name }
    if (proposal == null && planned == null && done.isNotEmpty()) {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { for (d in done) DoneSession(d) }
        return
    }
    var menu by remember { mutableStateOf<List<Line>?>(null) }
    val busy = state.busy
    val underWay = state.notes?.rir?.isNotEmpty() == true && state.notes.sessionId == planned?.id
    // Before the button that sends it, since it changes what is sent.
    val after = @Composable { if (day.day >= today && !underWay) LookAfter(session, home, day.day, state, actions) }
    Section {
        val status = if (proposal == null && planned?.onWatch == true) stringResource(R.string.on_your_watch) else null
        SessionTitle(session.title(), status)
        when {
            proposal != null -> {
                for (card in proposal.exercises.cards()) ExerciseRow(card, touched, busy) { menu = it }
                if (state.changes.isNotEmpty()) {
                    TextButton(actions::undoChanges, enabled = !busy) { Text(stringResource(R.string.training_undo)) }
                }
                after()
                if (day.day <= today.plusDays(1)) {
                    BigButton(stringResource(R.string.training_send), enabled = !busy) { actions.send(day.day, proposal) }
                } else {
                    Small(stringResource(R.string.training_look), Modifier.padding(top = 8.dp))
                }
                if (planned != null) TextButton(actions::closeProposal) { Text(stringResource(R.string.training_keep)) }
            }
            planned != null -> {
                for (card in planned.exercises.cards()) ExerciseRow(card, touched, false, null)
                val started = state.notes?.sessionId == planned.id
                if (!planned.onWatch && day.day >= today) {
                    Small(stringResource(R.string.training_not_on_watch), Modifier.padding(top = 8.dp))
                    BigButton(stringResource(R.string.training_send_again), enabled = !busy) { actions.send(day.day, null) }
                }
                BigButton(stringResource(if (started) R.string.training_continue else R.string.training_start)) { onBegin(planned) }
                // Once it is under way the watch is running it: a new one would leave its RIR behind.
                if (!started || state.notes.rir.isEmpty()) {
                    TextButton({ actions.propose(day.day, name, session.kind == SessionKind.LIGHT) }, enabled = !busy) {
                        Text(stringResource(R.string.training_replan))
                    }
                }
            }
            day.day < today -> Small(stringResource(R.string.not_recorded))
            else -> {
                for (e in home.outlines.find { it.name == name }?.exercises.orEmpty()) {
                    HorizontalDivider()
                    Text(e.name, Modifier.padding(vertical = 10.dp))
                }
                if (!busy) {
                    TextButton({ actions.propose(day.day, name, session.kind == SessionKind.LIGHT) }) { Text(stringResource(R.string.see_loads)) }
                }
            }
        }
        if (proposal == null) after()
        foot()
    }
    menu?.let { lines -> ExerciseMenu(lines, proposal?.exercises.orEmpty(), home.exercises, { menu = null }, actions::change) }
}

@Composable
private fun ExerciseRow(lines: List<Line>, touched: Set<String>, busy: Boolean, onMenu: ((List<Line>) -> Unit)?) {
    val line = lines.last()
    val name = lines.joinToString(" → ") { it.exercise }
    val colors = MaterialTheme.colorScheme
    HorizontalDivider()
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(name, fontWeight = FontWeight.SemiBold)
            Small(loadText(line.load, line.loadKg))
            for (note in line.notes()) Small(note)
            line.lastTime?.let { Small(stringResource(R.string.training_before, before(it.values, line.measure))) }
            if (lines.any { it.exercise in touched }) Small(stringResource(R.string.look_after), color = colors.tertiary)
            if ("exhausted" in line.flags) Small(stringResource(R.string.training_exhausted), color = colors.tertiary)
            if ("large_step" in line.flags) Small(stringResource(R.string.training_large_step), color = colors.tertiary)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text(targets(line.targets, line.measure), style = MaterialTheme.typography.titleMedium)
            Text(stringResource(ruleLabel(line.kind, line.outcome)), style = MaterialTheme.typography.labelLarge, color = colors.primary)
        }
        if (onMenu != null) {
            IconButton({ onMenu(lines) }, enabled = !busy) {
                Icon(painterResource(R.drawable.ic_more), stringResource(R.string.training_options, name))
            }
        }
    }
}

@Composable
private fun Line.notes(): List<String> = listOfNotNull(
    stringResource(R.string.training_per_side).takeIf { perSide },
    station,
    setupNote,
    note,
    transitionNote,
)

val LocalWholes = staticCompositionLocalOf<Load> { emptyMap() }

@Composable
fun loadText(load: Load, kg: Double? = null): String {
    if (load.isEmpty()) return stringResource(R.string.training_no_load)
    val lines = load.lines(LocalWholes.current, stringResource(R.string.load_whole))
    return when {
        kg == null -> lines.joinToString("\n")
        lines.size == 1 -> "${lines[0]} (${kg.shown(1)} kg)"
        else -> (lines + stringResource(R.string.load_total, kg.shown(1))).joinToString("\n")
    }
}

@Composable
private fun targets(values: List<Double>, measure: String): String {
    val shown = values.map { it.shown() }
    // 9 · 9 · 8, or 4 × 8 when they are all the same.
    val text = if (shown.size > 2 && shown.distinct().size == 1) "${shown.size} × ${shown[0]}" else shown.joinToString(" · ")
    return if (measure == SECONDS) "$text s" else text
}

@Composable
private fun before(values: List<Double?>, measure: String): String =
    values.map { it?.shown() ?: "–" }.joinToString(", ") + if (measure == SECONDS) " s" else ""

@StringRes
private fun ruleLabel(kind: String, outcome: String): Int = when {
    kind == "override" -> R.string.rule_override
    outcome == "deload" -> R.string.rule_deload
    kind == "hold" -> R.string.rule_hold_asked
    else -> when (outcome) {
        "first_time" -> R.string.rule_first
        "progress_reps" -> R.string.rule_more
        "progress_load" -> R.string.rule_load
        "advance" -> R.string.rule_advance
        "revert", "step_back" -> R.string.rule_back
        "none" -> R.string.rule_practice
        else -> R.string.rule_hold
    }
}

@Composable
private fun Problem(why: TrainingProblem) = Surface(
    color = MaterialTheme.colorScheme.tertiaryContainer,
    contentColor = MaterialTheme.colorScheme.onTertiaryContainer,
    shape = RoundedCornerShape(16.dp),
    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp),
) {
    Text(
        stringResource(
            when (why) {
                TrainingProblem.OFFLINE -> R.string.training_offline
                TrainingProblem.GARMIN -> R.string.training_garmin
                TrainingProblem.NOT_ON_WATCH -> R.string.training_saved_only
                TrainingProblem.NOTHING_YET -> R.string.training_nothing_yet
                TrainingProblem.CHANGED -> R.string.training_changed
                TrainingProblem.REFUSED -> R.string.training_refused
                TrainingProblem.NOT_STORED -> R.string.training_not_stored
                TrainingProblem.MODEL -> R.string.adapt_failed
                TrainingProblem.BUDGET -> R.string.week_budget
            },
        ),
        Modifier.fillMaxWidth().padding(16.dp),
    )
}

// One exercise, changed ----------------------------------------------------------------------------

private enum class MenuStep { ACTIONS, REPLACE, ADJUST }

@Composable
private fun ExerciseMenu(
    lines: List<Line>,
    session: List<Line>,
    exercises: List<ExerciseOption>,
    onClose: () -> Unit,
    onChange: (List<Change>) -> Unit,
) {
    val line = lines.last()
    var step by remember { mutableStateOf(MenuStep.ACTIONS) }
    fun done(vararg changes: Change) {
        onClose()
        onChange(changes.toList())
    }
    Sheet(lines.joinToString(" → ") { it.exercise }, onClose) {
        when (step) {
            MenuStep.ACTIONS -> {
                if (lines.size == 1) { // a drop set is one thing: it is done or skipped
                    Choice(R.string.training_replace, R.string.training_replace_hint) { step = MenuStep.REPLACE }
                    Choice(R.string.training_adjust, R.string.training_adjust_hint) { step = MenuStep.ADJUST }
                    if (line.kind == "hold") {
                        Choice(R.string.training_release, R.string.training_release_hint) { done(Change(line.track, "release", reason = REASON)) }
                    } else {
                        Choice(R.string.training_repeat, R.string.training_repeat_hint) { done(Change(line.track, "hold", reason = REASON)) }
                    }
                }
                Choice(R.string.training_skip, R.string.training_skip_hint) {
                    done(*lines.map { Change(it.track, "drop", reason = REASON) }.toTypedArray())
                }
            }
            MenuStep.REPLACE -> {
                val taken = session.map { it.exercise }
                for (e in exercises.filter { it.name !in taken }) {
                    Choice(e.name) { done(Change(line.track, "replace", replacement = e.name, reason = REASON)) }
                }
            }
            MenuStep.ADJUST -> Adjust(line, exercises.find { it.name == line.exercise }) { targets, load ->
                done(Change(line.track, "override", targets = targets, load = load, reason = REASON))
            }
        }
    }
}

@Composable
private fun Choice(@StringRes title: Int, @StringRes hint: Int, onClick: () -> Unit) =
    Choice(stringResource(title), stringResource(hint), onClick)

@Composable
private fun Choice(title: String, hint: String? = null, onClick: () -> Unit) {
    HorizontalDivider()
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 14.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium)
        hint?.let { Small(it) }
    }
}

/** Less for today: every set moves together, and the load goes down by what there is. */
@Composable
private fun ColumnScope.Adjust(line: Line, option: ExerciseOption?, onDone: (List<Int>, Load) -> Unit) {
    val step = if (line.measure == SECONDS) 5 else 1
    var moved by remember { mutableIntStateOf(0) }
    var load by remember { mutableStateOf(line.load) }
    val targets = line.targets.map { (it.toInt() + moved).coerceIn(1, MOST_TARGET) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        FilledTonalButton({ moved -= step }, enabled = targets.min() > 1) { Text("−", style = MaterialTheme.typography.titleLarge) }
        Text(
            targets(targets.map { it.toDouble() }, line.measure),
            Modifier.weight(1f),
            style = MaterialTheme.typography.headlineMedium,
            textAlign = TextAlign.Center,
        )
        FilledTonalButton({ moved += step }) { Text("+", style = MaterialTheme.typography.titleLarge) }
    }
    // The first time nobody knows what is right; afterwards the way up is the rules'.
    val first = line.lastTime == null
    val lighter = option?.loads.orEmpty().filter { first || it.loadKg <= line.loadKg + 0.01 }.let { if (first) it else it.reversed() }
    if (lighter.size > 1) {
        CardTitle(stringResource(R.string.training_load), Modifier.padding(top = 16.dp))
        for (o in lighter) {
            FilterChip(o.load == load, { load = o.load }, { Text(loadText(o.load, o.loadKg)) })
        }
    }
    BigButton(stringResource(R.string.training_only_today)) { onDone(targets, load) }
}

// During -------------------------------------------------------------------------------------------

/** One set at a time. The watch counts; here only the repetitions in reserve are told. */
@Composable
private fun Following(
    session: PlannedSession,
    notes: Notes,
    day: LocalDate,
    state: TrainingState,
    actions: TrainingActions,
    onLeave: () -> Unit,
) {
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
    val stops = remember(session) { session.exercises.stops() }
    if (notes.finished || stops.isEmpty()) return Waiting(day, state, actions, onLeave)
    val at = notes.at.coerceIn(stops.indices)
    val stop = stops[at]
    val line = stop.line
    fun next() = if (at == stops.lastIndex) actions.goTo(at, finished = true) else actions.goTo(at + 1)
    LazyScreen {
        item {
            Text(
                stop.lines.joinToString(" → ") { it.exercise },
                Modifier.semantics { heading() },
                style = MaterialTheme.typography.titleLarge,
            )
        }
        item {
            Section {
                Small(stringResource(R.string.training_set_of, stop.number, line.targets.size))
                Text(
                    stop.target(),
                    style = MaterialTheme.typography.displayLarge,
                )
                // How it is done, a pause or a slow way down, counts as much as how many.
                line.setupNote?.let { Text(it, style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary) }
                Text(loadText(line.load, line.loadKg))
                for (note in line.copy(setupNote = null).notes()) Small(note)
                Dots(stops.size, at)
            }
        }
        item {
            Section {
                if (stop.asks) {
                    CardTitle(stringResource(R.string.rir_question))
                    if (stop.lines.size > 1) Small(stringResource(R.string.rir_drop))
                    RirButtons(notes.of(line.track, stop.number)) {
                        actions.note(stop, it)
                        next()
                    }
                    Small(stringResource(R.string.rir_hint))
                } else {
                    BigButton(stringResource(R.string.training_done_set), onClick = ::next)
                }
            }
        }
        stops.getOrNull(at + 1)?.let { after ->
            item {
                Section {
                    Small(stringResource(R.string.training_follows))
                    CardTitle(
                        if (after.lines == stop.lines) {
                            stringResource(R.string.training_set, after.number)
                        } else {
                            after.lines.joinToString(" → ") { it.exercise }
                        },
                    )
                    Small("${after.target()}\n${loadText(after.line.load, after.line.loadKg)}")
                }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton({ actions.goTo(at - 1) }, Modifier.weight(1f), enabled = at > 0) { Text(stringResource(R.string.training_previous)) }
                if (stop.asks) TextButton(
                    {
                        actions.note(stop, null)
                        next()
                    },
                    Modifier.weight(1f),
                ) { Text(stringResource(R.string.training_no_rir)) }
                TextButton({ actions.goTo(at, finished = true) }, Modifier.weight(1f)) { Text(stringResource(R.string.training_finish)) }
            }
        }
    }
}

@Composable
private fun Stop.target(): String =
    lines.map { it.targets[number - 1].shown() }.joinToString(" + ") + if (line.measure == SECONDS) " s" else ""

@Composable
private fun Dots(count: Int, at: Int) {
    val colors = MaterialTheme.colorScheme
    Row(Modifier.fillMaxWidth().padding(top = 16.dp), Arrangement.spacedBy(3.dp)) {
        repeat(count) {
            val color = if (it < at) colors.primary else if (it == at) colors.onSurface else colors.surfaceContainerHighest
            Box(Modifier.weight(1f).height(6.dp).clip(CircleShape).background(color))
        }
    }
}

@Composable
private fun RirButtons(chosen: Double?, onChoose: (Double) -> Unit) =
    Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), Arrangement.spacedBy(6.dp)) {
        val colors = MaterialTheme.colorScheme
        for (n in 0..MOST_RIR) {
            val on = chosen == n.toDouble()
            Surface(
                onClick = { onChoose(n.toDouble()) },
                modifier = Modifier.weight(1f).heightIn(min = 60.dp),
                shape = RoundedCornerShape(14.dp),
                color = if (on) colors.primary else colors.surfaceContainerHighest,
                contentColor = if (on) colors.onPrimary else colors.onSurface,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text(if (n == MOST_RIR) "$n+" else "$n", style = MaterialTheme.typography.titleLarge)
                }
            }
        }
    }

@Composable
private fun Waiting(day: LocalDate, state: TrainingState, actions: TrainingActions, onLeave: () -> Unit) = LazyScreen {
    item {
        Section {
            CardTitle(stringResource(R.string.training_save_on_watch))
            Small(stringResource(R.string.training_save_on_watch_body), Modifier.padding(top = 4.dp))
        }
    }
    item { BigButton(stringResource(R.string.training_bring), enabled = !state.busy) { actions.read(day) } }
    item { TextButton({ actions.goTo(state.notes?.at ?: 0) }) { Text(stringResource(R.string.training_back_to_sets)) } }
    item { TextButton(onLeave) { Text(stringResource(R.string.training_see_session)) } }
}

// After --------------------------------------------------------------------------------------------

/** What the watch recorded and does not fit the plan by itself: asked, never guessed. */
@Composable
private fun Reading(
    reading: WatchReading,
    day: TrainingDay,
    exercises: List<ExerciseOption>,
    state: TrainingState,
    actions: TrainingActions,
) {
    val answers = state.answers
    val session = day.waiting?.exercises.orEmpty()
    val asked = reading.sets.filter { it.questions.isNotEmpty() }
    val open = asked.sumOf { it.open(answers[it.index], exercises, session).size }
    LazyScreen {
        item { Text(stringResource(R.string.reading_title), Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge) }
        for (set in asked) {
            item(key = set.index) { SetQuestion(set, answers[set.index], session, exercises, actions::answer) }
        }
        item {
            Section {
                CardTitle(stringResource(R.string.reading_rest))
                for ((name, sets) in reading.sets.filter { it.questions.isEmpty() }.groupBy { it.exercise.orEmpty() }) {
                    Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text(name, Modifier.weight(1f))
                        val rounds = sets.groupBy { it.number }.values // the two sides of a set are one
                        val unit = if (sets.all { it.reps == null }) " s" else ""
                        Text(rounds.map { r -> r.map { (it.reps ?: it.seconds ?: 0.0).shown() }.distinct().joinToString("/") }.joinToString(" · ") + unit)
                    }
                }
                if (reading.missing.isNotEmpty()) {
                    Small(
                        stringResource(R.string.reading_missing, reading.missing.joinToString(", ")),
                        Modifier.padding(top = 8.dp),
                        MaterialTheme.colorScheme.tertiary,
                    )
                }
            }
        }
        item {
            BigButton(stringResource(R.string.reading_save), enabled = open == 0 && !state.busy) {
                actions.confirm(day.day)
            }
        }
        item { TextButton(actions::closeReading) { Text(stringResource(R.string.reading_later)) } }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SetQuestion(
    set: WatchSet,
    answer: SetAnswer?,
    session: List<Line>,
    exercises: List<ExerciseOption>,
    onAnswer: (SetAnswer) -> Unit,
) = Section {
    var all by remember { mutableStateOf(false) }
    val now = answer ?: SetAnswer(set.index)
    val open = set.open(answer, exercises, session)
    val named = "which_exercise" in set.questions || "other_name" in set.questions
    CardTitle(
        when {
            "other_name" in set.questions -> stringResource(R.string.reading_other_name, set.exercise.orEmpty())
            named -> stringResource(R.string.reading_unknown)
            else -> set.exercise.orEmpty()
        },
    )
    Small(
        listOfNotNull(
            set.reps?.let { pluralStringResource(R.plurals.repetitions, it.toInt(), it.shown()) },
            set.seconds?.let { "${it.shown()} s" },
            "${set.watchKg.shown(1)} kg".takeIf { set.watchKg > 0 },
        ).joinToString(" · "),
    )
    FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (named) {
            val names = if (all) exercises.map { it.name } else (listOfNotNull(set.exercise) + session.map { it.exercise }).distinct()
            for (name in names) {
                FilterChip(now.exercise == name, { onAnswer(SetAnswer(set.index, exercise = name)) }, { Text(name) })
            }
            if (!all) FilterChip(false, { all = true }, { Text(stringResource(R.string.reading_another)) })
        }
        FilterChip(now.discard, { onAnswer(SetAnswer(set.index, discard = !now.discard)) }, { Text(stringResource(R.string.reading_discard)) })
    }
    if (now.discard) return@Section
    if ("which_side" in open || now.side != null) {
        Small(stringResource(R.string.reading_side), Modifier.padding(top = 8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(now.side == Side.LEFT, { onAnswer(now.copy(side = Side.LEFT)) }, { Text(stringResource(R.string.side_left)) })
            FilterChip(now.side == Side.RIGHT, { onAnswer(now.copy(side = Side.RIGHT)) }, { Text(stringResource(R.string.side_right)) })
        }
    }
    if ("which_load" in open || now.load != null) {
        Small(stringResource(R.string.reading_load), Modifier.padding(top = 8.dp))
        for (load in set.loadsFor((now.exercise ?: set.exercise).orEmpty(), exercises, session)) {
            FilterChip(now.load == load, { onAnswer(now.copy(load = load)) }, { Text(loadText(load)) })
        }
    }
    if ("how_many" in set.questions) {
        var typed by remember { mutableStateOf("") }
        NumberField(
            typed,
            {
                typed = it
                onAnswer(now.copy(value = it.typedNumber()?.takeIf { n -> n > 0 }))
            },
            stringResource(R.string.reading_how_many),
            Modifier.fillMaxWidth().padding(top = 8.dp),
            last = true,
        )
    }
}

@Composable
private fun DoneHeader(session: SessionDone) = Section {
    SessionTitle(session.sessionType ?: stringResource(R.string.training_done_title), stringResource(R.string.done_mark))
    Small(stringResource(R.string.training_done_body))
    if (session.notDone.isNotEmpty()) {
        Small(stringResource(R.string.training_not_done, session.notDone.joinToString(", ")), color = MaterialTheme.colorScheme.tertiary)
    }
}

@Composable
fun DoneSession(session: SessionDone) {
    DoneHeader(session)
    for (e in session.exercises) DoneCard(e)
}

@Composable
private fun DoneCard(e: ExerciseDone) = Section {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        CardTitle(e.exercise, Modifier.weight(1f))
        val unit = if (e.measure == SECONDS) " s" else ""
        Text(e.values { it.value.shown() } + unit, style = MaterialTheme.typography.titleMedium)
    }
    for ((load, kg) in e.sets.map { it.load to it.loadKg }.distinct()) Small(loadText(load, kg))
    if (e.setType != SetType.SKILL) {
        if (e.sets.any { it.target != null }) Small(stringResource(R.string.training_plan, e.values { it.target?.shown() ?: "–" }))
        if (e.sets.any { it.rir != null }) Small("RIR ${e.values { it.rir?.shown() ?: "–" }}")
        Small(stringResource(R.string.training_next_time), Modifier.padding(top = 8.dp))
        val next = e.next
        if (next.exercise != e.exercise) Text(next.exercise, color = MaterialTheme.colorScheme.primary)
        Text(
            "${targets(next.targets, e.measure)}\n${loadText(next.load, next.loadKg)}",
            color = MaterialTheme.colorScheme.primary,
        )
        if ("exhausted" in next.flags) Small(stringResource(R.string.training_exhausted), color = MaterialTheme.colorScheme.tertiary)
    }
}

/** Set by set; the two sides of one are together, and shown apart only when they differ. */
@Composable
fun ExerciseDone.values(of: @Composable (SetDone) -> String): String {
    val rounds = sets.groupBy { it.number }.toSortedMap().values
    return rounds.map { sides ->
        val alone = when (sides.singleOrNull()?.side) {
            Side.LEFT -> " (${stringResource(R.string.side_left).lowercase(locale())})"
            Side.RIGHT -> " (${stringResource(R.string.side_right).lowercase(locale())})"
            null -> ""
        }
        sides.map { of(it) }.distinct().joinToString("/") + alone
    }.joinToString(" · ")
}
