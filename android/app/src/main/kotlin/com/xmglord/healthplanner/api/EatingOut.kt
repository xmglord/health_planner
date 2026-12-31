@file:OptIn(ExperimentalSerializationApi::class)

package com.xmglord.healthplanner.api

import java.util.Locale
import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* What was eaten (requirements R9.51-R9.55, R9.66). A model only names foods; the figures are not its own. */

@Serializable
data class Dish(
    val key: String,
    val es: String,
    val en: String,
    val unit: String,
    /** Of one: small, normal and large. */
    val sizes: List<Double>,
    @SerialName("per_100") val per100: CoreNutrients,
    /** When a small one is made of something else: a small taco comes on two tortillas. */
    @SerialName("small_per_100") val smallPer100: CoreNutrients? = null,
) {
    /** What it is called, and what it is saved as. */
    val name: String get() = if (Locale.getDefault().language == "es") es else en
}

@Serializable
enum class DishSize {
    @SerialName("small") SMALL,
    @SerialName("normal") NORMAL,
    @SerialName("large") LARGE,
}

@Serializable
data class SeenDish(val dish: String, val count: Int, val size: DishSize)

/** What the user ate, as they say it. [before] are names of what was written down before. */
@Serializable
data class ReadMeal(val text: String, val photos: List<String>, val before: List<String>, @EncodeDefault val language: String)

/** One of the three; [before] is a place in what [ReadMeal] sent. */
@Serializable
data class FoodRef(val dish: String? = null, val productId: Int? = null, val before: Int? = null)

/** Without a [food], or without a [count], the user is asked. */
@Serializable
data class MealLine(
    val words: String,
    val food: FoodRef? = null,
    val options: List<FoodRef>,
    val count: Int? = null,
    /** Grams or millilitres of one, when the user said them. */
    val each: Double? = null,
    val size: DishSize,
    val fromPhoto: Boolean,
)

@Serializable
data class MealReading(val lines: List<MealLine>)

@Serializable
data class MenuDish(val name: String, val price: Double? = null, val kcal: Double? = null, val madeOf: List<SeenDish>)

@Serializable
data class MenuReading(val dishes: List<MenuDish>)

sealed interface PhotoResult<out R> {
    data class Read<R>(val reading: R) : PhotoResult<R>
    data class Refused(val code: String) : PhotoResult<Nothing>
}
