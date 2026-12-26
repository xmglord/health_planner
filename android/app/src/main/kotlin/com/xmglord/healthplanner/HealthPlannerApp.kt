package com.xmglord.healthplanner

import android.app.Application
import android.content.Context
import androidx.room.Room
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.auth.CredentialStore
import com.xmglord.healthplanner.auth.KeystoreCredentials
import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.data.LabelPhotos
import com.xmglord.healthplanner.data.PlannerDatabase
import com.xmglord.healthplanner.data.PlannerRepository
import com.xmglord.healthplanner.data.SyncWorker
import com.xmglord.healthplanner.data.TrainingNotes
import io.ktor.client.HttpClient
import io.ktor.client.engine.android.Android
import kotlinx.coroutines.flow.Flow

open class HealthPlannerApp : Application() {
    /** Built by hand: a handful of objects does not need a dependency framework. */
    val container: Container by lazy(::build)

    protected open fun build() = Container(this)

    override fun onCreate() {
        super.onCreate()
        SyncWorker.schedule(this)
    }
}

fun httpClient() = HttpClient(Android) {
    expectSuccess = false
    engine {
        connectTimeout = 10_000
        socketTimeout = 30_000
    }
}

class Container(
    context: Context,
    http: HttpClient = httpClient(),
    credentials: CredentialStore = KeystoreCredentials(context),
) {
    private val database =
        Room.databaseBuilder(context, PlannerDatabase::class.java, "planner.db").build()

    val requestSync: () -> Unit = { SyncWorker.request(context) }
    val syncing: Flow<Boolean> = SyncWorker.running(context)
    val session = Session(BuildConfig.SERVER, http, credentials)
    val api = ServerApi(BuildConfig.SERVER, http, session)
    val labelPhotos = LabelPhotos(context)
    val trainingNotes = TrainingNotes(context)
    val repository = PlannerRepository(
        database = database,
        api = api,
        requestSync = requestSync,
    )
}
