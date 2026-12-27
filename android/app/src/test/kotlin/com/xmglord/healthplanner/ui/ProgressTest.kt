package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.EasyPace
import com.xmglord.healthplanner.api.ExerciseProgress
import com.xmglord.healthplanner.api.ExerciseSession
import com.xmglord.healthplanner.api.GroupSets
import com.xmglord.healthplanner.api.MetricMean
import com.xmglord.healthplanner.api.Progress
import com.xmglord.healthplanner.api.RunProgress
import com.xmglord.healthplanner.api.StrengthProgress
import com.xmglord.healthplanner.api.TrendDay
import com.xmglord.healthplanner.api.WeekIndex
import com.xmglord.healthplanner.api.WeekMetres
import com.xmglord.healthplanner.data.Planner
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/** The progress tab over eight invented weeks. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class ProgressTest {
    @get:Rule
    val compose = createComposeRule()

    private val today = Contract.snapshot.currentDay
    private val since = today.minusDays(51)

    private fun exercise(name: String, change: Double?, by: Double, vararg first: Double, load: Map<String, List<String>> = emptyMap()) =
        ExerciseProgress(
            name,
            "reps",
            change,
            List(if (change == null) 2 else 8) { n ->
                val index = (100 + by * n).takeIf { change != null }
                ExerciseSession(since.plusDays(6L * n), first.map { it + (n * by / 3).toInt() }, load, 0.0, first.map { 2.0 }, index)
            },
        )

    private val progress = Progress(
        since,
        StrengthProgress(
            listOf(
                exercise("Ring row", 0.14, 2.3, 8.0, 8.0, 7.0, load = mapOf("Vest" to listOf("shell"))),
                exercise("Diamond push-up", 0.01, 0.1, 8.0, 8.0, 7.0),
                exercise("Split squat", -0.05, -0.8, 12.0, 12.0, load = mapOf("Dumbbells" to listOf("6 kg"))),
                exercise("Push-up", null, 0.0, 12.0, 12.0),
            ),
            0.033,
            List(8) { WeekIndex(since.plusDays(7L * it + 6), 100 + it * 0.47) },
            listOf(GroupSets("Full body", 12.0), GroupSets("Core", 6.0)),
            2.75,
        ),
        RunProgress(
            128,
            List(7) { EasyPace(since.plusDays(7L * it), 470.0 - 5 * it, 128, 470.0 - 5 * it) },
            -0.053,
            List(8) { WeekMetres(since.plusDays(7L * it - 2), 8000.0 + 800 * it) },
            6600.0,
            0.94,
            listOf(3, 4, 4),
            2.5,
        ),
    )

    private fun show() {
        val weights = List(52) { i ->
            val kg = 80 - 0.05 * i
            val means = mapOf("weight_kg" to MetricMean(kg, minOf(i + 1, 7)), "fat_pct" to MetricMean(24.0, minOf(i + 1, 7)))
            TrendDay(since.plusDays(i.toLong()), mapOf("weight_kg" to kg), means)
        }
        val snapshot = Contract.snapshot.let { it.copy(weight = it.weight.copy(days = weights), training = it.training!!.copy(progress = progress)) }
        val state = PlannerState(Planner(snapshot, Contract.now, emptyList(), emptyList()), signedIn = true, today = today)
        compose.setContent { PlannerTheme { PlannerApp(state, object : PlannerActions {}, Tab.PROGRESS) } }
    }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")
    private fun reach(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text, substring = true))

    @Test
    fun `all of it says one thing first`() {
        show()
        compose.onNodeWithText("Bajas de peso y tu fuerza sube").assertExists()
        photograph("progress_all")
        reach("Constancia")
        photograph("progress_all_end")
    }

    @Test
    @Config(qualifiers = "en-rUS-w411dp-h891dp-xxhdpi")
    fun `its parts can be read with large text`() {
        RuntimeEnvironment.setFontScale(1.3f)
        show()
        photograph("progress_large_text")
        for (part in listOf("Summary", "Body", "Strength", "Running")) {
            val drawn = mutableListOf<TextLayoutResult>()
            compose.onAllNodes(hasText(part) and hasClickAction())[0].performSemanticsAction(SemanticsActions.GetTextLayoutResult) { assertTrue(it(drawn)) }
            val wide = drawn.single().multiParagraph.intrinsics.maxIntrinsicWidth
            val room = drawn.single().layoutInput.constraints.maxWidth
            assertTrue("$part takes $wide of $room", wide <= room)
        }
    }

    @Test
    fun `an exercise opens from the list`() {
        show()
        compose.onNode(hasText("Fuerza") and hasClickAction()).performClick()
        compose.onNodeWithText("Suben: 1 · Igual: 1 · Bajan: 1").assertExists()
        compose.onNodeWithText("Faltan sesiones").assertExists()
        photograph("progress_strength")
        compose.onNodeWithText("Ring row").performClick()
        compose.onNodeWithText("Últimas sesiones").assertExists()
        photograph("progress_exercise")
        compose.onNodeWithText("‹ Fuerza").performClick()
        compose.onNodeWithText("Series por semana").assertExists()
    }

    @Test
    fun `running faster is up`() {
        show()
        compose.onNode(hasText("Carrera") and hasClickAction()).performClick()
        compose.onNodeWithText("Más rápido con el mismo pulso").assertExists()
        compose.onNodeWithText("7:23").assertExists()
        compose.onNodeWithContentDescription("7:50 por km", substring = true).assertExists()
        photograph("progress_running")
    }
}
