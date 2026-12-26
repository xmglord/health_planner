package com.xmglord.healthplanner.ui

import android.app.Application
import android.os.SystemClock
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.test.core.app.ApplicationProvider
import com.github.takahirom.roborazzi.captureRoboImage
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.AnnotateResult
import com.xmglord.healthplanner.api.Change
import com.xmglord.healthplanner.api.ConfirmSession
import com.xmglord.healthplanner.api.ExerciseOption
import com.xmglord.healthplanner.api.LoadOption
import com.xmglord.healthplanner.api.Proposal
import com.xmglord.healthplanner.api.Propose
import com.xmglord.healthplanner.api.ReadResult
import com.xmglord.healthplanner.api.ReadSession
import com.xmglord.healthplanner.api.SaveResult
import com.xmglord.healthplanner.api.SaveSession
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.SetAnswer
import com.xmglord.healthplanner.api.SetNote
import com.xmglord.healthplanner.api.Side
import com.xmglord.healthplanner.api.TrainingCall
import com.xmglord.healthplanner.api.WatchReading
import com.xmglord.healthplanner.api.WatchSet
import com.xmglord.healthplanner.data.Notes
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.TrainingNotes
import java.time.LocalDate
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** The training tab over what the server answered in its own tests (android/contract). */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, qualifiers = "es-rMX-w411dp-h891dp-xxhdpi")
class TrainingTest {
    @get:Rule
    val compose = createComposeRule()

    private val day = Contract.snapshot.currentDay
    private val rir = listOf(2, 1, 0).mapIndexed { n, r -> SetNote("Row", n + 1, r.toDouble()) } +
        listOf(SetNote("Split squat", 1, 2.0), SetNote("Split squat", 2, 2.0))
    private val calls = listOf<TrainingCall<*>>(
        Propose(day),
        SaveSession("training-01", day, 1),
        ReadSession(day, rir),
        ConfirmSession("training-02", day, 9000, listOf(SetAnswer(14, discard = true)), rir),
    )

    private val done = mutableListOf<Any?>()
    private val desk = object : TrainingActions {
        override fun propose(day: LocalDate, type: String?) {
            done.add(day to type)
        }
        override fun change(change: Change) {
            done.add(change)
        }
        override fun send(day: LocalDate, proposal: Proposal?) {
            done.add("send" to proposal?.proposalId)
        }
        override fun begin(sessionId: Int) {
            done.add("begin" to sessionId)
        }
        override fun goTo(stop: Int, finished: Boolean) {
            done.add(stop to finished)
        }
        override fun note(stop: Stop, rir: Double) {
            done.add(Triple(stop.line.track, stop.number, rir))
        }
        override fun read(day: LocalDate) {
            done.add("read")
        }
        override fun confirm(day: LocalDate, reading: WatchReading, answers: List<SetAnswer>) {
            done.add(answers)
        }
    }

    private fun show(training: TrainingState) = compose.setContent {
        val actions = object : PlannerActions {
            override val training = desk
        }
        val state = PlannerState(
            Planner(Contract.snapshot, Contract.now, emptyList(), emptyList()),
            signedIn = true,
            today = day,
            training = training,
        )
        PlannerTheme { PlannerApp(state, actions, Tab.TRAINING) }
    }

    private fun photograph(name: String) = compose.onRoot().captureRoboImage("build/screens/$name.png")

    private fun tap(text: String) {
        reach(text)
        compose.onNodeWithText(text).performClick()
    }

    private fun reach(text: String) {
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText(text))
    }

    // The contract --------------------------------------------------------------------------------

    @Test
    fun `the calls are the ones the server is tested with`() {
        val requests = JsonArray(
            calls.map { JsonObject(mapOf("path" to JsonPrimitive(it.path), "body" to Json.parseToJsonElement(it.body()))) },
        )
        val text = PRETTY.encodeToString(JsonArray.serializer(), requests) + "\n"
        val file = Contract.folder.resolve("training_requests.json")
        if (Contract.updating) file.writeText(text)
        assertEquals(file.readText(), text)
    }

    // The session as stops ------------------------------------------------------------------------

    @Test
    fun `a drop set is one stop for each round`() {
        val stops = PROPOSAL.exercises.stops()
        assertEquals(3 + 2 + 2 + 2, stops.size)
        assertEquals(listOf("Diamond push-up", "Push-up"), stops[5].lines.map { it.exercise })
        assertEquals(listOf(1, 2), stops.subList(5, 7).map { it.number })
    }

    @Test
    fun `an answer opens what it needs, and nothing else`() {
        fun option(kg: Double) = LoadOption(mapOf("Dumbbells" to listOf("$kg")), kg)
        val exercises = listOf(
            ExerciseOption("Squat", true, listOf(option(8.0), option(12.0))),
            ExerciseOption("Row", false, listOf(option(9.1), option(9.2))),
        )
        val set = WatchSet(4, reps = 10.0, watchKg = 9.0, questions = listOf("which_exercise"), loadOptions = emptyList())
        assertEquals(listOf("which_exercise"), set.open(null, exercises))
        assertEquals(emptyList<String>(), set.open(SetAnswer(4, discard = true), exercises))
        assertEquals(listOf("which_side", "which_load"), set.open(SetAnswer(4, exercise = "Squat"), exercises))
        assertEquals(listOf("which_load"), set.open(SetAnswer(4, exercise = "Squat", side = Side.LEFT), exercises))
        assertEquals(2, exercises[1].shownAs(9.0).size)
        val plain = set.copy(watchKg = 0.0)
        assertEquals(emptyList<String>(), plain.open(SetAnswer(4, exercise = "Row"), exercises))
    }

    @Test
    fun `the notes outlive the app`() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Application>()
        val notes = Notes(7).with(SetNote("Row", 1, 2.0)).with(SetNote("Row", 1, 3.0)).copy(at = 1)
        TrainingNotes(context).set(notes)
        val again = TrainingNotes(context)
        assertEquals(notes, again.notes.value)
        assertEquals(3.0, again.notes.value!!.of("Row", 1)!!, 0.0)
        again.set(null)
        assertNull(TrainingNotes(context).notes.value)
    }

    // The screens ---------------------------------------------------------------------------------

    @Test
    fun `the suggested session is asked for by itself`() {
        show(TrainingState())
        compose.waitForIdle()
        assertEquals(listOf<Any?>(day to "Full body"), done)
    }

    @Test
    fun `the proposal is read, changed and sent`() {
        show(TrainingState(proposal = PROPOSAL))
        photograph("training_proposal")
        compose.onNodeWithText("Diamond push-up → Push-up").assertExists()
        compose.onNodeWithContentDescription("Opciones de Ring row").performClick()
        compose.onNodeWithText("Saltarlo hoy").performClick()
        assertEquals("drop", (done.single() as Change).action)
        assertEquals("Row", (done.single() as Change).exercise)
        compose.waitForIdle()
        SystemClock.sleep(400) // a second tap right after a sheet closes is not meant for what is under it
        tap("Mandar al reloj")
        assertEquals("send" to 1, done.last())
    }

    @Test
    fun `less for today`() {
        show(TrainingState(proposal = PROPOSAL))
        compose.onNodeWithContentDescription("Opciones de Ring row").performClick()
        compose.onNodeWithText("Ajustar solo hoy").performClick()
        compose.onNodeWithText("−").performClick()
        compose.onNode(hasText("Sin carga") and hasAnyAncestor(isDialog())).performClick()
        compose.onNodeWithText("Usar solo hoy").performClick()
        val change = done.single() as Change
        assertEquals(listOf(8, 8, 7), change.targets)
        assertEquals(emptyMap<String, List<String>>(), change.load)
    }

    @Test
    fun `a stored session is followed set by set`() {
        val planned = SAVED.trainingDay.waiting!!
        show(TrainingState(fresh = SAVED.trainingDay, notes = Notes(planned.id, at = 1)))
        photograph("training_on_watch")
        tap("Seguir la sesión")
        photograph("training_set")
        compose.onNodeWithText("Serie 2 de 3").assertExists()
        compose.onNodeWithText("4+").performClick()
        assertEquals(listOf<Any?>(Triple("Row", 2, 4.0), 2 to false), done.takeLast(2))
    }

    @Test
    fun `the last set leads to the watch`() {
        val planned = SAVED.trainingDay.waiting!!
        show(TrainingState(fresh = SAVED.trainingDay, notes = Notes(planned.id, at = 8, finished = true), problem = TrainingProblem.NOTHING_YET))
        tap("Seguir la sesión")
        photograph("training_waiting")
        tap("Traer del reloj")
        assertEquals("read", done.last())
    }

    @Test
    fun `a set nobody planned is asked about`() {
        show(TrainingState(fresh = SAVED.trainingDay, reading = READING))
        photograph("training_question")
        reach("Guardar sesión")
        compose.onNodeWithText("Guardar sesión").assertIsNotEnabled()
        tap("No cuenta")
        reach("Guardar sesión")
        compose.onNodeWithText("Guardar sesión").assertIsEnabled().performClick()
        assertEquals(listOf(SetAnswer(14, discard = true)), done.last())
    }

    @Test
    fun `it ends with what comes next`() {
        show(TrainingState(finished = STORED))
        photograph("training_done")
        reach("RIR 2 · 1 · 0")
        reach("Listo")
    }

    private companion object {
        val PRETTY = Json { prettyPrint = true }
        val answers = Json.parseToJsonElement(Contract.folder.resolve("training_responses.json").readText()).jsonObject
        val PROPOSAL = ServerJson.decodeFromJsonElement(Proposal.serializer(), answers.getValue("propose"))
        val SAVED = ServerJson.decodeFromJsonElement(SaveResult.serializer(), answers.getValue("save"))
        val READING = ServerJson.decodeFromJsonElement(ReadResult.serializer(), answers.getValue("read")).readings.single()
        val STORED = ServerJson.decodeFromJsonElement(AnnotateResult.serializer(), answers.getValue("confirm")).session
    }
}
