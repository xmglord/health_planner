package com.xmglord.healthplanner.data

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.xmglord.healthplanner.HealthPlannerApp
import com.xmglord.healthplanner.auth.SignedOutException
import java.io.IOException
import java.time.Duration
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

/** Runs [PlannerRepository.sync] when there is a network, and again later when it fails. */
class SyncWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = try {
        (applicationContext as HealthPlannerApp).container.repository.sync()
        Result.success()
    } catch (_: SignedOutException) {
        Result.success() // the screen asks the user to sign in, which syncs again
    } catch (_: IOException) {
        Result.retry()
    }

    companion object {
        private const val NOW = "sync"
        private const val REGULARLY = "sync_regularly"
        private val ONLINE = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        /**
         * Replacing skips the backoff of a waiting run: the user just did something. Cancelling one
         * in the middle of a write is safe, since the next run repeats it with the same key.
         */
        fun request(context: Context) {
            val work = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(ONLINE)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, Duration.ofSeconds(15))
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, work)
        }

        fun running(context: Context): Flow<Boolean> =
            WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(NOW)
                .map { runs -> runs.any { it.state == WorkInfo.State.RUNNING } }

        /** Keeps tomorrow's plan on the phone even when the app is not opened. */
        fun schedule(context: Context) {
            val work = PeriodicWorkRequestBuilder<SyncWorker>(Duration.ofHours(6)).setConstraints(ONLINE).build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(REGULARLY, ExistingPeriodicWorkPolicy.KEEP, work)
        }
    }
}
