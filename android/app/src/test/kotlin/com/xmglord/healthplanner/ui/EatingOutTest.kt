package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasSetTextAction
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
import com.xmglord.healthplanner.api.ESTIMATED_PHOTO
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MenuReading
import com.xmglord.healthplanner.api.PlateReading
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.withPending
import java.time.Duration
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
import org.robolectric.shadows.ShadowSystemClock

/** A meal eaten out, over the server's own table and answers. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class EatingOutTest {
    @get:Rule
    val compose = createComposeRule()

    private val snapshot = Contract.snapshot
    private val dishes = snapshot.dishes
    private val shown = mutableStateOf<EatingState?>(null)
    private val saved = mutableListOf<List<Int>>()
    private val desk = object : EatingActions {
        override fun start(day: LocalDate, meal: Meal) {
            shown.value = shown.value ?: EatingState(day, meal)
        }
        override fun change(state: EatingState) {
            shown.value = state
        }
        override fun save(planned: List<Int>) {
            saved.add(planned)
        }
    }

    private fun show(state: EatingState? = null) {
        shown.value = state
        val actions = object : PlannerActions {
            override val eating = desk
        }
        compose.setContent {
            val planner = Planner(snapshot, Contract.now, emptyList(), emptyList())
            PlannerTheme { PlannerApp(PlannerState(planner, signedIn = true, today = snapshot.currentDay, eating = shown.value), actions) }
        }
        compose.onNodeWithContentDescription("Registrar").performClick()
        compose.onNodeWithText("Comí fuera").performClick()
        compose.waitForIdle()
        ShadowSystemClock.advanceBy(Duration.ofSeconds(1)) // past the taps a closing sheet swallows
    }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")
    private fun reach(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text, substring = true))
    private fun at(step: EatingStep) = EatingState(snapshot.currentDay, Meal.LUNCH, step)

    @Test
    fun `a dish is found by its name and corrected`() {
        show()
        compose.onNodeWithText("Foto del plato").assertExists()
        photograph("eating_start")
        reach("Buscar un platillo")
        compose.onNodeWithText("Buscar un platillo").performClick()
        compose.onNode(hasSetTextAction()).performTextInput("quesabi")
        photograph("eating_search")
        compose.onNodeWithText("Quesabirria").performClick()
        compose.onNodeWithContentDescription("Uno más: Quesabirria").performClick()
        compose.onNodeWithText("Grande").performClick()
        val dish = dishes.single { it.key == "quesabirria" }
        assertEquals(PlateLine("Quesabirria", "g", dish.per100, dish.sizes, 2, dish.sizes[2]), shown.value!!.lines.single())
        compose.onNodeWithText("Exacto").performClick()
        compose.onNode(hasSetTextAction()).performTextInput("120")
        assertEquals(240.0, shown.value!!.lines.single().total(1.0), 1e-9)
    }

    @Test
    fun `a small taco comes on two tortillas`() {
        val dish = dishes.single { it.key == "taco_pork" }
        show(at(EatingStep.PLATE).copy(lines = listOf(dish.line(3))))
        compose.onNodeWithText("Con doble tortilla").assertDoesNotExist()
        compose.onNodeWithText("Chico").performClick()
        compose.onNodeWithText("Con doble tortilla").assertExists()
        val small = 3 * dish.sizes[0] * dish.smallPer100!!.kcal!! / 100
        assertEquals(small, shown.value!!.lines.single().nutrients(1.0).kcal!!, 1e-9)
    }

    @Test
    fun `a plate from a photo is checked, shared and saved`() {
        show(at(EatingStep.PLATE).withPlate(PLATE, dishes))
        compose.onNodeWithText("Leído por IA: revisa los tamaños").assertExists()
        compose.onNodeWithText("Taco de cerdo (pastor, carnitas)").assertExists()
        photograph("eating_plate")
        reach("No se reconoció")
        compose.onNodeWithText("No cuenta").performClick()
        assertTrue(shown.value!!.unknown.isEmpty())
        reach("La mitad")
        compose.onNodeWithText("La mitad").performClick()
        val whole = shown.value!!.lines.kcal()
        val tacos = dishes.single { it.key == "taco_pork" }
        assertEquals(3 * tacos.sizes[1] * tacos.per100.kcal!! / 100, shown.value!!.lines.first().nutrients(1.0).kcal!!, 1e-9)
        reach("Guardar")
        photograph("eating_total")
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        compose.onNodeWithText("No, también lo comeré").performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals("the plan stays unless the user says it goes", listOf(emptyList<Int>()), saved)
        saved.clear()
        compose.onNodeWithText("Sí, lo quito del plan").performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(listOf(Contract.today.pending(Meal.LUNCH).map { it.id }), saved)

        val items = shown.value!!.items()
        assertTrue(items.all { it.provenance == ESTIMATED_PHOTO })
        val after = snapshot.withPending(listOf(LogIntake("k", Contract.now, snapshot.currentDay, Meal.LUNCH, items)))
        val total = after.days.single { it.day == snapshot.currentDay }.totals.getValue("kcal").value!!
        assertEquals(whole / 2, total - Contract.today.totals.getValue("kcal").value!!, 0.01)
    }

    @Test
    fun `a menu says what would be left and keeps its order`() {
        show(at(EatingStep.MENU).copy(menu = MENU))
        photograph("eating_menu")
        compose.onNodeWithText("Como en el menú").assertIsSelected()
        val known = dishes.associateBy { it.key }
        val burger = MENU.dishes.single { it.name == "Burger with fries" }.lines(known)
        assertEquals("what the menu prints wins", 1050.0, burger.kcal(), 1e-6)
        assertEquals(2, burger.size)
        compose.onNodeWithText("1,050 kcal").assertExists()
        reach("No se puede estimar")
        compose.onAllNodesWithText("Burger with fries").onFirst().performClick()
        assertEquals(burger, shown.value!!.lines)
        assertEquals(EatingStep.PLATE, shown.value!!.step)
    }

    @Test
    fun `without a connection the photo stays and searching works`() {
        show(at(EatingStep.START).copy(problem = LabelFailure.OFFLINE))
        compose.onNodeWithText("No hay conexión.", substring = true).assertExists()
        compose.onNodeWithText("Reintentar").assertExists()
        compose.onNodeWithText("Buscar un platillo").assertExists()
    }

    @Test
    fun `what was written down before comes with its own figures`() {
        val before = Contract.today.entries.first().copy(
            productId = null, name = "Torta del mercado", quantity = 250.0, unit = "g", nutrients = mapOf("kcal" to 600.0, "protein_g" to 30.0),
        )
        val line = before.asLine()!!
        assertEquals(600.0, line.nutrients(1.0).kcal!!, 1e-9)
        assertEquals(15.0, line.nutrients(0.5).proteinG!!, 1e-9)
        assertEquals(null, before.copy(unit = "cup").asLine())
    }

    private companion object {
        private val answers by lazy { Json.parseToJsonElement(Contract.folder.resolve("eating_responses.json").readText()).jsonObject }
        val PLATE by lazy { ServerJson.decodeFromJsonElement(PlateReading.serializer(), answers.getValue("plate")) }
        val MENU by lazy { ServerJson.decodeFromJsonElement(MenuReading.serializer(), answers.getValue("menu")) }
    }
}
