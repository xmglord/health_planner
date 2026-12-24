package com.xmglord.healthplanner.auth

import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.respondError
import io.ktor.client.request.forms.FormDataContent
import io.ktor.http.HttpStatusCode
import io.ktor.http.Parameters
import io.ktor.http.Url
import java.io.IOException
import java.security.MessageDigest
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import java.util.Base64
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

const val SERVER = "https://health.example.test"

class MemoryCredentials(var value: Credentials = Credentials()) : CredentialStore {
    override fun read() = value
    override fun write(credentials: Credentials) {
        value = credentials
    }
}

/** assertThrows for a suspending call. */
suspend inline fun <reified E : Exception> refused(call: suspend () -> Unit) {
    try {
        call()
    } catch (e: Exception) {
        if (e is E) return
        throw e
    }
    fail("expected ${E::class.simpleName}")
}

class SessionTest {
    private val now = Instant.parse("2030-03-13T20:15:00Z")
    private val store = MemoryCredentials()
    private val requests = mutableListOf<Pair<String, Parameters>>()
    private var answer = HttpStatusCode.OK
    private var issued = 0
    private val session = Session(
        SERVER,
        HttpClient(
            MockEngine { request ->
                requests += request.url.encodedPath to (request.body as FormDataContent).formData
                if (answer == HttpStatusCode.OK) {
                    issued++
                    respond("""{"access_token":"a$issued","refresh_token":"r$issued","expires_in":3600,"scope":"health"}""")
                } else {
                    respondError(answer)
                }
            },
        ),
        store,
        Clock.fixed(now, ZoneOffset.UTC),
    )

    private fun signedInUntil(seconds: Long) {
        store.value = Credentials(Tokens("old", "old-refresh", now.epochSecond + seconds))
    }

    @Test
    fun `signing in proves it started here`() = runTest {
        val asked = Url(session.begin()).parameters
        assertEquals("$SERVER/clients/android.json", asked["client_id"])
        assertEquals("S256", asked["code_challenge_method"])
        assertFalse(session.signedIn.value)

        session.finish("$SERVER/app/callback?code=c1&state=${asked["state"]}&iss=$SERVER")

        val (path, form) = requests.single()
        assertEquals("/token", path)
        assertEquals("c1", form["code"])
        val digest = MessageDigest.getInstance("SHA-256").digest(form["code_verifier"]!!.toByteArray())
        assertEquals(asked["code_challenge"], Base64.getUrlEncoder().withoutPadding().encodeToString(digest))
        assertTrue(session.signedIn.value)
        assertEquals("a1", session.accessToken())
        assertNull(store.value.pending)
    }

    @Test
    fun `a link that is not the answer is ignored and the sign-in goes on`() = runTest {
        val state = Url(session.begin()).parameters["state"]
        for (link in listOf("code=evil&state=other&iss=$SERVER", "code=evil")) {
            refused<SignInException> { session.finish("$SERVER/app/callback?$link") }
        }
        session.finish("$SERVER/app/callback?code=c1&state=$state&iss=$SERVER")
        assertTrue(session.signedIn.value)
    }

    @Test
    fun `an answer from another server is refused`() = runTest {
        val state = Url(session.begin()).parameters["state"]
        refused<SignInException> {
            session.finish("$SERVER/app/callback?code=c&state=$state&iss=https://other.example.test")
        }
        assertTrue(requests.isEmpty())
    }

    @Test
    fun `a token about to expire is refreshed once for everyone who waits`() = runTest {
        signedInUntil(30)
        val tokens = List(5) { async { session.accessToken() } }.awaitAll()
        assertEquals(List(5) { "a1" }, tokens)
        assertEquals("old-refresh", requests.single().second["refresh_token"])
    }

    @Test
    fun `a token the server rejected is replaced even if it looks fresh`() = runTest {
        signedInUntil(3000)
        assertEquals("old", session.accessToken())
        assertEquals("a1", session.accessToken(rejected = "old"))
        assertEquals("a1", session.accessToken(rejected = "old")) // someone else already replaced it
    }

    @Test
    fun `a refused refresh signs out, an unreachable server does not`() = runTest {
        signedInUntil(0)
        answer = HttpStatusCode.ServiceUnavailable
        refused<IOException> { session.accessToken() }
        assertEquals("old-refresh", store.value.tokens?.refresh)
        answer = HttpStatusCode.BadRequest
        refused<SignedOutException> { session.accessToken() }
        assertNull(store.value.tokens)
        assertFalse(session.signedIn.value)
    }

    @Test
    fun `signing out revokes the tokens`() = runTest {
        signedInUntil(3000)
        session.signOut()
        assertEquals("/revoke" to "old-refresh", requests.single().let { it.first to it.second["token"] })
        assertNull(store.value.tokens)
    }
}
