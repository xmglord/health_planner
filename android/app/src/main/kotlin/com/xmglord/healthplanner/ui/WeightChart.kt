package com.xmglord.healthplanner.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import kotlin.math.ceil
import kotlin.math.floor

data class WeightPoint(val day: LocalDate, val weighIn: Double?, val average: Double?)

/**
 * One measure, so one hue: each weigh-in is a faint dot, because a single one is noise, and the
 * 7-day average is the line to read. Dragging a finger reads a day.
 */
@Composable
fun WeightChart(points: List<WeightPoint>, name: String, modifier: Modifier = Modifier) {
    var selected by remember(points) { mutableStateOf<Int?>(null) }
    val colors = MaterialTheme.colorScheme
    val locale = locale()
    val measurer = rememberTextMeasurer()
    val axis = MaterialTheme.typography.labelSmall.copy(color = colors.onSurfaceVariant)
    val values = points.flatMap { listOfNotNull(it.weighIn, it.average) }
    if (values.isEmpty()) return
    val step = tickStep(values.max() - values.min())
    val low = floor(values.min() / step) * step
    val high = maxOf(ceil(values.max() / step) * step, low + step)
    val days = DateTimeFormatter.ofPattern("d MMM", locale)
    val averages = points.filter { it.average != null }
    val description = stringResource(
        R.string.chart_description,
        points.first().day.short(),
        points.last().day.short(),
        averages.first().average!!.shown(1),
        averages.last().average!!.shown(1),
        name,
    )

    Column(modifier) {
        Legend(points, selected)
        Canvas(
            Modifier.fillMaxWidth().weight(1f).padding(top = 8.dp)
                .semantics { contentDescription = description }
                .pointerInput(points) {
                    val at = { x: Float -> selected = nearest(x, size.width.toFloat(), GUTTER.toPx(), points.size) }
                    detectTapGestures { at(it.x) }
                }
                .pointerInput(points) {
                    detectHorizontalDragGestures { change, _ ->
                        selected = nearest(change.position.x, size.width.toFloat(), GUTTER.toPx(), points.size)
                    }
                },
        ) {
            val left = GUTTER.toPx()
            val inset = 6.dp.toPx() // room for a dot at each end
            val bottom = size.height - 18.dp.toPx()
            val top = 6.dp.toPx()
            fun x(i: Int) = left + inset + (size.width - left - 2 * inset) * i / maxOf(points.size - 1, 1)
            fun y(kg: Double) = bottom - ((kg - low) / (high - low)).toFloat() * (bottom - top)

            var tick = low
            while (tick <= high + step / 2) {
                drawLine(colors.outlineVariant, Offset(left, y(tick)), Offset(size.width, y(tick)), 1.dp.toPx())
                val text = measurer.measure(tick.shown(locale, if (step < 1) 1 else 0), axis)
                drawText(text, topLeft = Offset(0f, y(tick) - text.size.height / 2f))
                tick += step
            }
            val dates = listOfNotNull(
                0 to 0f,
                (points.size / 2 to 0.5f).takeIf { points.size >= ENOUGH_FOR_THREE_DATES },
                (points.size - 1 to 1f).takeIf { points.size > 1 },
            )
            for ((i, anchor) in dates) {
                val text = measurer.measure(points[i].day.format(days), axis)
                drawText(text, topLeft = Offset(x(i) - anchor * text.size.width, size.height - text.size.height))
            }

            selected?.let { drawLine(colors.outline, Offset(x(it), top), Offset(x(it), bottom), 1.dp.toPx()) }
            points.forEachIndexed { i, p ->
                p.weighIn?.let { drawCircle(colors.primary.copy(alpha = 0.35f), 3.dp.toPx(), Offset(x(i), y(it))) }
            }
            val line = Path()
            val area = Path()
            var started = false
            var lastX = 0f
            points.forEachIndexed { i, p ->
                val average = p.average
                if (average == null) {
                    if (started) area.lineTo(lastX, bottom)
                    started = false // no weigh-in in that window: a gap, not an invented slope
                } else {
                    if (started) {
                        line.lineTo(x(i), y(average))
                    } else {
                        line.moveTo(x(i), y(average))
                        area.moveTo(x(i), bottom)
                    }
                    area.lineTo(x(i), y(average))
                    started = true
                    lastX = x(i)
                }
            }
            if (started) area.lineTo(lastX, bottom)
            drawPath(area, colors.primary.copy(alpha = 0.14f))
            drawPath(line, colors.primary, style = Stroke(2.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
            // A single day has no line to draw.
            if (points.size == 1) points[0].average?.let { drawCircle(colors.primary, 5.dp.toPx(), Offset(x(0), y(it))) }
            selected?.let { i ->
                points[i].average?.let {
                    drawCircle(colors.surfaceContainerLow, 7.dp.toPx(), Offset(x(i), y(it)))
                    drawCircle(colors.primary, 5.dp.toPx(), Offset(x(i), y(it)))
                }
            }
        }
    }
}

private val GUTTER = 32.dp
private const val ENOUGH_FOR_THREE_DATES = 5

private fun nearest(x: Float, width: Float, gutter: Float, count: Int): Int =
    ((x - gutter) / (width - gutter) * (count - 1)).let { kotlin.math.round(it).toInt() }.coerceIn(0, count - 1)

/** Round steps that leave about four lines. */
private fun tickStep(range: Double): Double = listOf(0.5, 1.0, 2.0, 5.0, 10.0).firstOrNull { range / it <= 4 } ?: 20.0

/** The legend, which turns into the reading of the day under the finger. */
@Composable
private fun Legend(points: List<WeightPoint>, selected: Int?) {
    val point = selected?.let { points[it] }
    if (point != null) {
        val reading = listOfNotNull(
            point.day.short(),
            point.weighIn?.let { stringResource(R.string.weight_kg, it.shown(1)) },
            point.average?.let { stringResource(R.string.average_value, stringResource(R.string.weight_kg, it.shown(1))) },
        )
        Text(reading.joinToString(" · "), style = MaterialTheme.typography.labelMedium)
        return
    }
    val primary = MaterialTheme.colorScheme.primary
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Canvas(Modifier.size(16.dp)) {
                drawLine(primary, Offset(0f, center.y), Offset(size.width, center.y), 2.5.dp.toPx(), StrokeCap.Round)
            }
            Text(stringResource(R.string.chart_legend_line), Modifier.padding(start = 6.dp), style = MaterialTheme.typography.labelMedium)
        }
        if (points.any { it.weighIn != null }) Row(verticalAlignment = Alignment.CenterVertically) {
            Canvas(Modifier.size(12.dp)) { drawCircle(primary.copy(alpha = 0.35f), 3.dp.toPx()) }
            Text(stringResource(R.string.chart_legend_dot), Modifier.padding(start = 6.dp), style = MaterialTheme.typography.labelMedium)
        }
    }
}
