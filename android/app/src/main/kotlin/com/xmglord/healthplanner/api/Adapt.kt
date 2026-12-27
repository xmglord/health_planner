package com.xmglord.healthplanner.api

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* What changes a session or a day: a model names exercises (R9.61), rules say what to do today
   (R9.62), and the user edits the usual week (R9.63). */

/** What hurts or is missing, in the user's words and by what they marked. */
@Serializable
data class Adapt(
    val day: Day,
    val sessionType: String,
    val note: String = "",
    val sore: List<String> = emptyList(),
    val unavailable: List<String> = emptyList(),
    val changes: List<Change> = emptyList(),
    val language: String = "en",
) : TrainingCall<Adapted> {
    override val path get() = "adapt"
    override val answer get() = Adapted.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

/** [tracks] are its lines: more than one for a drop set. */
@Serializable
data class Swap(val exercise: String, val tracks: List<String>, val action: String, val replacement: String? = null, val reason: String)

@Serializable
data class Adapted(val swaps: List<Swap>, val seeSomeone: Boolean)

@Serializable
enum class Why {
    @SerialName("in_week") IN_WEEK,
    @SerialName("missed") MISSED,
    @SerialName("since") SINCE,
    @SerialName("never") NEVER,
    @SerialName("tomorrow") TOMORROW,
    @SerialName("distance") DISTANCE,
    @SerialName("in_a_row") IN_A_ROW,
    @SerialName("gap") GAP,
    @SerialName("enough") ENOUGH,
    @SerialName("tired") TIRED,
    @SerialName("ill") ILL,
    @SerialName("softer") SOFTER,
}

@Serializable
data class Reason(val why: Why, val session: WeekSession? = null, val days: Int? = null, val day: Day? = null)

/** Without sessions it is rest. */
@Serializable
data class Suggestion(
    val sessions: List<WeekSession>,
    val reasons: List<Reason>,
    val others: List<WeekSession> = emptyList(),
    val tomorrow: List<WeekSession>? = null,
)

/** By how the user feels. */
@Serializable
data class Advice(val well: Suggestion, val tired: Suggestion, val ill: Suggestion)

/** The usual week whole, Monday first. */
@Serializable
data class SaveUsual(val days: List<List<String>>) : TrainingCall<Usual> {
    override val path get() = "usual"
    override val answer get() = Usual.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class Usual(val usual: List<List<WeekSession>>)
