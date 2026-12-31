package com.xmglord.healthplanner

import com.xmglord.healthplanner.api.AddProduct
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.CoreNutrients
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.ESTIMATED_PHOTO
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.PrepareMeal
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.OutReason
import com.xmglord.healthplanner.api.Purchase
import com.xmglord.healthplanner.api.Recount
import com.xmglord.healthplanner.api.RetireProduct
import com.xmglord.healthplanner.api.DaySessions
import com.xmglord.healthplanner.api.ChangeRule
import com.xmglord.healthplanner.api.DietKind
import com.xmglord.healthplanner.api.RuleFields
import com.xmglord.healthplanner.api.SaveRule
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.SaveWeek
import com.xmglord.healthplanner.api.SavedDay
import com.xmglord.healthplanner.api.SavedMeal
import com.xmglord.healthplanner.api.StockOut
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.UpdateDay
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.Write
import java.io.File
import java.time.Instant

/** The files both sides are tested against (android/contract). */
object Contract {
    val folder = File(System.getProperty("contract")!!)
    val updating = System.getProperty("updateContract") != null

    val snapshotText: String = folder.resolve("snapshot.json").readText()
    val snapshot: Snapshot = ServerJson.decodeFromString(Snapshot.serializer(), snapshotText)
    val today: DayView = snapshot.today()
    val now: Instant = Instant.parse("2030-03-13T20:15:00Z")

    fun Snapshot.today(): DayView = days.single { it.day == currentDay }

    fun product(name: String) = snapshot.products.single { it.name == name }

    /** An afternoon with every kind of write, in order. The server applies it in its own tests. */
    val writes: List<Write> = run {
        val day = snapshot.currentDay
        val lunch = today.plan.filter { it.meal == Meal.LUNCH }
        val dinner = today.plan.filter { it.meal == Meal.DINNER }
        fun at(minute: Int) = Instant.parse("2030-03-13T20:%02d:00Z".format(minute))
        fun grams(value: Double) = Amount(value, "g")
        listOf(
            ConfirmMeal(
                "contract-01", at(1), day, Meal.LUNCH,
                listOf(
                    ConfirmLine(lunch[0].id, grams(243.0)),
                    ConfirmLine(lunch[1].id, removed = true),
                    ConfirmLine(lunch[2].id, grams(28.0)),
                ),
            ),
            LogIntake(
                "contract-02", at(2), day, Meal.SNACK,
                listOf(
                    CatalogItem(product("Strawberry yogurt").id, grams(125.0), WEIGHED),
                    EstimatedItem("Street corn", grams(180.0), CoreNutrients(260.0, 6.0, 12.0), confidence = 0.7),
                    CatalogItem(product("Corn tortilla").id, Amount(2.0, "piece"), LABEL_PORTION),
                ),
            ),
            CorrectEntry(
                "contract-03", at(3), day, today.entries.first().id,
                replacement = CatalogItem(product("Egg").id, grams(150.0), WEIGHED),
            ),
            AdjustPlan(
                "contract-09", at(3), day,
                dinner.filter { it.unit == "g" }.map { AdjustLine(it.id, grams(it.quantity!! * 0.6)) },
            ),
            PrepareMeal(
                "contract-08", at(3), day, Meal.DINNER,
                dinner.map { if (it.unit == "g") ConfirmLine(it.id, grams(140.0)) else ConfirmLine(it.id, grams(345.0), pieces = 1.0) },
            ),
            ConfirmMeal(
                "contract-04", at(4), day, Meal.DINNER,
                dinner.map { if (it.unit == "g") ConfirmLine(it.id, grams(140.0)) else ConfirmLine(it.id, grams(345.0), pieces = 1.0) },
            ),
            // "Not eaten yet": the plan line of the last breakfast entry waits again.
            CorrectEntry("contract-10", at(4), day, today.entries.last().id, remove = true, stillPlanned = true),
            LogWeighIn("contract-05", at(5), weightKg = 63.4, fatPct = 20.8),
            CorrectWeighIn("contract-11", at(5), day, today.weighIns.first().id, BodyFigures(63.9, 21.0)),
            // A label typed on its portion, eaten in pieces and gone; and one that only joins the catalog.
            AddProduct(
                "contract-12", at(5), GUMMIES, purchased = Amount(20.0, "piece"),
                eaten = Eaten(day, Meal.SNACK, Amount(20.0, "piece"), LABEL_PORTION),
            ),
            AddProduct("contract-13", at(5), GUMMIES.copy(name = "Oat milk", category = "occasional", unit = "ml", basisUnit = "ml", pieceWeightG = null)),
            UpdateDay("contract-06", at(6), day, actualType = DayTypeName.REST, close = true),
            Purchase("contract-07", at(7), product("Protein shake").id, Amount(12.0, "piece")),
            // The week ahead edited by hand, and the pantry put right.
            ChangeMeal(
                "contract-14", at(8), day.plusDays(1), Meal.LUNCH,
                removed = listOf(tomorrowsLunch[1].id),
                changed = listOf(AdjustLine(tomorrowsLunch[0].id, grams(200.0))),
                added = listOf(AddedLine(product("Corn tortilla").id, Amount(3.0, "piece")), AddedLine(product("Egg").id, grams(110.0))),
            ),
            UpdateDay("contract-15", at(8), day.plusDays(2), plannedType = DayTypeName.REST),
            Recount("contract-16", at(9), product("Monterey Jack cheese").id, grams(35.0)),
            StockOut("contract-17", at(9), product("Strawberry yogurt").id, OutReason.WASTE, grams(200.0)),
            StockOut("contract-18", at(9), product("Egg").id, OutReason.OTHER_USE),
            // A day of an accepted week, in place of what was planned for it.
            SaveTrainingWeek("contract-21", at(9), listOf(DaySessions(day.plusDays(4), listOf("long", "light:Core")), DaySessions(day.plusDays(5), emptyList()))),
            LogIntake(
                "contract-22", at(10), day, Meal.SNACK,
                listOf(EstimatedItem("Beer", Amount(355.0, "ml"), CoreNutrients(152.7, 1.6, 0.0, 12.6), ESTIMATED_PHOTO, 0.7)),
            ),
            RetireProduct("contract-20", at(9), product("Microwave popcorn").id),
            SaveRule("contract-23", at(10), RuleFields(DietKind.APART, "Egg", listOf(product("Egg").id), "yogurt", listOf(product("Strawberry yogurt").id))),
            SaveRule("contract-24", at(10), RuleFields(DietKind.EAT_OUT, "", weekdays = listOf(5), meals = listOf(Meal.LUNCH))),
            ChangeRule("contract-25", at(10), snapshot.rules.first().id, enabled = false),
            ChangeRule("contract-26", at(10), snapshot.rules.last().id, remove = true),
            SaveWeek(
                "contract-19", at(10),
                listOf(
                    SavedDay(
                        day.plusDays(3), DayTypeName.REST,
                        listOf(
                            SavedMeal(Meal.BREAKFAST, lines = listOf(AddedLine(product("Egg").id, grams(180.0)))),
                            SavedMeal(Meal.LUNCH, out = true),
                            SavedMeal(Meal.DINNER, lines = listOf(AddedLine(product("Protein shake").id, Amount(2.0, "piece")))),
                        ),
                    ),
                ),
                "Eating out",
            ),
        )
    }

    val GUMMIES get() = NewProduct(
        name = "Fruit gummies",
        category = "one_off",
        unit = "g",
        basisQuantity = 30.0,
        basisUnit = "g",
        kcal = 99.0,
        proteinG = 1.5,
        fatG = 0.0,
        carbsG = 23.4,
        sodiumMg = 12.0,
        pieceWeightG = 3.0,
    )

    val prepareDinner get() = writes.filterIsInstance<PrepareMeal>().single()

    private val tomorrowsLunch get() = snapshot.days.single { it.day == snapshot.currentDay.plusDays(1) }.plan.filter { it.meal == Meal.LUNCH }

    val pendingLunch get() = today.plan.filter { it.meal == Meal.LUNCH && it.status == PlanStatus.PENDING }
}
