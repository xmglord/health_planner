package com.xmglord.healthplanner.data

import androidx.room.AutoMigration
import androidx.room.ColumnInfo
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Insert
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import androidx.room.Upsert
import kotlinx.coroutines.flow.Flow

/** The last snapshot as the server sent it. It is read whole, so it is kept whole. */
@Entity(tableName = "cached_snapshot")
data class CachedSnapshot(
    val json: String,
    val etag: String?,
    @ColumnInfo(name = "fetched_at") val fetchedAt: Long,
    @PrimaryKey val id: Int = 1,
)

/** A write waiting for the server, in the order it was made. With an error, it waits for the user. */
@Entity(tableName = "outbox", indices = [Index("write_key", unique = true)])
data class OutboxRow(
    @ColumnInfo(name = "write_key") val key: String,
    val json: String,
    @ColumnInfo(name = "error_code") val errorCode: String? = null,
    @ColumnInfo(name = "error_message") val errorMessage: String? = null,
    @PrimaryKey(autoGenerate = true) val position: Long = 0,
)

/** Taken off the shopping list by hand, while the list still asks for the same amount. */
@Entity(tableName = "hidden_shopping")
data class HiddenItem(
    @PrimaryKey @ColumnInfo(name = "product_id") val productId: Int,
    val short: Double,
)

@Dao
interface PlannerDao {
    @Query("SELECT * FROM cached_snapshot WHERE id = 1")
    fun watchSnapshot(): Flow<CachedSnapshot?>

    @Query("SELECT * FROM cached_snapshot WHERE id = 1")
    suspend fun snapshot(): CachedSnapshot?

    @Upsert
    suspend fun save(snapshot: CachedSnapshot)

    @Query("SELECT * FROM outbox ORDER BY position")
    fun watchOutbox(): Flow<List<OutboxRow>>

    @Query("SELECT * FROM outbox WHERE error_code IS NULL ORDER BY position LIMIT 1")
    suspend fun next(): OutboxRow?

    @Insert
    suspend fun add(row: OutboxRow)

    @Query("UPDATE outbox SET error_code = :code, error_message = :message WHERE write_key = :key")
    suspend fun mark(key: String, code: String?, message: String?)

    @Query("DELETE FROM outbox WHERE write_key = :key")
    suspend fun remove(key: String)

    @Query("SELECT * FROM hidden_shopping")
    fun watchHidden(): Flow<List<HiddenItem>>

    @Upsert
    suspend fun hide(item: HiddenItem)

    @Query("DELETE FROM hidden_shopping")
    suspend fun clearHidden()

    @Query("SELECT * FROM outbox WHERE write_key = :key")
    suspend fun find(key: String): OutboxRow?

    @Query("DELETE FROM outbox")
    suspend fun clearOutbox()

    @Query("DELETE FROM cached_snapshot")
    suspend fun clearSnapshot()
}

@Database(
    entities = [CachedSnapshot::class, OutboxRow::class, HiddenItem::class],
    version = 2,
    autoMigrations = [AutoMigration(from = 1, to = 2)], // the outbox may hold what nobody else has
)
abstract class PlannerDatabase : RoomDatabase() {
    abstract fun dao(): PlannerDao
}
