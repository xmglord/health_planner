package com.xmglord.healthplanner.data

import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.Product
import java.text.Normalizer
import kotlin.math.abs

/*
 * A label of something the catalog already has (requirements R9.31). It only points it out: two
 * flavours can print the same figures, so the user is the one who says it is the same.
 */

private const val SAME = 0.03
private const val NEAR = 0.12
private const val ROUNDING = 0.6 // of a figure printed whole
private const val WORD = 4

fun List<Product>.alike(label: NewProduct): Product? {
    val printed = label.per100() ?: return null
    val words = label.name.words()
    return mapNotNull { p ->
        val figures = p.per100() ?: return@mapNotNull null
        val apart = printed.zip(figures).maxOf { (a, b) -> if (abs(a - b) <= ROUNDING) 0.0 else abs(a - b) / maxOf(a, b) }
        val named = words.isNotEmpty() && words == p.name.words()
        val related = words.any { it in p.name.words() }
        when {
            named && apart <= NEAR -> p to apart - 1 // its own name comes first
            apart <= SAME -> p to if (related) apart - 0.5 else apart
            related && apart <= NEAR -> p to apart
            else -> null
        }
    }.minByOrNull { it.second }?.first
}

private fun NewProduct.per100(): List<Double>? {
    if (basisQuantity <= 0) return null
    return listOf(kcal ?: return null, proteinG ?: return null, fatG ?: return null, carbsG ?: return null).map { it * 100 / basisQuantity }
}

private fun Product.per100(): List<Double>? {
    if (basisUnit == "piece" || basisQuantity <= 0) return null
    return listOf(kcal ?: return null, proteinG ?: return null, fatG ?: return null, carbsG ?: return null).map { it * 100 / basisQuantity }
}

private fun String.words(): Set<String> =
    Normalizer.normalize(lowercase(), Normalizer.Form.NFD).replace(Regex("""\p{Mn}+"""), "")
        .split(Regex("""[^\p{L}\p{N}]+""")).filter { it.length >= WORD }.toSet()
