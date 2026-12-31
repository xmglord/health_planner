package com.xmglord.healthplanner.api

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* The user's rules of the diet plan (requirement R9.68). The server's planner keeps them. */

@Serializable
enum class DietKind {
    /** The foods only go with one of the others. */
    @SerialName("needs") NEEDS,

    /** Never in the same meal. */
    @SerialName("apart") APART,

    /** It does not matter which of them. */
    @SerialName("same") SAME,
    @SerialName("always") ALWAYS,
    @SerialName("home") HOME,
    @SerialName("unused") UNUSED,
    @SerialName("at_least") AT_LEAST,
    @SerialName("at_most") AT_MOST,
    @SerialName("eat_out") EAT_OUT,
}

@Serializable
data class RuleFields(
    val kind: DietKind,
    /** What the user calls the food. */
    val words: String,
    val productIds: List<Int> = emptyList(),
    val withWords: String = "",
    val withIds: List<Int> = emptyList(),
    /** Days a week. */
    val times: Int = 1,
    /** Monday is 0. */
    val weekdays: List<Int> = emptyList(),
    val meals: List<Meal> = emptyList(),
)

@Serializable
data class DietRule(
    val id: Int,
    val enabled: Boolean,
    val kind: DietKind,
    val words: String,
    val productIds: List<Int> = emptyList(),
    val withWords: String = "",
    val withIds: List<Int> = emptyList(),
    val times: Int = 1,
    val weekdays: List<Int> = emptyList(),
    val meals: List<Meal> = emptyList(),
) {
    val fields get() = RuleFields(kind, words, productIds, withWords, withIds, times, weekdays, meals)

    constructor(id: Int, rule: RuleFields) :
        this(id, true, rule.kind, rule.words, rule.productIds, rule.withWords, rule.withIds, rule.times, rule.weekdays, rule.meals)
}

/** What a model understood of the user's words. Nothing is a rule until they keep it. */
@Serializable
data class RuleReading(val rules: List<RuleFields>, val notUnderstood: List<String> = emptyList())

@Serializable
data class ReadRule(val text: String) : WeekCall<RuleReading> {
    override val path get() = "rule"
    override val answer get() = RuleReading.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}

/** What else a meal could be: what was eaten before or, with [productIds], the user's own foods with their amounts. */
@Serializable
data class MealOptions(
    val day: Day,
    val meal: Meal,
    val kcal: Double,
    val others: List<Int> = emptyList(),
    val productIds: List<Int> = emptyList(),
) : WeekCall<Ideas> {
    override val path get() = "options"
    override val answer get() = Ideas.serializer()
    override fun body() = ServerJson.encodeToString(serializer(), this)
}
