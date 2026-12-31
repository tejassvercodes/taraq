package dev.taraq.guardian

import android.content.Context
import android.location.Location
import androidx.room.*
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.TimeUnit

// One durable in-progress drill per simulated head unit.
@Entity
data class Session(
    @PrimaryKey val slot: Int = 1,
    val id: String, val started: Long, val payload: String,
    val manual: Boolean, val attempted: Boolean = false, val recorded: Boolean = false,
    val choice: String = "", val delivered: Boolean = false,
    val phase: String = "countdown", val version: Int = 0,
    val assignment: String = "unconfirmed", val owner: Boolean = false,
    val call: String = "", val updated: Long = 0,
    val journey: String = "", val journeySent: Boolean = false,
    val desk: String = "", val disputed: Boolean = false
) {
    companion object {
        fun begin(manual: Boolean, fix: Location?, contactNumber: String = "", consent:Boolean=false): Session {
            val id = UUID.randomUUID().toString()
            val now = System.currentTimeMillis()
            val json = JSONObject().put("incident_id", id).put("source_id","AAOS-SIM-01")
                .put("mode","training").put("event_id","initial").put("trigger_id",id)
                .put("trigger", if (manual) "manual_sos" else "simulated_impact")
                .put("occurred_at", Instant.ofEpochMilli(now).toString())
            if (Regex("\\+[1-9][0-9]{7,14}").matches(contactNumber)) {
                val digest = MessageDigest.getInstance("SHA-256").digest(contactNumber.toByteArray(Charsets.US_ASCII))
                json.put("sms_consent",consent)
                json.put("contact_digest", digest.joinToString("") { "%02x".format(it.toInt() and 0xff) })
            }
            if (fix != null && fix.hasAccuracy() && now - fix.time in 0..60000L) {
                json.put("location", JSONObject().put("status","fix").put("source",fix.provider?.takeIf{it=="simulator"}?:"android")
                    .put("latitude",fix.latitude).put("longitude",fix.longitude)
                    .put("accuracy_m",fix.accuracy.toDouble())
                    .put("age_at_trigger_s",(now-fix.time)/1000.0)
                    .put("observed_at",Instant.ofEpochMilli(fix.time).toString()))
            }
            return Session(id=id, started=now, payload=json.toString(), manual=manual)
        }
    }
}

@Dao
interface SessionDao {
    @Query("SELECT * FROM Session WHERE slot=1") suspend fun current(): Session?
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun save(row: Session)
    @Query("DELETE FROM Session") suspend fun clear()
}

/** Keeps a drill that was saved by the previous build. */
val Upgrade = object: androidx.room.migration.Migration(1,2) {
    override fun migrate(db: androidx.sqlite.db.SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE Session ADD COLUMN journey TEXT NOT NULL DEFAULT ''")
        db.execSQL("ALTER TABLE Session ADD COLUMN journeySent INTEGER NOT NULL DEFAULT 0")
        db.execSQL("ALTER TABLE Session ADD COLUMN desk TEXT NOT NULL DEFAULT ''")
        db.execSQL("ALTER TABLE Session ADD COLUMN disputed INTEGER NOT NULL DEFAULT 0")
    }
}

/** The derived summary only. Raw fixes never leave the vehicle. */
fun Journey.payload(trigger: Long): String {
    fun field(value: String?) = JSONObject().put("value",value ?: JSONObject.NULL).put("status",if(value==null) "unknown" else "estimated")
    return JSONObject().put("event_id","journey").put("kind","journey_context").put("location_revision",1)
        .put("observed_at",Instant.ofEpochMilli(trigger-(ageSeconds*1000).toLong()).toString())
        .put("age_at_trigger_s",ageSeconds).put("accuracy_m",last.accuracy)
        .put("supporting_observations",org.json.JSONArray(support)).put("map_version",RoadMap.VERSION)
        .put("road",field(road)).put("landmark",field(landmark)).put("travel_direction",field(direction))
        .put("carriageway",field(carriageway)).put("access",field(null)).toString()
}

@Database(entities=[Session::class], version=2, exportSchema=false)
abstract class LocalStore: RoomDatabase() { abstract fun dao(): SessionDao }

class Service(val context: Context) {
    private val client = OkHttpClient.Builder().connectTimeout(2,TimeUnit.SECONDS)
        .callTimeout(4,TimeUnit.SECONDS).pingInterval(3,TimeUnit.SECONDS).build()
    private val base = "http://127.0.0.1:8040/incidents"
    fun token() = runCatching { File(context.filesDir,"vehicle.token").readText().trim() }.getOrDefault("")
    fun withdraw(id:String) {
        val req=Request.Builder().url("$base/$id/withdraw-sms").header("Authorization","Bearer "+token())
            .post("{}".toRequestBody("application/json".toMediaType())).build()
        client.newCall(req).execute().use { check(it.isSuccessful) }
    }
    fun reportImpact(id:String,result:String,reason:String){
        val payload=JSONObject().put("result",result).put("reason",reason)
        val req=Request.Builder().url(base.removeSuffix("/incidents")+"/signals/$id/result")
            .header("Authorization","Bearer "+token())
            .post(payload.toString().toRequestBody("application/json".toMediaType())).build()
        client.newCall(req).execute().use {check(it.isSuccessful)}
    }
    fun signal():JSONObject {
        val req=Request.Builder().url(base.removeSuffix("/incidents")+"/signals")
            .header("Authorization","Bearer "+token()).build()
        return client.newCall(req).execute().use { check(it.isSuccessful);JSONObject(it.body!!.string()) }
    }
    fun health(): String {
        if (token().isBlank()) return "Pair device"
        val request = Request.Builder().url("http://127.0.0.1:8040/health").build()
        return runCatching { client.newCall(request).execute().use {
            if (it.isSuccessful && JSONObject(it.body!!.string()).let { h -> h.optString("mode")=="training" && h.has("live_sms") })
                "Reachable" else "Unavailable"
        } }.getOrDefault("Offline")
    }

    fun send(s: Session, event: String): JSONObject {
        if(event=="create")check(health()=="Reachable")
        val path = when(event) {
            "create" -> ""
            "decision" -> "/${s.id}/decision"
            "journey" -> "/${s.id}/observations"
            else -> "/${s.id}"
        }
        val builder = Request.Builder().url(base+path).header("Authorization","Bearer "+token())
        if (event!="read") {
            val body = if(event=="create") s.payload else if(event=="journey") s.journey else JSONObject()
                .put("event_id", "driver-${s.choice}").put("channel","touch")
                .put("decision",s.choice).put("activation_revision",1).toString()
            builder.post(body.toRequestBody("application/json".toMediaType()))
        }
        return client.newCall(builder.build()).execute().use {
            check(it.isSuccessful) { "HTTP ${it.code}" }
            JSONObject(it.body!!.string())
        }
    }

    fun subscribe(id: String, receive: (JSONObject)->Unit, closed: ()->Unit): WebSocket {
        val request = Request.Builder().url("ws://127.0.0.1:8040/incidents/$id/updates").build()
        return client.newWebSocket(request,object: WebSocketListener(){
            override fun onOpen(webSocket: WebSocket, response: Response) { webSocket.send(token()) }
            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching { receive(JSONObject(text)) }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = closed()
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = closed()
        })
    }
}
