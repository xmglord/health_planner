package com.xmglord.healthplanner.data

import android.app.Application
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.Contract.today
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.auth.Credentials
import com.xmglord.healthplanner.auth.MemoryCredentials
import com.xmglord.healthplanner.auth.SERVER
import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.auth.SignedOutException
import com.xmglord.healthplanner.auth.Tokens
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.MockRequestHandleScope
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.respondError
import io.ktor.client.engine.mock.toByteArray
import io.ktor.client.request.HttpRequestData
import io.ktor.client.request.HttpResponseData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import java.io.IOException
import java.time.Clock
import java.time.ZoneOffset
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** The outbox against a server that fails in every way a phone meets. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class PlannerRepositoryTest {
    private val database = Room.inMemoryDatabaseBuilder(
        ApplicationProvider.getApplicationContext(),
        PlannerDatabase::class.java,
    ).allowMainThreadQueries().build()
    private val store = MemoryCredentials(
        Credentials(Tokens("access", "refresh", Contract.now.epochSecond + 3600)),
    )
    private val clock = Clock.fixed(Contract.now, ZoneOffset.UTC)
    private val calls = mutableListOf<String>()
    private var syncRequests = 0

    /** By path, what the server does next; by default it accepts everything. */
    private var server: suspend MockRequestHandleScope.(HttpRequestData) -> HttpResponseData = { accept(it) }

    private val http = HttpClient(
        MockEngine { request ->
            calls += request.url.encodedPath.substringAfterLast('/')
            server(request)
        },
    )
    private val session = Session(SERVER, http, store, clock)
    private val repository = PlannerRepository(
        database,
        ServerApi(SERVER, http, session),
        requestSync = { syncRequests++ },
        clock = clock,
        computation = Dispatchers.Unconfined,
    )

    private val answers = Json.parseToJsonElement(Contract.folder.resolve("responses.json").readText()).jsonArray

    private suspend fun MockRequestHandleScope.accept(request: HttpRequestData): HttpResponseData {
        if (request.url.encodedPath.endsWith("snapshot")) {
            if (request.headers[HttpHeaders.IfNoneMatch] == ETAG) return respond("", HttpStatusCode.NotModified)
            return respond(Contract.snapshotText, headers = headersOf(HttpHeaders.ETag, ETAG))
        }
        val body = request.body.toByteArray().decodeToString()
        val n = Contract.writes.indexOfFirst { it.key in body }
        return respond("""{"warnings":[],"day":${if (n < 0) null else answers[n]}}""")
    }

    private fun state() = runBlocking { repository.planner.first() }

    @After
    fun close() = database.close()

    @Test
    fun `the first sync fills the phone and the next one asks only for news`() = runBlocking {
        assertNull(state().snapshot)
        repository.sync()
        assertEquals(Contract.snapshot, state().snapshot)
        repository.sync()
        assertEquals(Contract.snapshot, state().snapshot)
        assertEquals(listOf("snapshot", "snapshot"), calls)
    }

    @Test
    fun `offline, a write shows at once and waits`() = runBlocking {
        repository.sync()
        server = { throw IOException("no network") }
        repository.add(Contract.writes[0])
        assertEquals(1, syncRequests)
        assertThrows(IOException::class.java) { runBlocking { repository.sync() } }
        val state = state()
        assertEquals(1, state.waiting.size)
        assertTrue(state.snapshot!!.today().provisional)
        assertTrue(state.snapshot.today().total("kcal")!! > Contract.today.total("kcal")!!)
    }

    @Test
    fun `writes go in order and the totals do not move when the server answers`() = runBlocking {
        repository.sync()
        Contract.writes.forEach { repository.add(it) }
        val offline = state().snapshot!!.today()
        calls.clear()
        server = { if (it.url.encodedPath.endsWith("snapshot")) respondError(HttpStatusCode.BadGateway) else accept(it) }
        assertThrows(IOException::class.java) { runBlocking { repository.sync() } }
        assertEquals(
            listOf(
                "confirm_meal", "log_intake", "correct_entry", "adjust_plan", "prepare_meal",
                "confirm_meal", "correct_entry", "weigh_in", "correct_weigh_in",
                "add_product", "add_product", "update_day", "purchase", "change_meal", "update_day",
                "recount", "stock_out", "stock_out", "save_training_week", "log_intake", "retire_product",
                "save_rule", "save_rule", "change_rule", "change_rule", "save_week", "snapshot",
            ),
            calls,
        )
        val synced = state()
        assertTrue(synced.waiting.isEmpty())
        assertFalse(synced.snapshot!!.today().provisional)
        assertEquals(offline.total("kcal")!!, synced.snapshot.today().total("kcal")!!, 1e-6)
        assertTrue(synced.snapshot.today().closed)
    }

    @Test
    fun `an answer lost on the way is asked for again with the same key`() = runBlocking {
        repository.sync()
        repository.add(Contract.writes[0])
        val bodies = mutableListOf<String>()
        server = {
            bodies += it.body.toByteArray().decodeToString()
            throw IOException("connection reset")
        }
        repeat(2) { assertThrows(IOException::class.java) { runBlocking { repository.sync() } } }
        assertEquals(2, bodies.size)
        assertEquals(bodies[0], bodies[1])
        server = { accept(it) }
        repository.sync()
        assertTrue(state().waiting.isEmpty())
    }

    @Test
    fun `a refused write steps aside and the rest go on`() = runBlocking {
        repository.sync()
        repository.add(Contract.writes[0])
        repository.add(LogWeighIn("weigh-in-01", Contract.now, 63.0))
        server = {
            if (it.url.encodedPath.endsWith("confirm_meal")) {
                respond("""{"code":"plan_changed","message":"not the one shown"}""", HttpStatusCode.Conflict)
            } else {
                accept(it)
            }
        }
        repository.sync()
        val refusal = state().refused.single()
        assertEquals("plan_changed", refusal.error.code)
        assertEquals(Contract.writes[0], refusal.write)
        assertTrue(state().waiting.isEmpty())
        assertFalse("a refused write is not shown as eaten", state().snapshot!!.today().provisional)

        repository.retry(refusal.write.key)
        assertEquals(1, state().waiting.size)
        repository.drop(refusal.write.key)
        assertTrue(state().waiting.isEmpty() && state().refused.isEmpty())
    }

    @Test
    fun `an expired sign-in keeps the outbox for later`() = runBlocking {
        repository.sync()
        repository.add(Contract.writes[0])
        server = { respondError(HttpStatusCode.Unauthorized) }
        assertThrows(SignedOutException::class.java) { runBlocking { repository.sync() } }
        assertFalse(session.signedIn.value)
        assertEquals(1, state().waiting.size)
    }

    @Test
    fun `what is taken off the list comes back when its amount changes`() = runBlocking {
        repository.sync()
        val item = state().snapshot!!.shopping.items.first()
        repository.hide(item)
        assertFalse(state().snapshot!!.shopping.items.any { it.productId == item.productId })
        assertEquals(1, state().hidden)
        repository.hide(item.copy(short = item.short + 1)) // it was hidden for another amount
        assertTrue(item in state().snapshot!!.shopping.items)
        repository.hide(item)
        repository.showHidden()
        assertEquals(0, state().hidden)
    }

    @Test
    fun `a weight still on the phone is corrected there`() = runBlocking {
        repository.sync()
        repository.add(LogWeighIn("weigh-in-01", Contract.now, 36.4))
        repository.correctPendingWeighIn("weigh-in-01", BodyFigures(63.4), "weigh-in-02")
        assertEquals(LogWeighIn("weigh-in-02", Contract.now, 63.4), state().waiting.single())
        repository.correctPendingWeighIn("weigh-in-02", null, "weigh-in-03")
        assertTrue(state().waiting.isEmpty())
    }

    @Test
    fun `forgetting leaves nothing on the phone`() = runBlocking {
        repository.sync()
        repository.add(Contract.writes[0])
        repository.forget()
        assertEquals(Planner(null, null, emptyList(), emptyList()), state())
    }

    private companion object {
        const val ETAG = "\"v1\""
    }
}
