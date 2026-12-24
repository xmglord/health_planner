package com.xmglord.healthplanner.ui

import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import java.time.LocalDate

data class BodyFigures(val weightKg: Double, val fatPct: Double?, val musclePct: Double?, val visceralFat: Double?)

/** Everything the user can do. The screens know nothing of the outbox or the network. */
interface PlannerActions {
    fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {}
    fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {}

    /** Without a replacement, the entry is removed. */
    fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) {}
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
