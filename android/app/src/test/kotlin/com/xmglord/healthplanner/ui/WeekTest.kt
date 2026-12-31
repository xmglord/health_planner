package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Surface
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.AskIdea
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.FillDay
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.DayWay
import com.xmglord.healthplanner.api.FilledDay
import com.xmglord.healthplanner.api.FilledMeal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeekLine
import com.xmglord.healthplanner.api.Ideas
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MealOptions
import com.xmglord.healthplanner.api.NoteAnswer
import com.xmglord.healthplanner.api.ReadRule
import com.xmglord.healthplanner.api.NoteRule
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.ProposedWeek
import com.xmglord.healthplanner.api.ReadNote
import com.xmglord.healthplanner.api.RuleKind
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.WeekCall
import com.xmglord.healthplanner.api.WeekMeal
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.closing
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.nutrientsOf
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.withPending
import java.time.LocalDate
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Planning the week over the server's own answers (android/contract/week_responses.json). */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class WeekTest {
    @get:Rule
    val compose = createComposeRule()

    private val today = Contract.snapshot.currentDay
    private val choices = Contract.snapshot.weekChoices(today).map { it.copy(included = true) }
    private val start = WeekState(choices.map { if (it.day == today.plusDays(2)) it.copy(out = setOf(Meal.DINNER)) else it })
    private val calls = listOf<WeekCall<*>>(
        start.request(),
        ReadNote("a burger one day, lunch out tomorrow", start.asked()),
        AskIdea(Meal.LUNCH, 700.0, listOf(Contract.product("Egg").id)),
        FillDay(today),
        MealOptions(today.plusDays(1), Meal.LUNCH, 700.0, listOf(Contract.product("Egg").id)),
        ReadRule("the bun only goes with a burger"),
    )

    private val done = mutableListOf<Any?>()
    private val shown = mutableStateOf<WeekState?>(null)
    private val desk = object : WeekActions {
        override fun choose(choice: DayChoice) {
            done.add(choice)
        }
        override fun readNote(text: String) {
            done.add(text)
        }
        override fun dropRule(rule: NoteRule) {
            shown.value = shown.value?.let { it.copy(rules = it.rules - rule) }
        }
        override fun propose() {
            done.add("propose")
        }
        override fun swap(day: LocalDate, meal: Meal, to: WeekMeal, fromAi: Boolean) {
            done.add(listOf(day, meal, to, fromAi))
        }
        override fun idea(day: LocalDate, meal: Meal) {
            done.add("idea" to meal)
        }
        override fun goTo(step: WeekStep) {
            done.add(step)
        }
        override fun accept(outText: String) {
            done.add(outText)
        }
    }
    private val actions = object : PlannerActions {
        override val week = desk
    }

    private fun show(state: WeekState) {
        shown.value = state
        compose.setContent {
            val planner = PlannerState(
                Planner(Contract.snapshot, Contract.now, emptyList(), emptyList()),
                signedIn = true,
                today = today,
                week = shown.value,
            )
            PlannerTheme { PlannerApp(planner, actions, Tab.PLAN) }
        }
    }

    private fun reach(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text))
    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")

    @Test
    fun `the calls are the ones the server is tested with`() {
        val requests = JsonArray(
            calls.map { JsonObject(mapOf("path" to JsonPrimitive(it.path), "body" to Json.parseToJsonElement(it.body()))) },
        )
        val text = PRETTY.encodeToString(JsonArray.serializer(), requests) + "\n"
        val file = Contract.folder.resolve("week_requests.json")
        if (Contract.updating) file.writeText(text)
        assertEquals(file.readText(), text)
    }

    @Test
    fun `days already planned are left alone`() {
        val week = Contract.snapshot.weekChoices(today)
        assertEquals(7, week.size)
        assertTrue(week.none { it.included }) // the sample week is planned
        assertEquals(DayTypeName.CARDIO, week.first().type)
    }

    @Test
    fun `a rule of the note counts until it is taken off`() {
        val tomorrow = today.plusDays(1)
        val out = NoteRule(RuleKind.EAT_OUT, "lunch out", days = listOf(tomorrow), meals = listOf(Meal.LUNCH))
        val rest = NoteRule(RuleKind.DAY_TYPE, "rest", days = listOf(tomorrow), dayType = DayTypeName.REST)
        val burger = NoteRule(RuleKind.WANT, "burger", productIds = listOf(3), times = 2)
        val state = start.copy(rules = listOf(out, rest, burger, NoteRule(RuleKind.AVOID, "eggs", productIds = listOf(1))))
        val asked = state.request()
        assertEquals(listOf(Meal.LUNCH), asked.days.first().out)
        assertEquals(DayTypeName.REST, asked.days.first().type)
        assertEquals(2, asked.wants.single().times)
        assertEquals(listOf(1), asked.avoid)
        assertEquals(emptyList<Meal>(), state.copy(rules = listOf(rest)).request().days.first().out)
    }

    @Test
    fun `an idea leaves out what the day has and what was not wanted`() {
        val day = WEEK.days.first()
        val yogurt = Contract.product("Strawberry yogurt").id
        val state = start.copy(week = WEEK, rules = listOf(NoteRule(RuleKind.AVOID, "yogurt", productIds = listOf(yogurt))))
        val call = state.ideaCall(day.day, Meal.DINNER)!!
        assertTrue(Contract.product("Egg").id in call.others)
        assertTrue(yogurt in call.others)
        assertTrue(Contract.product("Protein shake").id !in call.others) // it is only in the dinner being changed
    }

    @Test
    fun `an accepted week shows at once`() {
        val after = Contract.snapshot.withPending(listOf(WEEK.asWrite("Comer fuera", "k", Contract.now)))
        for (d in WEEK.days) {
            val plan = after.days.single { it.day == d.day }.plan.filter { it.status == PlanStatus.PENDING }
            val want = d.meals.flatMap { it.chosen?.lines.orEmpty() }
            assertEquals(want.size + d.meals.count { it.out }, plan.size)
            assertEquals(want.sumOf { it.kcal }, plan.sumOf { it.nutrients?.get("kcal") ?: 0.0 }, 1e-6)
        }
        val ids = after.days.flatMap { it.plan }.map { it.id }
        assertEquals(ids.size, ids.toSet().size)
    }

    // The screens ---------------------------------------------------------------------------------

    @Test
    fun `how the week comes`() {
        show(start.copy(rules = NOTE.rules, notUnderstood = NOTE.notUnderstood, readNote = "algo"))
        photograph("week_days")
        reach("¿Algo más?")
        reach("Armar la semana")
        photograph("week_note")
        compose.onNodeWithContentDescription("Quitar Sin yogurt").performClick()
        compose.onNodeWithText("Sin yogurt").assertDoesNotExist()
        compose.onNodeWithText("Armar la semana").performClick()
        assertEquals(listOf<Any?>("propose"), done)
    }

    @Test
    fun `a note does not count unless it is read`() {
        show(start)
        reach("¿Algo más?")
        compose.onNodeWithText("Entender mi nota").assertDoesNotExist()
        compose.onNodeWithText("Quiero hamburguesa un día y el sábado salgo a cenar").performTextInput("sin huevo")
        reach("Tu nota no cuenta hasta que toques Entender.")
        compose.onNodeWithText("Entender mi nota").performClick()
        assertEquals(listOf<Any?>("sin huevo"), done)
    }

    @Test
    fun `without a day there is nothing to build`() {
        show(WeekState(choices.map { it.copy(included = false) }))
        reach("Armar la semana")
        compose.onNodeWithText("Armar la semana").assertIsNotEnabled()
    }

    @Test
    fun `the whole week, and a meal changed for another`() {
        // The sample fortnight always eats the same, so it has no other option of its own.
        val varied = WEEK.copy(days = WEEK.days.map { d -> d.copy(meals = d.meals.map { it.copy(options = IDEAS.options) }) })
        show(start.copy(week = varied, step = WeekStep.WEEK))
        photograph("week_proposed")
        reach("Comer fuera")
        val day = WEEK.days.first()
        val lunch = day.meals.single { it.meal == Meal.LUNCH }
        reach("Mañana")
        compose.onAllNodesWithText(lunch.chosen!!.lines.joinToString(", ") { it.name }).onFirst().performClick()
        compose.onNodeWithText("Cambiar por").assertExists()
        compose.onNodeWithText("Proponer algo nuevo").performClick()
        assertEquals("idea" to Meal.LUNCH, done.single())
    }

    @Test
    fun `an option and an idea say where they come from`() {
        val day = WEEK.days.first()
        val slot = day.meals.single { it.meal == Meal.LUNCH }
        val state = start.copy(week = WEEK, step = WeekStep.WEEK, ideas = mapOf((day.day to Meal.LUNCH) to IDEAS.options))
        compose.setContent { PlannerTheme { Surface { Column { SwapMeal(day, slot, state, desk) {} } } } }
        photograph("week_swap")
        val idea = IDEAS.options.first()
        compose.onAllNodesWithText("Idea de la IA").onFirst().assertExists()
        compose.onAllNodes(hasText(idea.lines.joinToString(", ") { it.name }) and hasClickAction()).onFirst().performClick()
        assertEquals(listOf(day.day, Meal.LUNCH, idea, true), done.single())
    }

    @Test
    fun `only what the week uses is asked about`() {
        show(start.copy(week = WEEK, step = WeekStep.HAVE))
        compose.onNodeWithText("¿Tienes esto?").assertExists()
        compose.onNodeWithText("Egg").assertExists()
        photograph("week_have")
        reach("Aceptar la semana")
        compose.onNodeWithText("Aceptar la semana").performClick()
        assertEquals("Comer fuera", done.single())
    }

    @Test
    fun `a way to complete the day changes only what it says`() {
        assertEquals("the sample always eats the same", emptyList<DayWay>(), FILLED.ways)
        val day = Contract.today
        val lunch = day.pending(Meal.LUNCH)
        val dinner = day.pending(Meal.DINNER)
        fun line(product: Product, grams: Double) = nutrientsOf(CatalogItem(product.id, Amount(grams, "g"), WEIGHED), product)
            .let { WeekLine(product.id, product.name, grams, "g", it["kcal"]!!, it["protein_g"]!!) }
        fun same(item: PlanItem) = WeekLine(item.productId!!, item.productName!!, item.quantity!!, item.unit!!, item.expected("kcal")!!, item.expected("protein_g")!!)
        val meals = listOf(
            FilledMeal(Meal.LUNCH, true, listOf(line(Contract.product("Bacon burger patty"), 300.0), same(lunch[1]))),
            FilledMeal(Meal.DINNER, true, dinner.map(::same) + line(Contract.product("Egg"), 120.0)),
        )
        val lines = meals.flatMap { it.lines }
        val way = DayWay(day.total("kcal")!! + lines.sumOf { it.kcal }, day.total("protein_g")!! + lines.sumOf { it.proteinG }, meals)
        compose.setContent { PlannerTheme { Surface { Column { FillWays(FillState(day.day, listOf(way)), day, changes) } } } }
        photograph("fill_day")
        compose.onAllNodesWithText("Cambiar el plan").onFirst().performClick()
        val saved = done.map { it as Pair<*, *> }.associate { it.first as Meal to it.second as MealChange }
        assertEquals(way.meals.filter { it.changed }.map { it.meal }.toSet(), saved.keys)
        val writes = saved.map { (meal, c) -> ChangeMeal("k$meal", Contract.now, day.day, meal, c.removed, c.changed, c.added) }
        val after = Contract.snapshot.withPending(writes).days.single { it.day == day.day }
        assertEquals(way.kcal, after.closing("kcal")!!, 1e-6)
        assertEquals(way.proteinG, after.closing("protein_g")!!, 1e-6)
    }

    private val changes = object : PlannerActions {
        override fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) {
            done.add(meal to change)
        }
    }

    private companion object {
        val FILLED by lazy { ServerJson.decodeFromJsonElement(FilledDay.serializer(), answers.getValue("fill")) }
        val PRETTY = Json { prettyPrint = true }
        private val answers by lazy { Json.parseToJsonElement(Contract.folder.resolve("week_responses.json").readText()).jsonObject }
        val WEEK by lazy { ServerJson.decodeFromJsonElement(ProposedWeek.serializer(), answers.getValue("propose")) }
        val NOTE by lazy { ServerJson.decodeFromJsonElement(NoteAnswer.serializer(), answers.getValue("note")) }
        val IDEAS by lazy { ServerJson.decodeFromJsonElement(Ideas.serializer(), answers.getValue("idea")) }
    }
}
