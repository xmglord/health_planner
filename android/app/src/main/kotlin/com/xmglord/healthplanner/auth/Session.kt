package com.xmglord.healthplanner.auth

import io.ktor.client.HttpClient
import io.ktor.client.request.forms.submitForm
import io.ktor.client.statement.bodyAsText
import io.ktor.http.HttpStatusCode
import io.ktor.http.Parameters
import io.ktor.http.URLBuilder
import io.ktor.http.Url
import io.ktor.http.isSuccess
import java.io.IOException
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Clock
import java.util.Base64
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** Nobody is signed in, or the server no longer accepts this sign-in: only the user can fix it. */
class SignedOutException : Exception("signed out")

class SignInException(message: String) : Exception(message)

@Serializable
data class Tokens(val access: String, val refresh: String, val expiresAt: Long)

/** A sign-in the browser has not come back from yet. */
@Serializable
data class PendingSignIn(val state: String, val verifier: String)

@Serializable
data class Credentials(val tokens: Tokens? = null, val pending: PendingSignIn? = null)

/** Where the credentials rest. See [KeystoreCredentials]. */
interface CredentialStore {
    fun read(): Credentials
    fun write(credentials: Credentials)
}

/**
 * The app's sign-in with the server's own authorization server (ADR 0005, ADR 0009): authorization
 * code with PKCE in the browser, then rotating refresh tokens.
 */
class Session(
    private val server: String,
    private val http: HttpClient,
    private val store: CredentialStore,
    private val clock: Clock = Clock.systemUTC(),
) {
    private val clientId = "$server/clients/android.json"
    private val redirect = "$server/app/callback"
    private val mutex = Mutex()
    private val state = MutableStateFlow(store.read().tokens != null)

    val signedIn: StateFlow<Boolean> = state

    /** The address to open in the browser. */
    fun begin(): String {
        val pending = PendingSignIn(state = random(), verifier = random())
        store.write(store.read().copy(pending = pending))
        val challenge = Base64.getUrlEncoder().withoutPadding()
            .encodeToString(MessageDigest.getInstance("SHA-256").digest(pending.verifier.toByteArray()))
        return URLBuilder("$server/authorize").apply {
            parameters.append("response_type", "code")
            parameters.append("client_id", clientId)
            parameters.append("redirect_uri", redirect)
            parameters.append("scope", "health")
            parameters.append("resource", "$server/mcp")
            parameters.append("state", pending.state)
            parameters.append("code_challenge", challenge)
            parameters.append("code_challenge_method", "S256")
        }.buildString()
    }

    /** Finish with the link the browser opened the app with. */
    suspend fun finish(link: String) = mutex.withLock {
        val answer = Url(link).parameters
        val pending = store.read().pending ?: throw SignInException("no sign-in was started")
        // A link that is not the answer to this sign-in does not end it: any app can send one.
        if (answer["state"] != pending.state) throw SignInException("the answer is not for this sign-in")
        store.write(store.read().copy(pending = null))
        if (answer["iss"] != server) throw SignInException("the answer comes from another server")
        val code = answer["code"] ?: throw SignInException(answer["error"] ?: "no code in the answer")
        val issued = request(
            "grant_type" to "authorization_code",
            "code" to code,
            "redirect_uri" to redirect,
            "code_verifier" to pending.verifier,
        ) ?: throw SignInException("the server did not accept the code")
        save(issued)
    }

    /** A usable access token, refreshed when it is about to expire or [rejected] by the server. */
    suspend fun accessToken(rejected: String? = null): String = mutex.withLock {
        val tokens = store.read().tokens ?: throw SignedOutException()
        val fresh = clock.instant().epochSecond < tokens.expiresAt - MARGIN_S
        if (fresh && tokens.access != rejected) return tokens.access
        val issued = request("grant_type" to "refresh_token", "refresh_token" to tokens.refresh)
        if (issued == null) {
            store.write(Credentials())
            state.value = false
            throw SignedOutException()
        }
        save(issued)
    }

    /** Forget this phone here and, when it can be reached, on the server. */
    suspend fun signOut() = mutex.withLock {
        val tokens = store.read().tokens
        store.write(Credentials())
        state.value = false
        if (tokens != null) {
            try {
                http.submitForm(
                    "$server/revoke",
                    Parameters.build {
                        append("token", tokens.refresh)
                        append("client_id", clientId)
                    },
                )
            } catch (_: IOException) {
                // Offline: the tokens are gone from the phone, and the server's expire unused.
            }
        }
    }

    private fun save(issued: Issued): String {
        val tokens = Tokens(issued.access, issued.refresh, clock.instant().epochSecond + issued.expiresIn)
        store.write(Credentials(tokens))
        state.value = true
        return tokens.access
    }

    /** New tokens, or null when the server refuses the grant. Being unreachable is an exception. */
    private suspend fun request(vararg fields: Pair<String, String>): Issued? {
        val response = http.submitForm(
            "$server/token",
            Parameters.build {
                append("client_id", clientId)
                append("resource", "$server/mcp")
                fields.forEach { (k, v) -> append(k, v) }
            },
        )
        return when {
            response.status.isSuccess() -> JSON.decodeFromString(Issued.serializer(), response.bodyAsText())
            response.status == HttpStatusCode.BadRequest || response.status == HttpStatusCode.Unauthorized -> null
            else -> throw IOException("token endpoint answered ${response.status.value}")
        }
    }

    @Serializable
    private data class Issued(
        @SerialName("access_token") val access: String,
        @SerialName("refresh_token") val refresh: String,
        @SerialName("expires_in") val expiresIn: Long,
    )

    private companion object {
        const val MARGIN_S = 60
        val JSON = Json { ignoreUnknownKeys = true }

        fun random(): String {
            val bytes = ByteArray(32).also(SecureRandom()::nextBytes)
            return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
        }
    }
}
