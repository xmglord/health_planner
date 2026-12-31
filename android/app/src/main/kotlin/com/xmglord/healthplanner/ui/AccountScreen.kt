package com.xmglord.healthplanner.ui

import android.text.format.DateUtils
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.BuildConfig
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.AddProduct
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.PrepareMeal
import com.xmglord.healthplanner.api.Purchase
import com.xmglord.healthplanner.api.Recount
import com.xmglord.healthplanner.api.RetireProduct
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.ChangeRule
import com.xmglord.healthplanner.api.SaveRule
import com.xmglord.healthplanner.api.SaveWeek
import com.xmglord.healthplanner.api.StockOut
import com.xmglord.healthplanner.api.UpdateDay
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.data.Refusal

@Composable
fun AccountScreen(state: PlannerState, actions: PlannerActions) {
    val planner = state.planner ?: return
    var leaving by remember { mutableStateOf(false) }
    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (planner.refused.isNotEmpty()) {
            item { Title(stringResource(R.string.refused_title)) }
            items(planner.refused, key = { it.write.key }) { RefusedCard(it, actions) }
        }
        item { Title(stringResource(R.string.sync_title)) }
        item {
            Section {
                val updated = planner.fetchedAt?.let {
                    stringResource(R.string.last_sync, DateUtils.getRelativeTimeSpanString(it.toEpochMilli()).toString())
                }
                Text(updated ?: stringResource(R.string.never_synced))
                if (planner.waiting.isNotEmpty()) {
                    Small(stringResource(R.string.waiting, planner.waiting.size), Modifier.padding(top = 8.dp))
                    for (write in planner.waiting) Text(write.shown(), style = MaterialTheme.typography.bodyMedium)
                }
                HorizontalDivider(Modifier.padding(vertical = 12.dp))
                if (state.signedIn) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(actions::sync, enabled = !state.syncing) { Text(stringResource(R.string.sync_now)) }
                        OutlinedButton({ leaving = true }) { Text(stringResource(R.string.sign_out)) }
                    }
                } else {
                    if (state.signInFailed) Small(stringResource(R.string.sign_in_failed), color = MaterialTheme.colorScheme.error)
                    Button(actions::signIn, Modifier.fillMaxWidth()) { Text(stringResource(R.string.sign_in)) }
                }
            }
        }
        item { Small(stringResource(R.string.version, BuildConfig.VERSION_NAME), Modifier.padding(8.dp)) }
    }
    if (leaving) {
        val unsent = planner.waiting.size + planner.refused.size
        AlertDialog(
            onDismissRequest = { leaving = false },
            title = { Text(stringResource(R.string.sign_out)) },
            text = {
                val lost = if (unsent > 0) stringResource(R.string.sign_out_warning, unsent) + " " else ""
                Text(lost + stringResource(R.string.sign_out_body))
            },
            confirmButton = {
                TextButton({
                    leaving = false
                    actions.signOut()
                }) { Text(stringResource(R.string.sign_out)) }
            },
            dismissButton = { TextButton({ leaving = false }) { Text(stringResource(R.string.cancel)) } },
        )
    }
}

@Composable
private fun RefusedCard(refusal: Refusal, actions: PlannerActions) = Section {
    Text(refusal.write.shown(), style = MaterialTheme.typography.titleSmall)
    val changed = refusal.error.code == "plan_changed"
    Small(
        if (changed) stringResource(R.string.refused_plan_changed) else refusal.error.message,
        Modifier.padding(top = 4.dp),
    )
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp)) {
        TextButton({ actions.discard(refusal.write.key) }) { Text(stringResource(R.string.discard)) }
        // The same confirmation cannot pass once the plan is another one.
        if (!changed) TextButton({ actions.retry(refusal.write.key) }) { Text(stringResource(R.string.retry)) }
    }
}

@Composable
private fun Write.shown(): String = when (this) {
    is ConfirmMeal -> stringResource(R.string.write_confirm, stringResource(meal.label), day.short())
    is PrepareMeal -> stringResource(R.string.write_prepare, stringResource(meal.label), day.short())
    is AdjustPlan -> stringResource(R.string.write_adjust, day.short())
    is LogIntake -> stringResource(R.string.write_log, day.short())
    is CorrectEntry -> stringResource(R.string.write_correct, day.short())
    is CorrectWeighIn -> stringResource(R.string.write_correct, day.short())
    is LogWeighIn -> stringResource(R.string.write_weigh_in, weightKg.shown(1))
    is UpdateDay -> stringResource(R.string.write_update_day, day.short())
    is Purchase -> stringResource(R.string.write_purchase)
    is SaveTrainingWeek -> stringResource(R.string.write_training_week)
    is SaveRule, is ChangeRule -> stringResource(R.string.write_rule)
    is SaveWeek -> stringResource(R.string.write_week)
    is Recount, is StockOut, is RetireProduct -> stringResource(R.string.write_pantry)
    is ChangeMeal -> stringResource(R.string.write_change_meal, stringResource(meal.label), day.short())
    is AddProduct -> stringResource(R.string.write_add_product, product.name)
}
