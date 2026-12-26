package com.xmglord.healthplanner.ui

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
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunsHome
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.TrainingHome
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.WeekSessions
import com.xmglord.healthplanner.api.dayType
import com.xmglord.healthplanner.api.sessionOf
import java.time.LocalDate
import java.time.format.TextStyle

/** Where the tab is: the week, the strength session of a day, or one of its runs. */
sealed interface Opened {
    data object Week : Opened
    data object Strength : Opened
    data class Run(val day: LocalDate, val kind: RunKind) : Opened
}

val OpenedSaver = Saver<Opened, String>(
    save = {
        when (it) {
            Opened.Week -> "week"
            Opened.Strength -> "strength"
            is Opened.Run -> "${it.kind.code} ${it.day}"
        }
    },
    restore = { text ->
        when (text) {
            "week" -> Opened.Week
            "strength" -> Opened.Strength
            else -> Opened.Run(LocalDate.parse(text.substringAfter(' ')), RunKind.entries.first { it.code == text.substringBefore(' ') })
        }
    },
)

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

private sealed interface Asked {
    data class Of(val day: LocalDate) : Asked
    data class Move(val day: LocalDate) : Asked
    data class Add(val day: LocalDate) : Asked
    data object Sore : Asked
    data object Missing : Asked
}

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

/** What goes on each day. Changing one is saved at once, and its type follows. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun TrainingWeek(
    home: TrainingHome,
    today: LocalDate,
    state: TrainingState,
    actions: TrainingActions,
    diet: List<DayView>,
    onMeals: (Set<LocalDate>) -> Unit,
    onOpen: (LocalDate, WeekSession) -> Unit,
) {
    var next by rememberSaveable { mutableStateOf(false) }
    var asked by remember { mutableStateOf<Asked?>(null) }
    var meals by remember { mutableStateOf<Set<LocalDate>>(emptySet()) }
    val week = home.week.drop(if (next) WEEK else 0).take(WEEK)
    val care = state.care
    val close = { asked = null }

    /** Days whose type changes have other targets, so what was planned to eat may not fit them. */
    fun save(changed: Map<LocalDate, List<WeekSession>>) {
        close()
        meals = changed.filter { (day, sessions) ->
            val view = diet.find { it.day == day && day > today } ?: return@filter false
            view.dayType.effective != sessions.dayType() && view.plan.any { it.status == PlanStatus.PENDING }
        }.keys
        actions.plan(changed)
    }

    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(!next, { next = false }, { Text(stringResource(R.string.this_week)) })
                FilterChip(next, { next = true }, { Text(stringResource(R.string.next_week)) })
            }
        }
        item {
            Section {
                for (d in week) {
                    DayRow(d, d.day == today, diet.find { it.day == d.day }?.target?.kcal, touched(home, d, care)) { asked = Asked.Of(d.day) }
                    if (d != week.last()) HorizontalDivider()
                }
            }
        }
        // Until a week is used, the diet may still count its days as something else.
        val apart = week.filter { d -> d.day >= today && diet.find { it.day == d.day }?.let { it.dayType.effective != d.sessions.dayType() } == true }
        if (apart.isNotEmpty()) {
            item {
                Section {
                    Text(stringResource(R.string.diet_apart, apart.map { it.day.long() }.joinToString(", ")))
                    BigButton(stringResource(R.string.use_week)) { save(week.filter { it.day >= today }.associate { it.day to it.sessions }) }
                }
            }
        }
        item {
            Section {
                CardTitle(stringResource(R.string.care_title))
                FlowRow(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(care.sore.isNotEmpty(), { asked = Asked.Sore }, { Text(stringResource(R.string.care_sore)) })
                    FilterChip(care.missing.isNotEmpty(), { asked = Asked.Missing }, { Text(stringResource(R.string.care_missing)) })
                }
            }
        }
        home.runs?.let { runs -> item { Distance(runs, week.takeIf { !next }.orEmpty().filter { it.day >= today }) } }
    }
    when (val now = asked) {
        null -> Unit
        is Asked.Of -> {
            val d = week.find { it.day == now.day } ?: return
            Sheet(d.day.long(), close) {
                Small(stringResource(d.sessions.dayType().label))
                for (s in d.sessions) {
                    Choice(s.title(), touched(home, d.copy(sessions = listOf(s)), care)) {
                        close()
                        onOpen(d.day, s)
                    }
                }
                if (d.day < today) return@Sheet
                if (d.sessions.isNotEmpty()) {
                    TextButton({ asked = Asked.Move(d.day) }) { Text(stringResource(R.string.move_day)) }
                    TextButton({ save(mapOf(d.day to emptyList())) }) { Text(stringResource(R.string.rest_that_day)) }
                }
                TextButton({ asked = Asked.Add(d.day) }) { Text(stringResource(R.string.add_session)) }
            }
        }
        is Asked.Move -> {
            val from = home.week.first { it.day == now.day }
            Sheet(stringResource(R.string.move_to), close) {
                Small(stringResource(R.string.move_hint, from.day.long()))
                for (to in home.week.filter { it.day >= today && it.day != from.day }) {
                    Choice(to.day.long(), to.sessions.map { it.title() }.joined() ?: stringResource(R.string.type_rest)) {
                        save(mapOf(from.day to to.sessions, to.day to from.sessions))
                    }
                }
            }
        }
        is Asked.Add -> {
            val d = home.week.first { it.day == now.day }
            val codes = RunKind.entries.filter { home.runs != null }.map { it.code } + home.outlines.map { "strength:${it.name}" } + home.outlines.map { "light:${it.name}" }
            Sheet(stringResource(R.string.add_session), close) {
                for (code in codes.filter { c -> d.sessions.none { it.code == c } }) {
                    val session = sessionOf(code)
                    Choice(session.title(), null) { save(mapOf(d.day to d.sessions + session)) }
                }
            }
        }
        Asked.Sore -> Sheet(stringResource(R.string.care_sore), close) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for ((region, label) in SORE) {
                    val on = region in care.sore
                    FilterChip(on, { actions.careFor(care.copy(sore = if (on) care.sore - region else care.sore + region)) }, { Text(stringResource(label)) })
                }
            }
            Small(stringResource(R.string.care_hint), Modifier.padding(top = 8.dp))
        }
        Asked.Missing -> Sheet(stringResource(R.string.care_missing), close) {
            val equipment = home.outlines.flatMap { o -> o.exercises.flatMap { it.equipment } }.distinct().sorted()
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (e in equipment) {
                    val on = e in care.missing
                    FilterChip(on, { actions.careFor(care.copy(missing = if (on) care.missing - e else care.missing + e)) }, { Text(e) })
                }
            }
            Small(stringResource(R.string.care_when), Modifier.padding(top = 12.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(care.missingOn == null, { actions.careFor(care.copy(missingOn = null)) }, { Text(stringResource(R.string.care_all_week)) })
                for (d in home.week.filter { it.day >= today }.take(WEEK)) {
                    FilterChip(care.missingOn == d.day, { actions.careFor(care.copy(missingOn = d.day)) }, { Text(d.day.relativeTo(today)) })
                }
            }
        }
    }
    if (meals.isNotEmpty()) {
        AlertDialog(
            onDismissRequest = { meals = emptySet() },
            title = { Text(stringResource(R.string.type_changed)) },
            text = { Text(stringResource(R.string.type_changed_body, meals.sorted().map { it.long() }.joinToString(", "))) },
            confirmButton = {
                TextButton({
                    val days = meals
                    meals = emptySet()
                    onMeals(days)
                }) { Text(stringResource(R.string.adjust_meals)) }
            },
            dismissButton = { TextButton({ meals = emptySet() }) { Text(stringResource(R.string.leave_meals)) } },
        )
    }
}

private fun List<String>.joined(): String? = takeIf { it.isNotEmpty() }?.joinToString(" + ")

/** The exercises of a day that what hurts or is missing touches, by name. */
@Composable
private fun touched(home: TrainingHome, d: WeekSessions, care: Care): String? {
    val names = d.sessions.filter { it.kind != SessionKind.RUN }
        .flatMap { s -> care.touches(home.outlines.find { it.name == s.name }, d.day) }.map { it.name }.distinct()
    return if (names.isEmpty()) null else stringResource(R.string.care_touches, names.joinToString(", "))
}

@Composable
private fun DayRow(d: WeekSessions, today: Boolean, kcal: Double?, warning: String?, onOpen: () -> Unit) = Row(
    Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 60.dp).padding(vertical = 8.dp),
    Arrangement.spacedBy(12.dp),
    Alignment.CenterVertically,
) {
    val colors = MaterialTheme.colorScheme
    Text(
        d.day.dayOfWeek.getDisplayName(TextStyle.SHORT, locale()).replaceFirstChar { it.titlecase(locale()) },
        Modifier.width(48.dp),
        color = if (today) colors.primary else colors.onSurface,
        fontWeight = if (today) FontWeight.Bold else FontWeight.SemiBold,
    )
    Column(Modifier.weight(1f)) {
        Text(d.sessions.map { it.title() }.joined() ?: stringResource(R.string.type_rest), fontWeight = FontWeight.SemiBold)
        Small(listOfNotNull(stringResource(d.sessions.dayType().label), kcal?.let { stringResource(R.string.kcal, it.shown()) }).joinToString(" · "))
        warning?.let { Small(it, color = colors.tertiary) }
    }
    Icon(painterResource(R.drawable.ic_next), contentDescription = null, tint = colors.onSurfaceVariant)
}

@Composable
private fun Choice(title: String, detail: String?, onChoose: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onChoose).heightIn(min = 52.dp).padding(vertical = 10.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium)
        detail?.let { Small(it) }
    }
    HorizontalDivider()
}

/** What the week adds up to, and what the rule allows. Said, not enforced: the user decides. */
@Composable
private fun Distance(runs: RunsHome, ahead: List<WeekSessions>) = Section {
    CardTitle(stringResource(R.string.week_distance))
    val planned = ahead.flatMap { it.sessions }.sumOf { s -> runs.next.find { it.kind.code == s.code }?.metres() ?: 0.0 }
    val total = runs.distance.doneM + planned
    val limit = runs.distance.limitM
    Small(stringResource(R.string.week_distance_done, km(runs.distance.doneM), km(total)))
    if (limit != null) {
        val over = total > limit
        Small(
            stringResource(if (over) R.string.week_distance_over else R.string.week_distance_limit, km(limit)),
            color = if (over) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
