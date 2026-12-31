package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.performScrollTo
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
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.DishSize
import com.xmglord.healthplanner.api.ESTIMATED_DESCRIPTION
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.FoodRef
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.MealLine
import com.xmglord.healthplanner.api.MealReading
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.data.adjustment
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.room
import com.xmglord.healthplanner.api.ESTIMATED_PHOTO
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MenuReading
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.withPending
import java.time.Duration
import java.time.LocalDate
import java.util.Locale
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
    private val saved = mutableListOf<List<PlanItem>>()
    private val done = mutableListOf<Any?>()
    private val desk = object : EatingActions {
        override fun start(day: LocalDate, meal: Meal) {
            shown.value = shown.value ?: EatingState(day, meal)
        }
        override fun correct(day: LocalDate, entry: Entry) {
            shown.value = EatingState(day, entry.meal, EatingStep.PLATE, listOfNotNull(entry.asLine()), correcting = entry)
        }
        override fun look(day: LocalDate, meal: Meal) {
            shown.value = EatingState(day, meal, ahead = true)
        }
        override fun change(state: EatingState) {
            shown.value = state
        }
        override fun save(planned: List<PlanItem>) {
            saved.add(planned)
        }
        override fun read() {
            done.add("read")
        }
        override fun undo() {
            done.add("undo")
        }
    }

    private fun open(state: EatingState? = null, tab: Tab = Tab.TODAY, over: Snapshot = snapshot) {
        shown.value = state
        val actions = object : PlannerActions {
            override val eating = desk
            override fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) {
                done.add(Triple(day, meal, change))
            }
            override fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) {
                done.add(lines)
            }
            override fun startLabel(day: LocalDate, meal: Meal?) {
                done.add(day to meal)
            }
            override fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {
                done.add(item)
            }
        }
        compose.setContent {
            val planner = Planner(over, Contract.now, emptyList(), emptyList())
            PlannerTheme { PlannerApp(PlannerState(planner, signedIn = true, today = over.currentDay, eating = shown.value), actions, tab) }
        }
    }

    private fun show(state: EatingState? = null) {
        open(state)
        compose.onNodeWithContentDescription("Registrar").performClick()
        tap("¿Qué comiste?")
        settle()
    }

    private fun settle() {
        compose.waitForIdle()
        ShadowSystemClock.advanceBy(Duration.ofSeconds(1)) // past the taps a closing sheet swallows
    }

    private fun tap(text: String) = compose.onNodeWithText(text).performClick()
    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")
    private fun reach(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text, substring = true))
    private fun at(step: EatingStep) = EatingState(snapshot.currentDay, Meal.LUNCH, step)

    @Test
    fun `it is said as one would say it, for any meal of these days`() {
        show()
        compose.onNodeWithText("Listo").assertIsNotEnabled()
        compose.onNode(hasSetTextAction()).performTextInput("3 tacos y una cerveza")
        tap("Listo")
        assertEquals(listOf<Any?>("read"), done)
        tap("Ayer")
        tap("Cena")
        assertEquals(snapshot.currentDay.minusDays(1) to Meal.DINNER, shown.value!!.day to shown.value!!.meal)
        assertEquals("3 tacos y una cerveza", shown.value!!.text)
        photograph("eating_start")
    }

    @Test
    fun `what is not clear is asked, and nothing is guessed`() {
        show(at(EatingStep.START).with(READING, Foods(snapshot)))
        photograph("eating_question")
        compose.onNodeWithText("some tacos").assertExists()
        assertEquals("only the beer was clear", listOf("Cerveza"), shown.value!!.lines.map { it.name })
        compose.onAllNodesWithText("Taco de cerdo (pastor, carnitas)").onFirst().performClick()
        tap("3")
        compose.onNodeWithText("No conozco “a tlacoyo”. ¿Lo buscas?").assertExists()
        tap("Buscarlo")
        compose.onNode(hasSetTextAction()).performTextInput("quesabi")
        photograph("eating_search")
        tap("Quesabirria")
        assertEquals(EatingStep.PLATE, shown.value!!.step)
        compose.onNodeWithText("Dijiste: some tacos").assertExists()
        assertEquals(listOf("Cerveza" to 1, "Taco de cerdo (pastor, carnitas)" to 3, "Quesabirria" to 1), shown.value!!.lines.map { it.name to it.count })
    }

    @Test
    fun `a whole serving of another day is not counted by the piece`() {
        val cake = ate("Pastel del mercado", 240.0)
        val foods = Foods(with(cake))
        val said = MealLine("dos pasteles", FoodRef(before = 0), emptyList(), 2, null, DishSize.NORMAL, false)
        assertEquals(null, said.unclear(foods).settled)
        assertEquals(240.0, said.copy(count = 1).unclear(foods).settled!!.total(1.0), 1e-9)
        assertEquals(180.0, said.copy(each = 90.0).unclear(foods).settled!!.total(1.0), 1e-9)
    }

    @Test
    fun `a food of the pantry leaves it, and its amount is never made up`() {
        val foods = Foods(snapshot.copy(days = snapshot.days.map { it.copy(entries = emptyList()) }))
        val byWeight = foods.products.first { it.unit == "g" && it.pieceWeightG == null }
        assertEquals(0.0, byWeight.line(foods.past).amount, 0.0)
        show(at(EatingStep.PLATE).copy(lines = listOf(byWeight.line(emptyList()))))
        reach("Falta decir cuánto fue")
        compose.onNodeWithText("Falta decir cuánto fue").assertIsNotEnabled()
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasSetTextAction())
        compose.onNode(hasSetTextAction()).performTextInput("150")
        tap("Pesado")
        assertEquals(CatalogItem(byWeight.id, Amount(150.0, "g"), WEIGHED), shown.value!!.items().single())

        val byPiece = foods.products.first { it.unit == "piece" }
        val two = at(EatingStep.PLATE).copy(lines = listOf(byPiece.line(emptyList()).copy(count = 2)))
        assertEquals(CatalogItem(byPiece.id, Amount(2.0, "piece"), LABEL_PORTION), two.items().single())
    }

    @Test
    fun `a food is changed for another and keeps how many`() {
        show(at(EatingStep.PLATE).copy(lines = listOf(dishes.single { it.key == "taco_pork" }.line(3))))
        tap("Cambiar")
        compose.onNode(hasSetTextAction()).performTextInput("quesabi")
        tap("Quesabirria")
        assertEquals(listOf("Quesabirria" to 3), shown.value!!.lines.map { it.name to it.count })
    }

    @Test
    fun `something saved is opened to be corrected`() {
        val cake = ate("Pastel del mercado", 240.0)
        open(over = with(cake))
        val card = hasText("Pastel del mercado")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Colación"))
        compose.onNode(hasText("Colación") and hasClickAction()).performScrollTo().performClick()
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(card)
        compose.onNode(card).performClick()
        assertEquals(cake, shown.value!!.correcting)
        reach("Guardar")
        compose.onNodeWithText("¿Fue en lugar", substring = true).assertDoesNotExist()
        photograph("eating_correct")
        tap("Guardar")
        assertEquals(listOf(emptyList<PlanItem>()), saved)
    }

    @Test
    fun `once saved, the plan can come back`() {
        show(at(EatingStep.DONE).copy(lines = listOf(dishes.first().line(2)), removed = Contract.today.pending(Meal.LUNCH)))
        photograph("eating_done")
        tap("Regresarlo al plan")
        assertEquals(listOf<Any?>("undo"), done)
    }

    @Test
    fun `a dish is found by its name and corrected`() {
        show()
        reach("Buscar sin IA")
        tap("Buscar sin IA")
        compose.onNode(hasSetTextAction()).performTextInput("quesabi")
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
    fun `a label or known figures are still a way in`() {
        show()
        reach("Con su etiqueta o con mis números")
        tap("Con su etiqueta o con mis números")
        compose.onNodeWithText("Foto de la etiqueta").performClick()
        assertEquals(listOf<Any?>(snapshot.currentDay to shown.value!!.meal), done)
    }

    // Eating out, planned --------------------------------------------------------------------------

    private val tomorrow = snapshot.days.single { it.day == snapshot.currentDay.plusDays(1) }

    @Test
    fun `a meal of tomorrow is planned out and says what fits`() {
        open(tab = Tab.PLAN)
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasContentDescription("Comeré fuera: Comida"))
        compose.onNodeWithContentDescription("Comeré fuera: Comida").performScrollTo().performClick()
        val room = tomorrow.roomFor(Meal.LUNCH, true)!!
        val others = tomorrow.plan.filter { it.meal != Meal.LUNCH }.sumOf { it.expected("kcal") ?: 0.0 }
        assertEquals(tomorrow.target!!.kcal!! - others, room, 0.01)
        compose.onNodeWithText("${room.text()} kcal").assertExists()
        compose.onNode(isDialog()).captureRoboImage("build/screens/eating_away.png")
        tap("Guardar en el plan")
        assertEquals(listOf<Any?>(Triple(tomorrow.day, Meal.LUNCH, MealChange(outText = "Comer fuera"))), done)
    }

    @Test
    fun `room is taken from the other meals and never promised without them`() {
        val order = snapshot.mealOrder(tomorrow)
        val cut = tomorrow.adjustment(150.0, order - Meal.LUNCH)
        open(tab = Tab.PLAN)
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasContentDescription("Comeré fuera: Comida"))
        compose.onNodeWithContentDescription("Comeré fuera: Comida").performScrollTo().performClick()
        tap("150 kcal más")
        val room = tomorrow.roomFor(Meal.LUNCH, true)!! + 150 - cut.leftKcal
        compose.onNodeWithText("${room.text()} kcal").assertExists()
        assertTrue(cut.changes.none { it.item.meal == Meal.LUNCH })
        compose.onNodeWithText("Guardar en el plan").performScrollTo().performClick()
        assertEquals(cut.lines, done.last())
    }

    @Test
    fun `a meal planned out shows its room, offline too, and can go back`() {
        val write = ChangeMeal("k", Contract.now, tomorrow.day, Meal.LUNCH, outText = "Comer fuera")
        val after = snapshot.withPending(listOf(write)).days.single { it.day == tomorrow.day }
        val out = after.plan.single { it.meal == Meal.LUNCH }
        assertEquals("Comer fuera", out.placeholderText)
        assertEquals(tomorrow.roomFor(Meal.LUNCH, true)!!, after.room()!!, 0.01)
        assertEquals(tomorrow.proteinFor(Meal.LUNCH)!!, after.proteinFor(Meal.LUNCH)!!, 0.01)

        val known = after.copy(plan = after.plan.map { if (it == out) it.copy(id = 900) else it })
        open(tab = Tab.PLAN, over = snapshot.copy(days = snapshot.days.map { if (it.day == known.day) known else it }))
        reach("Caben ${after.room()!!.text()} kcal")
        compose.onNodeWithContentDescription("Ver qué cabe: Comida").performScrollTo().performClick()
        compose.onNodeWithText("Guardar en el plan").assertIsNotEnabled()
        compose.onNodeWithText("Mejor en casa").performScrollTo().performClick()
        assertEquals(listOf<Any?>(Triple(tomorrow.day, Meal.LUNCH, MealChange(removed = listOf(900)))), done)
    }

    @Test
    fun `before eating it, nothing can be written down`() {
        val state = EatingState(tomorrow.day, Meal.LUNCH, EatingStep.PLATE, listOf(dishes.first().line()), ahead = true)
        show(state)
        reach("Aquí no se anota nada")
        compose.onNodeWithText("Guardar").assertDoesNotExist()
    }

    private fun Double.text() = shown(Locale.US)

    private fun ate(name: String, grams: Double) = Contract.today.entries.first().copy(
        id = 901, productId = null, planItemId = null, name = name, meal = Meal.SNACK, quantity = grams, unit = "g",
        provenance = ESTIMATED_DESCRIPTION, nutrients = mapOf("kcal" to 600.0, "protein_g" to 9.0),
    )

    private fun with(entry: Entry) = snapshot.copy(days = snapshot.days.map { if (it.day == snapshot.currentDay) it.copy(entries = listOf(entry)) else it })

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
        val plate = listOf("taco_pork" to 3, "guacamole" to 1, "beer" to 1).map { (key, n) -> dishes.single { it.key == key }.line(n, fromPhoto = true) }
        show(at(EatingStep.PLATE).copy(lines = plate))
        compose.onNodeWithText("Leído por IA: revisa los tamaños").assertExists()
        photograph("eating_plate")
        reach("La mitad")
        compose.onNodeWithText("La mitad").performClick()
        val whole = shown.value!!.lines.kcal()
        val tacos = dishes.single { it.key == "taco_pork" }
        assertEquals(3 * tacos.sizes[1] * tacos.per100.kcal!! / 100, shown.value!!.lines.first().nutrients(1.0).kcal!!, 1e-9)
        reach("Contesta lo del plan")
        photograph("eating_total")
        compose.onNodeWithText("Contesta lo del plan").assertIsNotEnabled()
        compose.onNodeWithText("No, también lo comeré").performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals("the plan stays unless the user says it goes", listOf(emptyList<PlanItem>()), saved)
        saved.clear()
        compose.onNodeWithText("Sí, lo quito del plan").performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(listOf(Contract.today.pending(Meal.LUNCH)), saved)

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
    fun `without a connection what was written stays and searching works`() {
        show(at(EatingStep.START).copy(problem = LabelFailure.OFFLINE))
        compose.onNodeWithText("No hay conexión.", substring = true).assertExists()
        compose.onNodeWithText("Reintentar").assertExists()
        reach("Buscar sin IA")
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
        val READING by lazy { ServerJson.decodeFromJsonElement(MealReading.serializer(), answers.getValue("meal")) }
        val MENU by lazy { ServerJson.decodeFromJsonElement(MenuReading.serializer(), answers.getValue("menu")) }
    }
}
