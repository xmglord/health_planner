package com.xmglord.healthplanner.api

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* The training tab's part of the contract (requirements §9.9). Loads are named by their parts. */

typealias Load = Map<String, List<String>>

@Serializable
data class TrainingHome(
    val days: List<TrainingDay>,
    val exercises: List<ExerciseOption>,
    /** Two weeks from this Monday. */
    val week: List<WeekSessions> = emptyList(),
    val outlines: List<Outline> = emptyList(),
    /** Null while the server has no heart-rate settings. */
    val runs: RunsHome? = null,
    /** This week's days before yesterday. */
    val earlier: List<TrainingDay> = emptyList(),
    val progress: Progress? = null,
    /** What to do today, by how the user feels. */
    val advice: Advice? = null,
    /** The usual week, Monday first. */
    val usual: List<List<WeekSession>> = emptyList(),
)

@Serializable
data class LoadOption(val load: Load, val loadKg: Double)

@Serializable
data class ExerciseOption(val name: String, val perSide: Boolean, val loads: List<LoadOption>)

@Serializable
data class TrainingDay(
    val day: Day,
    val suggestedSession: String? = null,
    val suggestedLight: Boolean = false,
    val sessionTypes: List<String>,
    val planned: List<PlannedSession>,
    val done: List<SessionDone>,
    val holds: List<Hold>,
) {
    val waiting: PlannedSession? get() = planned.firstOrNull { it.status == "saved" }
}

@Serializable
data class Hold(val exercise: String)

@Serializable
enum class SetType {
    @SerialName("working") WORKING,
    @SerialName("drop") DROP,
    @SerialName("max_test") MAX_TEST,
    @SerialName("warmup") WARMUP,
    @SerialName("skill") SKILL,
}

@Serializable
enum class Side {
    @SerialName("left") LEFT,
    @SerialName("right") RIGHT,
}

/** One exercise of a session. Lines of one position are the segments of a drop set. */
@Serializable
data class Line(
    val position: Int,
    val segment: Int? = null,
    val exercise: String,
    val track: String,
    val setType: SetType,
    val measure: String,
    val perSide: Boolean,
    val outcome: String,
    val flags: List<String>,
    val kind: String,
    val targets: List<Double>,
    val load: Load,
    val loadKg: Double,
    val lastTime: LastTime? = null,
    val station: String? = null,
    val transitionNote: String? = null,
    val note: String? = null,
    val setupNote: String? = null,
    /** "needs:" and what is missing, or "loads:" and what is sore. */
    val marks: List<String> = emptyList(),
)

@Serializable
data class LastTime(val exercise: String, val values: List<Double?>, val load: Load, val loadKg: Double)

@Serializable
data class PlannedSession(
    val id: Int,
    val sessionType: String,
    val status: String,
    val exercises: List<Line>,
    val onWatch: Boolean,
)

@Serializable
data class Proposal(val proposalId: Int, val day: Day, val sessionType: String, val exercises: List<Line>)

@Serializable
data class SetDone(
    val number: Int,
    val side: Side? = null,
    val value: Double,
    val target: Double? = null,
    val rir: Double? = null,
    val load: Load = emptyMap(),
    val loadKg: Double = 0.0,
)

@Serializable
data class NextTime(
    val outcome: String,
    val flags: List<String>,
    val exercise: String,
    val targets: List<Double>,
    val load: Load,
    val loadKg: Double,
)

@Serializable
data class ExerciseDone(
    val exercise: String,
    val track: String,
    val setType: SetType,
    val measure: String,
    val sets: List<SetDone>,
    val next: NextTime,
)

@Serializable
data class SessionDone(
    val id: Int,
    val day: Day,
    val sessionType: String? = null,
    val exercises: List<ExerciseDone>,
    val notDone: List<String>,
)

@Serializable
data class WatchSet(
    val index: Int,
    val reps: Double? = null,
    val seconds: Double? = null,
    val watchKg: Double,
    val exercise: String? = null,
    val number: Int? = null,
    val side: Side? = null,
    val target: Double? = null,
    val questions: List<String>,
    val loadOptions: List<Load>,
)

@Serializable
data class WatchReading(
    val activityId: Long,
    val stored: SessionDone? = null,
    val sets: List<WatchSet>,
    val missing: List<String>,
)

@Serializable
data class ReadResult(val readings: List<WatchReading>)

@Serializable
data class SaveResult(val trainingDay: TrainingDay, val onWatch: Boolean)

@Serializable
data class AnnotateResult(val session: SessionDone)

// What the app asks ---------------------------------------------------------------------------------

/** A call of the tab: its path, what it sends and what comes back. */
sealed interface TrainingCall<R> {
    val path: String
    val answer: KSerializer<R>
    fun body(): String
}

@Serializable
data class Change(
    val exercise: String,
    val action: String,
    val replacement: String? = null,
    val targets: List<Int>? = null,
    val load: Load? = null,
    val reason: String,
)

@Serializable
data class Propose(
    val day: Day,
    val sessionType: String? = null,
    val changes: List<Change> = emptyList(),
    val light: Boolean = false,
    val unavailable: List<String> = emptyList(),
    val sore: List<String> = emptyList(),
) : TrainingCall<Proposal> {
    override val path get() = "propose"
    override val answer get() = Proposal.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

/** Without a proposal, what is stored for the day and is not on the watch yet is sent. */
@Serializable
data class SaveSession(val key: String, val day: Day, val proposalId: Int? = null) : TrainingCall<SaveResult> {
    override val path get() = "save"
    override val answer get() = SaveResult.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class SetNote(val exercise: String, val number: Int, val rir: Double)

@Serializable
data class ReadSession(val day: Day, val rir: List<SetNote>) : TrainingCall<ReadResult> {
    override val path get() = "read"
    override val answer get() = ReadResult.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class SetAnswer(
    val index: Int,
    val discard: Boolean = false,
    val exercise: String? = null,
    val side: Side? = null,
    val value: Double? = null,
    val load: Load? = null,
)

@Serializable
data class ConfirmSession(
    val key: String,
    val day: Day,
    val activityId: Long,
    val answers: List<SetAnswer>,
    val rir: List<SetNote>,
) : TrainingCall<AnnotateResult> {
    override val path get() = "confirm"
    override val answer get() = AnnotateResult.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

sealed interface TrainingResult<out R> {
    data class Done<R>(val value: R) : TrainingResult<R>
    data class Refused(val error: ServerError) : TrainingResult<Nothing>
}
