package com.xmglord.healthplanner.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.xmglord.healthplanner.R
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.data.eatenKcal
import com.xmglord.healthplanner.data.pending
import com.xmglord.healthplanner.data.pendingKcal
import kotlin.math.abs

/** How solid a layer is drawn: what is certain stands out. */
enum class Fill(val alpha: Float) { EATEN(1f), READY(0.62f), PLANNED(0.32f) }

data class Layer(val meal: Meal, val fill: Fill, val kcal: Double)

/** Round the ring: eaten, weighed and waiting, planned, and last what is being tried. */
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

/**
 * The day as a ring, the whole turn being the target. Past it, the turn is all the food and a mark
 * says where the target was. [left] in the middle, negative when over; without a target, [eaten].
 */
@Composable
fun Ring(layers: List<Layer>, target: Double?, left: Double?, eaten: Double, modifier: Modifier = Modifier) {
    val said = layers.map {
        val text = when (it.fill) {
            Fill.EATEN -> R.string.glass_eaten
            Fill.READY -> R.string.glass_ready
            Fill.PLANNED -> R.string.glass_planned
        }
        stringResource(text, stringResource(it.meal.label), it.kcal.shown())
    }.joinToString()
    val colors = MaterialTheme.colorScheme
    val total = layers.sumOf { it.kcal }
    val turn = maxOf(target ?: total, total, 1.0)
    Box(modifier.size(158.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize().semantics { contentDescription = said }) {
            arc(colors.onSurface.copy(alpha = 0.12f), 0f, 360f)
            var from = 0f
            for (layer in layers) {
                val sweep = (layer.kcal / turn * 360).toFloat()
                arc(layer.meal.color.copy(alpha = layer.fill.alpha), from, maxOf(sweep - GAP_DEGREES, 0.5f))
                from += sweep
            }
            if (target != null && total > target) {
                rotate((target / turn * 360).toFloat()) {
                    drawLine(colors.onSurface, Offset(center.x, 0f), Offset(center.x, THICK.toPx() + 4.dp.toPx()), 3.dp.toPx())
                }
            }
        }
        Column(Modifier.padding(horizontal = 26.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(
                abs(left ?: eaten).shown(),
                autoSize = TextAutoSize.StepBased(18.sp, 36.sp),
                style = MaterialTheme.typography.displaySmall,
                maxLines = 1,
            )
            val label = when {
                left == null -> R.string.eaten_now
                left >= 0 -> R.string.left_now
                else -> R.string.over_now
            }
            Text(stringResource(label), style = MaterialTheme.typography.bodySmall, maxLines = 1)
        }
    }
}

private val THICK = 17.dp
private const val GAP_DEGREES = 2f

private fun DrawScope.arc(color: Color, from: Float, sweep: Float) {
    val thick = THICK.toPx()
    drawArc(
        color,
        startAngle = from - 90,
        sweepAngle = sweep,
        useCenter = false,
        topLeft = Offset(thick / 2, thick / 2),
        size = Size(size.width - thick, size.height - thick),
        style = Stroke(thick),
    )
}

/** The names of the colours, once each. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MealKey(layers: List<Layer>, modifier: Modifier = Modifier) =
    FlowRow(modifier, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        for (meal in layers.map { it.meal }.distinct().sortedBy { it.ordinal }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(9.dp).background(meal.color, CircleShape))
                Text(stringResource(meal.label), Modifier.padding(start = 6.dp), style = MaterialTheme.typography.bodySmall)
            }
        }
    }
