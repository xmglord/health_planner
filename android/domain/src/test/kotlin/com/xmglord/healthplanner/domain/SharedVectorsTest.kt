package com.xmglord.healthplanner.domain

import java.io.File
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlin.math.abs
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.double
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Assertions.fail
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory

/** The Kotlin implementation against the shared test vectors (requirements R3.1). */
class SharedVectorsTest {
    @TestFactory
    fun unitConversion() = suite("unit_conversion") { i ->
        conversion(convert(product(i.text("product")).first, quantity(i.obj("quantity"))))
    }

    @TestFactory
    fun measuredPieces() = suite("measured_pieces") { i ->
        val p = product(i.text("product")).first
        conversion(convertMeasuredPieces(p, quantity(i.obj("quantity")), i.number("pieces")))
    }

    @TestFactory
    fun dayTotal() = suite("day_total") { i ->
        val t = i.obj("target")
        val target = Target(t.number("kcal"), t.number("protein_g"), t.number("protein_g_max"))
        val r = dayTotal(i.list("entries").map { item(it.jsonObject) }, target)
        json(
            "totals" to JsonObject(
                r.totals.entries.associate { (n, v) ->
                    n.key to json("value" to num(v.value), "coverage_pct" to num(v.coveragePct))
                },
            ),
            "energy_split" to json("measured" to num(r.measuredKcal), "estimated" to num(r.estimatedKcal)),
            "remaining" to json(
                "kcal" to num(r.remainingKcal),
                "protein_g" to num(r.remainingProteinG),
                "protein_g_to_max" to num(r.remainingProteinGToMax),
            ),
            "assumptions" to JsonArray(
                r.assumptions.map { json("code" to str(it.code.code), "entry" to JsonPrimitive(it.entry)) },
            ),
        )
    }

    @TestFactory
    fun bodyProgress() = suite("body_progress") { i ->
        val averages = i["averages"]?.jsonArray?.map { it.jsonPrimitive.doubleOrNull }
        if (averages != null) {
            val pace = weeklyPace(averages).map {
                json("from" to JsonPrimitive(it.from), "to" to JsonPrimitive(it.to), "per_week" to num(it.perWeek))
            }
            return@suite json("pace" to JsonArray(pace))
        }
        fun mean(key: String) = i.obj(key).let { BodyMean(it.number("weight_kg"), it.number("fat_pct")) }
        val c = bodyChange(mean("start"), mean("end"))
        json(
            "change" to json(
                "weight_kg" to num(c.weightKg),
                "fat_kg" to num(c.fatKg),
                "lean_kg" to num(c.leanKg),
                "fat_share_pct" to num(c.fatSharePct),
            ),
        )
    }

    @TestFactory
    fun labelCheck() = suite("label_check") { i ->
        val figures = i.obj("figures").entries.associate { (key, v) ->
            Nutrient.entries.single { it.key == key } to v.jsonPrimitive.doubleOrNull
        }
        val c = labelCheck(i.number("basis_g"), figures)
        json(
            "over" to JsonArray(c.over.map { str(it.key) }),
            "energy_from_macros" to num(c.energyFromMacros),
            "mismatch" to JsonPrimitive(c.mismatch),
        )
    }

    @TestFactory
    fun planCut() = suite("plan_cut") { i ->
        val meals = i.list("meals").map { meal ->
            meal.jsonArray.map { it.jsonObject }.map { line ->
                val unit = unit(line.text("unit"))
                val (conversions, nutrients) = product(line.text("product"))
                // A gum package or a tuna package may not convert; neither is a line that can give.
                val one = try {
                    dayTotal(listOf(ProductItem(conversions, nutrients, Quantity(1.0, unit), Provenance.WEIGHED)), null)
                } catch (_: DomainException) {
                    null
                }
                PlanLine(
                    unit,
                    line.number("quantity"),
                    line.number("planned"),
                    one?.totals?.get(Nutrient.KCAL)?.value,
                    one?.totals?.get(Nutrient.PROTEIN)?.value,
                    line.getValue("optional").jsonPrimitive.boolean,
                )
            }
        }
        val r = cutPlan(i.number("excess_kcal"), meals, i.number("excess_protein_g"))
        json(
            "cuts" to JsonArray(
                r.cuts.map {
                    json(
                        "meal" to JsonPrimitive(it.meal),
                        "line" to JsonPrimitive(it.line),
                        "quantity" to num(it.quantity),
                    )
                },
            ),
            "left_kcal" to num(r.leftKcal),
            "left_protein_g" to num(r.leftProteinG),
        )
    }

    @TestFactory
    fun stock() = suite("stock") { i ->
        val list = i["shopping_list"]?.jsonObject
        if (list != null) {
            val needed = list.list("planned").map { it.jsonObject }.groupBy { it.text("product") }.toSortedMap()
            val rows = shoppingList(
                needed.map { (key, lines) ->
                    val p = product(key).first
                    val need = lines.sumOf { asStock(p, quantity(it.obj("quantity"))) }
                    Need(key, need, list.obj("on_hand").number(key), p.packageQuantity)
                },
            )
            return@suite json(
                "rows" to JsonArray(
                    rows.map {
                        json(
                            "product" to str(it.key),
                            "planned" to num(it.planned),
                            "on_hand" to num(it.onHand),
                            "short" to num(it.short),
                            "packages_to_buy" to num(it.packagesToBuy?.toDouble()),
                        )
                    },
                ),
            )
        }
        val move = i.obj("move")
        val op = move.obj("op")
        val p = product(move.text("product")).first
        val onHand = move.number("on_hand")
        fun amount(key: String) = op[key]?.let { quantity(it.jsonObject) }
        val m = when (op.text("kind")) {
            "purchase" -> purchase(p, onHand, amount("quantity")!!, amount("stated_total"))
            "recount" -> recount(p, onHand, amount("counted")!!)
            "eaten" -> eaten(p, onHand, op.number("taken"))
            else -> stockOut(p, onHand, amount("quantity"))
        }
        json(
            "movement" to num(m.movement),
            "stock" to num(m.after.stock),
            "pieces" to num(m.after.pieces),
            "packages" to num(m.after.packages),
            "warnings" to JsonArray(m.warnings.map { str(it.code) }),
        )
    }

    @TestFactory
    fun weightTrend() = suite("weight_trend") { i ->
        json("trend" to JsonArray(weightTrend(i.list("weights_kg").map { it.jsonPrimitive.doubleOrNull }).map(::num)))
    }

    @TestFactory
    fun weightAverage() = suite("weight_average") { i ->
        val values = i.list("values").map { it.jsonPrimitive.doubleOrNull }
        val window = i.getValue("window_days").jsonPrimitive.int
        fun mean(m: Mean) = json("mean" to num(m.mean), "n" to JsonPrimitive(m.n))
        json(
            "moving_average" to orError { JsonArray(movingAverage(values, window).map(::mean)) },
            "window_change" to orError {
                val c = windowChange(values, window)
                json(
                    "current" to mean(c.current),
                    "previous" to mean(c.previous),
                    "difference" to num(c.difference),
                    "per_week" to num(c.perWeek),
                )
            },
        )
    }

    @TestFactory
    fun dietDay() = suite("diet_day") { i ->
        val moment = OffsetDateTime.parse(i.text("moment")).toInstant()
        json("day" to str(dietDay(moment, ZoneId.of(i.text("time_zone")), LocalTime.parse(i.text("cutoff"))).toString()))
    }

    @TestFactory
    fun periodSummary() = suite("period_summary") { i ->
        val days = i.list("days").map { it.jsonObject }
        JsonObject(
            listOf("kcal", "protein_g").associateWith { n ->
                val s = periodSummary(days.map { DayFigure(it.numberOrNull(n), it.numberOrNull("target_$n")) })
                json(
                    "mean" to num(s.mean),
                    "target" to num(s.target),
                    "difference" to num(s.difference),
                    "n" to JsonPrimitive(s.n),
                )
            },
        )
    }

    @TestFactory
    fun trainingLoads() = suite("training_loads") { i ->
        val e = exercise(i.text("exercise"))
        val load = load(i.obj("load"))
        when (i.text("operation")) {
            "total" -> e.kg(load).let { json("kg" to num(it), "watch_kg" to num(watchKg(it))) }
            "next" -> {
                val p = i.number("p")
                checkLoadStep(p)
                val up = nextLoad(e.slots, e.bodyweight, load, p, i.numberOrNull("body_kg"))
                val shown = up?.let {
                    json("load" to loadJson(it.load), "kg" to num(it.kg), "large" to JsonPrimitive(it.large))
                }
                json("next" to (shown ?: JsonNull))
            }
            else -> lighterLoad(e.slots, e.bodyweight, load, i.number("share"))
                .let { json("load" to loadJson(it), "kg" to num(e.kg(it))) }
        }
    }

    @TestFactory
    fun trainingProgression() = suite("training_progression") { i ->
        val segments = i["segments"]?.jsonArray?.map { it.jsonObject }
        if (segments == null) {
            shown(nextPrescription(history(i), LocalDate.parse(i.text("day"))))
        } else {
            val day = LocalDate.parse(segments.first().text("day"))
            json("segments" to JsonArray(dropSetPrescription(segments.map(::history), day).map(::shown)))
        }
    }

    /** A new suite is implemented here or left to the server on purpose, never forgotten (R3.3). */
    @Test
    fun everySuiteIsAccountedFor() {
        val files = VECTORS.listFiles { f -> f.extension == "json" }!!.map { it.nameWithoutExtension }.toSet()
        assertEquals(files, IMPLEMENTED + SERVER_ONLY + CATALOGS)
    }

    private companion object {
        val VECTORS = File(System.getProperty("vectors"))
        val IMPLEMENTED = setOf(
            "unit_conversion", "measured_pieces", "day_total", "weight_trend", "weight_average",
            "diet_day", "period_summary", "training_loads", "training_progression", "plan_cut",
            "body_progress", "label_check", "stock",
        )

        /** Planning, targets and Garmin need the server's data, so the phone asks for them. */
        val SERVER_ONLY = setOf(
            "expenditure", "targets", "solver", "training_session", "training_matching",
        )
        val CATALOGS = setOf("catalog", "training_catalog")

        fun read(name: String): JsonObject =
            Json.parseToJsonElement(VECTORS.resolve("$name.json").readText()).jsonObject

        val products = read("catalog").obj("products")
        val training = read("training_catalog")

        fun suite(name: String, compute: (JsonObject) -> JsonElement): List<DynamicTest> {
            val data = read(name)
            val tolerance = data.obj("tolerance").number("abs")
            return data.list("cases").map { it.jsonObject }.map { case ->
                dynamicTest(case.text("id")) {
                    assertMatches(orError { compute(case.obj("input")) }, case.getValue("expected"), tolerance, "")
                }
            }.also { assertTrue(it.isNotEmpty(), "$name has no cases") }
        }

        fun orError(compute: () -> JsonElement): JsonElement = try {
            compute()
        } catch (e: DomainException) {
            json("error" to str(e.code.code))
        }

        /** Equal within the tolerance; lists in order; null only matches null (R3.1). */
        fun assertMatches(got: JsonElement, expected: JsonElement, tolerance: Double, path: String) {
            when (expected) {
                is JsonObject -> {
                    if (got !is JsonObject) fail<Unit>("$path: $got is not an object")
                    assertEquals(expected.keys, got.jsonObject.keys, path)
                    expected.forEach { (k, v) -> assertMatches(got.jsonObject.getValue(k), v, tolerance, "$path.$k") }
                }
                is JsonArray -> {
                    if (got !is JsonArray) fail<Unit>("$path: $got is not a list")
                    assertEquals(expected.size, got.jsonArray.size, path)
                    expected.forEachIndexed { k, v -> assertMatches(got.jsonArray[k], v, tolerance, "$path[$k]") }
                }
                is JsonPrimitive -> {
                    val want = expected.takeUnless { it.isString }?.doubleOrNull
                    val have = (got as? JsonPrimitive)?.takeUnless { it.isString }?.doubleOrNull
                    if (want == null || have == null) {
                        assertEquals(expected, got, path)
                    } else {
                        assertTrue(abs(have - want) <= tolerance, "$path: $have != $want")
                    }
                }
            }
        }

        fun JsonObject.obj(key: String): JsonObject = getValue(key).jsonObject
        fun JsonObject.list(key: String): JsonArray = getValue(key).jsonArray
        fun JsonObject.text(key: String): String = getValue(key).jsonPrimitive.content
        fun JsonObject.number(key: String): Double = getValue(key).jsonPrimitive.double
        fun JsonObject.numberOrNull(key: String): Double? = get(key)?.jsonPrimitive?.doubleOrNull
        fun json(vararg fields: Pair<String, JsonElement>): JsonObject = buildJsonObject {
            fields.forEach { (k, v) -> put(k, v) }
        }

        fun num(x: Double?): JsonElement = x?.let(::JsonPrimitive) ?: JsonNull
        fun str(x: String): JsonElement = JsonPrimitive(x)

        /** An unknown key is a refusal, as it is for the server's tools. */
        inline fun <reified T : Enum<T>> byKey(key: String, keyOf: (T) -> String): T =
            enumValues<T>().find { keyOf(it) == key }
                ?: throw DomainException(ErrorCode.INVALID_ARGUMENT, "unknown value $key")

        fun unit(key: String): MeasureUnit = byKey(key) { it.key }
        fun state(key: String): FoodState = byKey(key) { it.key }

        fun nutrients(o: JsonObject): Map<Nutrient, Double> = o.entries
            .filter { it.value !is JsonNull }
            .associate { (k, v) -> byKey<Nutrient>(k) { it.key } to v.jsonPrimitive.double }

        fun product(key: String): Pair<ProductConversions, Map<Nutrient, Double>> {
            val p = products.obj(key)
            return ProductConversions(
                unit = unit(p.text("unit")),
                basisQuantity = p.number("basis_quantity"),
                basisUnit = unit(p.text("basis_unit")),
                basisState = state(p.text("basis_state")),
                pieceWeightG = p.numberOrNull("piece_weight_g"),
                densityGPerMl = p.numberOrNull("density_g_per_ml"),
                yieldRatio = p.numberOrNull("yield_ratio"),
                packageQuantity = p.numberOrNull("package_quantity"),
            ) to nutrients(p.obj("nutrients"))
        }

        fun quantity(q: JsonObject) = Quantity(
            q.number("value"),
            unit(q.text("unit")),
            q["state"]?.jsonPrimitive?.contentOrNull?.let(::state),
        )

        fun item(e: JsonObject): Item {
            val quantity = quantity(e.obj("quantity"))
            val provenance = byKey<Provenance>(e.text("provenance")) { it.key }
            if ("product" !in e) return FreeItem(nutrients(e.obj("nutrients")), quantity, provenance)
            val (conversions, nutrients) = product(e.text("product"))
            return ProductItem(conversions, nutrients, quantity, provenance)
        }

        fun conversion(c: Conversion) = json(
            "basis_quantity" to num(c.basisQuantity),
            "mass_g" to num(c.massG),
            "stock_quantity" to num(c.stockQuantity),
            "stock_pieces" to num(c.stockPieces),
            "assumptions" to JsonArray(c.assumptions.map { str(it.code) }),
        )

        fun load(o: JsonObject): Load = o.mapValues { (_, v) -> v.jsonArray.map { it.jsonPrimitive.content } }
        fun loadJson(l: Load) = JsonObject(l.mapValues { (_, v) -> JsonArray(v.map(::str)) })

        fun implement(key: String): Implement {
            val i = training.obj("implements").obj(key)
            return Implement(
                byKey(i.text("kind")) { it.key },
                byKey(i.text("unit")) { it.key },
                i.list("loads").map { it.jsonObject }.map {
                    Part(it.text("label"), it.number("load"), it["base"]?.jsonPrimitive?.boolean ?: false)
                },
            )
        }

        fun exercise(key: String): Exercise {
            val e = training.obj("exercises").obj(key)
            return Exercise(
                key = key,
                measure = byKey(e.text("measure")) { it.key },
                rMin = e.getValue("r_min").jsonPrimitive.int,
                rMax = e.getValue("r_max").jsonPrimitive.int,
                slots = e.list("slots").map { it.jsonObject }.map {
                    val name = it.text("implement")
                    Slot(name, implement(name), it.getValue("count").jsonPrimitive.int)
                },
                bodyweight = e.getValue("bodyweight").jsonPrimitive.boolean,
                bigJump = e.getValue("big_jump").jsonPrimitive.boolean,
            )
        }

        fun history(i: JsonObject): History {
            val q = i.obj("params")
            fun param(key: String) = q.getValue(key).jsonPrimitive.int
            return History(
                rule = byKey(i.text("rule")) { it.key },
                ladder = i.list("ladder").map { exercise(it.jsonPrimitive.content) },
                params = Params(
                    p = q.number("p"),
                    sessionsToAdvance = param("sessions_to_advance"),
                    revertMargin = param("revert_margin"),
                    jumpMargin = param("jump_margin"),
                    stallExposures = param("stall_exposures"),
                    workingSets = param("working_sets"),
                    maxSets = param("max_sets"),
                ),
                exposures = i.list("exposures").map { exposure(it.jsonObject) },
                held = i["hold"]?.jsonPrimitive?.boolean ?: false,
                start = i["start"]?.jsonObject?.let { Start(exercise(it.text("exercise")), load(it.obj("load"))) },
                bodyKg = i.numberOrNull("body_kg"),
            )
        }

        fun exposure(x: JsonObject) = Exposure(
            day = LocalDate.parse(x.text("day")),
            exercise = exercise(x.text("exercise")),
            kind = byKey(x.text("kind")) { it.key },
            load = load(x.obj("load")),
            sets = x.list("sets").map { it.jsonObject }.map {
                DoneSet(it.getValue("round").jsonPrimitive.int, it.number("value"), it["load"]?.jsonObject?.let(::load))
            },
            targets = x["targets"]?.jsonArray?.map { it.jsonPrimitive.double }.orEmpty(),
        )

        fun shown(p: Prescription) = json(
            "outcome" to str(p.outcome.key),
            "exercise" to str(p.exercise.key),
            "load" to loadJson(p.load),
            "load_kg" to num(p.loadKg),
            "targets" to JsonArray(p.targets.map(::num)),
            "flags" to JsonArray(p.flags.map { str(it.key) }),
        )
    }
}
