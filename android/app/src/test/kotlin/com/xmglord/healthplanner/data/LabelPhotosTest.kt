package com.xmglord.healthplanner.data

import android.app.Application
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import com.xmglord.healthplanner.Contract
import com.xmglord.healthplanner.api.LabelResult
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.auth.Credentials
import com.xmglord.healthplanner.auth.MemoryCredentials
import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.auth.Tokens
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.OutgoingContent
import java.io.File
import java.io.IOException
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A label's photo on the phone and on its way to the reader (requirements R9.25, R9.28). */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class LabelPhotosTest {
    private val context: Application = ApplicationProvider.getApplicationContext()
    private val photos = LabelPhotos(context)

    private fun picture(width: Int, height: Int): Uri {
        val file = File(context.cacheDir, "picked.png")
        val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        return Uri.fromFile(file)
    }

    @Test
    fun `a photo waits, smaller, with its day and meal`() = runTest {
        val kept = photos.keep(picture(4000, 3000), Contract.today.day, Meal.SNACK)
        val image = photos.bytes(kept).let { BitmapFactory.decodeByteArray(it, 0, it.size) }
        assertEquals(2400 to 1800, image.width to image.height)
        // Another start of the app finds it.
        assertEquals(listOf(kept), LabelPhotos(context).waiting.value)
        photos.drop(kept)
        assertEquals(emptyList<WaitingLabel>(), LabelPhotos(context).waiting.value)
    }

    @Test
    fun `signing out leaves no photo`() = runTest {
        photos.keep(picture(40, 30), Contract.today.day, null)
        photos.clear()
        assertTrue(photos.waiting.value.isEmpty())
    }

    @Test
    fun `what is not a picture is said, not sent`() = runTest {
        val file = File(context.cacheDir, "notes.txt").apply { writeText("no picture") }
        val failure = runCatching { photos.keep(Uri.fromFile(file), Contract.today.day, null) }.exceptionOrNull()
        assertTrue("$failure", failure is IOException)
    }

    private fun api(status: HttpStatusCode, answer: String): ServerApi {
        val http = HttpClient(
            MockEngine { request ->
                assertEquals("/api/v1/read_label", request.url.encodedPath)
                assertEquals("image/jpeg", (request.body as OutgoingContent.ByteArrayContent).contentType.toString())
                respond(answer, status)
            },
        ) { expectSuccess = false }
        val signedIn = MemoryCredentials(Credentials(Tokens("token", "refresh", Long.MAX_VALUE)))
        return ServerApi("https://example.test", http, Session("https://example.test", http, signedIn))
    }

    @Test
    fun `the reader's answers are told apart`() = runTest {
        val jpeg = byteArrayOf(1)
        val read = api(HttpStatusCode.OK, """{"name":null,"basis_quantity":30.0,"basis_unit":"g","kcal":99.0}""").readLabel(jpeg)
        assertEquals(99.0, (read as LabelResult.Read).reading.kcal!!, 0.0)
        val busy = api(HttpStatusCode.ServiceUnavailable, """{"code":"reader_unavailable","message":"x"}""").readLabel(jpeg)
        assertEquals(LabelResult.Refused("reader_unavailable"), busy)
        val proxy = runCatching { api(HttpStatusCode.BadGateway, "<html>").readLabel(jpeg) }.exceptionOrNull()
        assertTrue("$proxy", proxy is IOException)
    }
}
