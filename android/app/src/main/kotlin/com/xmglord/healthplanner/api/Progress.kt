package com.xmglord.healthplanner.api

import kotlinx.serialization.Serializable

/* How strength and running move over eight weeks (requirements R9.56-R9.59). The server's figures. */

@Serializable
data class Progress(val since: Day, val strength: StrengthProgress, val runs: RunProgress)

@Serializable
data class StrengthProgress(
    val exercises: List<ExerciseProgress>,
    /** The mean of the exercises that can be compared. */
    val change: Double? = null,
    val weeks: List<WeekIndex>,
    /** Of the last four weeks, by session type. */
    val sets: List<GroupSets>,
    val perWeek: Double,
)

@Serializable
data class ExerciseProgress(val exercise: String, val measure: String, val change: Double? = null, val sessions: List<ExerciseSession>)

@Serializable
data class ExerciseSession(
    val day: Day,
    val values: List<Double>,
    val load: Load,
    val loadKg: Double,
    val rir: List<Double?>,
    /** Against the first ones of the period, which are 100. */
    val index: Double? = null,
)

@Serializable
data class WeekIndex(val until: Day, val index: Double)

@Serializable
data class GroupSets(val name: String, val perWeek: Double)

@Serializable
data class RunProgress(
    val atHr: Int? = null,
    val easy: List<EasyPace>,
    /** Of the pace at [atHr]: less than zero is faster. */
    val change: Double? = null,
    val weeks: List<WeekMetres>,
    val longestM: Double? = null,
    val underShare: Double? = null,
    val repeats: List<Int>,
    val perWeek: Double,
)

/** Seconds a kilometre: as it was run, and at the heart rate all are compared at. */
@Serializable
data class EasyPace(val day: Day, val paceS: Double, val avgHr: Int, val levelS: Double)

@Serializable
data class WeekMetres(val monday: Day, val metres: Double)
