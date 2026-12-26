package com.xmglord.healthplanner.api

import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.Contract.today
import com.xmglord.healthplanner.data.withPending
import java.time.LocalDate
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class ContractTest {
    @Test
    fun `the server's snapshot is read whole`() {
        val snapshot = Contract.snapshot
        assertEquals(LocalDate.of(2030, 3, 13), snapshot.currentDay)
        assertEquals(22, snapshot.days.size)
        assertEquals("04:00", snapshot.dayCutoff)
        assertEquals(DayTypeName.STRENGTH, snapshot.today().dayType.effective)
        assertEquals(2300.0, snapshot.today().target?.kcal!!, 0.0)
        assertNotNull(snapshot.weight.summary.weightKgPerWeek)
        assertEquals(4, snapshot.shopping.items.size)
        assertNotNull(Contract.product("Egg").pieceWeightG)
    }

    /** The server's tests apply these requests; UPDATE_CONTRACT=1 rewrites them after a change. */
    @Test
    fun `the requests are the ones the server is tested with`() {
        val requests = JsonArray(
            Contract.writes.map { write ->
                val (path, body) = write.request()
                JsonObject(mapOf("path" to JsonPrimitive(path), "body" to Json.parseToJsonElement(body)))
            },
        )
        val text = PRETTY.encodeToString(JsonArray.serializer(), requests) + "\n"
        val file = Contract.folder.resolve("requests.json")
        if (Contract.updating) file.writeText(text)
        assertEquals(file.readText(), text)
    }

    @Test
    fun `a write survives the outbox`() {
        for (write in Contract.writes) {
            val stored = ServerJson.encodeToString(Write.serializer(), write)
            assertEquals(write, ServerJson.decodeFromString(Write.serializer(), stored))
        }
    }

    /** What the phone shows offline after each write is what the server answered to it. */
    @Test
    fun `offline and server agree`() {
        val answers = Json.parseToJsonElement(Contract.folder.resolve("responses.json").readText()).jsonArray
        assertEquals(Contract.writes.size, answers.size)
        for ((n, answer) in answers.withIndex()) {
            if (answer is JsonNull) continue // a purchase changes no day
            val server = ServerJson.decodeFromJsonElement(DayView.serializer(), answer)
            val phone = Contract.snapshot.withPending(Contract.writes.take(n + 1)).days.single { it.day == server.day }.sameIds(server)
            val step = Contract.writes[n].key
            for (nutrient in listOf("kcal", "protein_g", "fat_g", "carbs_g")) {
                assertEquals("$step $nutrient", server.total(nutrient)!!, phone.total(nutrient)!!, 1e-6)
            }
            assertEquals(step, server.energySplit.estimated, phone.energySplit.estimated, 1e-6)
            assertEquals(step, server.energySplit.measured, phone.energySplit.measured, 1e-6)
            assertEquals(step, server.target, phone.target)
            assertEquals(step, server.closed, phone.closed)
            assertEquals(step, server.dayType, phone.dayType)
            assertEquals(step, server.plan.associate { it.id to it.status }, phone.plan.associate { it.id to it.status })
            assertEquals(step, server.plan.associate { it.id to it.preparedQuantity }, phone.plan.associate { it.id to it.preparedQuantity })
            assertEquals(step, server.plan.associate { it.id to it.preparedG }, phone.plan.associate { it.id to it.preparedG })
            assertEquals(step, server.entries.map { it.pieces }.sortedBy { it ?: 0.0 }, phone.entries.map { it.pieces }.sortedBy { it ?: 0.0 })
            assertEquals(step, server.plan.associate { it.id to it.adjustedFrom }, phone.plan.associate { it.id to it.adjustedFrom })
            for (item in phone.plan) {
                val there = server.plan.single { it.id == item.id }
                assertEquals(step, there.quantity ?: 0.0, item.quantity ?: 0.0, 1e-6)
                assertEquals(step, there.nutrients?.get("kcal") ?: 0.0, item.nutrients?.get("kcal") ?: 0.0, 1e-6)
            }
            assertEquals(step, server.entries.mapNotNull { it.planItemId }.toSet(), phone.entries.mapNotNull { it.planItemId }.toSet())
            assertEquals(step, server.entries.map(::shown).sorted(), phone.entries.map(::shown).sorted())
            assertEquals(step, server.weighIns.map { it.weightKg to it.countsForDay }, phone.weighIns.map { it.weightKg to it.countsForDay })
        }
    }

    /** The pantry after all of it: what was eaten, bought, counted and thrown away, and what is short. */
    @Test
    fun `the pantry is the server's`() {
        val server = ServerJson.decodeFromString(Pantry.serializer(), Contract.folder.resolve("pantry.json").readText())
        val phone = Contract.snapshot.withPending(Contract.writes)
        // What was just added to the catalog has no id here until the server answers.
        val known = phone.products.map { it.id }.toSet()
        val there = server.stock.filter { it.productId in known }.sortedBy { it.productId }
        val here = phone.stock.sortedBy { it.productId }
        assertEquals(there.map { it.productId }, here.map { it.productId })
        for ((s, p) in there.zip(here)) {
            assertEquals(s.name, s.stock, p.stock, 1e-6)
            assertEquals(s.name, s.pieces ?: 0.0, p.pieces ?: 0.0, 1e-6)
            assertEquals(s.name, s.packages ?: 0.0, p.packages ?: 0.0, 1e-6)
        }
        assertEquals(server.shopping.items.map { it.productId to it.packagesToBuy }, phone.shopping.items.map { it.productId to it.packagesToBuy })
        for ((s, p) in server.shopping.items.zip(phone.shopping.items)) assertEquals(s.name, s.short, p.short, 1e-6)
    }

    @Serializable
    private data class Pantry(val stock: List<StockLevel>, val shopping: ShoppingList)

    /** A line added here takes its id from the server; until then it is known by what it says. */
    private fun DayView.sameIds(server: DayView) = copy(
        plan = plan.map { mine ->
            val theirs = server.plan.find { it.meal == mine.meal && it.productId == mine.productId && it.quantity == mine.quantity }
            if (mine.id < 0 && theirs != null) mine.copy(id = theirs.id) else mine
        },
    )

    private companion object {
        val PRETTY = Json { prettyPrint = true }
    }

    private fun shown(e: Entry) = "${e.meal} ${e.name} ${e.quantity} ${e.unit} ${e.provenance}"
}
