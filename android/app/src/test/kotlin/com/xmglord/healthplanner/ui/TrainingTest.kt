package com.xmglord.healthplanner.ui

import android.app.Application
import android.os.SystemClock
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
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
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.SetAnswer
import com.xmglord.healthplanner.api.SetNote
import com.xmglord.healthplanner.api.SetType
import com.xmglord.healthplanner.api.Side
import com.xmglord.healthplanner.api.TrainingCall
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
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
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
        override fun propose(day: LocalDate, type: String?, light: Boolean) {
            done.add(day to type)
        }
        override fun change(changes: List<Change>) {
            done.add(changes)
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
        override fun note(stop: Stop, rir: Double?) {
            done.add(Triple(stop.line.track, stop.number, rir))
        }
        override fun read(day: LocalDate) {
            done.add("read")
        }
        override fun answer(answer: SetAnswer) {
            shown.value = shown.value.copy(answers = shown.value.answers + (answer.index to answer))
        }
        override fun confirm(day: LocalDate) {
            done.add(shown.value.answers.values.toList())
        }
    }

    private val shown = mutableStateOf(TrainingState())

    private fun show(training: TrainingState) {
        shown.value = training
        compose.setContent { Tab() }
    }

    @Composable
    private fun Tab() {
        val actions = object : PlannerActions {
            override val training = desk
        }
        val state = PlannerState(
            Planner(ALONE, Contract.now, emptyList(), emptyList()),
            signedIn = true,
            today = day,
            training = shown.value,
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
    fun `a hold is not asked for repetitions in reserve`() {
        val row = PROPOSAL.exercises.first { it.setType == SetType.WORKING }
        assertTrue(Stop(listOf(row), 1).asks)
        assertFalse(Stop(listOf(row.copy(measure = SECONDS)), 1).asks)
    }

    @Test
    fun `a load is a line for each implement, and a full vest is named whole`() {
        val vest = listOf("shell", "small", "large")
        val exercises = listOf(
            ExerciseOption("Squat", true, listOf(LoadOption(mapOf("Vest" to vest, "Dumbbells" to listOf("12")), 20.0), LoadOption(mapOf("Vest" to listOf("shell")), 1.0))),
        )
        val wholes = exercises.wholes()
        assertEquals("one dumbbell is not a whole", mapOf("Vest" to vest), wholes)
        assertEquals(listOf("Vest: all", "Dumbbells: 12"), mapOf("Vest" to vest.reversed(), "Dumbbells" to listOf("12")).lines(wholes, "all"))
        assertEquals(listOf("Vest: shell + small"), mapOf("Vest" to listOf("shell", "small")).lines(wholes, "all"))
    }

    @Test
    fun `an answer opens what it needs, and nothing else`() {
        fun option(kg: Double) = LoadOption(mapOf("Dumbbells" to listOf("$kg")), kg)
        val exercises = listOf(
            ExerciseOption("Squat", true, listOf(option(8.0), option(12.0))),
            ExerciseOption("Row", false, listOf(option(9.1), option(9.2))),
        )
        val set = WatchSet(4, reps = 10.0, watchKg = 9.0, questions = listOf("which_exercise"), loadOptions = emptyList())
        assertEquals(listOf("which_exercise"), set.open(null, exercises, emptyList()))
        assertEquals(emptyList<String>(), set.open(SetAnswer(4, discard = true), exercises, emptyList()))
        assertEquals(listOf("which_side", "which_load"), set.open(SetAnswer(4, exercise = "Squat"), exercises, emptyList()))
        assertEquals(listOf("which_load"), set.open(SetAnswer(4, exercise = "Squat", side = Side.LEFT), exercises, emptyList()))
        assertEquals(2, exercises[1].shownAs(9.0).size)
        val plain = set.copy(watchKg = 0.0)
        assertEquals("nothing weighs nothing", 2, plain.loadsFor("Row", exercises, emptyList()).size)
        val planned = PROPOSAL.exercises.first().copy(exercise = "Row", load = option(9.1).load)
        assertEquals(listOf(planned.load, emptyMap()), plain.loadsFor("Row", exercises, listOf(planned)))
        val bare = exercises + ExerciseOption("Plank", false, listOf(LoadOption(emptyMap(), 0.0)))
        assertEquals(emptyList<String>(), plain.open(SetAnswer(4, exercise = "Plank"), bare, emptyList()))
    }

    @Test
    fun `the notes outlive the app`() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Application>()
        val notes = Notes(7).with("Row", 1, 2.0).with("Row", 1, 3.0).with("Row", 2, 1.0).with("Row", 2, null).copy(at = 1)
        TrainingNotes(context).set(notes)
        val again = TrainingNotes(context)
        assertEquals(notes, again.notes.value)
        assertEquals(1, again.notes.value!!.rir.size)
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
        assertEquals(listOf("Row" to "drop"), changed())
        compose.waitForIdle()
        SystemClock.sleep(400) // a second tap right after a sheet closes is not meant for what is under it
        tap("Mandar al reloj")
        assertEquals("send" to 1, done.last())
    }

    private fun changed() = (done.last() as List<*>).map { (it as Change).exercise to it.action }

    @Test
    fun `a drop set is skipped whole`() {
        show(TrainingState(proposal = PROPOSAL))
        compose.onNodeWithContentDescription("Opciones de Diamond push-up → Push-up").performClick()
        compose.onNodeWithText("Saltarlo hoy").performClick()
        assertEquals(listOf("Diamond push-up" to "drop", "Push-up" to "drop"), changed())
    }

    @Test
    fun `what was just sent stays until a newer snapshot`() {
        val sent = TrainingState(fresh = SAVED.trainingDay, freshSince = Contract.now)
        assertEquals(sent, sent.against(null))
        assertEquals(sent, sent.against(Contract.now.minusMillis(1)))
        assertNull(sent.against(Contract.now).fresh)
    }

    @Test
    fun `a new proposal does not lose the stored session`() {
        show(TrainingState(fresh = SAVED.trainingDay, proposal = PROPOSAL))
        reach("Volver a mi sesión")
        compose.onNodeWithText("Seguir la sesión").assertDoesNotExist()
        shown.value = shown.value.copy(proposal = null)
        reach("Empezar")
    }

    @Test
    fun `less for today`() {
        show(TrainingState(proposal = PROPOSAL))
        compose.onNodeWithContentDescription("Opciones de Ring row").performClick()
        compose.onNodeWithText("Ajustar solo hoy").performClick()
        compose.onNodeWithText("−").performClick()
        compose.onNode(hasText("Sin carga") and hasAnyAncestor(isDialog())).performClick()
        compose.onNodeWithText("Usar solo hoy").performClick()
        val change = (done.single() as List<*>).single() as Change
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
        /** Only the strength session on each day: the week has its own tests. */
        val ALONE = Contract.snapshot.let { s ->
            s.copy(training = s.training?.let { t -> t.copy(week = t.week.map { d -> d.copy(sessions = d.sessions.filter { it.kind != SessionKind.RUN }) }) })
        }
        val PRETTY = Json { prettyPrint = true }
        val answers = Json.parseToJsonElement(Contract.folder.resolve("training_responses.json").readText()).jsonObject
        val PROPOSAL = ServerJson.decodeFromJsonElement(Proposal.serializer(), answers.getValue("propose"))
        val SAVED = ServerJson.decodeFromJsonElement(SaveResult.serializer(), answers.getValue("save"))
        val READING = ServerJson.decodeFromJsonElement(ReadResult.serializer(), answers.getValue("read")).readings.single()
        val STORED = ServerJson.decodeFromJsonElement(AnnotateResult.serializer(), answers.getValue("confirm")).session
    }
}
