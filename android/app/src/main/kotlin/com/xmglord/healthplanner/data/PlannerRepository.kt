package com.xmglord.healthplanner.data

import androidx.room.withTransaction
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.api.ServerError
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.Snapshot
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.api.WriteResult
import java.time.Clock
import java.time.Instant
import kotlin.math.abs
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject

/** A write the server refused: it stays until the user drops it or asks to try again. */
data class Refusal(val write: Write, val error: ServerError)

private const val SAME_AMOUNT = 0.01

/** What the screens show: the server's snapshot with the waiting writes on top. */
data class Planner(
    val snapshot: Snapshot?,
    val fetchedAt: Instant?,
    val waiting: List<Write>,
    val refused: List<Refusal>,
    /** How many things the user took off the shopping list. */
    val hidden: Int = 0,
)

/** The phone's copy of the data and the outbox (ADR 0009). The server stays the record. */
class PlannerRepository(
    private val database: PlannerDatabase,
    private val api: ServerApi,
    private val requestSync: () -> Unit,
    private val clock: Clock = Clock.systemUTC(),
    computation: CoroutineDispatcher = Dispatchers.Default,
) {
    private val dao = database.dao()
    private val syncing = Mutex()

    private val cached = dao.watchSnapshot().distinctUntilChanged().map { row ->
        row?.let { ServerJson.decodeFromString(Snapshot.serializer(), it.json) to Instant.ofEpochMilli(it.fetchedAt) }
    }

    val planner: Flow<Planner> = combine(cached, dao.watchOutbox(), dao.watchHidden()) { cache, rows, hidden ->
        val (refused, waiting) = rows.partition { it.errorCode != null }
        val writes = waiting.map { it.write() }
        val snapshot = cache?.first?.withPending(writes)
        val seen = snapshot?.shopping?.items.orEmpty().filter { item ->
            hidden.none { it.productId == item.productId && abs(it.short - item.short) < SAME_AMOUNT }
        }
        Planner(
            snapshot = snapshot?.copy(shopping = snapshot.shopping.copy(items = seen)),
            hidden = snapshot?.shopping?.items.orEmpty().size - seen.size,
            fetchedAt = cache?.second,
            waiting = writes,
            refused = refused.map { Refusal(it.write(), ServerError(it.errorCode.orEmpty(), it.errorMessage.orEmpty())) },
        )
    }.flowOn(computation)

    /** Keep a write and try to send it. It is safe on the phone once this returns. */
    suspend fun add(write: Write) {
        dao.add(OutboxRow(write.key, ServerJson.encodeToString(Write.serializer(), write)))
        requestSync()
    }

    suspend fun hide(item: ShoppingItem) = dao.hide(HiddenItem(item.productId, item.short))

    suspend fun showHidden() = dao.clearHidden()

    /** The weigh-in keeps its moment. If it was sent meanwhile, there is nothing left to replace. */
    suspend fun correctPendingWeighIn(key: String, figures: BodyFigures?, newKey: String) = syncing.withLock {
        val old = dao.find(key)?.write() ?: return@withLock
        val fixed = figures?.let { f ->
            when (old) {
                is LogWeighIn -> LogWeighIn(newKey, old.occurredAt, f.weightKg, f.fatPct, f.musclePct, f.visceralFat)
                is CorrectWeighIn -> old.copy(key = newKey, replacement = f)
                else -> null
            }
        } ?: (old as? CorrectWeighIn)?.copy(key = newKey, replacement = null)
        database.withTransaction {
            dao.remove(key)
            fixed?.let { dao.add(OutboxRow(it.key, ServerJson.encodeToString(Write.serializer(), it))) }
        }
        requestSync()
    }

    suspend fun drop(key: String) = dao.remove(key)

    suspend fun retry(key: String) {
        dao.mark(key, null, null)
        requestSync()
    }

    /** Forget everything on this phone; what the server has is untouched. */
    suspend fun forget() = syncing.withLock {
        database.withTransaction {
            dao.clearOutbox()
            dao.clearSnapshot()
            dao.clearHidden()
        }
    }

    /**
     * Send what waits, in order, then read the server again. One at a time: a snapshot read while a
     * write is in flight could show it twice. Throws IOException when the server is out of reach
     * and SignedOutException when it needs the user; both leave the rest of the outbox as it was.
     */
    suspend fun sync() = syncing.withLock {
        while (true) {
            val row = dao.next() ?: break
            when (val result = api.send(row.write())) {
                is WriteResult.Done -> database.withTransaction {
                    dao.remove(row.key)
                    result.day?.let { replaceDay(it) }
                }
                is WriteResult.Refused -> dao.mark(row.key, result.error.code, result.error.message)
            }
        }
        api.snapshot(dao.snapshot()?.etag)
            ?.let { dao.save(CachedSnapshot(it.json, it.etag, clock.millis())) }
            ?: dao.snapshot()?.let { dao.save(it.copy(fetchedAt = clock.millis())) }
        Unit
    }

    /** Put the day the server answered with in the cache, so the totals never step back. */
    private suspend fun replaceDay(day: JsonObject) {
        val cached = dao.snapshot() ?: return
        val snapshot = ServerJson.parseToJsonElement(cached.json).jsonObject
        val days = snapshot.getValue("days").jsonArray.map { if (it.jsonObject["day"] == day["day"]) day else it }
        val updated = JsonObject(snapshot + ("days" to JsonArray(days)))
        dao.save(cached.copy(json = updated.toString(), etag = null)) // no longer what the etag names
    }

    private fun OutboxRow.write(): Write = ServerJson.decodeFromString(Write.serializer(), json)
}
