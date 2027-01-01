package com.xmglord.healthplanner.ui

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.Adapt
import com.xmglord.healthplanner.api.Adapted
import com.xmglord.healthplanner.api.ConfirmRun
import com.xmglord.healthplanner.api.DaySessions
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.ExerciseDone
import com.xmglord.healthplanner.api.Figures
import com.xmglord.healthplanner.api.NextTime
import com.xmglord.healthplanner.api.PastDay
import com.xmglord.healthplanner.api.PastRun
import com.xmglord.healthplanner.api.PastSession
import com.xmglord.healthplanner.api.PastWeek
import com.xmglord.healthplanner.api.PlannedRun
import com.xmglord.healthplanner.api.Proposal
import com.xmglord.healthplanner.api.ReadPast
import com.xmglord.healthplanner.api.ReadRun
import com.xmglord.healthplanner.api.Reason
import com.xmglord.healthplanner.api.RunKind
import com.xmglord.healthplanner.api.RunRead
import com.xmglord.healthplanner.api.RunReading
import com.xmglord.healthplanner.api.RunSaved
import com.xmglord.healthplanner.api.SaveRun
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.SaveUsual
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.SessionDone
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.SetDone
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.Sport
import com.xmglord.healthplanner.api.Suggestion
import com.xmglord.healthplanner.api.Swap
import com.xmglord.healthplanner.api.TrainingCall
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.Why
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
    private val calls = listOf<TrainingCall<*>>(SaveRun(today, RunKind.EASY, "Trote suave"), ReadRun(today), ConfirmRun(today, 9000, RunKind.EASY), ReadPast(today), Adapt(today, "Full body", "Me molesta el codo", listOf("elbow_left"), emptyList(), emptyList(), "es"), SaveUsual(USUAL))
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
        override fun read(day: LocalDate) {
            done.add("sets" to day)
        }
        override fun adapt(day: LocalDate, type: String, light: Boolean, note: String, language: String) {
            done.add(listOf(day, type, light, note, language))
        }
        override fun takeSwap(swap: Swap) {
            done.add("take" to swap)
        }
        override fun leaveSwap(swap: Swap) {
            done.add("leave" to swap)
        }
        override fun saveUsual(days: List<List<String>>, then: () -> Unit) {
            done.add(days)
            then()
        }
        override fun look(monday: LocalDate) {
            done.add("look" to monday)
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
    private fun settle() {
        compose.waitForIdle()
        ShadowSystemClock.advanceBy(Duration.ofSeconds(1)) // past the taps that are swallowed after a change
    }
    private fun day(text: String) {
        compose.onNode(hasContentDescription(text, substring = true) and hasClickAction()).performClick()
        settle()
    }
    private fun tap(text: String, last: Boolean = false) {
        reach(text)
        compose.onAllNodes(hasText(text) and hasClickAction()).let { if (last) it.onLast() else it.onFirst() }.performScrollTo().performClick()
        settle()
    }

    @Test
    fun `the calls are the ones the server is tested with`() {
        val requests = JsonArray(calls.map { JsonObject(mapOf("path" to JsonPrimitive(it.path), "body" to Json.parseToJsonElement(it.body()))) })
        val text = PRETTY.encodeToString(JsonArray.serializer(), requests) + "\n"
        val file = Contract.folder.resolve("run_requests.json")
        if (Contract.updating) file.writeText(text)
        assertEquals(file.readText(), text)
        assertTrue(SAVED.onWatch)
        assertEquals(1, READ.day.done.size)
        assertEquals(listOf(210), PAST.days.last().walks.map { it.kcal })
        assertEquals(151, PAST.days[1].runs.single().figures?.maxHr)
    }

    @Test
    fun `today is open under the week`() {
        show()
        compose.onNode(hasContentDescription("Full body + Trote suave", substring = true)).assertExists()
        photograph("training_week")
        reach("Si pasas de")
        tap("Ver detalle")
        reach("La vez pasada")
        photograph("run_easy")
        tap("Mandar al reloj", last = true)
        assertEquals(Triple(today, RunKind.EASY, "Trote suave"), done.last())
    }

    @Test
    fun `a day further ahead opens its own session, only to look at`() {
        val next = today.plusDays(5)
        show(TrainingState(proposal = PROPOSAL.copy(day = next)))
        compose.onNodeWithContentDescription("Semana siguiente").performClick()
        settle()
        compose.onNodeWithText("Lunes 18 mar").assertExists()
        reach("Así iría hoy")
        compose.onNodeWithText("Mandar al reloj").assertDoesNotExist()
        compose.onNodeWithText("Ring row").assertExists()
    }

    @Test
    fun `each day asks for its own session`() {
        show()
        day("Sábado 16 mar")
        assertEquals(Triple(today.plusDays(3), "Core", true), done.last())
    }

    @Test
    fun `a session moves by touching its new day, and the diet hears of it`() {
        show()
        day("Jueves 14 mar")
        photograph("run_intervals")
        compose.onNodeWithText("se acaban los intervalos de hoy", substring = true).assertExists()
        reach("Agregar una sesión") // down there, the days are out of sight
        tap("Mover")
        compose.onNodeWithText("¿A qué día lo muevo?").assertIsDisplayed()
        photograph("training_move")
        val to = today.plusDays(2)
        day("Viernes 15 mar")
        assertEquals(mapOf(today.plusDays(1) to emptyList(), to to listOf("intervals")), done.filterIsInstance<Map<*, *>>().single())
        val types = snapshot.value.days.associate { it.day to it.dayType.planned }
        assertEquals(DayTypeName.REST, types[today.plusDays(1)])
        assertEquals(DayTypeName.CARDIO, types[to])
        reach("Ajustar las comidas")
        compose.onNodeWithText("Ajustar las comidas").performClick()
        assertEquals(setOf(today.plusDays(1), to), done.last())
    }

    @Test
    fun `a session is taken out, and with it what was waiting`() {
        val run = home.runs!!.next.first { it.kind == RunKind.EASY }
        val waiting = home.runs.let { r -> r.copy(days = r.days.map { if (it.day == today) it.copy(planned = PlannedRun(1, run, onWatch = true)) else it }) }
        snapshot.value = snapshot.value.copy(training = home.copy(runs = waiting))
        show()
        reach("En tu reloj")
        tap("Quitar", last = true)
        assertEquals(mapOf(today to listOf("strength:Full body")), done.filterIsInstance<Map<*, *>>().last())
        assertEquals(null, snapshot.value.training!!.runs!!.days.first { it.day == today }.planned)
        tap("Quitar")
        compose.onNodeWithText("Nada que hacer este día.").assertExists()
        tap("Agregar una sesión")
        tap("Trote largo")
        assertEquals(mapOf(today to listOf("long")), done.filterIsInstance<Map<*, *>>().last())
    }

    /** Yesterday with a run that was sent and never made. */
    private fun missed(onWatch: Boolean = true) {
        val run = home.runs!!.next.first { it.kind == RunKind.LONG }
        val runs = home.runs.let { r -> r.copy(days = r.days.map { if (it.day == yesterday) it.copy(planned = PlannedRun(1, run, onWatch), done = emptyList()) else it }) }
        snapshot.value = snapshot.value.copy(training = home.copy(runs = runs))
    }
    private val yesterday = today.minusDays(1)
    private val week = PastWeek(today.minusDays(2), emptyList(), null, complete = true)

    @Test
    fun `what was not done yesterday can wait today`() {
        missed()
        show(TrainingState(past = mapOf(week.monday to week)))
        day("Martes 12 mar")
        reach("Pasarla a hoy")
        photograph("training_missed")
        tap("Pasarla a hoy")
        val had = home.week.first { it.day == today }.sessions.map { it.code }
        assertEquals(mapOf(yesterday to emptyList(), today to had + "long"), done.filterIsInstance<Map<*, *>>().single())
        compose.onNodeWithText("Volver a hoy").assertDoesNotExist() // it is today that is open
        assertEquals(DayTypeName.REST, snapshot.value.days.first { it.day == yesterday }.dayType.effective)
        reach("Trote largo")
    }

    @Test
    fun `what was not done yesterday leaves it`() {
        missed(onWatch = false)
        show(TrainingState(past = mapOf(week.monday to week)))
        day("Martes 12 mar")
        compose.onNodeWithText("Mandar al reloj").assertDoesNotExist()
        tap("No la hice")
        assertEquals(mapOf(yesterday to emptyList<String>()), done.filterIsInstance<Map<*, *>>().single())
        assertEquals(null, snapshot.value.training!!.runs!!.days.first { it.day == yesterday }.planned)
        compose.onNodeWithText("No la hice").assertDoesNotExist()
    }

    @Test
    fun `a type said by hand follows the sessions again`() {
        val said = snapshot.value.days.map { if (it.day == today) it.copy(dayType = it.dayType.copy(actual = DayTypeName.REST)) else it }
        val write = SaveTrainingWeek("k", Contract.now, listOf(DaySessions(today, listOf("easy"))))
        val after = snapshot.value.copy(days = said).withPending(listOf(write))
        assertEquals(DayTypeName.CARDIO, after.days.first { it.day == today }.dayType.effective)
    }

    @Test
    fun `the diet is told of a week it does not know`() {
        show()
        reach("Usar esta semana también en la dieta")
        compose.onNodeWithText("Usar esta semana también en la dieta").performClick()
        val saved = done.filterIsInstance<Map<*, *>>().single()
        assertEquals((0L..4L).map { today.plusDays(it) }.toSet(), saved.keys)
        val used = snapshot.value.days.filter { it.day in saved.keys }.associate { it.day to it.dayType.planned }
        assertEquals(DayTypeName.STRENGTH_CARDIO, used[today])
        compose.onNodeWithText("Usar esta semana también en la dieta").assertDoesNotExist()
    }

    @Test
    fun `what hurts is said in the session, and a model proposes`() {
        show(TrainingState(proposal = PROPOSAL.copy(day = today)))
        tap("Me duele algo")
        compose.onNodeWithText("Proponer cambios").assertIsNotEnabled()
        compose.onNode(hasSetTextAction()).performScrollTo().performTextInput("Me molesta el codo al jalar ")
        tap("Proponer cambios")
        assertEquals(listOf(today, "Full body", false, "Me molesta el codo al jalar", "es"), done.last())
        shown.value = shown.value.copy(adapted = AdaptedSession(today, "Full body", ADAPTED))
        reach("Quitar Diamond push-up → Push-up")
        photograph("training_adapt")
        tap("Cambiarlo")
        assertEquals("take" to ADAPTED.swaps[0], done.last())
        tap("Dejarlo igual", last = true)
        assertEquals("leave" to ADAPTED.swaps[1], done.last())
        shown.value = shown.value.copy(adapted = AdaptedSession(today, "Full body", Adapted(emptyList(), seeSomeone = true)))
        reach("Con esto mejor no entrenes")
    }

    @Test
    fun `what to do today comes with its reasons`() {
        show()
        tap("¿Qué hago hoy?")
        tap("Enfermo")
        reach("Primero recupérate")
        photograph("training_ill")
        tap("Cambiar mañana por Trote suave")
        assertEquals(mapOf(today to emptyList(), today.plusDays(1) to listOf("easy")), done.filterIsInstance<Map<*, *>>().last())
        // The day is free now, so a rule says what fits it.
        val b = WeekSession("strength:Core", SessionKind.STRENGTH, "Core")
        val easy = WeekSession("easy", SessionKind.RUN)
        val reasons = listOf(
            Reason(Why.SINCE, b, 6, today.minusDays(6)),
            Reason(Why.TOMORROW, WeekSession("intervals", SessionKind.RUN)),
            Reason(Why.DISTANCE),
        )
        snapshot.value = snapshot.value.let { s -> s.copy(training = s.training!!.let { it.copy(advice = it.advice!!.copy(well = Suggestion(listOf(b), reasons, listOf(easy)))) }) }
        tap("¿Qué hago hoy?")
        tap("Bien")
        reach("Core: hace 6 días de la última, el jueves 7 mar.")
        photograph("training_today")
        tap("Mejor: Trote suave")
        assertEquals(mapOf(today to listOf("easy")), done.filterIsInstance<Map<*, *>>().last())
    }

    @Test
    fun `the usual week is edited whole`() {
        show()
        compose.onNodeWithContentDescription("Semana siguiente").performClick()
        settle()
        tap("Editar mi semana habitual")
        compose.onNodeWithText("Guardar").assertIsNotEnabled()
        photograph("training_usual")
        compose.onAllNodesWithText("Agregar").onFirst().performClick()
        tap("Core")
        compose.onNodeWithText("Guardar").performClick()
        val usual = home.usual.map { d -> d.map { it.code } }
        assertEquals(listOf(usual[0] + "strength:Core") + usual.drop(1), done.last())
        settle()
        reach("Editar mi semana habitual")
    }

    @Test
    fun `what hurts or is missing marks its exercises`() {
        show(TrainingState(proposal = PROPOSAL.copy(day = today)))
        tap("Me duele algo")
        tap("Rodilla")
        assertEquals(setOf("knee"), shown.value.care.sore)
        val full = home.outlines.single { it.name == "Full body" }
        assertEquals(listOf("Split squat"), shown.value.care.touches(full, today).map { it.name })
        reach("Con cuidado")
        photograph("training_care")
        val rain = Care(missing = setOf("Rings"), missingOn = today.plusDays(1))
        assertTrue(rain.touches(full, today).isEmpty())
        assertEquals(listOf("Ring row"), rain.touches(full, today.plusDays(1)).map { it.name })
    }

    @Test
    fun `a run is read back with its heart rate`() {
        show(TrainingState(freshRun = READ.day))
        reach("Bajo el límite: 35 min de 35 min")
        photograph("run_done")
    }

    @Test
    fun `a run without its workout is asked about`() {
        show(TrainingState(runAsks = listOf(RunReading(77, "2030-03-13 19:00:00", 5200.0, 2300.0))))
        compose.onNodeWithText("¿Qué carrera fue esta?").assertExists()
        compose.onNodeWithText("Ninguna de estas").performClick()
        assertEquals(77L to null, done.last())
    }

    @Test
    fun `what a reading brought comes into view`() {
        show()
        reach("Agregar")
        compose.onNodeWithText("¿Qué carrera fue esta?").assertDoesNotExist()
        shown.value = TrainingState(freshRun = READ.day.copy(done = emptyList()), runAsks = listOf(RunReading(77, "2030-03-13 19:00:00", 5200.0, 2300.0)))
        settle()
        compose.onNodeWithText("¿Qué carrera fue esta?").assertIsDisplayed()
        shown.value = TrainingState(freshRun = READ.day)
        settle()
        compose.onNodeWithText("Bajo el límite: 35 min de 35 min").assertIsDisplayed()
    }

    private val lastWeek = today.minusDays(9)
    private val walk = Figures(1, "2030-03-04 09:00:00", Sport.WALK, "Walk", 1500.0, 2450.0, 170, 118, 151)

    private fun weeks(): Map<LocalDate, PastWeek> {
        val e = ExerciseDone("Ring row", "ring_row", SetType.WORKING, "reps", listOf(8.0, 8.0, 7.0).mapIndexed { n, v -> SetDone(n + 1, value = v, target = 8.0, rir = 2.0) }, NEXT)
        val session = SessionDone(40, lastWeek, "Full body", listOf(e), emptyList())
        val whole = Figures(2, "2030-03-04 18:00:00", Sport.STRENGTH, "Strength", 3180.0, 0.0, 298, 105, 144)
        val run = READ.day.done.single().copy(id = 41, day = lastWeek.plusDays(1))
        val ran = Figures(3, "2030-03-05 18:00:00", Sport.RUN, "Run", 2580.0, 6100.0, 306, 131, 139)
        val days = List(7) { PastDay(lastWeek.plusDays(it.toLong())) }.toMutableList()
        days[0] = days[0].copy(sessions = listOf(PastSession(session, whole)), walks = listOf(walk, walk))
        days[1] = days[1].copy(runs = listOf(PastRun(run, ran)))
        days[3] = days[3].copy(others = listOf(whole.copy(activityId = 9, name = "Strength")))
        return mapOf(lastWeek to PastWeek(lastWeek, days, lastWeek, complete = true))
    }

    @Test
    fun `a week that passed says what the watch recorded`() {
        show(TrainingState(past = weeks()))
        assertTrue(done.contains("look" to today.minusDays(2)))
        compose.onNodeWithContentDescription("Semana anterior").performClick()
        settle()
        compose.onNodeWithText("4 mar a 10 mar").assertExists()
        compose.onNodeWithText("298").assertExists()
        compose.onNodeWithText("2 caminatas · 4.9 km · 50 min").assertExists()
        compose.onNodeWithText("Ring row").performClick()
        compose.onNodeWithText("7 repeticiones · Plan: 8 · RIR 2").assertExists()
        photograph("training_past")
        compose.onNodeWithContentDescription("Semana anterior").assertIsNotEnabled()
        day("Martes 5 mar: Trote suave")
        compose.onNodeWithText("7:00").assertExists()
        photograph("training_past_run")
        day("Miércoles 6 mar: No entrenaste")
        compose.onNodeWithText("Tu reloj no grabó fuerza ni carrera este día.").assertExists()
        photograph("training_past_none")
        day("Jueves 7 mar: Strength")
        tap("Leer sus series")
        assertEquals("sets" to lastWeek.plusDays(3), done.last())
        tap("Volver a hoy")
        compose.onNodeWithText("Esta semana").assertExists()
    }

    @Test
    fun `a day that passed does not say what the week had for it`() {
        show(TrainingState(past = mapOf(today.minusDays(2) to PastWeek(today.minusDays(2), emptyList(), null, complete = true))))
        day("Lunes 11 mar: No entrenaste") // the week usually has a session that day
        compose.onNodeWithText("Full body").assertDoesNotExist()
        compose.onNodeWithText("Tu reloj no grabó fuerza ni carrera este día.").assertExists()
    }

    @Test
    fun `without Garmin it says so and can be tried again`() {
        show(TrainingState(pastFailed = true))
        day("Lunes 11 mar")
        compose.onNodeWithText("No se pudo leer esta semana.").assertExists()
        tap("Reintentar")
        assertEquals("look" to today.minusDays(2), done.last())
    }

    @Test
    fun `a day of the week that passed says what was done`() {
        show()
        day("Martes 12 mar")
        reach("Hecho ✓")
        compose.onNodeWithText("Mover").assertDoesNotExist()
        compose.onNodeWithText("Agregar una sesión").assertDoesNotExist()
    }

    private companion object {
        val USUAL = listOf(listOf("strength:Full body"), listOf("easy"), listOf("strength:Full body", "easy"), listOf("intervals"), emptyList(), listOf("long"), emptyList())
        val ADAPTED by lazy { ServerJson.decodeFromJsonElement(Adapted.serializer(), answers.getValue("adapt")) }
        val NEXT = NextTime(outcome = "progress_reps", flags = emptyList(), exercise = "Ring row", targets = listOf(9.0), load = emptyMap(), loadKg = 0.0)
        val PROPOSAL by lazy {
            val answers = Json.parseToJsonElement(Contract.folder.resolve("training_responses.json").readText()).jsonObject
            ServerJson.decodeFromJsonElement(Proposal.serializer(), answers.getValue("propose"))
        }
        val PRETTY = Json { prettyPrint = true }
        private val answers by lazy { Json.parseToJsonElement(Contract.folder.resolve("run_responses.json").readText()).jsonObject }
        val SAVED by lazy { ServerJson.decodeFromJsonElement(RunSaved.serializer(), answers.getValue("save_run")) }
        val PAST by lazy { ServerJson.decodeFromJsonElement(PastWeek.serializer(), answers.getValue("past")) }
        val READ by lazy { ServerJson.decodeFromJsonElement(RunRead.serializer(), answers.getValue("read_run")) }
    }
}
