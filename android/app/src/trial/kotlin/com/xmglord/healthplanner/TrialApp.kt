package com.xmglord.healthplanner

import com.xmglord.healthplanner.auth.CredentialStore
import com.xmglord.healthplanner.auth.Credentials
import com.xmglord.healthplanner.auth.KeystoreCredentials
import com.xmglord.healthplanner.auth.Tokens
import io.ktor.client.plugins.HttpSend
import io.ktor.client.plugins.plugin
import io.ktor.http.URLProtocol

/**
 * The app as it is, already signed in to the test server on the machine that runs the emulator
 * (tests/phone_server.py). The server keeps its https identity; only the wire is plain.
 */
class TrialApp : HealthPlannerApp() {
    override fun build(): Container {
        val http = httpClient()
        http.plugin(HttpSend).intercept { request ->
            request.url.protocol = URLProtocol.HTTP
            request.url.host = "127.0.0.1" // `adb reverse` takes it to the server; Android 17 blocks 10.0.2.2
            request.url.port = 8000
            execute(request)
        }
        return Container(this, http, SignedIn(KeystoreCredentials(this)))
    }
}

private class SignedIn(private val store: CredentialStore) : CredentialStore by store {
    override fun read(): Credentials = store.read().takeIf { it != Credentials() }
        ?: Credentials(Tokens("e2e-access", "e2e-refresh", 0))
}
