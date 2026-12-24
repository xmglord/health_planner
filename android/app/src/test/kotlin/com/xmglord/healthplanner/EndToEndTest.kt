package com.xmglord.healthplanner

import android.app.Application
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.xmglord.healthplanner.Contract.today
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.auth.Credentials
import com.xmglord.healthplanner.auth.MemoryCredentials
import com.xmglord.healthplanner.auth.SERVER
import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.auth.SignedOutException
import com.xmglord.healthplanner.auth.Tokens
import com.xmglord.healthplanner.auth.refused
import com.xmglord.healthplanner.data.PlannerDatabase
import com.xmglord.healthplanner.data.PlannerRepository
import io.ktor.client.HttpClient
import io.ktor.client.engine.android.Android
import io.ktor.client.plugins.HttpSend
import io.ktor.client.plugins.plugin
import io.ktor.http.URLProtocol
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeNotNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Runs only from scripts/phone_e2e.sh, which starts the server. Everything here is the app's own. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class EndToEndTest {
    @Test
    fun `an afternoon offline reaches the server`() {
        val address = System.getenv("E2E_SERVER")
        assumeNotNull(address)
        val http = HttpClient(Android) { expectSuccess = false }
        // The server keeps its https identity, which it insists on; only the wire is plain here.
        http.plugin(HttpSend).intercept { request ->
            request.url.protocol = URLProtocol.HTTP
            request.url.host = address!!
            request.url.port = 8000
            execute(request)
        }
        val store = MemoryCredentials(Credentials(Tokens("e2e-access", "e2e-refresh", 0)))
        val session = Session(SERVER, http, store)
        val database = Room.inMemoryDatabaseBuilder(
            ApplicationProvider.getApplicationContext(),
            PlannerDatabase::class.java,
        ).allowMainThreadQueries().build()
        val repository = PlannerRepository(database, ServerApi(SERVER, http, session), requestSync = {})

        runBlocking {
            repository.sync() // refreshes the expired token on the way
            assertFalse(store.value.tokens!!.refresh == "e2e-refresh")
            assertEquals(Contract.snapshot, repository.planner.first().snapshot)

            Contract.writes.forEach { repository.add(it) }
            // The same lunch again, as if confirmed twice: the plan has nothing left to confirm.
            val twice = (Contract.writes[0] as ConfirmMeal).copy(key = "contract-twice")
            repository.add(twice)
            val offline = repository.planner.first().snapshot!!.today()
            repository.sync()

            val after = repository.planner.first()
            val day = after.snapshot!!.today()
            assertTrue(after.waiting.isEmpty())
            assertEquals("plan_changed", after.refused.single().error.code)
            assertEquals(offline.total("kcal")!!, day.total("kcal")!!, 1e-6)
            assertEquals(offline.total("protein_g")!!, day.total("protein_g")!!, 1e-6)
            assertTrue(day.closed)
            repository.sync() // nothing new: the ETag matches
            assertEquals(day, repository.planner.first().snapshot!!.today())

            session.signOut()
            refused<SignedOutException> { repository.sync() }
        }
        database.close()
        http.close()
    }
}
