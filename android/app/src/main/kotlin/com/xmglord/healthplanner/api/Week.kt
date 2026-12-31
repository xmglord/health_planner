package com.xmglord.healthplanner.api

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/*
 * Planning the week (requirements §9.7). These calls compute, or ask a model, while the user looks:
 * nothing is stored until the week is accepted, and that is a write like any other.
 */

@Serializable
data class WeekDay(val day: Day, val type: DayTypeName, val out: List<Meal> = emptyList())

@Serializable
data class Wanted(val productIds: List<Int>, val times: Int = 1, val days: List<Day> = emptyList())

@Serializable
data class WeekLine(
    val productId: Int,
    val name: String,
    val quantity: Double,
    val unit: String,
    val kcal: Double,
    val proteinG: Double,
)

@Serializable
data class WeekMeal(val lines: List<WeekLine>, val kcal: Double, val proteinG: Double)

@Serializable
data class MealSlot(
    val meal: Meal,
    val out: Boolean,
    /** Null when it is eaten out, or when nothing accepted before fits. */
    val chosen: WeekMeal? = null,
    val options: List<WeekMeal> = emptyList(),
    /** A model named its foods. Only on this phone, until the week is accepted. */
    val fromAi: Boolean = false,
)

@Serializable
data class ProposedDay(
    val day: Day,
    val type: DayTypeName,
    val target: Target,
    val freeKcal: Double,
    val meals: List<MealSlot>,
)

@Serializable
data class ProposedWeek(val days: List<ProposedDay>)

@Serializable
enum class RuleKind {
    @SerialName("eat_out") EAT_OUT,
    @SerialName("day_type") DAY_TYPE,
    @SerialName("want") WANT,
    @SerialName("avoid") AVOID,
}

/** What a model understood of a note, already checked by the server. The user can take it off. */
@Serializable
data class NoteRule(
    val kind: RuleKind,
    val words: String,
    val days: List<Day> = emptyList(),
    val meals: List<Meal> = emptyList(),
    val dayType: DayTypeName? = null,
    val productIds: List<Int> = emptyList(),
    val times: Int = 1,
)

@Serializable
data class NoteAnswer(val rules: List<NoteRule>, val notUnderstood: List<String> = emptyList())

@Serializable
data class Ideas(
    val options: List<WeekMeal>,
    /** Asked for, and not in the catalog. */
    val notFound: List<String> = emptyList(),
)

sealed interface WeekCall<R> {
    val path: String
    val answer: KSerializer<R>
    fun body(): String
}

@Serializable
data class ProposeWeek(
    val days: List<WeekDay>,
    val wants: List<Wanted> = emptyList(),
    val avoid: List<Int> = emptyList(),
) : WeekCall<ProposedWeek> {
    override val path get() = "propose"
    override val answer get() = ProposedWeek.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class ReadNote(val text: String, val days: List<WeekDay>) : WeekCall<NoteAnswer> {
    override val path get() = "note"
    override val answer get() = NoteAnswer.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class AskIdea(
    val meal: Meal,
    val kcal: Double,
    val others: List<Int>,
    /** What the user wants to eat, in their words. */
    val text: String? = null,
) : WeekCall<Ideas> {
    override val path get() = "idea"
    override val answer get() = Ideas.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

/** How the meals still to be weighed could make up for what a day lacks. It asks no model. */
@Serializable
data class FillDay(val day: Day) : WeekCall<FilledDay> {
    override val path get() = "fill"
    override val answer get() = FilledDay.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

@Serializable
data class FilledDay(val ways: List<DayWay>)

@Serializable
data class DayWay(val kcal: Double, val proteinG: Double, val meals: List<FilledMeal>)

@Serializable
data class FilledMeal(val meal: Meal, val changed: Boolean, val lines: List<WeekLine>)

sealed interface WeekResult<out R> {
    data class Done<R>(val value: R) : WeekResult<R>
    data class Refused(val error: ServerError) : WeekResult<Nothing>
}

// The accepted week --------------------------------------------------------------------------------

@Serializable
data class SavedDay(val day: Day, val type: DayTypeName, val meals: List<SavedMeal>)

@Serializable
data class SavedMeal(val meal: Meal, val out: Boolean = false, val lines: List<AddedLine> = emptyList())
