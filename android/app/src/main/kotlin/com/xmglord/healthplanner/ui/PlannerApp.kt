package com.xmglord.healthplanner.ui

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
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
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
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

enum class Tab(@param:StringRes val label: Int, @param:DrawableRes val icon: Int) {
    TODAY(R.string.tab_today, R.drawable.ic_today),
    WEEK(R.string.tab_week, R.drawable.ic_list),
    PROGRESS(R.string.tab_progress, R.drawable.ic_progress),
    ACCOUNT(R.string.tab_account, R.drawable.ic_account),
}

@Composable
fun PlannerApp(state: PlannerState, actions: PlannerActions, start: Tab = Tab.TODAY) {
    val snapshot = state.planner?.snapshot
    val today = state.today
    if (snapshot == null || today == null) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            if (state.planner != null && !state.signedIn) Welcome(state.signInFailed, actions) else Loading()
        }
        return
    }
    val tabs = rememberSaveableStateHolder()
    var tab by rememberSaveable { mutableStateOf(start) }
    Scaffold(
        bottomBar = {
            NavigationBar {
                for (t in Tab.entries) {
                    NavigationBarItem(
                        selected = t == tab,
                        onClick = { tab = t },
                        icon = { Icon(painterResource(t.icon), contentDescription = null) },
                        label = { Text(stringResource(t.label)) },
                    )
                }
            }
        },
    ) { padding ->
        Column(Modifier.padding(padding).consumeWindowInsets(padding).imePadding().fillMaxSize()) {
            if (tab != Tab.ACCOUNT) Banners(state, actions) { tab = Tab.ACCOUNT }
            // Half-typed weights are still there after a look at another tab.
            tabs.SaveableStateProvider(tab) {
                when (tab) {
                    Tab.TODAY -> DayScreen(snapshot, today, actions)
                    Tab.WEEK -> WeekScreen(snapshot, today, actions, state.planner.hidden)
                    Tab.PROGRESS -> ProgressScreen(snapshot, today)
                    Tab.ACCOUNT -> AccountScreen(state, actions)
                }
            }
        }
    }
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
