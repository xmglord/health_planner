package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.ChangeRule
import com.xmglord.healthplanner.api.DietKind
import com.xmglord.healthplanner.api.DietRule
import com.xmglord.healthplanner.api.Ideas
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.RuleReading
import com.xmglord.healthplanner.api.SaveRule
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.data.adjustment
import com.xmglord.healthplanner.data.besides
import com.xmglord.healthplanner.data.broken
import com.xmglord.healthplanner.data.kcalFor
import com.xmglord.healthplanner.data.overProteinG
import com.xmglord.healthplanner.data.useOf
import com.xmglord.healthplanner.data.withPending
import java.time.DayOfWeek
import java.time.LocalDate
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** The user's rules of the diet plan, and another meal in place of the planned one (R9.68-R9.70). */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class DietTest {
    @get:Rule
    val compose = createComposeRule()

    private val snapshot = Contract.snapshot
    private val tomorrow = snapshot.days.single { it.day == snapshot.currentDay.plusDays(1) }
    private val lunch = tomorrow.plan.filter { it.meal == Meal.LUNCH }
    private val slot = Slot(tomorrow.day, Meal.LUNCH, tomorrow.kcalFor(Meal.LUNCH)!!, tomorrow.besides(Meal.LUNCH))
    private val bun = Contract.product("Burger bun").id
    private val burger = Contract.product("Bacon burger patty").id
    private val egg = Contract.product("Egg")
    private val done = mutableListOf<Any?>()
    private val diet = object : DietActions {
        override fun ask(slot: Slot, text: String) {
            done.add(text)
        }
        override fun build(slot: Slot, products: List<Int>) {
            done.add(products)
        }
        override fun readRule(text: String) {
            done.add(text)
        }
        override fun answered(rule: RuleFields, keep: Boolean) {
            done.add(rule to keep)
        }
        override fun saveRule(rule: RuleFields) {
            done.add(rule)
        }
        override fun switchRule(id: Int, on: Boolean) {
            done.add(id to on)
        }
        override fun removeRule(id: Int) {
            done.add(id)
        }
    }

    private fun show(content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) = compose.setContent {
        PlannerTheme { Surface { Column(Modifier.verticalScroll(rememberScrollState()), content = content) } }
    }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")

    private fun rule(kind: DietKind, vararg ids: Int, with: List<Int> = emptyList()) =
        DietRule(7, RuleFields(kind, "x", ids.toList(), "y", with))

    // What the rules say ----------------------------------------------------------------------------

    @Test
    fun `a meal is told which rules it breaks`() {
        val needs = rule(DietKind.NEEDS, bun, with = listOf(burger))
        val apart = rule(DietKind.APART, bun, with = listOf(egg.id))
        val never = rule(DietKind.UNUSED, egg.id)
        val all = listOf(needs, apart, never)
        assertEquals(emptyList<DietRule>(), all.broken(setOf(bun, burger)))
        assertEquals(listOf(needs), all.broken(setOf(bun)))
        assertEquals(all, all.broken(setOf(bun, egg.id)))
        assertEquals(emptyList<DietRule>(), listOf(needs.copy(enabled = false)).broken(setOf(bun)))
    }

    private fun Snapshot.after(vararg rules: RuleFields) =
        withPending(rules.mapIndexed { i, r -> SaveRule("rule-$i", Contract.now, r) })

    @Test
    fun `the last word on a product counts, before it reaches the server`() {
        assertEquals(DietKind.ALWAYS, snapshot.useOf(egg))
        val after = snapshot.after(
            RuleFields(DietKind.UNUSED, "Huevo y pan", listOf(egg.id, bun)),
            RuleFields(DietKind.HOME, "Huevo", listOf(egg.id)),
        )
        assertEquals(DietKind.HOME, after.useOf(egg))
        assertEquals(DietKind.UNUSED, after.useOf(Contract.product("Burger bun")))
        val first = snapshot.rules.first()
        val off = snapshot.withPending(listOf(ChangeRule("off", Contract.now, first.id, enabled = false)))
        assertTrue(!off.rules.first().enabled)
        val gone = snapshot.withPending(listOf(ChangeRule("gone", Contract.now, first.id, remove = true)))
        assertEquals(snapshot.rules.drop(1), gone.rules)
        assertEquals(snapshot.rules.size, snapshot.after(first.fields.copy(words = "otra vez")).rules.size)
    }

    @Test
    fun `a day usually eaten out comes marked`() {
        val out = RuleFields(DietKind.EAT_OUT, "", weekdays = listOf(5), meals = listOf(Meal.LUNCH))
        val week = snapshot.after(out).weekChoices(snapshot.currentDay)
        for (d in week) assertEquals(if (d.day.dayOfWeek == DayOfWeek.SATURDAY) setOf(Meal.LUNCH) else emptySet(), d.out)
    }

    // The plan after eating more --------------------------------------------------------------------

    @Test
    fun `a snack leaves the plan before dinner gives anything`() {
        val snack = lunch.first().copy(id = 900, meal = Meal.SNACK, quantity = 100.0, nutrients = mapOf("kcal" to 200.0, "protein_g" to 10.0))
        val day = tomorrow.copy(plan = tomorrow.plan + snack)
        val order = Meal.entries.toList()
        val cut = day.adjustment(180.0, order)
        assertEquals(mapOf(Meal.SNACK to listOf(900)), cut.removed)
        assertEquals(emptyList<AdjustLine>(), cut.lines)
        val calls = mutableListOf<Any>()
        val actions = object : PlannerActions {
            override fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) {
                calls.add(lines)
            }
            override fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) {
                calls.add(change)
            }
        }
        actions.adjustPlan(day.day, cut)
        assertEquals(listOf<Any>(MealChange(removed = listOf(900))), calls)
        show { AdjustmentLines(cut) }
        compose.onNodeWithText("Sin ${snack.productName}").assertExists()
    }

    @Test
    fun `a treat in a meal may leave it too`() {
        val dinner = tomorrow.plan.filter { it.meal == Meal.DINNER }
        val treat = lunch.first().copy(id = 901, meal = Meal.DINNER, productId = 999, quantity = 100.0, nutrients = mapOf("kcal" to 300.0, "protein_g" to 3.0))
        val day = tomorrow.copy(plan = tomorrow.plan + treat)
        assertEquals(mapOf(Meal.DINNER to listOf(901)), day.adjustment(280.0, listOf(Meal.DINNER), setOf(999)).removed)
        val kept = day.adjustment(280.0, listOf(Meal.DINNER))
        assertEquals(emptyMap<Meal, List<Int>>(), kept.removed)
        assertTrue(kept.lines.any { it.planItemId == 901 } && dinner.isNotEmpty())
    }

    @Test
    fun `protein over its ceiling is brought down`() {
        val most = tomorrow.target!!.copy(proteinGMax = 60.0)
        val day = tomorrow.copy(target = most)
        val over = day.overProteinG()
        assertTrue(over > 0)
        val cut = day.adjustment(0.0, Meal.entries.toList(), excessProteinG = over)
        assertTrue(cut.changes.isNotEmpty())
        assertTrue(cut.leftProteinG < over)
    }

    // The screens -----------------------------------------------------------------------------------

    @Composable
    private fun androidx.compose.foundation.layout.ColumnScope.Choices(state: DietState) {
        MealChoices(slot, lunch.map { Food(it.productId!!, it.productName!!) }, snapshot, state, diet) { meal, ai -> done.add(meal to ai) }
    }

    @Test
    fun `a meal is asked for in the user's words`() {
        val state = DietState(slot, past = OPTIONS.options, asked = IDEAS.options, notFound = listOf("sushi"))
        show { Choices(state) }
        compose.onNodeWithText("Buscar en mi catálogo").assertIsNotEnabled()
        compose.onNodeWithText("En tus palabras").performTextInput("algo con huevo")
        compose.onNodeWithText("Buscar en mi catálogo").performClick()
        compose.onNodeWithText("No está en tu catálogo: sushi").assertExists()
        photograph("diet_change_meal")
        val idea = IDEAS.options.first()
        compose.onAllNodes(hasText(idea.lines.first().name, substring = true) and hasText("Idea de la IA") and hasClickAction()).onFirst().performScrollTo().performClick()
        assertEquals(listOf("algo con huevo", idea to true), done)
    }

    @Test
    fun `foods put together get their amounts, and say what rule they break`() {
        val built = IDEAS.options.first().let { it.copy(lines = listOf(it.lines.first().copy(productId = bun, name = "Burger bun", quantity = 120.0))) }
        show { Choices(DietState(slot, past = emptyList(), built = built)) }
        compose.onNodeWithText("Armarla yo").performScrollTo().performClick()
        compose.onNodeWithText("Calcular cantidades").assertIsNotEnabled()
        compose.onNode(hasText("Burger bun") and hasClickAction()).performClick()
        compose.onNodeWithText("Va contra tu regla: Bun: solo con burger. Tú decides.").assertExists()
        photograph("diet_build_meal")
        compose.onNodeWithText("Usar esta comida").performScrollTo().performClick()
        assertEquals(listOf<Any?>(built to false), done)
    }

    @Test
    fun `why a meal will not do becomes a rule`() {
        show { Choices(DietState(slot, past = emptyList())) }
        compose.onNodeWithText("No me gusta, decir por qué").performClick()
        compose.onNodeWithText("No van juntos").performClick()
        val (a, b) = lunch[0] to lunch[2]
        compose.onNodeWithText(a.productName!!).performClick()
        photograph("diet_why_not")
        compose.onNodeWithText(b.productName!!).performClick()
        assertEquals(RuleFields(DietKind.APART, a.productName, listOf(a.productId!!), b.productName, listOf(b.productId!!)), done.single())
        compose.onNodeWithText("Guardada como regla. Elige otra comida abajo.").assertExists()
    }

    @Test
    fun `the rules are read, kept, switched off and removed`() {
        val said = RULE.rules.single()
        compose.setContent {
            PlannerTheme { Surface { Column { RulesScreen(snapshot, DietState(reading = RULE), diet) {} } } }
        }
        photograph("diet_my_rules")
        compose.onNodeWithText("Escríbela como la dirías").performTextInput("el pan solo con hamburguesa")
        compose.onNodeWithText("Entender mi regla").performClick()
        compose.onNodeWithText("Guardarla").performClick()
        val first = snapshot.rules.first()
        compose.onNodeWithContentDescription("Bun: solo con burger").performClick()
        compose.onNodeWithContentDescription("Quitar Bun: solo con burger").performClick()
        assertEquals(listOf("el pan solo con hamburguesa", said to true, first.id to false, first.id), done)
    }

    @Test
    fun `a product says how the plans use it`() {
        show { ProductUse(egg, snapshot, diet) }
        photograph("diet_product")
        compose.onNodeWithText("Comprarlo siempre").performClick() // it already is
        compose.onNodeWithText("Solo si hay en casa").performClick()
        assertEquals(listOf<Any?>(RuleFields(DietKind.HOME, "Egg", listOf(egg.id))), done)
    }

    @Test
    fun `another meal takes the place of the whole one`() {
        val saved = mutableListOf<MealChange>()
        show { OtherMeal(Meal.LUNCH, tomorrow, snapshot, DietState(slot, past = IDEAS.options), diet) { saved.add(it) } }
        val option = IDEAS.options.first()
        compose.onAllNodesWithText(option.lines.first().name, substring = true).onFirst().performScrollTo().performClick()
        val pending = lunch.filter { it.status == PlanStatus.PENDING }.map { it.id }
        assertEquals(MealChange(removed = pending, added = option.asLines()), saved.single())
        assertEquals(Amount(option.lines[0].quantity, option.lines[0].unit), saved.single().added[0].quantity)
    }

    private companion object {
        private val answers by lazy { Json.parseToJsonElement(Contract.folder.resolve("week_responses.json").readText()).jsonObject }
        val IDEAS by lazy { ServerJson.decodeFromJsonElement(Ideas.serializer(), answers.getValue("idea")) }
        val OPTIONS by lazy { ServerJson.decodeFromJsonElement(Ideas.serializer(), answers.getValue("options")) }
        val RULE by lazy { ServerJson.decodeFromJsonElement(RuleReading.serializer(), answers.getValue("rule")) }
    }
}
