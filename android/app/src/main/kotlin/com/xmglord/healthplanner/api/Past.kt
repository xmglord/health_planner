package com.xmglord.healthplanner.api

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* The weeks that passed, as the watch recorded them (requirement R9.60). */

@Serializable
enum class Sport {
    @SerialName("strength") STRENGTH,
    @SerialName("run") RUN,
    @SerialName("walk") WALK,
    @SerialName("other") OTHER,
}

/** An activity as a whole. */
@Serializable
data class Figures(
    val activityId: Long,
    val startedAt: String,
    val kind: Sport,
    val name: String,
    val durationS: Double,
    val distanceM: Double,
    val kcal: Int? = null,
    val avgHr: Int? = null,
    val maxHr: Int? = null,
)

@Serializable
data class PastSession(val done: SessionDone, val figures: Figures? = null)

@Serializable
data class PastRun(val done: RunDone, val figures: Figures? = null)

@Serializable
data class PastDay(
    val day: Day,
    val sessions: List<PastSession> = emptyList(),
    val runs: List<PastRun> = emptyList(),
    /** Recorded, and not stored with its sets or as a run; or of another sport. */
    val others: List<Figures> = emptyList(),
    val walks: List<Figures> = emptyList(),
)

@Serializable
data class PastWeek(
    val monday: Day,
    val days: List<PastDay>,
    /** Nothing is stored before it. */
    val first: Day? = null,
    /** False: Garmin did not answer, so something may be missing. */
    val complete: Boolean,
)

@Serializable
data class ReadPast(val day: Day) : TrainingCall<PastWeek> {
    override val path get() = "past"
    override val answer get() = PastWeek.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}
