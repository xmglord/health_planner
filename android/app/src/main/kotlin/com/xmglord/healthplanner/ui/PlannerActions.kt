package com.xmglord.healthplanner.ui

import android.net.Uri
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.OutReason
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.data.Adjustment
import java.time.LocalDate

/** Everything the user can do. The screens know nothing of the outbox or the network. */
interface PlannerActions {
    val training: TrainingActions get() = NoTraining
    val week: WeekActions get() = NoWeek
    val eating: EatingActions get() = NoEating
    val diet: DietActions get() = NoDiet

    /** Ways to make up for what a day lacks. */
    fun fillDay(day: LocalDate) {}
    fun closeFill() {}

    fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {}

    /** Weighed now, eaten later. */
    fun prepareMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) {}

    /** What is still to be weighed, after eating more than planned. */
    fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) {}

    /** The same, with what leaves the plan. */
    fun adjustPlan(day: LocalDate, by: Adjustment) {
        if (by.lines.isNotEmpty()) adjustPlan(day, by.lines)
        for ((meal, ids) in by.removed) changeMeal(day, meal, MealChange(removed = ids))
    }
    fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) {}

    /** Without a replacement, the entry is removed. */
    fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) {}

    /** Marked as eaten too soon: the entries go, and what was planned waits again. */
    fun notEatenYet(day: LocalDate, entries: List<Entry>) {}
    fun weighIn(figures: BodyFigures) {}

    /** Without figures, the weigh-in is taken back. */
    fun correctWeighIn(day: LocalDate, weighIn: WeighIn, figures: BodyFigures?) {}
    fun chooseWeighIn(day: LocalDate, id: Int) {}
    /** What the day turned out to be; ahead of today, what it is planned to be. [sessions] are the days of training that change with it. */
    fun setDayType(day: LocalDate, type: DayTypeName, sessions: Map<LocalDate, List<WeekSession>> = emptyMap()) {}
    fun closeDay(day: LocalDate) {}
    fun buy(productId: Int, amount: Amount) {}

    /** What is really there; zero is none left. */
    fun recount(productId: Int, counted: Amount) {}

    /** Gone without being eaten; null is all of it. */
    fun stockOut(productId: Int, reason: OutReason, amount: Amount?) {}

    /** Out of the catalog and the pantry. */
    fun retire(productId: Int) {}

    /** A planned meal edited by hand, today or later. */
    fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) {}

    /** Out of sight on this phone until the amount changes. */
    fun hide(item: ShoppingItem) {}
    fun showHidden() {}
    fun discard(key: String) {}

    /** The label of something new, for a day and, when it is known, a meal. */
    fun startLabel(day: LocalDate, meal: Meal?) {}

    /** Where the camera leaves its picture; null where there is no camera to ask. */
    fun photoTarget(): Uri? = null
    fun labelPhoto(photo: Uri) {}

    /** The oldest photo still to be read, or the one that failed. */
    fun readLabel() {}
    fun typeLabel() {}
    fun dropLabelPhoto() {}
    fun closeLabel() {}

    /** Saves it and closes the form. */
    fun addProduct(product: NewProduct, purchased: Amount?, eaten: Eaten?) {}
    /** The label was of something in the catalog already. */
    fun useProduct(productId: Int, purchased: Amount?, eaten: Eaten?) {}
    fun retry(key: String) {}
    fun sync() {}
    fun signIn() {}
    fun signOut() {}
}
