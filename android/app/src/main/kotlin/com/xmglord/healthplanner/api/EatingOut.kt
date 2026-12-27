package com.xmglord.healthplanner.api

import java.util.Locale
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* Eating out (requirements R9.51-R9.55). The figures are the table's; a photo only names dishes. */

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

@Serializable
data class PlateReading(val dishes: List<SeenDish>, val unknown: List<String>)

@Serializable
data class MenuDish(val name: String, val price: Double? = null, val kcal: Double? = null, val madeOf: List<SeenDish>)

@Serializable
data class MenuReading(val dishes: List<MenuDish>)

sealed interface PhotoResult<out R> {
    data class Read<R>(val reading: R) : PhotoResult<R>
    data class Refused(val code: String) : PhotoResult<Nothing>
}
