package com.xmglord.healthplanner.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.Snapshot
import java.time.LocalDate
import com.xmglord.healthplanner.data.room

enum class Tab(@param:StringRes val label: Int, @param:DrawableRes val icon: Int) {
    TODAY(R.string.tab_today, R.drawable.ic_today),
    PLAN(R.string.tab_plan, R.drawable.ic_list),
    TRAINING(R.string.tab_training, R.drawable.ic_training),
    PROGRESS(R.string.tab_progress, R.drawable.ic_progress),
}

@Composable
fun PlannerApp(state: PlannerState, actions: PlannerActions, start: Tab = Tab.TODAY) =
    CompositionLocalProvider(LocalStrayTaps provides remember { StrayTaps() }) { Screens(state, actions, start) }

@Composable
private fun Screens(state: PlannerState, real: PlannerActions, start: Tab) {
    val snapshot = state.planner?.snapshot
    var short by remember { mutableStateOf<ShortStock?>(null) }
    val eatingNow by rememberUpdatedState(state.eating)
    val actions = remember(real, snapshot) { if (snapshot == null) real else PantryGuard(real, snapshot, { eatingNow }) { short = it } }
    val today = state.today
    if (snapshot == null || today == null) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            if (state.planner != null && !state.signedIn) Welcome(state.signInFailed, actions) else Loading()
        }
        return
    }
    val tabs = rememberSaveableStateHolder()
    var tab by rememberSaveable { mutableStateOf(start) }
    var account by rememberSaveable { mutableStateOf(false) }
    var logging by rememberSaveable { mutableStateOf(false) }
    // Leaving it for a look at another tab loses nothing.
    var outside by rememberSaveable { mutableStateOf(false) }
    val takePhoto = rememberFoodCamera(actions)
    var ask by remember { mutableStateOf<Open?>(null) }
    // The label of something new, or figures the user knows: for the meal being written down.
    var typing by rememberSaveable { mutableStateOf(false) }
    val eat = Eat(
        start = { day, meal ->
            actions.eating.start(day, meal ?: snapshot.nextToWeigh(day) ?: Meal.SNACK)
            outside = true
        },
        correct = { day, entry ->
            actions.eating.correct(day, entry)
            outside = true
        },
        look = { day, meal ->
            actions.eating.look(day, meal)
            outside = true
        },
    )
    BackHandler(account) { account = false }
    BackHandler(!account && tab != Tab.TODAY) { tab = Tab.TODAY }
    Scaffold(
        LocalStrayTaps.current.guard,
        bottomBar = {
            Menu(tab.takeIf { !account }, { logging = true }) {
                tab = it
                outside = false
                account = false
            }
        },
    ) { padding ->
        Column(Modifier.padding(padding).consumeWindowInsets(padding).imePadding().fillMaxSize()) {
            if (account) {
                AccountBar { account = false }
                AccountScreen(state, actions)
                return@Column
            }
            val eating = state.eating?.takeIf { outside }
            if (eating != null) {
                EatingScreen(eating, snapshot, today, actions, takePhoto, { typing = true }) { outside = false }
                return@Column
            }
            val openAccount = { account = true }
            Banners(state, actions, openAccount)
            // Half-typed weights are still there after a look at another tab.
            val wholes = remember(snapshot.training) { snapshot.training?.exercises.orEmpty().wholes() }
            CompositionLocalProvider(LocalWholes provides wholes) {
                tabs.SaveableStateProvider(tab) {
                    Column {
                        if (tab != Tab.TODAY) ScreenBar(stringResource(tab.label), openAccount)
                        when (tab) {
                            Tab.TODAY -> DayScreen(snapshot, today, actions, openAccount, ask, { ask = null }, eat, state.diet)
                            Tab.PLAN -> PlanScreen(snapshot, today, actions, state.planner.hidden, state.week, eat, state.diet)
                            Tab.TRAINING -> TrainingScreen(snapshot.training, today, state.training, actions.training, snapshot.days) { changed ->
                                actions.week.begin(snapshot, today, changed)
                                tab = Tab.PLAN
                            }
                            Tab.PROGRESS -> ProgressScreen(snapshot)
                        }
                    }
                }
            }
        }
    }
    // What fits is a question about today; another day is only being written down.
    LabelSheet(state.label, actions, snapshot.products, snapshot.days.find { it.day == today && it.day == state.label?.day }?.room())
    short?.let { ShortStockSheet(it, real) { short = null } }
    state.fill?.let { fill -> snapshot.days.find { it.day == fill.day }?.let { FillSheet(fill, it, actions) } }
    state.eating?.takeIf { typing }?.let { now ->
        AddFoodSheet(
            now.meal,
            snapshot.products,
            snapshot.past(),
            { typing = false },
            onLabel = {
                typing = false
                actions.startLabel(now.day, it)
            },
        ) { meal, item ->
            outside = false
            actions.logFood(now.day, meal, item)
        }
    }
    if (logging) {
        val day = snapshot.days.find { it.day == today }
        LogSheet(day, day?.let(snapshot::mealOrder).orEmpty(), { logging = false }) {
            logging = false
            account = false
            tab = Tab.TODAY
            if (it is Open.Add) eat.start(today, null) else ask = it
        }
    }
}

private fun Snapshot.nextToWeigh(on: LocalDate): Meal? = days.find { it.day == on }?.let { day ->
    mealOrder(day).firstOrNull { day.mealState(it) == MealState.TO_WEIGH || day.mealState(it) == MealState.TO_LOG }
}

/** Two screens, the button to log from any of them, and two more. */
@Composable
private fun Menu(selected: Tab?, onLog: () -> Unit, onTab: (Tab) -> Unit) = NavigationBar {
    for (t in Tab.entries) {
        if (t == Tab.TRAINING) {
            Box(Modifier.weight(1f).align(Alignment.CenterVertically), contentAlignment = Alignment.Center) {
                FilledIconButton(onLog, Modifier.size(56.dp)) {
                    Icon(painterResource(R.drawable.ic_add), stringResource(R.string.log_something))
                }
            }
        }
        NavigationBarItem(
            selected = t == selected,
            onClick = { onTab(t) },
            icon = { Icon(painterResource(t.icon), contentDescription = null) },
            label = { Text(stringResource(t.label), maxLines = 1) },
        )
    }
}

/** What can be logged now, whatever screen it is asked from; today opens with it. */
@Composable
private fun LogSheet(day: DayView?, order: List<Meal>, onClose: () -> Unit, onAsk: (Open) -> Unit) =
    Sheet(stringResource(R.string.log_title), onClose) {
        if (day == null) {
            Text(stringResource(R.string.no_plan))
            return@Sheet
        }
        Small(stringResource(if (day.closed) R.string.logs_today_closed else R.string.logs_today))
        val weighed = day.weighIns.find { it.countsForDay }
        val rows = order.filter { day.mealState(it) == MealState.TO_WEIGH }
            .map { stringResource(R.string.weigh_meal, stringResource(it.label)) to Open.Weigh(it) } + listOf(
            stringResource(R.string.what_did_you_eat) to Open.Add(null),
            stringResource(R.string.try_one) to Open.TryCraving,
            if (weighed == null) {
                stringResource(R.string.my_weight) to Open.NewWeighIn
            } else {
                stringResource(R.string.correct_weigh_in) to Open.FixWeighIn(weighed)
            },
        )
        for ((text, ask) in rows) {
            HorizontalDivider()
            Text(
                text,
                Modifier.fillMaxWidth().clickable { onAsk(ask) }.padding(vertical = 18.dp),
                style = MaterialTheme.typography.titleMedium,
            )
        }
    }

@Composable
private fun AccountBar(onBack: () -> Unit) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 4.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    IconButton(onBack) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
    Text(stringResource(R.string.tab_account), style = MaterialTheme.typography.titleLarge)
}

@Composable
private fun Loading() = Box(contentAlignment = Alignment.Center) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
        CircularProgressIndicator()
        Text(stringResource(R.string.loading), color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Welcome(failed: Boolean, actions: PlannerActions) = Column(
    Modifier.fillMaxSize().padding(32.dp),
    verticalArrangement = Arrangement.Center,
) {
    Text(stringResource(R.string.app_name), style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
    Spacer(Modifier.height(8.dp))
    Text(stringResource(R.string.welcome), style = MaterialTheme.typography.displaySmall)
    Spacer(Modifier.height(16.dp))
    Text(stringResource(R.string.welcome_body), color = MaterialTheme.colorScheme.onSurfaceVariant)
    Spacer(Modifier.height(32.dp))
    if (failed) {
        Text(
            stringResource(R.string.sign_in_failed),
            Modifier.fillMaxWidth().padding(bottom = 12.dp),
            color = MaterialTheme.colorScheme.error,
            textAlign = TextAlign.Center,
        )
    }
    Button(onClick = actions::signIn, Modifier.fillMaxWidth().height(52.dp)) { Text(stringResource(R.string.sign_in)) }
}

/** Only what needs the user. Waiting for the network is normal and shown where it applies. */
@Composable
private fun Banners(state: PlannerState, actions: PlannerActions, review: () -> Unit) {
    val refused = state.planner?.refused.orEmpty().size
    if (!state.signedIn) {
        Banner(stringResource(R.string.signed_out_banner), stringResource(R.string.sign_in), actions::signIn)
    }
    val labels = state.waitingLabels
    if (labels > 0 && state.label == null) {
        Banner(pluralStringResource(R.plurals.waiting_labels, labels, labels), stringResource(R.string.read_label), actions::readLabel)
    }
    if (refused > 0) {
        Banner(pluralStringResource(R.plurals.refused_banner, refused, refused), stringResource(R.string.review), review)
    }
}

@Composable
private fun Banner(text: String, action: String, onAction: () -> Unit) = Surface(
    color = MaterialTheme.colorScheme.tertiaryContainer,
    contentColor = MaterialTheme.colorScheme.onTertiaryContainer,
) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, Modifier.weight(1f).padding(vertical = 8.dp), style = MaterialTheme.typography.bodyMedium)
        TextButton(onClick = onAction) { Text(action, color = MaterialTheme.colorScheme.onTertiaryContainer) }
    }
}
