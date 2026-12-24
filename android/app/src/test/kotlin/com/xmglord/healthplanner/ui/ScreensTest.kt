package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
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
import androidx.compose.ui.test.performTouchInput
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.ServerError
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.Refusal
import com.xmglord.healthplanner.data.withPending
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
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
        override fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {
            done.add(meal to item)
        }
        override fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) {
            done.add(entryId to replacement)
        }
        override fun weighIn(figures: BodyFigures) {
            done.add(figures)
        }
        override fun setDayType(day: LocalDate, type: DayTypeName) {
            done.add(type)
        }
        override fun closeDay(day: LocalDate) {
            done.add(day)
        }
        override fun buy(productId: Int, amount: Amount) {
            done.add(productId to amount)
        }
        override fun discard(key: String) {
            done.add(key)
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

    private fun show(state: PlannerState = state(), tab: Tab = Tab.TODAY, dark: Boolean = false) =
        compose.setContent { PlannerTheme(dark) { PlannerApp(state, actions, tab) } }

    private fun form(content: @Composable () -> Unit) =
        compose.setContent { PlannerTheme(false) { Surface(Modifier.fillMaxWidth()) { content() } } }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")

    private fun scrollTo(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text))

    // The screens ---------------------------------------------------------------------------------

    @Test
    fun today() {
        show()
        compose.onNodeWithText("Quedan 1,861 kcal").assertExists()
        photograph("today")
        scrollTo("Cerrar el día")
        photograph("today_end")
    }

    @Test
    fun `today in the dark with writes waiting`() {
        show(state(waiting = Contract.writes.take(4)), dark = true)
        compose.onNodeWithText("Por enviar").assertExists()
        photograph("today_dark_waiting")
    }

    @Test
    fun `the week and what to buy`() {
        show(tab = Tab.WEEK)
        photograph("week")
        compose.onAllNodesWithText("Comprado").onFirst().performClick()
        compose.onNodeWithText("Guardar").performClick()
        assertEquals(Contract.product("Bacon burger patty").id to Amount(3.0, "package"), done.single())
    }

    @Test
    fun progress() {
        show(tab = Tab.PROGRESS)
        photograph("progress")
        val chart = compose.onNodeWithContentDescription("Peso del", substring = true)
        chart.performTouchInput { click(centerRight.copy(x = width * 0.8f)) }
        compose.onNodeWithText("promedio", substring = true).assertExists()
        photograph("progress_reading")
    }

    @Test
    fun `progress in the dark`() {
        show(tab = Tab.PROGRESS, dark = true)
        photograph("progress_dark")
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
        compose.onNodeWithText("Quedan 1,861 kcal").assertExists()
    }

    @Test
    fun `a phone offline for weeks says so instead of failing`() {
        show(state().copy(today = Contract.snapshot.currentDay.plusDays(30)))
        compose.onNodeWithText("Quedan", substring = true).assertDoesNotExist()
    }

    // What the user does --------------------------------------------------------------------------

    @Test
    fun `a meal is confirmed with what the scale said`() {
        form { SheetBody("Confirmar comida") { ConfirmMealForm(Contract.pendingLunch) { done.add(it) } } }
        compose.onNodeWithText("Confirmar").assertIsNotEnabled() // grams are never assumed (R2.10)
        photograph("confirm_empty")
        compose.onNodeWithText("Bacon burger patty").performTextInput("243")
        compose.onNodeWithText("Monterey Jack cheese").performTextInput("28,5")
        compose.onNodeWithText("Confirmar").assertIsNotEnabled()
        compose.onNodeWithContentDescription("Burger bun: Comido").performClick()
        photograph("confirm_filled")
        compose.onNodeWithText("Confirmar").performClick()
        val (patty, bun, cheese) = Contract.pendingLunch.map { it.id }
        assertEquals(
            listOf(
                ConfirmLine(patty, Amount(243.0, "g")),
                ConfirmLine(bun, removed = true),
                ConfirmLine(cheese, Amount(28.5, "g")),
            ),
            done.single(),
        )
    }

    @Test
    fun `weighed as planned takes one tap, and pieces none`() {
        val dinner = Contract.today.pending(Meal.DINNER)
        form { SheetBody("Confirmar cena") { ConfirmMealForm(dinner) { done.add(it) } } }
        compose.onNodeWithText("Pesé todo como lo planeado").performClick()
        compose.onNodeWithText("Confirmar").performClick()
        val expected = dinner.map { ConfirmLine(it.id, if (it.unit == "g") Amount(it.quantity!!, "g") else null) }
        assertEquals(expected, done.single())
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
    fun `the day type is changed from its chip`() {
        show()
        compose.onNodeWithText("Fuerza").performClick()
        compose.onNodeWithText("Descanso").performClick()
        assertEquals(DayTypeName.REST, done.single())
    }

    @Test
    fun `an entry can be removed`() {
        show()
        scrollTo("Egg")
        compose.onNodeWithText("Egg").performClick()
        compose.onNodeWithText("Quitar").performScrollTo().performClick()
        assertEquals(Contract.today.entries.first { it.name == "Egg" }.id to null, done.single())
    }
}
