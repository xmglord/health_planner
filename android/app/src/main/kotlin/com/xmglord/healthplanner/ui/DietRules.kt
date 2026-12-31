package com.xmglord.healthplanner.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DietKind
import com.xmglord.healthplanner.api.DietRule
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.data.USES
import com.xmglord.healthplanner.data.useOf
import java.time.DayOfWeek
import java.time.format.TextStyle

/* "My rules" (requirement R9.68): a short list, written as the user would say it. */

private const val RULE_LENGTH = 300

private val GROUPS = listOf(
    R.string.rules_pairs to setOf(DietKind.NEEDS, DietKind.APART, DietKind.SAME),
    R.string.rules_buying to USES,
    R.string.rules_often to setOf(DietKind.AT_LEAST, DietKind.AT_MOST, DietKind.EAT_OUT),
)

@Composable
fun RuleFields.shown(): String = said().replaceFirstChar { it.uppercase(locale()) }

@Composable
private fun RuleFields.said(): String {
    val locale = locale()
    return when (kind) {
        DietKind.NEEDS -> stringResource(R.string.diet_rule_needs, words, withWords)
        DietKind.APART -> stringResource(R.string.diet_rule_apart, words, withWords)
        DietKind.SAME -> stringResource(R.string.diet_rule_same, words)
        DietKind.ALWAYS -> stringResource(R.string.diet_rule_always, words)
        DietKind.HOME -> stringResource(R.string.diet_rule_home, words)
        DietKind.UNUSED -> stringResource(R.string.diet_rule_unused, words)
        DietKind.AT_LEAST -> pluralStringResource(R.plurals.diet_rule_at_least, times, words, times)
        DietKind.AT_MOST -> pluralStringResource(R.plurals.diet_rule_at_most, times, words, times)
        DietKind.EAT_OUT -> stringResource(
            R.string.diet_rule_eat_out,
            weekdays.joinToString(", ") { DayOfWeek.of(it + 1).getDisplayName(TextStyle.FULL_STANDALONE, locale) }.replaceFirstChar { it.uppercase(locale) },
            meals.map { stringResource(it.label).lowercase(locale) }.joinToString(", "),
        )
    }
}

@Composable
fun RulesScreen(snapshot: Snapshot, state: DietState, diet: DietActions, onBack: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onBack) { Icon(painterResource(R.drawable.ic_previous), stringResource(R.string.back)) }
        Text(stringResource(R.string.my_rules), Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge)
    }
    LazyColumn(contentPadding = ScreenPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { NewRule(snapshot, state, diet) }
        for ((title, kinds) in GROUPS) {
            val rules = snapshot.rules.filter { it.kind in kinds }
            item(key = title) {
                Section {
                    CardTitle(stringResource(title))
                    if (rules.isEmpty()) Small(stringResource(R.string.rules_none))
                    for (rule in rules) RuleRow(rule, diet)
                }
            }
        }
        item { Small(stringResource(R.string.rules_hint)) }
    }
}

@Composable
private fun NewRule(snapshot: Snapshot, state: DietState, diet: DietActions) = Section {
    var text by rememberSaveable { mutableStateOf("") }
    CardTitle(stringResource(R.string.rule_add))
    OutlinedTextField(
        text,
        { text = it.take(RULE_LENGTH) },
        Modifier.fillMaxWidth().padding(top = 8.dp),
        label = { Text(stringResource(R.string.rule_write)) },
        placeholder = { Text(stringResource(R.string.rule_example)) },
    )
    AiButton(stringResource(R.string.rule_read), enabled = text.isNotBlank() && state.waiting == null) { diet.readRule(text.trim()) }
    if (state.waiting == DietWait.RULE) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
    if (state.waiting == null) state.problem?.let { Text(stringResource(it.text), Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.tertiary) }
    val reading = state.reading ?: return@Section
    if (reading.rules.isNotEmpty()) AiTag(stringResource(R.string.rule_understood), Modifier.padding(top = 12.dp))
    for (rule in reading.rules) {
        Text(rule.shown(), Modifier.padding(top = 8.dp), style = MaterialTheme.typography.titleMedium)
        // The products are what the rule really acts on: a wrong one has to be seen.
        val names = snapshot.products.associate { it.id to it.name }
        Small((rule.productIds + rule.withIds).mapNotNull(names::get).joinToString(", "))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton({
                text = ""
                diet.answered(rule, keep = true)
            }) { Text(stringResource(R.string.rule_keep)) }
            TextButton({ diet.answered(rule, keep = false) }) { Text(stringResource(R.string.rule_not_it)) }
        }
    }
    if (reading.notUnderstood.isNotEmpty()) {
        Small(
            stringResource(R.string.week_not_understood, reading.notUnderstood.joinToString("; ")),
            Modifier.padding(top = 8.dp),
            MaterialTheme.colorScheme.tertiary,
        )
    }
}

/** One made on this phone has no id on the server yet, so it cannot be changed until it is there. */
@Composable
private fun RuleRow(rule: DietRule, diet: DietActions) {
    val text = rule.fields.shown()
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        val colors = MaterialTheme.colorScheme
        Text(text, Modifier.weight(1f), color = if (rule.enabled) colors.onSurface else colors.onSurfaceVariant)
        Switch(rule.enabled, { diet.switchRule(rule.id, it) }, Modifier.semantics { contentDescription = text }, enabled = rule.id > 0)
        IconButton({ diet.removeRule(rule.id) }, enabled = rule.id > 0) {
            Icon(painterResource(R.drawable.ic_close), stringResource(R.string.take_off, text))
        }
    }
    HorizontalDivider()
}

private val USE_LABELS = listOf(
    Triple(DietKind.ALWAYS, R.string.use_always, R.string.use_always_hint),
    Triple(DietKind.HOME, R.string.use_home, R.string.use_home_hint),
    Triple(DietKind.UNUSED, R.string.use_none, R.string.use_none_hint),
)

/** How the plan treats one product. */
@Composable
fun ColumnScope.ProductUse(product: Product, snapshot: Snapshot, diet: DietActions) {
    val now = snapshot.useOf(product)
    CardTitle(stringResource(R.string.in_plans), Modifier.padding(top = 20.dp))
    for ((kind, label, hint) in USE_LABELS) {
        Row(
            Modifier.fillMaxWidth().selectable(kind == now, role = Role.RadioButton) {
                if (kind != now) diet.saveRule(RuleFields(kind, product.name, listOf(product.id)))
            }.heightIn(min = 56.dp),
            Arrangement.spacedBy(12.dp),
            Alignment.CenterVertically,
        ) {
            RadioButton(kind == now, null)
            Column(Modifier.weight(1f)) {
                Text(stringResource(label))
                Small(stringResource(hint))
            }
        }
    }
    val others = snapshot.rules.filter { it.enabled && it.kind !in USES && product.id in it.productIds + it.withIds }
    if (others.isNotEmpty()) Small(stringResource(R.string.its_rules), Modifier.padding(top = 8.dp))
    for (rule in others) Text(rule.fields.shown())
}
