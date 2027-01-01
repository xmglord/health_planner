package com.xmglord.healthplanner.data

import com.xmglord.healthplanner.api.AddProduct
import com.xmglord.healthplanner.api.AddedLine
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.DayType
import com.xmglord.healthplanner.api.DayView
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.EstimatedItem
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LABEL_PORTION
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.NutrientTotal
import com.xmglord.healthplanner.api.PlanItem
import com.xmglord.healthplanner.api.PlanStatus
import com.xmglord.healthplanner.api.PrepareMeal
import com.xmglord.healthplanner.api.Product
import com.xmglord.healthplanner.api.Purchase
import com.xmglord.healthplanner.api.Recount
import com.xmglord.healthplanner.api.RetireProduct
import com.xmglord.healthplanner.api.ChangeRule
import com.xmglord.healthplanner.api.SaveRule
import com.xmglord.healthplanner.api.SaveTrainingWeek
import com.xmglord.healthplanner.api.SaveWeek
import com.xmglord.healthplanner.api.SessionKind
import com.xmglord.healthplanner.api.SavedDay
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.StockOut
import com.xmglord.healthplanner.api.UpdateDay
import com.xmglord.healthplanner.api.WEIGHED
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.dayType
import com.xmglord.healthplanner.api.sessionOf
import com.xmglord.healthplanner.api.typeWith
import com.xmglord.healthplanner.domain.DomainException
import com.xmglord.healthplanner.domain.FoodState
import com.xmglord.healthplanner.domain.FreeItem
import com.xmglord.healthplanner.domain.Item
import com.xmglord.healthplanner.domain.MeasureUnit
import com.xmglord.healthplanner.domain.Nutrient
import com.xmglord.healthplanner.domain.ProductConversions
import com.xmglord.healthplanner.domain.ProductItem
import com.xmglord.healthplanner.domain.Provenance
import com.xmglord.healthplanner.domain.Quantity
import com.xmglord.healthplanner.domain.dayTotal
import com.xmglord.healthplanner.domain.dietDay
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

/*
 * The snapshot as it will look once the outbox reaches the server. The nutrients come from the
 * rules shared with the server (test_vectors/), so what the phone shows offline is what the server
 * will answer; until it does, the day is marked provisional.
 */

private val CORE = listOf(Nutrient.KCAL, Nutrient.PROTEIN, Nutrient.FAT, Nutrient.CARBS)

fun Snapshot.dietDayOf(moment: Instant): LocalDate =
    dietDay(moment, ZoneId.of(timeZone), LocalTime.parse(dayCutoff))

fun Snapshot.withPending(writes: List<Write>): Snapshot =
    if (writes.isEmpty()) this else writes.fold(this) { s, write -> s.with(write).eatenSince(s.days) }.shoppingAgain()

private fun Snapshot.with(write: Write): Snapshot = when (write) {
    is ConfirmMeal -> onDay(write.day) { confirm(it, write) }
    is PrepareMeal -> onDay(write.day) { prepare(it, write) }
    is AdjustPlan -> onDay(write.day) { adjust(it, write) }
    is LogIntake -> onDay(write.day) { day ->
        write.items.foldIndexed(day) { i, d, item -> d.plus(entry(write, i, write.meal, item)) }
    }
    is CorrectEntry -> onDay(write.day) { correct(it, write) }
    is LogWeighIn -> onDay(dietDayOf(write.occurredAt)) { weighIn(it, write) }
    is CorrectWeighIn -> onDay(write.day) { correctWeighIn(it, write) }
    is UpdateDay -> onDay(write.day) { update(it, write) }
    is ChangeMeal -> onDay(write.day) { change(it, write) }
    is SaveTrainingWeek -> trainingWeek(write)
    is SaveWeek -> write.days.fold(this) { s, saved -> s.onDay(saved.day) { week(it, saved, write) } }
    is Purchase -> moved(write.productId, PantryMove.BUY, write.quantity)
    is Recount -> moved(write.productId, PantryMove.COUNT, write.counted)
    is StockOut -> moved(write.productId, PantryMove.OUT, write.quantity)
    is RetireProduct -> copy(products = products.filter { it.id != write.productId }, stock = stock.filter { it.productId != write.productId })
    is SaveRule -> copy(rules = rules.plus(write.rule, localId(write, 0)))
    is ChangeRule -> copy(
        rules = rules.mapNotNull { r ->
            if (r.id != write.ruleId) r else r.copy(enabled = write.enabled ?: r.enabled).takeUnless { write.remove }
        },
    )
    // The product itself waits for the server: what is logged of it needs its real id.
    is AddProduct -> write.eaten?.let { eaten ->
        onDay(eaten.day) { it.plus(entry(write, eaten)) }
    } ?: this
}

private fun Snapshot.onDay(day: LocalDate, change: Snapshot.(DayView) -> DayView): Snapshot =
    copy(days = days.map { if (it.day == day) change(it).copy(provisional = true) else it })

private fun Snapshot.confirm(day: DayView, write: ConfirmMeal): DayView {
    val lines = write.lines.associateBy { it.planItemId }
    val planned = day.plan.filter { it.id in lines && it.status == PlanStatus.PENDING }
    val removed = planned.filter { lines.getValue(it.id).removed }.map { it.id }.toSet()
    val eaten = planned.filter { it.id !in removed }.mapNotNull { item ->
        val measured = lines.getValue(item.id).quantity
        val amount = measured ?: Amount(item.quantity ?: return@mapNotNull null, item.unit ?: return@mapNotNull null)
        val source = if (measured == null || measured.unit == "piece") LABEL_PORTION else WEIGHED
        item.id to CatalogItem(item.productId ?: return@mapNotNull null, amount, source, pieces = lines.getValue(item.id).pieces)
    }
    val done = planned.map { it.id }.toSet()
    val after = day.copy(
        plan = day.plan.filter { it.id !in removed }
            .map { if (it.id in done) it.copy(status = PlanStatus.CONFIRMED) else it },
    )
    return eaten.foldIndexed(after) { i, d, (line, item) ->
        d.plus(entry(write, i, write.meal, item).copy(planItemId = line))
    }
}

private fun prepare(day: DayView, write: PrepareMeal): DayView {
    val lines = write.lines.associateBy { it.planItemId }
    return day.copy(
        plan = day.plan.filter { lines[it.id]?.removed != true }
            .map { item ->
                val line = lines[item.id] ?: return@map item
                val weight = line.quantity?.value
                item.copy(preparedQuantity = line.pieces ?: weight, preparedG = weight.takeIf { line.pieces != null })
            },
    )
}

private fun Snapshot.change(day: DayView, write: ChangeMeal): DayView {
    val time = day.plan.filter { it.meal == write.meal }.firstNotNullOfOrNull { it.plannedTime }
    if (write.outText != null) {
        val out = PlanItem(id = localId(write, 0), meal = write.meal, plannedTime = time, placeholderText = write.outText, status = PlanStatus.PENDING)
        return day.copy(plan = day.plan.filterNot { it.meal == write.meal && it.status == PlanStatus.PENDING } + out)
    }
    val kept = adjusted(day.copy(plan = day.plan.filter { it.id !in write.removed }), write.changed)
    val added = write.added.mapIndexed { i, line -> planned(localId(write, i), write.meal, time, line) }
    return kept.copy(plan = kept.plan + added)
}

private fun Snapshot.planned(id: Int, meal: Meal, time: String?, line: AddedLine): PlanItem {
    val product = products.find { it.id == line.productId }
    return PlanItem(
        id = id,
        meal = meal,
        plannedTime = time,
        productId = line.productId,
        productName = product?.name,
        quantity = line.quantity.value,
        unit = line.quantity.unit,
        status = PlanStatus.PENDING,
        pieceWeightG = product?.pieceWeightG?.takeIf { line.quantity.unit == "piece" && product.unit == "piece" },
        nutrients = nutrientsOf(CatalogItem(line.productId, line.quantity, WEIGHED), product),
    )
}

private fun Snapshot.trainingWeek(write: SaveTrainingWeek): Snapshot {
    val changed = write.days.associate { it.day to it.sessions.map(::sessionOf) }
    val before = training?.week.orEmpty().associate { it.day to it.sessions }

    /** The server takes out what the day had and no longer has; rest, or a day that passed, keeps only what is named. */
    fun left(day: LocalDate, kind: (WeekSession) -> String?): (String) -> Boolean {
        val now = changed.getValue(day)
        val names = now.mapNotNull(kind)
        val had = before[day].orEmpty().mapNotNull(kind)
        return { it !in names && (now.isEmpty() || day < currentDay || it in had) }
    }
    val home = training?.copy(
        week = training.week.map { d -> changed[d.day]?.let { d.copy(sessions = it, saved = true) } ?: d },
        days = training.days.map { d ->
            val sessions = changed[d.day] ?: return@map d
            val first = sessions.find { it.kind != SessionKind.RUN }
            val gone = left(d.day) { it.name }
            d.copy(
                suggestedSession = first?.name,
                suggestedLight = first?.kind == SessionKind.LIGHT,
                planned = d.planned.filterNot { it.status == "saved" && gone(it.sessionType) },
            )
        },
        runs = training.runs?.let { runs ->
            runs.copy(
                days = runs.days.map { d ->
                    if (d.day !in changed) return@map d
                    val gone = left(d.day) { s -> s.code.takeIf { s.kind == SessionKind.RUN } }
                    d.copy(planned = d.planned?.takeUnless { gone(it.plan.kind.code) })
                },
            )
        },
    )
    return write.days.fold(copy(training = home)) { s, d ->
        s.onDay(d.day) { view ->
            val sessions = changed.getValue(d.day)
            val type = sessions.dayType()
            val was = view.dayType
            update(
                view,
                when {
                    d.day < currentDay -> was.copy(actual = training?.typeWith(d.day, sessions) ?: type)
                    // A type said by hand would hide this one.
                    else -> was.copy(planned = type, actual = was.actual?.let { type })
                },
            )
        }
    }
}

private fun Snapshot.week(day: DayView, saved: SavedDay, write: SaveWeek): DayView {
    var n = 64 * write.days.indexOf(saved) // apart from the lines of the other days
    fun next() = localId(write, 0) - n++
    val lines = saved.meals.flatMap { m ->
        val time = days.flatMap { it.plan }.findLast { it.meal == m.meal && it.plannedTime != null }?.plannedTime
        if (m.out) {
            listOf(PlanItem(id = next(), meal = m.meal, plannedTime = time, placeholderText = write.outText, status = PlanStatus.PENDING))
        } else {
            m.lines.map { planned(next(), m.meal, time, it) }
        }
    }
    val type = day.dayType.copy(planned = saved.type)
    return update(day, type).copy(plan = day.plan.filter { it.status != PlanStatus.PENDING } + lines)
}

private fun adjust(day: DayView, write: AdjustPlan): DayView = adjusted(day, write.lines)

private fun adjusted(day: DayView, lines: List<AdjustLine>): DayView {
    val amounts = lines.associate { it.planItemId to it.quantity.value }
    return day.copy(
        plan = day.plan.map { item ->
            val from = item.quantity
            val to = amounts[item.id]
            if (from == null || to == null) return@map item
            item.copy(
                quantity = to,
                adjustedFrom = (item.adjustedFrom ?: from).takeIf { it != to },
                nutrients = item.nutrients?.mapValues { (_, v) -> v?.let { it * to / from } },
            )
        },
    )
}

private fun Snapshot.correct(day: DayView, write: CorrectEntry): DayView {
    val old = day.entries.find { it.id == write.entryId } ?: return day
    val without = day.copy(
        entries = day.entries - old,
        totals = day.totals.shifted(old.nutrients, sign = -1),
        energySplit = day.energySplit.shifted(old, sign = -1),
    )
    val replacement = write.replacement
        ?: return without.copy(
            plan = day.plan.mapNotNull { line ->
                when {
                    line.id != old.planItemId -> line
                    !write.stillPlanned -> null // not eaten at all: it leaves the plan
                    old.provenance == WEIGHED && old.unit == line.unit ->
                        line.copy(status = PlanStatus.PENDING, preparedQuantity = old.quantity, preparedG = null)
                    old.provenance == WEIGHED && line.unit == "piece" && old.pieces != null ->
                        line.copy(status = PlanStatus.PENDING, preparedQuantity = old.pieces, preparedG = old.quantity)
                    else -> line.copy(status = PlanStatus.PENDING)
                }
            },
        )
    return without.plus(entry(write, 0, old.meal, replacement).copy(planItemId = old.planItemId))
}

private fun weighIn(day: DayView, write: LogWeighIn): DayView = day.copy(
    weighIns = day.weighIns + WeighIn(
        id = localId(write, 0),
        measuredAt = write.occurredAt,
        weightKg = write.weightKg,
        fatPct = write.fatPct,
        musclePct = write.musclePct,
        visceralFat = write.visceralFat,
        countsForDay = day.weighIns.none { it.countsForDay }, // the first of a day counts (R1.13)
        pendingKey = write.key,
    ),
)

private fun correctWeighIn(day: DayView, write: CorrectWeighIn): DayView {
    val old = day.weighIns.find { it.id == write.weighInId } ?: return day
    val figures = write.replacement
    if (figures != null) {
        val fixed = old.copy(
            id = localId(write, 0),
            weightKg = figures.weightKg,
            fatPct = figures.fatPct,
            musclePct = figures.musclePct,
            visceralFat = figures.visceralFat,
            pendingKey = write.key,
        )
        return day.copy(weighIns = day.weighIns.map { if (it == old) fixed else it })
    }
    val left = day.weighIns - old
    return day.copy(weighIns = if (old.countsForDay) left.mapIndexed { i, w -> w.copy(countsForDay = i == 0) } else left)
}

private fun Snapshot.update(day: DayView, write: UpdateDay): DayView {
    val type = day.dayType.copy(
        planned = write.plannedType ?: day.dayType.planned,
        actual = write.actualType ?: day.dayType.actual,
    )
    return update(day, type).copy(
        closed = day.closed || write.close,
        weighIns = write.countingWeighIn?.let { id ->
            day.weighIns.map { it.copy(countsForDay = it.id == id) }
        } ?: day.weighIns,
    )
}

/** Another day of the same type has that type's target; without one the old target stays. */
private fun Snapshot.update(day: DayView, type: DayType): DayView {
    val target = if (type.effective == day.dayType.effective) {
        day.target
    } else {
        days.lastOrNull { it.dayType.effective == type.effective && it.day <= currentDay }?.target ?: day.target
    }
    return day.copy(dayType = type, target = target)
}

private fun Snapshot.entry(write: Write, index: Int, meal: Meal, item: IntakeItem): Entry {
    val product = (item as? CatalogItem)?.let { i -> products.find { it.id == i.productId } }
    return Entry(
        pieces = (item as? CatalogItem)?.pieces,
        id = localId(write, index),
        meal = meal,
        loggedAt = write.occurredAt,
        productId = product?.id,
        name = product?.name ?: (item as? EstimatedItem)?.name.orEmpty(),
        quantity = item.quantity.value,
        unit = item.quantity.unit,
        provenance = item.provenance,
        nutrients = nutrientsOf(item, product),
        pendingKey = write.key,
    )
}

private fun entry(write: AddProduct, eaten: Eaten): Entry {
    val product = write.product.asProduct(localId(write, 0))
    val item = CatalogItem(product.id, eaten.quantity, eaten.provenance, eaten.confidence)
    return Entry(
        id = localId(write, 0),
        meal = eaten.meal,
        loggedAt = write.occurredAt,
        productId = product.id,
        name = product.name,
        quantity = item.quantity.value,
        unit = item.quantity.unit,
        provenance = item.provenance,
        nutrients = nutrientsOf(item, product),
        pendingKey = write.key,
    )
}

/** Negative, so it never meets a server id, and stable while the write waits. */
private fun localId(write: Write, index: Int): Int = -(1 + ((write.key.hashCode() and 0xFFFFFF) * 64 + index))

/** The core nutrients of an item by the shared rules; empty when they cannot be known here. */
fun nutrientsOf(item: IntakeItem, product: Product?): Map<String, Double?> {
    val counted = try {
        dayTotal(listOf(item.toDomain(product) ?: return emptyMap()), null)
    } catch (_: DomainException) {
        return emptyMap() // the server will refuse it, and say why
    }
    return CORE.associate { it.key to counted.totals.getValue(it).value }
}

private fun IntakeItem.toDomain(product: Product?): Item? {
    val unit = MeasureUnit.entries.find { it.key == quantity.unit } ?: return null
    val amount = Quantity(quantity.value, unit)
    val source = Provenance.entries.find { it.key == provenance } ?: return null
    return when (this) {
        is EstimatedItem -> FreeItem(
            known(nutrients.kcal, nutrients.proteinG, nutrients.fatG, nutrients.carbsG),
            amount,
            source,
        )
        is CatalogItem -> product?.let {
            ProductItem(it.conversions() ?: return null, known(it.kcal, it.proteinG, it.fatG, it.carbsG), amount, source)
        }
    }
}

private fun known(vararg values: Double?): Map<Nutrient, Double> =
    CORE.zip(values.toList()).mapNotNull { (n, v) -> v?.let { n to it } }.toMap()

internal fun Product.conversions(): ProductConversions? = ProductConversions(
    unit = MeasureUnit.entries.find { it.key == unit } ?: return null,
    basisQuantity = basisQuantity,
    basisUnit = MeasureUnit.entries.find { it.key == basisUnit } ?: return null,
    basisState = FoodState.entries.find { it.key == basisState } ?: return null,
    pieceWeightG = pieceWeightG,
    densityGPerMl = densityGPerMl,
    yieldRatio = yieldRatio,
    packageQuantity = packageQuantity,
)

private fun DayView.plus(entry: Entry): DayView = copy(
    entries = entries + entry,
    // "Eating out" is answered by what was logged for that meal.
    plan = plan.map {
        val answered = it.placeholderText != null && it.meal == entry.meal && it.status == PlanStatus.PENDING
        if (answered) it.copy(status = PlanStatus.REPLACED) else it
    },
    totals = totals.shifted(entry.nutrients, sign = 1),
    energySplit = energySplit.shifted(entry, sign = 1),
)

/** An unknown nutrient adds nothing to what is known (I4). */
private fun Map<String, NutrientTotal>.shifted(by: Map<String, Double?>, sign: Int) = mapValues { (n, total) ->
    by[n]?.let { total.copy(value = (total.value ?: 0.0) + sign * it) } ?: total
}

private fun com.xmglord.healthplanner.api.EnergySplit.shifted(entry: Entry, sign: Int) =
    (sign * (entry.nutrients[Nutrient.KCAL.key] ?: 0.0)).let { kcal ->
        if (entry.estimated) copy(estimated = estimated + kcal) else copy(measured = measured + kcal)
    }
