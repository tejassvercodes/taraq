package dev.taraq.guardian

import android.content.SharedPreferences
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import java.time.Instant
import java.util.UUID
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.json.JSONArray
import org.json.JSONObject

private val PHONE = Regex("\\+[1-9][0-9]{7,14}")
private const val FIX_LASTS = 60_000L

/** Lets the server recognise an approved contact. The key keeps anyone else from guessing the number. */
fun contactDigest(number: String, key: ByteArray): String {
    val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }
    return mac.doFinal(number.toByteArray(Charsets.US_ASCII)).joinToString("") { "%02x".format(it) }
}

/** The one drill in progress in this car. It survives a restart. */
@Entity
data class Session(
    @PrimaryKey val slot: Int = 1,
    val id: String,
    val started: Long,
    val payload: String,
    val manual: Boolean,
    val attempted: Boolean = false,
    val recorded: Boolean = false,
    val choice: String = "",
    val delivered: Boolean = false,
    val phase: String = "countdown",
    val version: Int = 0,
    val assignment: String = "unconfirmed",
    val owner: Boolean = false,
    val call: String = "",
    val updated: Long = 0,
    val journey: String = "",
    val journeySent: Boolean = false,
    val desk: String = "",
    val disputed: Boolean = false,
) {
    val ended get() = phase == "cancelled" || phase == "closed"

    fun withoutConsent(): Session {
        val body = JSONObject(payload)
        return if (body.has("sms_consent")) copy(payload = body.put("sms_consent", false).toString()) else this
    }

    companion object {
        fun begin(alert: Alert, now: Long, id: String = UUID.randomUUID().toString()): Session {
            val body = JSONObject()
                .put("incident_id", id).put("trigger_id", id).put("event_id", "initial")
                .put("source_id", "AAOS-SIM-01").put("mode", "training")
                .put("trigger", if (alert.manual) "manual_sos" else "simulated_impact")
                .put("occurred_at", Instant.ofEpochMilli(now).toString())
            // The number itself never leaves the car.
            if (alert.key != null && PHONE.matches(alert.number)) {
                body.put("sms_consent", alert.consent)
                    .put("contact_digest", contactDigest(alert.number, alert.key))
            }
            alert.scene?.takeIf { now - it.time in 0..FIX_LASTS }?.let { body.put("location", it.json(now)) }
            alert.vehicle?.let { body.put("vehicle", it) }
            return Session(id = id, started = now, payload = body.toString(), manual = alert.manual)
        }

        private fun Scene.json(now: Long) = JSONObject()
            .put("status", "fix").put("source", source).put("latitude", lat).put("longitude", lon)
            .put("accuracy_m", accuracy).put("age_at_trigger_s", (now - time) / 1000.0)
            .put("observed_at", Instant.ofEpochMilli(time).toString())
    }
}

/** The derived summary only. Raw positions never leave the car. */
fun Journey.payload(trigger: Long): String {
    fun field(value: String?) = JSONObject()
        .put("value", value ?: JSONObject.NULL).put("status", if (value == null) "unknown" else "estimated")
    return JSONObject().put("event_id", "journey").put("kind", "journey_context").put("location_revision", 1)
        .put("observed_at", Instant.ofEpochMilli(trigger - (ageSeconds * 1000).toLong()).toString())
        .put("age_at_trigger_s", ageSeconds).put("accuracy_m", last.accuracy)
        .put("supporting_observations", JSONArray(support)).put("map_version", RoadMap.VERSION)
        .put("road", field(road)).put("landmark", field(landmark)).put("travel_direction", field(direction))
        .put("carriageway", field(carriageway)).put("access", field(null)).toString()
}

@Dao
interface SessionDao {
    @Query("SELECT * FROM Session WHERE slot=1") suspend fun current(): Session?
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun save(row: Session)
    @Query("DELETE FROM Session") suspend fun clear()
}

@Database(entities = [Session::class], version = 2, exportSchema = false)
abstract class LocalStore : RoomDatabase() {
    abstract fun dao(): SessionDao
}

/** Keeps a drill that was saved by the first build. */
val Upgrade = object : Migration(1, 2) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE Session ADD COLUMN journey TEXT NOT NULL DEFAULT ''")
        db.execSQL("ALTER TABLE Session ADD COLUMN journeySent INTEGER NOT NULL DEFAULT 0")
        db.execSQL("ALTER TABLE Session ADD COLUMN desk TEXT NOT NULL DEFAULT ''")
        db.execSQL("ALTER TABLE Session ADD COLUMN disputed INTEGER NOT NULL DEFAULT 0")
    }
}

class SavedSession(private val dao: SessionDao, private val prefs: SharedPreferences) : SessionStore {
    override suspend fun load() = dao.current()
    override suspend fun save(session: Session) = dao.save(session)
    override suspend fun clear() = dao.clear()
    override var withdrawal: String
        get() = prefs.getString("withdraw", "").orEmpty()
        set(value) = prefs.edit().putString("withdraw", value).apply()
}
