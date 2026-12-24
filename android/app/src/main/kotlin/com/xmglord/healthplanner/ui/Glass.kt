package com.xmglord.healthplanner.ui

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.data.eatenKcal
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.pendingKcal

private val GLASS_HEIGHT = 300.dp
private const val HEADROOM = 1.15 // over the target, so that going past it can be seen

enum class Fill { EATEN, READY, PLANNED }

data class Layer(val meal: Meal, val fill: Fill, val kcal: Double)

/** From the bottom up: eaten, weighed and waiting, planned, and on top what is being tried. */
fun DayView.layers(order: List<Meal>, craving: Double?): List<Layer> {
    val waiting = order.map { meal ->
        val ready = pending(meal).any { it.preparedQuantity != null }
        Layer(meal, if (ready) Fill.READY else Fill.PLANNED, pendingKcal(meal))
    }
    return buildList {
        for (meal in order) add(Layer(meal, Fill.EATEN, eatenKcal(meal)))
        addAll(waiting.sortedBy { it.fill })
        if (craving != null) add(Layer(Meal.SNACK, Fill.READY, craving))
    }.filter { it.kcal > 0 }
}

/** The day as a glass: each meal is a layer as tall as its energy, up to the target's line. */
@Composable
fun Glass(layers: List<Layer>, target: Double, hero: Color, modifier: Modifier = Modifier) {
    val top = maxOf(target * HEADROOM, layers.sumOf { it.kcal } * 1.02)
    fun tall(kcal: Double): Dp = GLASS_HEIGHT * (kcal / top).toFloat()
    val said = layers.map {
        val text = when (it.fill) {
            Fill.EATEN -> R.string.glass_eaten
            Fill.READY -> R.string.glass_ready
            Fill.PLANNED -> R.string.glass_planned
        }
        stringResource(text, stringResource(it.meal.label), it.kcal.shown())
    }.joinToString()
    val shape = RoundedCornerShape(topStart = 6.dp, topEnd = 6.dp, bottomStart = 26.dp, bottomEnd = 26.dp)
    Box(
        modifier.height(GLASS_HEIGHT + 4.dp).clip(shape).background(Color.White).padding(start = 4.dp, end = 4.dp, bottom = 4.dp)
            .clearAndSetSemantics { contentDescription = said },
    ) {
        val inside = RoundedCornerShape(bottomStart = 22.dp, bottomEnd = 22.dp)
        Column(
            Modifier.fillMaxSize().clip(inside).background(Color.White.copy(alpha = 0.08f).compositeOver(hero)),
            verticalArrangement = Arrangement.Bottom,
        ) { for (layer in layers.asReversed()) LayerBox(layer, tall(layer.kcal), hero) }
        val line = GLASS_HEIGHT - tall(target)
        Box(
            Modifier.fillMaxWidth().height(3.dp).offset(y = line).drawBehind {
                val dash = PathEffect.dashPathEffect(floatArrayOf(8.dp.toPx(), 5.dp.toPx()))
                drawLine(Color.White, Offset(0f, center.y), Offset(size.width, center.y), size.height, pathEffect = dash)
            },
        )
        val tag = with(LocalDensity.current) { 18.sp.toDp() }
        Text(
            stringResource(R.string.goal),
            Modifier.align(Alignment.TopEnd).offset(y = line + 1.5.dp - tag / 2)
                .background(Color.White, RoundedCornerShape(topStart = 9.dp, bottomStart = 9.dp)).padding(horizontal = 7.dp),
            color = MealInk,
            style = MaterialTheme.typography.labelMedium.copy(lineHeight = 18.sp),
            fontWeight = FontWeight.Bold,
        )
    }
}

@Composable
private fun LayerBox(layer: Layer, tall: Dp, hero: Color) {
    val height by animateDpAsState(tall, label = "layer")
    val color = layer.meal.color
    val planned = MealInk.copy(alpha = 0.5f).compositeOver(color)
    val light = Color.White.copy(alpha = 0.35f).compositeOver(color)
    val lineHeight = with(LocalDensity.current) { 17.sp.toDp() }
    Box(
        Modifier.fillMaxWidth().height(height).drawBehind {
            drawRect(if (layer.fill == Fill.PLANNED) planned else color)
            if (layer.fill == Fill.READY) {
                clipRect {
                    val gap = 18.dp.toPx()
                    var x = -size.height
                    while (x < size.width) {
                        drawLine(light, Offset(x, size.height), Offset(x + size.height, 0f), gap / 2.8f)
                        x += gap
                    }
                }
            }
            drawLine(hero, Offset.Zero, Offset(size.width, 0f), 2.dp.toPx() * 2)
        },
        contentAlignment = Alignment.Center,
    ) {
        val name = stringResource(layer.meal.label)
        val text = when {
            tall > lineHeight * 2.2f -> "$name\n${layer.kcal.shown()}"
            tall > lineHeight * 1.2f -> name
            else -> return@Box
        }
        Text(
            text,
            color = if (layer.fill == Fill.PLANNED) Color.White else MealInk,
            style = MaterialTheme.typography.labelLarge.copy(lineHeight = 17.sp),
            fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}
