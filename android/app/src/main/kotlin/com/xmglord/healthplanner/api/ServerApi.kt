package com.xmglord.healthplanner.api

import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.auth.SignedOutException
import io.ktor.client.HttpClient
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentType
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.ByteArrayContent
import io.ktor.http.content.OutgoingContent
import io.ktor.http.content.TextContent
import io.ktor.http.isSuccess
import java.io.IOException
import java.util.Locale
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

data class FreshSnapshot(val json: String, val etag: String?)

sealed interface WriteResult {
    /** [day] is the raw day as the server holds it now, or null when no day changed. */
    data class Done(val day: JsonObject?) : WriteResult

    /** The server understood it and said no: retrying the same thing cannot work. */
    data class Refused(val error: ServerError) : WriteResult
}

sealed interface LabelResult {
    data class Read(val reading: LabelReading) : LabelResult
    data class Refused(val code: String) : LabelResult
}

/** The calls of the phone's API. An [IOException] means "not now"; the outbox tries again later. */
class ServerApi(private val server: String, private val http: HttpClient, private val session: Session) {

    /** Null when nothing changed since [etag]. */
    suspend fun snapshot(etag: String?): FreshSnapshot? {
        val response = authorized { token ->
            http.get("$server/api/v1/snapshot") {
                header(HttpHeaders.Authorization, "Bearer $token")
                etag?.let { header(HttpHeaders.IfNoneMatch, it) }
            }
        }
        return when {
            response.status == HttpStatusCode.NotModified -> null
            response.status.isSuccess() -> FreshSnapshot(response.bodyAsText(), response.headers[HttpHeaders.ETag])
            else -> throw IOException("the server answered ${response.status.value}")
        }
    }

    suspend fun send(write: Write): WriteResult {
        val (path, body) = write.request()
        val response = authorized { token ->
            http.post("$server/api/v1/$path") {
                header(HttpHeaders.Authorization, "Bearer $token")
                setBody(TextContent(body, ContentType.Application.Json))
            }
        }
        val text = response.bodyAsText()
        return when {
            response.status.isSuccess() -> {
                val day = ServerJson.parseToJsonElement(text).jsonObject["day"]
                WriteResult.Done(day.takeUnless { it is JsonNull }?.jsonObject)
            }
            response.status.value in RETRY -> throw IOException("the server answered ${response.status.value}")
            else -> WriteResult.Refused(
                try {
                    ServerJson.decodeFromString(ServerError.serializer(), text)
                } catch (_: SerializationException) {
                    ServerError("http_${response.status.value}", response.status.description)
                },
            )
        }
    }

    /** Slow, and it costs: only when the user asks. It writes nothing. */
    suspend fun readLabel(jpeg: ByteArray): LabelResult {
        val response = authorized { token ->
            http.post("$server/api/v1/read_label") {
                header(HttpHeaders.Authorization, "Bearer $token")
                setBody(ByteArrayContent(jpeg, ContentType.Image.JPEG))
            }
        }
        val text = response.bodyAsText()
        return try {
            if (response.status.isSuccess()) {
                LabelResult.Read(ServerJson.decodeFromString(LabelReading.serializer(), text))
            } else {
                LabelResult.Refused(ServerJson.decodeFromString(ServerError.serializer(), text).code)
            }
        } catch (e: SerializationException) {
            throw IOException("the server answered ${response.status.value}", e)
        }
    }

    suspend fun readMeal(meal: ReadMeal) =
        read("read_meal", TextContent(ServerJson.encodeToString(ReadMeal.serializer(), meal), ContentType.Application.Json), MealReading.serializer())

    suspend fun readMenu(jpeg: ByteArray) =
        read("read_menu", ByteArrayContent(jpeg, ContentType.Image.JPEG), MenuReading.serializer())

    private suspend fun <R> read(path: String, body: OutgoingContent, answer: KSerializer<R>): PhotoResult<R> {
        val response = authorized { token ->
            http.post("$server/api/v1/$path") {
                header(HttpHeaders.Authorization, "Bearer $token")
                header(HttpHeaders.AcceptLanguage, Locale.getDefault().toLanguageTag())
                setBody(body)
            }
        }
        val text = response.bodyAsText()
        return try {
            if (response.status.isSuccess()) {
                PhotoResult.Read(ServerJson.decodeFromString(answer, text))
            } else {
                PhotoResult.Refused(ServerJson.decodeFromString(ServerError.serializer(), text).code)
            }
        } catch (e: SerializationException) {
            throw IOException("the server answered ${response.status.value}", e)
        }
    }

    /** Nothing waits in the outbox: it computes, or reaches Garmin, while the user looks. */
    suspend fun <R> training(call: TrainingCall<R>): TrainingResult<R> {
        val response = authorized { token ->
            http.post("$server/api/v1/training/${call.path}") {
                header(HttpHeaders.Authorization, "Bearer $token")
                setBody(TextContent(call.body(), ContentType.Application.Json))
            }
        }
        val text = response.bodyAsText()
        return try {
            if (response.status.isSuccess()) {
                TrainingResult.Done(ServerJson.decodeFromString(call.answer, text))
            } else {
                TrainingResult.Refused(ServerJson.decodeFromString(ServerError.serializer(), text))
            }
        } catch (e: SerializationException) {
            throw IOException("the server answered ${response.status.value}", e)
        }
    }

    /** Nothing waits in the outbox: it computes, or asks a model, while the user looks. */
    suspend fun <R> week(call: WeekCall<R>): WeekResult<R> {
        val response = authorized { token ->
            http.post("$server/api/v1/week/${call.path}") {
                header(HttpHeaders.Authorization, "Bearer $token")
                setBody(TextContent(call.body(), ContentType.Application.Json))
            }
        }
        val text = response.bodyAsText()
        return try {
            if (response.status.isSuccess()) {
                WeekResult.Done(ServerJson.decodeFromString(call.answer, text))
            } else {
                WeekResult.Refused(ServerJson.decodeFromString(ServerError.serializer(), text))
            }
        } catch (e: SerializationException) {
            throw IOException("the server answered ${response.status.value}", e)
        }
    }

    private suspend fun authorized(call: suspend (String) -> HttpResponse): HttpResponse {
        val token = session.accessToken()
        val first = call(token)
        if (first.status != HttpStatusCode.Unauthorized) return first
        val second = call(session.accessToken(rejected = token))
        if (second.status == HttpStatusCode.Unauthorized) throw SignedOutException()
        return second
    }

    private companion object {
        /** Timeouts, rate limits and server faults: the write may be fine, the moment was not. */
        val RETRY = setOf(408, 425, 429) + (500..599)
    }
}
