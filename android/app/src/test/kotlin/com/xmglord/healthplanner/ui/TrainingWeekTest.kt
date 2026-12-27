package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.ConfirmRun
import com.xmglord.healthplanner.api.DaySessions
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Proposal
import com.xmglord.healthplanner.api.ReadRun
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunRead
import com.xmglord.healthplanner.api.RunReading
import com.xmglord.healthplanner.api.RunSaved
import com.xmglord.healthplanner.api.SaveRun
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.TrainingCall
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.withPending
import java.time.Duration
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
import org.robolectric.shadows.ShadowSystemClock

/** The training week and its runs, over the server's own answers. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class TrainingWeekTest {
    @get:Rule
    val compose = createComposeRule()

    private val today = Contract.snapshot.currentDay
    private val home = Contract.snapshot.training!!
    private val calls = listOf<TrainingCall<*>>(SaveRun(today, RunKind.EASY, "Trote suave"), ReadRun(today), ConfirmRun(today, 9000, RunKind.EASY))
    private val done = mutableListOf<Any?>()
    private val shown = mutableStateOf(TrainingState())
    private val snapshot = mutableStateOf(Contract.snapshot)
    private val desk = object : TrainingActions {
        override fun propose(day: LocalDate, type: String?, light: Boolean) {
            done.add(Triple(day, type, light))
        }
        override fun careFor(care: Care) {
            shown.value = shown.value.copy(care = care)
        }
        override fun plan(days: Map<LocalDate, List<WeekSession>>) {
            done.add(days.mapValues { (_, s) -> s.map { it.code } })
            val write = SaveTrainingWeek("k", Contract.now, days.map { (d, s) -> DaySessions(d, s.map { it.code }) })
            snapshot.value = snapshot.value.withPending(listOf(write))
        }
        override fun sendRun(day: LocalDate, kind: RunKind, name: String) {
            done.add(Triple(day, kind, name))
        }
        override fun readRun(day: LocalDate) {
            done.add("read" to day)
        }
        override fun sayRun(day: LocalDate, activityId: Long, kind: RunKind?) {
            done.add(activityId to kind)
        }
    }
    private val planning = object : WeekActions {
        override fun begin(snapshot: Snapshot, today: LocalDate, only: Set<LocalDate>) {
            done.add(only)
        }
    }

    private fun show(state: TrainingState = TrainingState()) {
        shown.value = state
        val actions = object : PlannerActions {
            override val training = desk
            override val week = planning
        }
        compose.setContent {
            val planner = Planner(snapshot.value, Contract.now, emptyList(), emptyList())
            PlannerTheme { PlannerApp(PlannerState(planner, signedIn = true, today = today, training = shown.value), actions, Tab.TRAINING) }
        }
    }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")
    private fun reach(text: String) = compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text, substring = true))
    /** Over the week, which names the same sessions. */
    private fun inSheet(text: String) = compose.onAllNodes(hasText(text) and hasClickAction()).onLast().performClick().also {
        compose.waitForIdle()
        ShadowSystemClock.advanceBy(Duration.ofSeconds(1)) // past the taps a closing sheet swallows
    }
    private fun row(text: String) = compose.onAllNodes(hasText(text, substring = true) and hasClickAction()).onFirst()

    @Test
    fun `the calls are the ones the server is tested with`() {
        val requests = JsonArray(calls.map { JsonObject(mapOf("path" to JsonPrimitive(it.path), "body" to Json.parseToJsonElement(it.body()))) })
        val text = PRETTY.encodeToString(JsonArray.serializer(), requests) + "\n"
        val file = Contract.folder.resolve("run_requests.json")
        if (Contract.updating) file.writeText(text)
        assertEquals(file.readText(), text)
        assertTrue(SAVED.onWatch)
        assertEquals(1, READ.day.done.size)
    }

    @Test
    fun `the week, and a session opened from it`() {
        show()
        compose.onNodeWithText("Full body + Trote suave").assertExists()
        photograph("training_week")
        compose.onNodeWithText("Full body + Trote suave").performClick()
        inSheet("Trote suave")
        compose.onNodeWithText("Cuándo bajar o parar").assertExists()
        photograph("run_easy")
        reach("Mandar al reloj")
        photograph("run_send")
        compose.onNodeWithText("Mandar al reloj").performClick()
        assertEquals(Triple(today, RunKind.EASY, "Trote suave"), done.last())
    }

    @Test
    fun `a day further ahead opens its own session, only to look at`() {
        val proposal = ServerJson.decodeFromJsonElement(
            Proposal.serializer(),
            Json.parseToJsonElement(Contract.folder.resolve("training_responses.json").readText()).jsonObject.getValue("propose"),
        )
        val next = today.plusDays(5)
        show(TrainingState(proposal = proposal.copy(day = next)))
        compose.onNodeWithText("La que sigue").performClick()
        row("Lun").performClick()
        inSheet("Full body")
        assertEquals(Triple(next, "Full body", false), done.first())
        compose.onNodeWithText("Lunes 18 mar").assertExists()
        reach("Así iría hoy")
        compose.onNodeWithText("Mandar al reloj").assertDoesNotExist()
    }

    @Test
    fun `a day changes place and the diet hears of it`() {
        show()
        row("Intervalos").performClick()
        compose.onNodeWithText("Cambiar de día").performClick()
        val to = today.plusDays(2)
        compose.onNode(hasText("Viernes 15 mar") and hasClickAction()).performScrollTo().performClick()
        assertEquals(mapOf(today.plusDays(1) to emptyList(), to to listOf("intervals")), done.single())
        val types = snapshot.value.days.associate { it.day to it.dayType.planned }
        assertEquals(DayTypeName.REST, types[today.plusDays(1)])
        assertEquals(DayTypeName.CARDIO, types[to])
        compose.onNodeWithText("Ajustar las comidas").performClick()
        assertEquals(setOf(today.plusDays(1), to), done.last())
    }

    @Test
    fun `the diet is told of a week it does not know`() {
        show()
        reach("Usar esta semana también en la dieta")
        compose.onNodeWithText("Usar esta semana también en la dieta").performClick()
        val saved = done.single() as Map<*, *>
        assertEquals((0L..4L).map { today.plusDays(it) }.toSet(), saved.keys)
        val used = snapshot.value.days.filter { it.day in saved.keys }.associate { it.day to it.dayType.planned }
        assertEquals(DayTypeName.STRENGTH_CARDIO, used[today])
        compose.onNodeWithText("Usar esta semana también en la dieta").assertDoesNotExist()
    }

    @Test
    fun `what hurts or is missing marks its exercises`() {
        show()
        reach("Me duele algo")
        compose.onNodeWithText("Me duele algo").performClick()
        compose.onNodeWithText("Rodilla").performClick()
        assertEquals(setOf("knee"), shown.value.care.sore)
        val full = home.outlines.single { it.name == "Full body" }
        assertEquals(listOf("Split squat"), shown.value.care.touches(full, today).map { it.name })
        val rain = Care(missing = setOf("Rings"), missingOn = today.plusDays(1))
        assertTrue(rain.touches(full, today).isEmpty())
        assertEquals(listOf("Ring row"), rain.touches(full, today.plusDays(1)).map { it.name })
    }

    @Test
    fun `intervals say when they are over`() {
        show()
        row("Intervalos").performClick()
        inSheet("Intervalos")
        compose.onAllNodes(hasText("5 × 4 min")).onFirst().assertExists()
        compose.onNodeWithText("se acaban los intervalos de hoy", substring = true).assertExists()
        photograph("run_intervals")
    }

    @Test
    fun `a run is read back with its heart rate`() {
        show(TrainingState(freshRun = READ.day))
        compose.onNodeWithText("Full body + Trote suave").performClick()
        inSheet("Trote suave")
        compose.onNodeWithText("Bajo el límite: 35 min de 35 min").assertExists()
        photograph("run_done")
    }

    @Test
    fun `a run without its workout is asked about`() {
        show(TrainingState(runAsks = listOf(RunReading(77, "2030-03-13 19:00:00", 5200.0, 2300.0))))
        compose.onNodeWithText("Full body + Trote suave").performClick()
        inSheet("Trote suave")
        compose.onNodeWithText("¿Qué carrera fue esta?").assertExists()
        compose.onNodeWithText("Ninguna de estas").performClick()
        assertEquals(77L to null, done.last())
    }

    private companion object {
        val PRETTY = Json { prettyPrint = true }
        private val answers by lazy { Json.parseToJsonElement(Contract.folder.resolve("run_responses.json").readText()).jsonObject }
        val SAVED by lazy { ServerJson.decodeFromJsonElement(RunSaved.serializer(), answers.getValue("save_run")) }
        val READ by lazy { ServerJson.decodeFromJsonElement(RunRead.serializer(), answers.getValue("read_run")) }
    }
}
