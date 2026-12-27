package com.xmglord.healthplanner.api

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* The training week and its runs (requirements §8.10). The limits come in bpm from the server. */

@Serializable
enum class SessionKind {
    @SerialName("run") RUN,
    @SerialName("strength") STRENGTH,
    @SerialName("light") LIGHT,
}

@Serializable
data class WeekSession(val code: String, val kind: SessionKind, val name: String? = null)

@Serializable
data class WeekSessions(val day: Day, val sessions: List<WeekSession>, val saved: Boolean = false)

@Serializable
data class Outline(val name: String, val exercises: List<OutlinedExercise>)

@Serializable
data class OutlinedExercise(val name: String, val regions: List<String>, val equipment: List<String>)

@Serializable
enum class RunKind(val code: String) {
    @SerialName("easy") EASY("easy"),
    @SerialName("long") LONG("long"),
    @SerialName("intervals") INTERVALS("intervals"),
}

@Serializable
data class RunsHome(val next: List<RunPlan>, val days: List<RunDay>, val distance: WeekDistance, val earlier: List<RunDay> = emptyList())

@Serializable
data class WeekDistance(val doneM: Double, val limitM: Double? = null)

@Serializable
data class RunPlan(
    val kind: RunKind,
    val outcome: String,
    val mainS: Int? = null,
    val distanceM: Double? = null,
    val repeats: Int? = null,
    val steps: List<RunStep>,
    val limits: RunLimits,
    val seconds: Double? = null,
    val last: RunDone? = null,
)

@Serializable
data class RunStep(
    val role: String,
    val times: Int,
    val seconds: Int? = null,
    val metres: Double? = null,
    val low: Int? = null,
    val high: Int? = null,
)

@Serializable
data class RunLimits(val easyCap: Int, val easyBack: Int, val recoveryHigh: Int)

@Serializable
data class RunDone(
    val id: Int,
    val day: Day,
    val kind: RunKind? = null,
    val distanceM: Double,
    val durationS: Double,
    val mainS: Double,
    val avgHr: Int? = null,
    val maxHr: Int? = null,
    val underShare: Double? = null,
    val repeats: Int = 0,
    val asPlanned: Boolean? = null,
    val chart: List<Int> = emptyList(),
)

@Serializable
data class PlannedRun(val id: Int, val plan: RunPlan, val onWatch: Boolean)

@Serializable
data class RunDay(val day: Day, val planned: PlannedRun? = null, val done: List<RunDone> = emptyList())

/** Not made from the workout: only the user knows what it was. */
@Serializable
data class RunReading(val activityId: Long, val startedAt: String, val distanceM: Double, val durationS: Double)

@Serializable
data class RunRead(val day: RunDay, val asks: List<RunReading> = emptyList())

@Serializable
data class RunSaved(val day: RunDay, val onWatch: Boolean)

@Serializable
data class SaveRun(val day: Day, val kind: RunKind, val name: String) : TrainingCall<RunSaved> {
    override val path get() = "save_run"
    override val answer get() = RunSaved.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class ReadRun(val day: Day) : TrainingCall<RunRead> {
    override val path get() = "read_run"
    override val answer get() = RunRead.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class ConfirmRun(val day: Day, val activityId: Long, val kind: RunKind? = null) : TrainingCall<RunRead> {
    override val path get() = "confirm_run"
    override val answer get() = RunRead.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class DaySessions(val day: Day, val sessions: List<String>)

/** What the diet calls a day with these sessions; the server decides the same. */
fun List<WeekSession>.dayType(): DayTypeName {
    val lifts = any { it.kind != SessionKind.RUN }
    val runs = any { it.kind == SessionKind.RUN }
    return when {
        lifts && runs -> DayTypeName.STRENGTH_CARDIO
        lifts -> DayTypeName.STRENGTH
        runs -> DayTypeName.CARDIO
        else -> DayTypeName.REST
    }
}

/** A session from its code: a run, or strength:<name> and light:<name>. */
fun sessionOf(code: String): WeekSession {
    val kind = code.substringBefore(':')
    val name = code.substringAfter(':', "").ifEmpty { null }
    return WeekSession(code, if (name == null) SessionKind.RUN else if (kind == "light") SessionKind.LIGHT else SessionKind.STRENGTH, name)
}
