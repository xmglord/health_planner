package com.xmglord.healthplanner.domain

import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

/*
 * Which day a moment belongs to (I11), and what a run of days averages (R9.8). Specification:
 * test_vectors/reference.py; suites `diet_day` and `period_summary`.
 */

/** The local date, or the one before until [cutoff] on the local clock. */
public fun dietDay(moment: Instant, zone: ZoneId, cutoff: LocalTime): LocalDate {
    val local = moment.atZone(zone)
    return if (local.toLocalTime() < cutoff) local.toLocalDate().minusDays(1) else local.toLocalDate()
}

/** A day's total and target of one nutrient; null when unknown. */
public data class DayFigure(val total: Double?, val target: Double?)

public data class PeriodSummary(val mean: Double?, val target: Double?, val difference: Double?, val n: Int)

/** Only the days whose total and target are both known count, on both sides. */
public fun periodSummary(days: List<DayFigure>): PeriodSummary {
    val known = days.mapNotNull { d -> if (d.total != null && d.target != null) d.total to d.target else null }
    if (known.isEmpty()) return PeriodSummary(null, null, null, 0)
    val mean = known.sumOf { it.first } / known.size
    val target = known.sumOf { it.second } / known.size
    return PeriodSummary(mean, target, mean - target, known.size)
}
