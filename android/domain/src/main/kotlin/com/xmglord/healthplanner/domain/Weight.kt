package com.xmglord.healthplanner.domain

/*
 * The weight trend and its moving averages (architecture section 5, requirement R2.20).
 * Specification: test_vectors/reference.py; suites `weight_trend` and `weight_average`.
 * Lists hold one value per consecutive day, null on a day without a weigh-in.
 */

private const val SMOOTHING = 0.10
private val WINDOW_DAYS = 3..28
private const val RATE_MIN_WEIGH_INS = 3

/** Exponential smoothing; a day without a weight carries the trend. */
public fun weightTrend(weights: List<Double?>): List<Double?> =
    weights.runningFold(null as Double?) { trend, w ->
        when {
            w == null -> trend
            trend == null -> w
            else -> trend + SMOOTHING * (w - trend)
        }
    }.drop(1)

public data class Mean(val mean: Double?, val n: Int)

public data class WindowChange(val current: Mean, val previous: Mean, val difference: Double?, val perWeek: Double?)

private fun checkWindow(days: Int) {
    if (days !in WINDOW_DAYS) refuse(ErrorCode.INVALID_ARGUMENT, "a window is $WINDOW_DAYS days")
}

private fun meanOf(values: List<Double?>): Mean {
    val seen = values.filterNotNull()
    return Mean(if (seen.isEmpty()) null else seen.sum() / seen.size, seen.size)
}

/** Per day, the mean of the weigh-ins in the window that ends on it. */
public fun movingAverage(values: List<Double?>, window: Int): List<Mean> {
    checkWindow(window)
    return values.indices.map { meanOf(values.subList(maxOf(0, it - window + 1), it + 1)) }
}

/** The last window against the one before it; the weekly rate needs enough weigh-ins in both. */
public fun windowChange(values: List<Double?>, window: Int): WindowChange {
    checkWindow(window)
    if (values.size < 2 * window) refuse(ErrorCode.INVALID_ARGUMENT, "two windows of days are needed")
    val current = meanOf(values.takeLast(window))
    val previous = meanOf(values.dropLast(window).takeLast(window))
    val difference = if (current.mean != null && previous.mean != null) current.mean - previous.mean else null
    val enough = minOf(current.n, previous.n) >= RATE_MIN_WEIGH_INS
    return WindowChange(current, previous, difference, if (enough) difference?.let { it / window * 7 } else null)
}
