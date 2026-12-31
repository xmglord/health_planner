package com.xmglord.healthplanner.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import androidx.core.content.FileProvider
import com.xmglord.healthplanner.api.Meal
import java.io.ByteArrayOutputStream
import java.io.File
import java.time.LocalDate
import kotlin.math.max
import kotlin.math.roundToInt
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext

/** The longest side the reader uses; small print needs most of it. */
private const val LONG_EDGE = 2400
private const val QUALITY = 85
private const val NO_MEAL = "any"

/** A photo still to be read, and the day and meal it was taken for. */
data class WaitingLabel(val file: String, val day: LocalDate, val meal: Meal?)

/** Label photos, kept in the app's own storage only until they are read. */
class LabelPhotos(private val context: Context) {
    private val folder = File(context.filesDir, "labels")
    private val shot = File(context.cacheDir, "photos/shot.jpg")
    private val found = MutableStateFlow(list())

    /** The oldest first. */
    val waiting: StateFlow<List<WaitingLabel>> = found

    /** Where the camera leaves its picture. */
    fun target(): Uri {
        shot.parentFile?.mkdirs()
        return FileProvider.getUriForFile(context, "${context.packageName}.photos", shot)
    }

    /** Upright, no larger than what is read, and without the place and time a camera writes in it. */
    suspend fun jpeg(photo: Uri, longEdge: Int = LONG_EDGE): ByteArray = withContext(Dispatchers.IO) {
        val source = ImageDecoder.createSource(context.contentResolver, photo)
        val bitmap = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val scale = longEdge.toDouble() / max(info.size.width, info.size.height)
            if (scale < 1) {
                decoder.setTargetSize((info.size.width * scale).roundToInt(), (info.size.height * scale).roundToInt())
            }
        }
        ByteArrayOutputStream().use {
            bitmap.compress(Bitmap.CompressFormat.JPEG, QUALITY, it)
            shot.delete()
            it.toByteArray()
        }
    }

    suspend fun keep(photo: Uri, day: LocalDate, meal: Meal?): WaitingLabel = withContext(Dispatchers.IO) {
        val jpeg = jpeg(photo)
        folder.mkdirs()
        val file = File(folder, "${System.currentTimeMillis()}_${day}_${meal?.name ?: NO_MEAL}.jpg")
        file.writeBytes(jpeg)
        found.value = list()
        WaitingLabel(file.name, day, meal)
    }

    suspend fun bytes(label: WaitingLabel): ByteArray =
        withContext(Dispatchers.IO) { File(folder, label.file).readBytes() }

    suspend fun drop(label: WaitingLabel) = withContext(Dispatchers.IO) {
        File(folder, label.file).delete()
        found.value = list()
    }

    suspend fun clear() = withContext(Dispatchers.IO) {
        folder.deleteRecursively()
        shot.delete()
        found.value = list()
    }

    private fun list(): List<WaitingLabel> = folder.list().orEmpty().sorted().mapNotNull { name ->
        val (_, day, meal) = name.removeSuffix(".jpg").split("_", limit = 3).takeIf { it.size == 3 } ?: return@mapNotNull null
        WaitingLabel(name, LocalDate.parse(day), Meal.entries.find { it.name == meal })
    }
}
