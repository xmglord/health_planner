package com.xmglord.healthplanner

import android.app.Application
import android.content.Context
import androidx.room.Room
import com.xmglord.healthplanner.api.ServerApi
import com.xmglord.healthplanner.auth.KeystoreCredentials
import com.xmglord.healthplanner.auth.Session
import com.xmglord.healthplanner.data.LabelPhotos
import com.xmglord.healthplanner.data.PlannerDatabase
import com.xmglord.healthplanner.data.PlannerRepository
import com.xmglord.healthplanner.data.SyncWorker
import io.ktor.client.HttpClient
import io.ktor.client.engine.android.Android
import kotlinx.coroutines.flow.Flow

class HealthPlannerApp : Application() {
    /** Built by hand: a handful of objects does not need a dependency framework. */
    val container: Container by lazy { Container(this) }

    override fun onCreate() {
        super.onCreate()
        SyncWorker.schedule(this)
    }
}

class Container(context: Context) {
    private val http = HttpClient(Android) {
        expectSuccess = false
        engine {
            connectTimeout = 10_000
            socketTimeout = 30_000
        }
    }
    private val database =
        Room.databaseBuilder(context, PlannerDatabase::class.java, "planner.db").build()

    val requestSync: () -> Unit = { SyncWorker.request(context) }
    val syncing: Flow<Boolean> = SyncWorker.running(context)
    val session = Session(BuildConfig.SERVER, http, KeystoreCredentials(context))
    val api = ServerApi(BuildConfig.SERVER, http, session)
    val labelPhotos = LabelPhotos(context)
    val repository = PlannerRepository(
        database = database,
        api = api,
        requestSync = requestSync,
    )
}
