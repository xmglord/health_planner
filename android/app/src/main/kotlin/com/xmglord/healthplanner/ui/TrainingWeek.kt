package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.PastDay
import com.xmglord.healthplanner.api.PastWeek
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.PlannedSession
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunsHome
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.Sport
import com.xmglord.healthplanner.api.TrainingDay
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.WeekSessions
import com.xmglord.healthplanner.api.dayType
import com.xmglord.healthplanner.api.sessionOf
import java.time.LocalDate
import java.time.format.TextStyle

private const val WEEK = 7
private val SORE = listOf(
    "shoulder" to R.string.region_shoulder,
    "elbow" to R.string.region_elbow,
    "wrist" to R.string.region_wrist,
    "grip" to R.string.region_grip,
    "lower_back" to R.string.region_lower_back,
    "hip" to R.string.region_hip,
    "knee" to R.string.region_knee,
    "ankle" to R.string.region_ankle,
)

@Composable
fun RunKind.title(): String = stringResource(
    when (this) {
        RunKind.EASY -> R.string.run_easy
        RunKind.LONG -> R.string.run_long
        RunKind.INTERVALS -> R.string.run_intervals
    },
)

@Composable
fun WeekSession.title(): String = when (kind) {
    SessionKind.RUN -> RunKind.entries.first { it.code == code }.title()
    SessionKind.STRENGTH -> name.orEmpty()
    SessionKind.LIGHT -> stringResource(R.string.session_light, name.orEmpty())
}

/** The week, and the chosen day in full: nothing opens on top of it. A change is saved at once. */
@Composable
fun TrainingWeek(
    home: TrainingHome,
    day: TrainingDay,
    today: LocalDate,
    state: TrainingState,
    actions: TrainingActions,
    diet: List<DayView>,
    onMeals: (Set<LocalDate>) -> Unit,
    onDay: (LocalDate) -> Unit,
    onBegin: (PlannedSession) -> Unit,
) {
    val on = day.day
    val current = today.monday()
    // The week on top. While something is moved it may be another than the chosen day's.
    var shownDay by rememberSaveable { mutableStateOf(on.monday().toEpochDay()) }
    val shown = LocalDate.ofEpochDay(shownDay)
    var moving by rememberSaveable(on.toEpochDay()) { mutableStateOf<String?>(null) }
    var adding by rememberSaveable(on.toEpochDay()) { mutableStateOf(false) }
    var meals by remember { mutableStateOf<Set<LocalDate>>(emptySet()) }
    val week = List(WEEK) { i -> shown.plusDays(i.toLong()).let { d -> home.week.find { it.day == d } ?: WeekSessions(d, emptyList()) } }
    val care = state.care
    val gone = on < today
    fun runDay(d: LocalDate) = state.freshRun?.takeIf { it.day == d } ?: home.runs?.let { r -> (r.days + r.earlier).find { it.day == d } }
    val runDay = runDay(on)
    fun recorded(d: LocalDate) =
        state.past[d.monday()].on(d, if (d == on) day else (home.days + home.earlier).find { it.day == d }, runDay(d))
    // Of a day that passed, what the week had for it says nothing; only what still waits for its reading.
    val open = on >= today.minusDays(1)
    val sessions = if (gone) {
        listOfNotNull(runDay?.planned?.takeIf { open }?.let { sessionOf(it.plan.kind.code) })
    } else {
        home.week.find { it.day == on }?.sessions.orEmpty()
    }
    LaunchedEffect(shown) {
        if (shown <= current && (shown == current || state.past[shown]?.complete != true)) actions.look(shown)
    }

    /** Days whose type changes have other targets, so what was planned to eat may not fit them. */
    fun save(changed: Map<LocalDate, List<WeekSession>>) {
        meals = changed.filter { (d, there) ->
            val view = diet.find { it.day == d && d > today } ?: return@filter false
            view.dayType.effective != there.dayType() && view.plan.any { it.status == PlanStatus.PENDING }
        }.keys
        actions.plan(changed)
    }

    /** It takes the place of what was there, which comes to this day. */
    fun moveTo(to: LocalDate) {
        val session = sessions.find { it.code == moving } ?: return
        val there = home.week.find { it.day == to }?.sessions.orEmpty().filter { it.code != session.code }
        val here = sessions.filter { it.code != session.code }
        moving = null
        save(mapOf(on to (here + there.filter { t -> here.none { it.code == t.code } }), to to listOf(session)))
        onDay(to)
    }
    fun backToToday() {
        shownDay = current.toEpochDay()
        onDay(today)
    }
    BackHandler(on != today) { backToToday() }
    BackHandler(moving != null) { moving = null }
    val list = rememberLazyListState()
    // The button is at the end of a session, and the days to touch are at the top.
    LaunchedEffect(moving) { if (moving != null) list.animateScrollToItem(0) }

    // Only the first session without a plan is computed by itself; any other, when it is asked for.
    val stored = day.planned.filter { it.status == "saved" }
    val wanted = sessions.firstOrNull { it.kind != SessionKind.RUN }
        ?.takeIf { on >= today && state.proposal?.day != on && day.done.isEmpty() && stored.none { p -> p.sessionType == it.name } }
    val idle = !state.busy && state.problem == null
    LaunchedEffect(on, wanted?.code, idle) {
        if (wanted != null && idle) actions.propose(on, wanted.name, wanted.kind == SessionKind.LIGHT)
    }

    val foot: @Composable (WeekSession) -> Unit = { session ->
        if (on >= today) {
            Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(8.dp)) {
                TextButton({ moving = session.code }) { Text(stringResource(R.string.move_session)) }
                TextButton({ save(mapOf(on to sessions - session)) }) { Text(stringResource(R.string.remove_session)) }
            }
        }
    }
    LazyColumn(state = list, contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item(key = "week") {
            val first = state.past.values.firstNotNullOfOrNull { it.first }?.monday()
            val from = if (moving != null) current else first
            Strip(
                week, on, today, moving != null, ::recorded,
                before = (from == null || shown > from),
                after = shown <= current,
                onStop = { moving = null },
                onWeek = { by ->
                    val to = shown.plusWeeks(by)
                    shownDay = to.toEpochDay()
                    if (moving == null) onDay(if (to == current) today else to)
                },
            ) { if (moving != null) moveTo(it) else onDay(it) }
        }
        item(key = "day") {
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                CardTitle(if (on == today) stringResource(R.string.today) else on.long(), Modifier.weight(1f))
                if (!gone) {
                    val kcal = diet.find { it.day == on }?.target?.kcal
                    Small(listOfNotNull(stringResource(sessions.dayType().label), kcal?.let { stringResource(R.string.kcal, it.shown()) }).joinToString(" · "))
                } else {
                    TextButton(::backToToday) { Text(stringResource(R.string.back_to_today)) }
                }
            }
        }
        if (meals.isNotEmpty()) {
            item(key = "meals") {
                Section {
                    CardTitle(stringResource(R.string.type_changed))
                    Small(stringResource(R.string.type_changed_body, meals.sorted().map { it.long() }.joinToString(", ")))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TextButton({
                            val days = meals
                            meals = emptySet()
                            onMeals(days)
                        }) { Text(stringResource(R.string.adjust_meals)) }
                        TextButton({ meals = emptySet() }) { Text(stringResource(R.string.leave_meals)) }
                    }
                }
            }
        }
        if (state.freshRun == null || state.freshRun.day == on) {
            for (ask in state.runAsks) item(key = "ask ${ask.activityId}") { WhatWasIt(ask, on, state.busy, actions) }
        }
        val kinds = sessions.map { it.code }
        // Asked for in the chat, or done instead of what the week says.
        val others = stored.filter { p -> open && sessions.none { it.name == p.sessionType } }.map { sessionOf("strength:${it.sessionType}") }
        for (s in sessions + others) {
            item(key = "${on.toEpochDay()} ${s.code}") {
                if (s.kind == SessionKind.RUN) {
                    home.runs?.let { runs -> RunCard(s.run(), on, today, runDay, runs, state, actions) { foot(s) } }
                } else {
                    val touched = care.touches(home.outlines.find { it.name == s.name }, on).map { it.name }.toSet()
                    StrengthCard(s, day, today, home, state, actions, touched, onBegin) { if (s !in others) foot(s) }
                }
            }
        }
        if (gone) {
            past(recorded(on), state.past[on.monday()], sessions.isEmpty() && others.isEmpty(), on, home, state, actions)
        } else {
            for (done in day.done.filter { d -> (sessions + others).none { it.name == d.sessionType } }) {
                item(key = "done ${done.id}") { Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { DoneSession(done) } }
            }
            for (run in runDay?.done.orEmpty().filter { it.kind?.code !in kinds }) {
                item(key = "run ${run.id}") { home.runs?.let { OtherRun(run, it) } }
            }
            if (sessions.isEmpty() && others.isEmpty() && day.done.isEmpty() && runDay?.done.isNullOrEmpty()) {
                item(key = "rest") {
                    Section {
                        CardTitle(stringResource(R.string.type_rest))
                        Small(stringResource(R.string.rest_body))
                    }
                }
            }
        }
        if (on <= today) recorded(on).walks.takeIf { it.isNotEmpty() }?.let { item(key = "walks") { Walks(it) } }
        if (on >= today) {
            item(key = "add") { Add(home, sessions, adding, { adding = it }) { save(mapOf(on to sessions + it)) } }
            item(key = "care") { LookAfter(home, care, on, actions) }
        }
        // Until a week is used, the diet may still count its days as something else.
        val apart = week.filter { d -> d.day >= today && diet.find { it.day == d.day }?.let { it.dayType.effective != d.sessions.dayType() } == true }
        if (apart.isNotEmpty()) {
            item(key = "apart") {
                Section {
                    Text(stringResource(R.string.diet_apart, apart.map { it.day.long() }.joinToString(", ")))
                    BigButton(stringResource(R.string.use_week)) { save(week.filter { it.day >= today }.associate { it.day to it.sessions }) }
                }
            }
        }
        val runs = home.runs
        if (runs != null && shown == current) {
            item(key = "distance") { Distance(runs, week.filter { it.day >= today }) }
        } else if (shown < current && state.past[shown] != null) {
            item(key = "distance") { Aside(stringResource(R.string.week_run), km(week.sumOf { d -> recorded(d.day).runs.sumOf { it.done.distanceM } })) }
        }
    }
}

private fun WeekSession.run() = RunKind.entries.first { it.code == code }

private fun List<String>.joined(): String? = takeIf { it.isNotEmpty() }?.joinToString(" + ")

/** What was done on a day that passed, or why there is nothing to say. */
private fun LazyListScope.past(
    did: PastDay,
    week: PastWeek?,
    nothingWaits: Boolean,
    on: LocalDate,
    home: TrainingHome,
    state: TrainingState,
    actions: TrainingActions,
) {
    for (s in did.sessions) item(key = "done ${s.done.id}") { PastSessionCard(s) }
    for (r in did.runs) item(key = "run ${r.done.id}") { OtherRun(r.done, home.runs, r.figures) }
    val asked = state.runAsks.map { it.activityId }
    for (f in did.others.filter { it.activityId !in asked }) item(key = "seen ${f.activityId}") { Unread(f, on, state.busy, actions) }
    val monday = on.monday()
    when {
        week?.complete == true -> if (!did.trained && nothingWaits) {
            item(key = "none") {
                Section {
                    CardTitle(stringResource(R.string.no_training))
                    Small(stringResource(R.string.no_training_body))
                }
            }
        }
        state.looking == monday -> item(key = "looking") { LinearProgressIndicator(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 16.dp)) }
        week != null || state.pastFailed -> item(key = "failed") {
            Section {
                Text(stringResource(if (week != null) R.string.past_offline else R.string.past_unread))
                TextButton({ actions.look(monday) }) { Text(stringResource(R.string.retry)) }
            }
        }
    }
}

@Composable
private fun range(monday: LocalDate) = stringResource(R.string.week_range, monday.short(), monday.plusDays(WEEK - 1L).short())

/** Seven days to touch, and the weeks before and after. While something is moved, touching a day puts it there. */
@Composable
private fun Strip(
    week: List<WeekSessions>,
    on: LocalDate,
    today: LocalDate,
    moving: Boolean,
    recorded: (LocalDate) -> PastDay,
    before: Boolean,
    after: Boolean,
    onStop: () -> Unit,
    onWeek: (Long) -> Unit,
    onDay: (LocalDate) -> Unit,
) = Section {
    val colors = MaterialTheme.colorScheme
    val monday = week.first().day
    if (moving) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CardTitle(stringResource(R.string.move_where), Modifier.weight(1f))
            TextButton(onStop) { Text(stringResource(R.string.cancel)) }
        }
        Small(stringResource(R.string.move_swap))
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        IconButton({ onWeek(-1) }, enabled = before) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.week_before)) }
        val title = when (monday) {
            today.monday() -> stringResource(R.string.this_week)
            today.monday().plusWeeks(1) -> stringResource(R.string.next_week)
            else -> range(monday)
        }
        CardTitle(title, Modifier.weight(1f).wrapContentWidth())
        IconButton({ onWeek(1) }, enabled = after) { Icon(painterResource(R.drawable.ic_next), stringResource(R.string.week_after)) }
    }
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), Arrangement.spacedBy(4.dp)) {
        for (d in week) {
            val open = !moving || (d.day >= today && d.day != on)
            val chosen = d.day == on
            val did = if (d.day <= today) recorded(d.day) else PastDay(d.day)
            val gone = d.day < today
            val lifts = if (gone) did.sessions.size + did.others.count { it.kind == Sport.STRENGTH } else d.sessions.count { it.kind != SessionKind.RUN }
            val runs = if (gone) did.runs.size + did.others.count { it.kind == Sport.RUN } else d.sessions.count { it.kind == SessionKind.RUN }
            val names = if (gone) did.titles() else d.sessions.map { it.title() }
            val about = "${d.day.long()}: ${names.joined() ?: stringResource(if (gone) R.string.no_training else R.string.type_rest)}"
            val ink = when {
                !open -> colors.onSurfaceVariant.copy(alpha = 0.4f)
                chosen -> colors.onPrimaryContainer
                d.day == today -> colors.primary
                else -> colors.onSurface
            }
            Column(
                Modifier.weight(1f).clip(RoundedCornerShape(14.dp))
                    .background(if (chosen) colors.primaryContainer else if (moving && open) colors.surfaceContainerHighest else Color.Transparent)
                    .clickable(enabled = open) { onDay(d.day) }
                    .clearAndSetSemantics {
                        contentDescription = about
                        selected = chosen
                        if (open) {
                            onClick {
                                onDay(d.day)
                                true
                            }
                        }
                    }
                    .heightIn(min = 64.dp).padding(vertical = 8.dp),
                Arrangement.spacedBy(4.dp),
                Alignment.CenterHorizontally,
            ) {
                Text(d.day.dayOfWeek.getDisplayName(TextStyle.NARROW, locale()), style = MaterialTheme.typography.labelMedium, color = ink)
                Text("${d.day.dayOfMonth}", style = MaterialTheme.typography.titleMedium, color = ink, fontWeight = if (d.day == today) FontWeight.Bold else FontWeight.SemiBold)
                Row(Modifier.height(6.dp), Arrangement.spacedBy(3.dp), Alignment.CenterVertically) {
                    repeat(lifts) { Box(Modifier.size(6.dp).clip(CircleShape).background(colors.primary)) }
                    repeat(runs) { Box(Modifier.size(6.dp).clip(CircleShape).background(RunBlue)) }
                    if (did.walks.isNotEmpty()) Dash()
                }
            }
        }
    }
}

@Composable
private fun PastDay.titles(): List<String> =
    sessions.map { it.done.sessionType ?: stringResource(R.string.type_strength) } +
        runs.map { it.done.kind?.title() ?: stringResource(R.string.run_free) } + others.map { it.name }

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Add(home: TrainingHome, there: List<WeekSession>, open: Boolean, onOpen: (Boolean) -> Unit, onAdd: (WeekSession) -> Unit) {
    if (!open) {
        OutlinedButton({ onOpen(true) }, Modifier.fillMaxWidth().heightIn(min = 52.dp)) { Text(stringResource(R.string.add_session)) }
        return
    }
    val codes = RunKind.entries.filter { home.runs != null }.map { it.code } + home.outlines.map { "strength:${it.name}" } + home.outlines.map { "light:${it.name}" }
    Section {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CardTitle(stringResource(R.string.add_session), Modifier.weight(1f))
            TextButton({ onOpen(false) }) { Text(stringResource(R.string.cancel)) }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            // The light one of a session is that session.
            for (session in codes.map(::sessionOf).filter { s -> there.none { it.code == s.code || (it.name != null && it.name == s.name) } }) {
                FilterChip(false, {
                    onOpen(false)
                    onAdd(session)
                }, { Text(session.title()) })
            }
        }
    }
}

/** What hurts and what is missing: it marks exercises, and the user decides. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LookAfter(home: TrainingHome, care: Care, on: LocalDate, actions: TrainingActions) = Section {
    var sore by rememberSaveable { mutableStateOf(care.sore.isNotEmpty()) }
    var missing by rememberSaveable { mutableStateOf(care.missing.isNotEmpty()) }
    CardTitle(stringResource(R.string.care_title))
    FlowRow(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(sore || care.sore.isNotEmpty(), { sore = !sore }, { Text(stringResource(R.string.care_sore)) })
        FilterChip(missing || care.missing.isNotEmpty(), { missing = !missing }, { Text(stringResource(R.string.care_missing)) })
    }
    if (sore) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((region, label) in SORE) {
                val marked = region in care.sore
                FilterChip(marked, { actions.careFor(care.copy(sore = if (marked) care.sore - region else care.sore + region)) }, { Text(stringResource(label)) })
            }
        }
        Small(stringResource(R.string.care_hint))
    }
    if (missing) {
        val equipment = home.outlines.flatMap { o -> o.exercises.flatMap { it.equipment } }.distinct().sorted()
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (e in equipment) {
                val marked = e in care.missing
                // Rain is of a day until it is said to be of the week.
                val whenever = if (care.missing.isEmpty()) on else care.missingOn
                FilterChip(marked, { actions.careFor(care.copy(missing = if (marked) care.missing - e else care.missing + e, missingOn = whenever)) }, { Text(e) })
            }
        }
        if (care.missing.isNotEmpty()) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(care.missingOn == on, { actions.careFor(care.copy(missingOn = on)) }, { Text(stringResource(R.string.care_this_day)) })
                FilterChip(care.missingOn == null, { actions.careFor(care.copy(missingOn = null)) }, { Text(stringResource(R.string.care_all_week)) })
            }
        }
    }
}

/** What the week adds up to, and what the rule allows. Said, not enforced: the user decides. */
@Composable
private fun Distance(runs: RunsHome, ahead: List<WeekSessions>) = Column {
    val planned = ahead.flatMap { it.sessions }.sumOf { s -> runs.next.find { it.kind.code == s.code }?.metres() ?: 0.0 }
    val done = km(runs.distance.doneM)
    val limit = runs.distance.limitM
    Aside(stringResource(R.string.week_distance), if (limit == null) done else stringResource(R.string.km_of, done, km(limit)))
    if (limit != null && runs.distance.doneM + planned > limit) {
        Small(stringResource(R.string.week_distance_over, km(runs.distance.doneM + planned)), Modifier.padding(horizontal = 8.dp), MaterialTheme.colorScheme.tertiary)
    }
}

@Composable
private fun Aside(name: String, value: String) = Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), Arrangement.spacedBy(12.dp)) {
    Small(name, Modifier.weight(1f))
    Small(value)
}
