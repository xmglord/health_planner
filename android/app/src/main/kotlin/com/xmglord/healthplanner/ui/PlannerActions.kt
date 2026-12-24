package com.xmglord.healthplanner.ui

import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import java.time.LocalDate

data class BodyFigures(val weightKg: Double, val fatPct: Double?, val musclePct: Double?, val visceralFat: Double?)

/** Everything the user can do. The screens know nothing of the outbox or the network. */
interface PlannerActions {
    fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {}

    /** Weighed now, eaten later. */
    fun prepareMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {}

    /** What is still to be weighed, after eating more than planned. */
    fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) {}
    fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {}

    /** Without a replacement, the entry is removed. */
    fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) {}

    /** Marked as eaten too soon: the entries go, and what was planned waits again. */
    fun notEatenYet(day: LocalDate, entries: List<Entry>) {}
    fun weighIn(figures: BodyFigures) {}
    fun chooseWeighIn(day: LocalDate, id: Int) {}
    fun setDayType(day: LocalDate, type: DayTypeName) {}
    fun closeDay(day: LocalDate) {}
    fun buy(productId: Int, amount: Amount) {}
    fun discard(key: String) {}
    fun retry(key: String) {}
    fun sync() {}
    fun signIn() {}
    fun signOut() {}
}
