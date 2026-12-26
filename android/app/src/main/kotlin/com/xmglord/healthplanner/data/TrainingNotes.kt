package com.xmglord.healthplanner.data

import android.content.Context
import com.xmglord.healthplanner.api.ServerJson
import com.xmglord.healthplanner.api.SetNote
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import kotlinx.serialization.Serializable

/** The session under way: where the user is, and the repetitions in reserve told in the rests. */
@Serializable
data class Notes(
    val sessionId: Int,
    val at: Int = 0,
    /** All its sets went by: what is left is on the watch. */
    val finished: Boolean = false,
    val rir: List<SetNote> = emptyList(),
) {
    fun of(track: String, number: Int): Double? = rir.find { it.exercise == track && it.number == number }?.rir

    /** Without a [value], what was said of the set is taken back. */
    fun with(track: String, number: Int, value: Double?): Notes = copy(
        rir = rir.filterNot { it.exercise == track && it.number == number } +
            listOfNotNull(value?.let { SetNote(track, number, it) }),
    )
}

/** Kept on this phone until the session is stored with them: nobody else has them. */
class TrainingNotes(context: Context) {
    private val file = File(context.filesDir, "training_notes.json")
    private val writing = Mutex()
    private val state = MutableStateFlow(read())
    val notes: StateFlow<Notes?> = state

    /** Seen at once, and on disk in the order it was changed. */
    suspend fun set(value: Notes?) {
        state.value = value
        writing.withLock {
            withContext(Dispatchers.IO) {
                val now = state.value
                if (now == null) {
                    file.delete()
                } else {
                    val next = File(file.path + ".new")
                    next.writeText(ServerJson.encodeToString(Notes.serializer(), now))
                    next.renameTo(file)
                }
            }
        }
    }

    private fun read(): Notes? = try {
        if (file.exists()) ServerJson.decodeFromString(Notes.serializer(), file.readText()) else null
    } catch (_: SerializationException) {
        null
    }
}
