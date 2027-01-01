package com.xmglord.healthplanner.ui

import androidx.activity.OnBackPressedDispatcher
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import android.app.Application
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.click
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performTouchInput
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.Contract.today
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.LabelReading
import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.OutReason
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.MetricMean
import com.xmglord.healthplanner.api.NutrientTotal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.ServerError
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.TrendDay
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.expected
import com.xmglord.healthplanner.data.Refusal
import com.xmglord.healthplanner.data.alike
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.shortFor
import com.xmglord.healthplanner.data.withPending
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/** The screens over the server's own sample data, used by hand and photographed. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class ScreensTest {
    @get:Rule
    val compose = createComposeRule()

    private val done = mutableListOf<Any?>()
    private val actions = object : PlannerActions {
        override fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {
            done.add(lines)
        }
        override fun prepareMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {
            done.add("ready" to lines)
        }
        override fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) {
            done.add("adjust" to lines)
        }
        override fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {
            done.add(meal to item)
        }
        override fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) {
            done.add(entryId to replacement)
        }
        override fun notEatenYet(day: LocalDate, entries: List<Entry>) {
            done.add(entries)
        }
        override fun weighIn(figures: BodyFigures) {
            done.add(figures)
        }
        override fun correctWeighIn(day: LocalDate, weighIn: WeighIn, figures: BodyFigures?) {
            done.add(weighIn.id to figures)
        }
        override fun hide(item: ShoppingItem) {
            done.add(item)
        }
        override fun setDayType(day: LocalDate, type: DayTypeName, sessions: Map<LocalDate, List<WeekSession>>) {
            done.add(if (sessions.isEmpty()) type else type to sessions.mapValues { (_, s) -> s.map { it.code } })
        }
        override fun closeDay(day: LocalDate) {
            done.add(day)
        }
        override fun buy(productId: Int, amount: Amount) {
            done.add(productId to amount)
        }
        override fun recount(productId: Int, counted: Amount) {
            done.add(Triple("count", productId, counted))
        }
        override fun stockOut(productId: Int, reason: OutReason, amount: Amount?) {
            done.add(Triple(reason, productId, amount))
        }
        override fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) {
            done.add(Triple(day, meal, change))
        }
        override fun retire(productId: Int) {
            done.add("retire" to productId)
        }
        override fun fillDay(day: LocalDate) {
            done.add("fill" to day)
        }
        override fun useProduct(productId: Int, purchased: Amount?, eaten: Eaten?) {
            done.add(Triple(productId, purchased, eaten))
        }
        override fun discard(key: String) {
            done.add(key)
        }
        override fun startLabel(day: LocalDate, meal: Meal?) {
            done.add(day to meal)
        }
        override fun readLabel() {
            done.add("read label")
        }
        override fun addProduct(product: NewProduct, purchased: Amount?, eaten: Eaten?) {
            done.add(listOf(product, purchased, eaten))
        }
        override fun signIn() {
            done.add("sign in")
        }
    }

    private fun state(
        snapshot: Snapshot? = Contract.snapshot,
        waiting: List<Write> = emptyList(),
        refused: List<Refusal> = emptyList(),
        signedIn: Boolean = true,
    ) = PlannerState(
        Planner(snapshot?.withPending(waiting), Contract.now, waiting, refused),
        signedIn = signedIn,
        today = snapshot?.currentDay,
    )

    private fun show(state: PlannerState = state(), tab: Tab = Tab.TODAY) =
        compose.setContent { PlannerTheme { PlannerApp(state, actions, tab) } }

    private fun form(content: @Composable () -> Unit) =
        compose.setContent { PlannerTheme { Surface(Modifier.fillMaxWidth()) { content() } } }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")

    private fun scrollTo(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text))

    /** By its card: the ring's key names the meals too. */
    private fun openMeal(name: String) = compose.onNode(hasText(name) and hasClickAction()).performScrollTo().performClick()

    private fun openLunch() = openMeal("Comida")

    /** The sample day with some of its writes on top. */
    private fun afterwards(vararg writes: Write) = state(waiting = writes.toList())

    // The screens ---------------------------------------------------------------------------------

    @Test
    fun today() {
        show()
        compose.onNodeWithText("1,861").assertExists() // only what was eaten is taken away
        compose.onNodeWithText("674 kcal").assertExists() // the whole plan is
        // What the day ends at if the plan is eaten: 1,626 kcal and 114 g, as the plan of any day here.
        compose.onNodeWithText("Con lo planeado cierras en 1,626 kcal").assertExists()
        compose.onNodeWithText("Con lo planeado: 114 g").assertExists()
        photograph("today")
        scrollTo("Cerrar el día")
        photograph("today_end")
    }

    @Test
    fun `today with a meal ready and writes waiting`() {
        show(state(waiting = Contract.writes.take(5)))
        compose.onNodeWithText("Ya me la comí").assertExists() // the dinner that was left ready
        photograph("today_ready")
    }

    @Test
    fun `the week and what to buy`() {
        show(tab = Tab.PLAN)
        photograph("week")
        compose.onAllNodesWithText("Comprado").onFirst().performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(Contract.product("Bacon burger patty").id to Amount(3.0, "package"), done.single())
    }

    @Test
    fun `the pantry is found, bought and counted`() {
        show(tab = Tab.PLAN)
        scrollTo("Despensa")
        compose.onNodeWithText("Despensa").performClick()
        compose.onNodeWithText("Bacon burger patty").assertExists()
        photograph("pantry")
        compose.onNodeWithText("Busca en tu catálogo").performTextInput("egg")
        compose.onNode(hasText("Egg") and hasClickAction()).performClick()
        compose.onNodeWithText("Lo conté").performClick()
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        compose.onNodeWithText("Cantidad").performTextInput("0")
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(Triple("count", Contract.product("Egg").id, Amount(0.0, "g")), done.single())
    }

    @Test
    fun `what went bad leaves the pantry whole or in part`() {
        val cheese = Contract.product("Monterey Jack cheese")
        form { Column { PantryForm(cheese, Contract.snapshot, actions) {} } }
        compose.onNodeWithText("Ya no está").performClick()
        compose.onNodeWithText("Quedará en: 0 g").assertExists()
        photograph("pantry_out")
        compose.onNodeWithText("Una parte").performClick()
        compose.onNodeWithText("Cantidad").performTextInput("40")
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(Triple(OutReason.WASTE, cheese.id, Amount(40.0, "g")), done.single())
    }

    @Test
    fun `a product leaves the catalog, but not from under a plan`() {
        form { Column { PantryForm(Contract.product("Egg"), Contract.snapshot, actions) {} } }
        compose.onNodeWithText("Está en tu plan: cámbialo ahí antes de quitarlo del catálogo.").assertExists()
        compose.onNodeWithText("Quitar del catálogo").assertDoesNotExist()
    }

    @Test
    fun `taking a product out asks first`() {
        val popcorn = Contract.product("Microwave popcorn")
        form { Column { PantryForm(popcorn, Contract.snapshot, actions) {} } }
        compose.onNodeWithText("Quitar del catálogo").performClick()
        assertTrue(done.isEmpty())
        compose.onNodeWithText("Sí, quitarlo").performClick()
        assertEquals("retire" to popcorn.id, done.single())
    }

    private fun eat(item: IntakeItem) = LogIntake("k", Contract.now, Contract.today.day, Meal.SNACK, listOf(item))

    @Test
    fun `eating more than there was asks what is left`() {
        val yogurt = Contract.product("Strawberry yogurt")
        val item = CatalogItem(yogurt.id, Amount(2500.0, "g"), WEIGHED)
        var asked: ShortStock? = null
        val guard = PantryGuard(actions, Contract.snapshot, { null }) { asked = it }
        guard.logFood(Contract.today.day, Meal.SNACK, item.copy(quantity = Amount(100.0, "g")))
        assertEquals(1, done.size) // there was enough: nothing is asked
        guard.logFood(Contract.today.day, Meal.SNACK, item)
        assertEquals(1, done.size)
        form { Column { ShortStockForm(asked!!, actions) {} } }
        val burger = CatalogItem(Contract.product("Bacon burger patty").id, Amount(900.0, "g"), WEIGHED)
        assertTrue("already marked to be counted", Contract.snapshot.shortFor(eat(burger)).isEmpty())
        val tortilla = burger.copy(productId = Contract.product("Corn tortilla").id)
        assertTrue("never in the pantry", Contract.snapshot.shortFor(eat(tortilla)).isEmpty())
        photograph("short_stock")
        compose.onNodeWithText("¿Cuánto queda ahora?").performTextReplacement("50")
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(listOf(Meal.SNACK to item, Triple("count", yogurt.id, Amount(50.0, "g"))), done.drop(1))
    }

    @Test
    fun `a label of something in the catalog is not added twice`() {
        val known = Contract.product("Strawberry yogurt")
        val reading = LabelReading(
            "Yogur sabor fresa", basisQuantity = 200.0, kcal = known.kcal!! * 2, proteinG = known.proteinG!! * 2,
            fatG = known.fatG!! * 2, carbsG = known.carbsG!! * 2, transFatG = 0.2,
        )
        form {
            SheetBody("Producto nuevo") {
                LabelSteps(LabelState(Contract.today.day, Meal.SNACK, LabelStep.Form(reading)), actions, Contract.snapshot.products, null, {}, {})
            }
        }
        // The portion, and trans fat in the milligrams labels print.
        compose.onAllNodesWithText("200").assertCountEquals(2)
        photograph("label_same")
        compose.onNodeWithText("Sí, es este").performScrollTo().performClick()
        compose.onNodeWithText("¿Cuánto compraste? (opcional)").performTextInput("400")
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        assertEquals(Triple(known.id, Amount(400.0, "g"), null), done.single())
    }

    @Test
    fun `only what is like it is pointed out`() {
        val products = Contract.snapshot.products
        val egg = Contract.product("Egg")
        val label = NewProduct("Huevo blanco", category = "staple", unit = "g", basisQuantity = 50.0, basisUnit = "g",
            kcal = egg.kcal!! / 2, proteinG = egg.proteinG!! / 2, fatG = egg.fatG!! / 2, carbsG = egg.carbsG!! / 2)
        assertEquals(egg, products.alike(label))
        assertEquals(null, products.alike(label.copy(kcal = egg.kcal * 0.7)))
        assertEquals(null, products.alike(label.copy(kcal = null)))
    }

    @Test
    fun `a day that falls short offers to be completed`() {
        show()
        compose.onNodeWithText("Completar el día").performClick()
        assertEquals("fill" to Contract.today.day, done.single())
    }

    @Test
    fun `a day ahead adds up its plan`() {
        val ahead = Contract.snapshot.days.single { it.day == Contract.snapshot.currentDay.plusDays(1) }
        val kcal = ahead.plan.sumOf { it.expected("kcal") ?: 0.0 }
        assertTrue(kcal > 0)
        show()
        compose.onNodeWithContentDescription("Día siguiente").performClick()
        compose.onNodeWithText("%,.0f de ".format(java.util.Locale.US, kcal), substring = true).assertExists()
        photograph("day_ahead")
    }

    @Test
    fun `a planned meal is changed`() {
        val tomorrow = Contract.snapshot.days.single { it.day == Contract.snapshot.currentDay.plusDays(1) }
        val lunch = tomorrow.plan.filter { it.meal == Meal.LUNCH }
        form {
            Column {
                ChangeMealForm(Meal.LUNCH, tomorrow, Contract.snapshot.products, emptyMap()) { done.add(it) }
            }
        }
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        compose.onNodeWithText(lunch[0].productName!!).performTextReplacement("200")
        compose.onNodeWithContentDescription("Quitar ${lunch[1].productName}").performClick()
        compose.onNodeWithText("Agregar otro alimento").performClick()
        compose.onNodeWithText("Busca en tu catálogo").performTextInput("tortilla")
        compose.onNode(hasText("Corn tortilla") and hasClickAction()).performClick()
        compose.onNodeWithText("Cantidad").performTextInput("3")
        compose.onNodeWithText("Guardar").assertDoesNotExist() // the tortillas are not in yet
        compose.onNodeWithText("Agregar a la comida").performClick()
        compose.onNodeWithText("Proteína:", substring = true).assertExists()
        photograph("change_meal")
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(
            MealChange(
                listOf(lunch[1].id),
                listOf(AdjustLine(lunch[0].id, Amount(200.0, "g"))),
                listOf(AddedLine(Contract.product("Corn tortilla").id, Amount(3.0, Contract.product("Corn tortilla").units().first()))),
            ),
            done.single(),
        )
    }

    @Test
    fun `a change without a connection waits before it is weighed`() {
        val snack = ChangeMeal(
            "k", Contract.now, Contract.snapshot.currentDay, Meal.SNACK,
            added = listOf(AddedLine(Contract.product("Corn tortilla").id, Amount(2.0, "piece"))),
        )
        show(afterwards(snack))
        openMeal("Colación")
        compose.onNodeWithText("Este cambio espera conexión. Podrás pesarla o cambiarla cuando se envíe.").assertExists()
        compose.onNodeWithText("Ya me la comí").assertDoesNotExist()
    }

    @Test
    fun `something is taken off the shopping list`() {
        show(tab = Tab.PLAN)
        compose.onNodeWithContentDescription("Quitar Bacon burger patty de la lista").performClick()
        assertEquals("Bacon burger patty", (done.single() as ShoppingItem).name)
    }

    @Test
    fun `a weight typed wrong is corrected or taken back`() {
        show()
        scrollTo("Corregir peso")
        compose.onNodeWithText("Corregir peso").performClick()
        val old = Contract.today.weighIns.single { it.countsForDay }
        compose.onNodeWithText("Peso, kg").performTextReplacement("63.4")
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        val (id, figures) = done.single() as Pair<*, *>
        assertEquals(old.id to 63.4, id to (figures as BodyFigures).weightKg)
        assertEquals(old.fatPct, figures.fatPct)
    }

    /** Nineteen weeks of weigh-ins losing 0.05 kg a day, of which 80% is fat. */
    private val longer = Contract.snapshot.copy(
        weight = Contract.snapshot.weight.copy(
            days = List(133) { i ->
                val weight = 80 - 0.05 * i
                val fat = 100 * (20 - 0.04 * i) / weight
                val means = mapOf("weight_kg" to MetricMean(weight, minOf(i + 1, 7)), "fat_pct" to MetricMean(fat, minOf(i + 1, 7)))
                TrendDay(Contract.today.day.minusDays(132L - i), mapOf("weight_kg" to weight + (i % 5 - 2) * 0.2), means)
            },
        ),
    )

    @Test
    fun progress() {
        show(state(longer), Tab.PROGRESS)
        compose.onNodeWithText("Cuerpo").performClick()
        photograph("progress")
        val chart = compose.onNodeWithContentDescription("Peso del", substring = true)
        chart.performTouchInput { click(centerRight.copy(x = width * 0.8f)) }
        compose.onNodeWithText("promedio", substring = true).assertExists()
        // From the first full week on: 126 days, 6.3 kg, 5.04 of them fat.
        scrollTo("80% fue grasa")
        compose.onNodeWithText("-5 kg").assertExists()
        scrollTo("Ritmo: -0.35 kg por semana")
        photograph("progress_end")
    }

    @Test
    fun `progress between two dates, and of fat alone`() {
        show(state(longer), Tab.PROGRESS)
        compose.onNodeWithText("Cuerpo").performClick()
        compose.onNodeWithText("30 días").performClick()
        compose.onNodeWithText("Grasa: 14.7 kg").assertDoesNotExist()
        compose.onNode(hasText("Grasa") and hasClickAction()).performClick()
        compose.onNodeWithText("Grasa: 14.7 kg").assertExists() // 20 - 0.04 * 132
        compose.onNodeWithText("Elegir fechas").performClick()
        compose.onNodeWithText("Ver").assertIsNotEnabled()
        photograph("progress_dates")
        compose.onNodeWithText("Cancelar").performClick()
    }

    @Test
    fun `with two weeks of weigh-ins nothing is made up`() {
        show(tab = Tab.PROGRESS)
        compose.onNodeWithText("Todavía faltan sesiones para comparar").assertExists()
        compose.onNodeWithText("Cuerpo").performClick()
        compose.onNodeWithText("fue grasa", substring = true).assertDoesNotExist()
        compose.onNodeWithText("Ritmo", substring = true).assertDoesNotExist()
    }

    // The menu -------------------------------------------------------------------------------------

    @Test
    fun `the button in the middle logs from any screen`() {
        show(tab = Tab.PROGRESS)
        compose.onNodeWithContentDescription("Registrar").performClick()
        compose.onNode(isDialog()).captureRoboImage("build/screens/log.png")
        compose.onNodeWithText("Pesar: Comida").performClick()
        compose.onNode(hasText("Pesada y ya me la comí") and hasAnyAncestor(isDialog())).assertExists()
    }

    @Test
    fun `once weighed, the menu corrects the weight instead of asking for another`() {
        show()
        compose.onNodeWithContentDescription("Registrar").performClick()
        compose.onNodeWithText("Mi peso").assertDoesNotExist()
        compose.onNode(hasText("Corregir peso") and hasAnyAncestor(isDialog())).performClick()
        compose.onNodeWithText("Peso, kg").assertExists()
    }

    @Test
    fun `a craving is tried from another screen`() {
        show(tab = Tab.PLAN)
        compose.onNodeWithContentDescription("Registrar").performClick()
        compose.onNodeWithText("Probar un antojo").performClick()
        compose.onNodeWithText("Busca en tu catálogo").assertExists()
    }

    @Test
    fun `a day of the week is opened from its column`() {
        show(tab = Tab.PLAN)
        photograph("plan")
        compose.onNodeWithContentDescription("Viernes", substring = true).performClick()
        scrollTo("Viernes 15 mar")
    }

    @Test
    fun `the account is behind the gear, and one goes back`() {
        show(tab = Tab.TRAINING)
        compose.onNodeWithText("Esta semana").assertExists()
        compose.onNodeWithContentDescription("Cuenta").performClick()
        compose.onNodeWithText("Sincronizar").assertExists()
        photograph("account")
        compose.onNodeWithContentDescription("Regresar").performClick()
        compose.onNodeWithText("Esta semana").assertExists()
    }

    @Test
    fun `what the server refused can be read and dropped`() {
        val refusal = Refusal(Contract.writes[0], ServerError("plan_changed", "x"))
        show(state(waiting = Contract.writes.drop(1).take(2), refused = listOf(refusal)))
        compose.onNodeWithText("Revisar").performClick()
        photograph("account_refused")
        compose.onNodeWithText("Reintentar").assertDoesNotExist()
        compose.onNodeWithText("Descartar").performClick()
        assertEquals("contract-01", done.single())
    }

    @Test
    fun `the first time it asks to sign in`() {
        show(state(snapshot = null, signedIn = false))
        photograph("welcome")
        compose.onNodeWithText("Entrar").performClick()
        assertEquals("sign in", done.single())
    }

    @Test
    fun `an ended sign-in does not hide the plan`() {
        show(state(signedIn = false))
        compose.onNodeWithText("Tu sesión terminó", substring = true).assertExists()
        compose.onNodeWithText("1,861").assertExists()
    }

    @Test
    fun `a phone offline for weeks says so instead of failing`() {
        show(state().copy(today = Contract.snapshot.currentDay.plusDays(30)))
        compose.onNodeWithText("Te quedan").assertDoesNotExist()
    }

    // What the user does --------------------------------------------------------------------------

    @Test
    fun `a meal is weighed on the first screen`() {
        show()
        openLunch()
        compose.onNodeWithText("Pesada, la dejo lista").performScrollTo().assertIsNotEnabled() // R2.10
        compose.onNodeWithText("Bacon burger patty").performTextInput("243")
        compose.onNodeWithText("Monterey Jack cheese").performTextInput("28,5")
        compose.onNodeWithText("Pesada, la dejo lista").assertIsNotEnabled()
        compose.onNodeWithContentDescription("Burger bun: Comido").performClick()
        photograph("weigh_filled")
        compose.onNodeWithText("Pesada y ya me la comí").performScrollTo().performClick()
        val (patty, bun, cheese) = Contract.pendingLunch.map { it.id }
        val lines = listOf(
            ConfirmLine(patty, Amount(243.0, "g")),
            ConfirmLine(bun, removed = true),
            ConfirmLine(cheese, Amount(28.5, "g")),
        )
        assertEquals(lines, done.single())
        compose.onNodeWithText("Pesada y ya me la comí").assertDoesNotExist() // the card closes
    }

    @Test
    fun `half-typed weights survive a look at another tab`() {
        show()
        openLunch()
        compose.onNodeWithText("Bacon burger patty").performTextInput("243")
        compose.onNodeWithText("Plan").performClick()
        compose.onNodeWithText("Hoy").performClick()
        compose.onNodeWithText("243").assertExists()
    }

    @Test
    fun `a meal that was left ready is eaten with one tap`() {
        show(afterwards(Contract.prepareDinner))
        photograph("ready")
        compose.onNodeWithText("Ya me la comí").performScrollTo().performClick()
        val (shake, yogurt) = Contract.today.pending(Meal.DINNER).partition { it.unit == "piece" }
        assertEquals(
            setOf(ConfirmLine(shake.single().id, Amount(345.0, "g"), pieces = 1.0), ConfirmLine(yogurt.single().id, Amount(140.0, "g"))),
            (done.single() as List<*>).toSet(),
        )
    }

    @Test
    fun `weighing again starts from what the scale said`() {
        val dinner = state(waiting = listOf(Contract.prepareDinner)).planner!!.snapshot!!.today().pending(Meal.DINNER)
        form { SheetBody("Cena") { WeighMealForm(dinner, onReady = null) { done.add(it) } } }
        compose.onNodeWithText("140").assertExists()
        compose.onNodeWithText("Pesada y ya me la comí").assertIsEnabled()
    }

    @Test
    fun `a meal that will not be eaten leaves the plan`() {
        form { SheetBody("Comida") { WeighMealForm(Contract.pendingLunch, onReady = {}) { done.add(it) } } }
        for (item in Contract.pendingLunch) {
            compose.onNodeWithContentDescription("${item.productName}: Comido").performClick()
        }
        compose.onNodeWithText("No me la voy a comer").performClick()
        assertTrue(done.isEmpty()) // it cannot be put back from the phone, so it asks
        compose.onNodeWithText("Sí, quitarla del plan").performClick()
        assertEquals(Contract.pendingLunch.map { ConfirmLine(it.id, removed = true) }, done.single())
    }

    @Test
    fun `weighed as planned takes one tap, and pieces none`() {
        val dinner = Contract.today.pending(Meal.DINNER)
        form { SheetBody("Cena") { WeighMealForm(dinner, onReady = null) { done.add(it) } } }
        compose.onNodeWithText("Pesé todo como lo planeado").performClick()
        compose.onNodeWithText("Pesada y ya me la comí").performClick()
        val expected = dinner.map { ConfirmLine(it.id, if (it.unit == "g") Amount(it.quantity!!, "g") else null) }
        assertEquals(expected, done.single())
    }

    @Test
    @Config(qualifiers = "en-rUS-w411dp-h891dp-xxhdpi")
    fun `pieces and their grams stay level with large text`() {
        RuntimeEnvironment.setFontScale(1.3f)
        form { SheetBody("Dinner") { WeighMealForm(Contract.today.pending(Meal.DINNER), onReady = {}) {} } }
        photograph("weigh_large_text")
        val pieces = compose.onNodeWithText("Protein shake").fetchSemanticsNode().boundsInRoot
        val grams = compose.onNodeWithContentDescription("Protein shake, g").fetchSemanticsNode().boundsInRoot
        assertEquals(pieces.top, grams.top, 1f)
    }

    @Test
    fun `pieces can go on the scale, and a slipped digit is caught`() {
        val dinner = Contract.today.pending(Meal.DINNER)
        form { SheetBody("Cena") { WeighMealForm(dinner, onReady = { done.add(it) }) {} } }
        compose.onNodeWithText("Pesé todo como lo planeado").performClick()
        val grams = compose.onNodeWithContentDescription("Protein shake, g")
        compose.onNodeWithText("≈ 330 g").assertExists() // what it counts when left empty
        grams.performTextInput("34") // a shake weighs 330
        compose.onNodeWithText("Revisa los gramos").assertExists()
        compose.onNodeWithText("Pesada, la dejo lista").assertIsNotEnabled()
        grams.performTextReplacement("345")
        photograph("weigh_pieces")
        compose.onNodeWithText("Pesada, la dejo lista").performClick()
        val shake = dinner.single { it.unit == "piece" }
        assertTrue(ConfirmLine(shake.id, Amount(345.0, "g"), pieces = 1.0) in done.single() as List<*>)
    }

    @Test
    fun `the morning starts with the weight and breakfast open`() {
        val empty = Contract.today.copy(
            weighIns = emptyList(),
            entries = emptyList(),
            totals = Contract.today.totals.mapValues { NutrientTotal(0.0) },
            plan = Contract.today.plan.map { it.copy(status = PlanStatus.PENDING) },
        )
        val morning = Contract.snapshot.copy(
            days = Contract.snapshot.days.map { if (it.day == empty.day) empty else it },
        )
        show(state(snapshot = morning))
        photograph("morning")
        compose.onNodeWithText("Linseed bread").assertExists()
        compose.onNodeWithText("Registrar mi peso").performScrollTo().performClick()
        compose.onNodeWithText("Peso, kg").performTextInput("63.4")
        compose.onNodeWithText("Grasa corporal, %").performTextInput("21.0")
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        assertEquals(BodyFigures(63.4, 21.0, null, null), done.single())
    }

    // A craving -----------------------------------------------------------------------------------

    private fun tryCraving(search: String, name: String, grams: String) {
        compose.onNodeWithText("Te cabe un antojo de").performClick()
        compose.onNodeWithText("Busca en tu catálogo").performTextInput(search)
        compose.onNodeWithText(name).performClick()
        compose.onNodeWithText("Cantidad").performTextInput(grams)
    }

    private val popcorn = Contract.product("Microwave popcorn").id

    @Test
    fun `a craving that fits is said to fit`() {
        show()
        compose.onNodeWithText("Te cabe un antojo de").performClick()
        compose.onNodeWithText("Busca en tu catálogo").performTextInput("popcorn")
        compose.onNodeWithText("Microwave popcorn").performClick()
        compose.onNodeWithText("Te caben hasta 129 g.").assertExists() // 674.1 / 5.2
        compose.onNodeWithText("Cantidad").performTextInput("40")
        compose.onNodeWithText("Sí cabe. Después te sobran 466 kcal.").assertExists()
        photograph("craving_fits")
        compose.onNodeWithText("Me lo comí").performScrollTo().performClick()
        assertEquals(Meal.SNACK to CatalogItem(popcorn, Amount(40.0, "g"), WEIGHED), done.single())
    }

    @Test
    fun `a craving that does not fit comes with what the plan goes down to`() {
        show()
        tryCraving("popcorn", "Microwave popcorn", "150")
        compose.onNodeWithText("No cabe completo: te pasas por 106 kcal. Te caben hasta 129 g.").assertExists()
        // Dinner first, down to half; the bun gives the rest.
        compose.onNodeWithText("Strawberry yogurt: de 150 g a 75 g").assertExists()
        compose.onNodeWithText("Burger bun: de 120 g a 105 g").assertExists()
        photograph("craving_over")
        compose.onNodeWithText("Me lo comí y ajusto el plan").performScrollTo().performClick()
        val eaten = Meal.SNACK to CatalogItem(popcorn, Amount(150.0, "g"), WEIGHED)
        val yogurt = Contract.today.plan.single { it.productName == "Strawberry yogurt" }.id
        val bun = Contract.today.plan.single { it.productName == "Burger bun" }.id
        val lines = listOf(AdjustLine(yogurt, Amount(75.0, "g")), AdjustLine(bun, Amount(105.0, "g")))
        assertEquals(listOf(eaten, "adjust" to lines), done)
    }

    @Test
    fun `a meal planned without figures is said not to be counted`() {
        val plan = Contract.today.plan.map {
            if (it.meal != Meal.DINNER) it else it.copy(productId = null, productName = null, quantity = null, unit = null, nutrients = null, placeholderText = "Eating out")
        }
        val out = Contract.today.copy(plan = plan)
        show(state(Contract.snapshot.copy(days = Contract.snapshot.days.map { if (it.day == out.day) out else it })))
        compose.onNodeWithText("Falta contar, sin calorías: Cena").assertExists()
        photograph("uncounted")
    }

    private val donuts = LogIntake(
        "donuts-1", Contract.now, Contract.today.day, Meal.SNACK,
        listOf(CatalogItem(Contract.product("Filled donut").id, Amount(2.0, "piece"), LABEL_PORTION)),
    )

    @Test
    fun `eating more than planned offers to adjust what is not weighed`() {
        show(afterwards(donuts))
        compose.onNodeWithText("Con lo planeado te pasas por 106 kcal").assertExists()
        photograph("adjust")
        compose.onNodeWithText("Ajustar el plan").performScrollTo().performClick()
        assertEquals("adjust", (done.single() as Pair<*, *>).first)
        compose.onNodeWithText("Dejarlo así").performScrollTo().performClick()
        compose.onNodeWithText("Ajustar el plan").assertDoesNotExist()
    }

    @Test
    fun `a weighed meal is never adjusted`() {
        show(afterwards(Contract.prepareDinner, donuts))
        compose.onNodeWithText("Strawberry yogurt: de", substring = true).assertDoesNotExist()
        compose.onNodeWithText("Burger bun: de", substring = true).assertExists()
    }

    @Test
    fun `an adjusted plan can be put back`() {
        val yogurt = Contract.today.plan.single { it.productName == "Strawberry yogurt" }
        show(afterwards(AdjustPlan("adjust-1", Contract.now, Contract.today.day, listOf(AdjustLine(yogurt.id, Amount(75.0, "g"))))))
        openMeal("Cena")
        compose.onNodeWithText("Ajustado: 75 g (antes 150 g)").assertExists()
        compose.onNodeWithText("Volver al plan original").performScrollTo().performClick()
        assertEquals("adjust" to listOf(AdjustLine(yogurt.id, Amount(150.0, "g"))), done.single())
    }

    @Test
    fun `eaten by mistake is taken back`() {
        show()
        openMeal("Desayuno")
        compose.onNodeWithText("Todavía no me la como").performScrollTo().performClick()
        assertEquals(Contract.today.entries, done.single())
    }

    @Test
    fun `what was eaten before comes back with its figures`() {
        val corn = Contract.writes.filterIsInstance<LogIntake>().first()
        val past = state(waiting = listOf(corn)).planner!!.snapshot!!.past()
        form { SheetBody("Agregar") { AddFoodForm(Contract.snapshot.products, "corn", past) { done.add(it) } } }
        compose.onNodeWithText("Street corn").performClick()
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        val item = done.single() as EstimatedItem
        assertEquals("Street corn" to 180.0, item.name to item.quantity.value)
        assertEquals(260.0, item.nutrients.kcal!!, 0.0)
    }

    @Test
    fun `half of what was eaten before is half its figures`() {
        val corn = Contract.writes.filterIsInstance<LogIntake>().first()
        val past = state(waiting = listOf(corn)).planner!!.snapshot!!.past()
        form { SheetBody("Agregar") { AddFoodForm(Contract.snapshot.products, "corn", past) { done.add(it) } } }
        compose.onNodeWithText("Street corn").performClick()
        compose.onNodeWithText("Gramos, más o menos").performTextReplacement("90")
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        assertEquals(130.0, (done.single() as EstimatedItem).nutrients.kcal!!, 0.0)
    }

    @Test
    fun `an amount far from the plan is pointed out`() {
        form { SheetBody("Comida") { WeighMealForm(Contract.pendingLunch, onReady = null) {} } }
        val first = Contract.pendingLunch.first()
        val name = first.productName.orEmpty()
        compose.onNodeWithText(name).performTextInput("15000")
        compose.onNodeWithText("¿Es correcto?", substring = true).assertExists()
        compose.onNodeWithText(name).performTextReplacement(first.quantity!!.toInt().toString())
        compose.onNodeWithText("¿Es correcto?", substring = true).assertDoesNotExist()
    }

    @Test
    fun `a weight far from the last one is pointed out but can be saved`() {
        form { SheetBody("Peso") { WeighInForm(before = 63.4) { done.add(it) } } }
        compose.onNodeWithText("Peso, kg").performTextInput("73.4")
        compose.onNodeWithText("¿Es correcto? El anterior fue 63.4 kg").assertExists()
        compose.onNodeWithText("Guardar").assertIsEnabled()
        compose.onNodeWithText("Peso, kg").performTextReplacement("6.34")
        compose.onNodeWithText("Revisa el peso").assertExists()
    }

    @Test
    fun `a craving half typed survives a look at another tab, and going back closes it`() {
        lateinit var back: OnBackPressedDispatcher
        compose.setContent {
            back = LocalOnBackPressedDispatcherOwner.current!!.onBackPressedDispatcher
            PlannerTheme { PlannerApp(state(), actions, Tab.TODAY) }
        }
        tryCraving("popcorn", "Microwave popcorn", "40")
        compose.onNodeWithText("Progreso").performClick()
        compose.onNodeWithText("Hoy").performClick()
        compose.onNodeWithText("Sí cabe. Después te sobran 466 kcal.").assertExists()
        compose.runOnIdle { back.onBackPressed() }
        compose.onNodeWithText("Microwave popcorn").assertDoesNotExist()
        compose.onNodeWithText("Te cabe un antojo de").performClick()
        compose.onNodeWithText("Busca en tu catálogo").assertExists() // a new one starts empty
    }

    @Test
    fun `a day with everything eaten`() {
        show(state(waiting = Contract.writes.filterIsInstance<ConfirmMeal>()))
        photograph("all_done")
    }

    @Test
    fun `the meals follow the clock, and midnight comes last`() {
        val late = Contract.today.copy(
            plan = Contract.today.plan.map {
                when (it.meal) {
                    Meal.BREAKFAST -> it.copy(plannedTime = "10:00:00")
                    Meal.DINNER -> it.copy(plannedTime = "00:30:00")
                    else -> it
                }
            },
        )
        assertEquals(
            listOf(Meal.BREAKFAST, Meal.LUNCH, Meal.SNACK, Meal.DINNER),
            Contract.snapshot.mealOrder(late),
        )
    }

    @Test
    fun `food is added to the day and meal it is asked from`() {
        val asked = mutableListOf<Pair<LocalDate, Meal?>>()
        compose.setContent {
            PlannerTheme {
                Surface {
                    DayScreen(Contract.snapshot, Contract.today.day, actions, {}, eat = Eat(start = { day, meal -> asked.add(day to meal) }))
                }
            }
        }
        compose.onNodeWithText("Comí algo más").performScrollTo().performClick()
        compose.onNodeWithContentDescription("Día anterior").performClick()
        compose.onAllNodesWithText("Agregar").onFirst().performScrollTo().performClick()
        assertEquals(listOf(Contract.today.day to null, Contract.today.day.minusDays(1) to Meal.BREAKFAST), asked)
    }

    @Test
    fun `food from the catalog shows what it adds`() {
        form { SheetBody("Agregar") { AddFoodForm(Contract.snapshot.products, "yogurt") { done.add(it) } } }
        compose.onNodeWithText("Strawberry yogurt").performClick()
        compose.onNodeWithText("Cantidad").performTextInput("200")
        compose.onNodeWithText("190 kcal", substring = true).assertExists() // 95 kcal per 100 g
        photograph("add_product")
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(CatalogItem(Contract.product("Strawberry yogurt").id, Amount(200.0, "g"), WEIGHED), done.single())
    }

    @Test
    fun `food outside the catalog is an estimate with what is known`() {
        form { SheetBody("Agregar") { AddFoodForm(Contract.snapshot.products, "Elote") { done.add(it) } } }
        compose.onNodeWithText("No está en el catálogo").performClick()
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        compose.onNodeWithText("Gramos, más o menos").performTextInput("180")
        compose.onNodeWithText("Energía").performTextInput("260")
        photograph("add_estimate")
        compose.onNodeWithText("Guardar").performScrollTo().assertIsEnabled().performClick()
        val item = done.single() as EstimatedItem
        assertEquals("Elote", item.name)
        assertEquals(260.0, item.nutrients.kcal!!, 0.0)
        assertEquals(null, item.nutrients.proteinG)
    }

    @Test
    fun `a slipped digit in the weight is caught before saving`() {
        form { SheetBody("Peso") { WeighInForm { done.add(it) } } }
        compose.onNodeWithText("Peso, kg").performTextInput("6.34")
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        compose.onNodeWithText("Peso, kg").performTextInput("0") // the cursor is at the start
        photograph("weigh_in")
    }

    // A label -------------------------------------------------------------------------------------

    private val gummies = LabelReading(
        name = "Gomitas de frutas",
        basisQuantity = 30.0,
        kcal = 99.0,
        proteinG = 1.5,
        fatG = 0.0,
        carbsG = 23.4,
        sodiumMg = 12.0,
        pieceWeightG = 3.0,
    )

    private fun label(step: LabelStep, meal: Meal? = Meal.SNACK, room: Double? = null) = form {
        SheetBody("Producto nuevo") { LabelSteps(LabelState(Contract.today.day, meal, step), actions, Contract.snapshot.products, room, {}, {}) }
    }

    @Test
    fun `a craving that is not in the catalog has the same ways in`() {
        show()
        compose.onNodeWithText("Te cabe un antojo de").performClick()
        compose.onNodeWithText("No está en el catálogo").performScrollTo().performClick()
        photograph("craving_new")
        compose.onNodeWithText("Foto de la etiqueta").performScrollTo().performClick()
        assertEquals(Contract.today.day to Meal.SNACK, done.single())
    }

    @Test
    fun `a craving read from its label is told whether it fits`() {
        label(LabelStep.Form(gummies), room = 100.0)
        val ate = compose.onNodeWithText("¿Cuánto comiste?").performScrollTo()
        ate.performTextInput("30")
        compose.onNodeWithText("Sí cabe. Después te sobran 1 kcal.").assertExists()
        ate.performTextReplacement("60")
        compose.onNodeWithText("No cabe completo: te pasas por 98 kcal.").assertExists()
    }

    @Test
    fun `what was read is checked and eaten once`() {
        label(LabelStep.Form(gummies))
        photograph("label_form")
        compose.onNodeWithText("Guardar").performScrollTo().assertIsNotEnabled() // how much is still missing
        compose.onNodeWithText("piezas").performScrollTo().performClick()
        compose.onNodeWithText("¿Cuánto comiste?").performScrollTo().performTextInput("20")
        compose.onNodeWithText("198 kcal", substring = true).assertExists()
        photograph("label_form_end")
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        val twenty = Amount(20.0, "piece")
        val eaten = Eaten(Contract.today.day, Meal.SNACK, twenty, LABEL_PORTION)
        assertEquals(listOf(Contract.GUMMIES.copy(name = "Gomitas de frutas"), twenty, eaten), done.single())
    }

    @Test
    fun `a label can go to the catalog without eating it`() {
        label(LabelStep.Form(gummies))
        compose.onNodeWithText("Guardar en mi catálogo").performScrollTo().performClick()
        compose.onNodeWithText("Guardar").performScrollTo().performClick()
        val saved = done.single() as List<*>
        assertEquals("occasional", (saved[0] as NewProduct).category)
        assertEquals(listOf(null, null), saved.drop(1))
    }

    @Test
    fun `figures from two columns are pointed out and impossible ones are not saved`() {
        label(LabelStep.Form(gummies.copy(kcal = 260.0)))
        compose.onNodeWithText("Los macros suman 100 kcal", substring = true).assertExists()
        compose.onNodeWithText("Energía").performTextReplacement("990")
        compose.onNodeWithText("más de lo que cabe", substring = true).assertExists()
        compose.onNodeWithText("Guardar en mi catálogo").performScrollTo().performClick()
        compose.onNodeWithText("Guardar").performScrollTo().assertIsNotEnabled()
    }

    @Test
    fun `without a connection the photo waits`() {
        label(LabelStep.Failed(LabelFailure.OFFLINE))
        photograph("label_offline")
        compose.onNodeWithText("Reintentar").performClick()
        assertEquals("read label", done.single())
    }

    @Test
    fun `a label still to be read is remembered`() {
        show(state().copy(waitingLabels = 1))
        compose.onNodeWithText("Leer").performClick()
        assertEquals("read label", done.single())
    }

    @Test
    fun `where the photo comes from`() {
        label(LabelStep.Choose)
        photograph("label_choose")
        compose.onNodeWithText("Tomar foto").assertExists()
    }

    @Test
    fun `closing a day names what is still planned`() {
        show()
        scrollTo("Cerrar el día")
        compose.onNodeWithText("Cerrar el día").performClick()
        compose.onNodeWithText("Comida, Cena", substring = true).assertExists()
        compose.onNode(hasText("Cerrar el día") and hasAnyAncestor(isDialog()) and hasClickAction()).performClick()
        assertEquals(Contract.snapshot.currentDay, done.single())
    }

    @Test
    fun `a day type that goes with its training is changed from its chip`() {
        show()
        retype("Fuerza y cardio")
        assertEquals(DayTypeName.STRENGTH_CARDIO, done.single())
    }

    private fun retype(to: String) {
        scrollTo("Fuerza")
        compose.onNodeWithText("Fuerza").performClick()
        compose.onNodeWithText(to).performClick()
    }

    @Test
    fun `training that does not go with the new type is asked about`() {
        show()
        retype("Descanso")
        assertTrue(done.isEmpty())
        compose.onNodeWithText("Entreno todavía tiene: Full body + Trote suave").assertExists()
        photograph("retype")
        compose.onNodeWithText("Dejar así").performClick()
        assertEquals(DayTypeName.REST, done.single())
    }

    @Test
    fun `only what does not go with the new type is taken out`() {
        show()
        retype("Cardio")
        compose.onNodeWithText("Quitar").performClick()
        assertEquals(DayTypeName.CARDIO to mapOf(Contract.snapshot.currentDay to listOf("easy")), done.single())
    }

    @Test
    fun `training moves to another day beside what it has`() {
        show()
        retype("Descanso")
        compose.onNodeWithText("Pasar a otro día").performClick()
        compose.mainClock.advanceTimeBy(1_000)
        compose.onNode(isDialog()).captureRoboImage("build/screens/retype_where.png")
        compose.onNodeWithText("Mañana · Intervalos").performClick()
        val today = Contract.snapshot.currentDay
        val sessions = mapOf(today to emptyList(), today.plusDays(1) to listOf("intervals", "strength:Full body", "easy"))
        assertEquals(DayTypeName.REST to sessions, done.single())
    }

    @Test
    fun `an entry can be removed`() {
        show()
        openMeal("Desayuno")
        compose.onNodeWithText("Egg").performScrollTo().performClick()
        compose.onNodeWithText("Quitar").performScrollTo().performClick()
        assertEquals(Contract.today.entries.first { it.name == "Egg" }.id to null, done.single())
    }
}
