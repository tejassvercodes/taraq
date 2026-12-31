package dev.taraq.guardian

import kotlinx.coroutines.flow.Flow
import org.json.JSONObject

/** Everything the incident logic needs from outside, so it can be tested without a car. */
interface SessionStore {
    suspend fun load(): Session?
    suspend fun save(session: Session)
    suspend fun clear()

    /** The incident whose contact must not get further texts, kept until the service has heard it. */
    var withdrawal: String
}

enum class Health { REACHABLE, UNPAIRED, UNAVAILABLE, OFFLINE }

sealed interface Reply {
    data class Ok(val snapshot: Snapshot) : Reply
    data class Refused(val code: Int) : Reply
    data object Unreachable : Reply
}

interface IncidentApi {
    suspend fun health(): Health
    suspend fun create(session: Session): Reply
    suspend fun decide(session: Session): Reply
    suspend fun journey(session: Session): Reply
    suspend fun read(session: Session): Reply
    suspend fun withdraw(incident: String): Reply

    /** Ends when the connection ends. */
    fun updates(incident: String): Flow<Snapshot>
}

interface Ticker {
    /** Milliseconds that keep counting through clock changes. */
    fun elapsed(): Long
    fun wall(): Long
}

interface Cues {
    /** [stillValid] is asked at the last moment. [finished] is called only if the prompt was heard to the end. */
    fun play(cue: Cue, stillValid: suspend () -> Boolean = { true }, finished: () -> Unit = {})
    fun stop()
}

/** Where the car was, from the GPS or the simulator. */
data class Scene(val lat: Double, val lon: Double, val accuracy: Double, val time: Long, val source: String)

/** What is known at the moment of an impact or an SOS. */
class Alert(
    val manual: Boolean,
    val scene: Scene? = null,
    val vehicle: JSONObject? = null,
    val number: String = "",
    val consent: Boolean = false,
    val key: ByteArray? = null,
    /** Works out the approach while the alert is already on its way. */
    val approach: suspend (startedAt: Long) -> String? = { null },
)

/** The service's view of the incident, as far as the car shows it. */
data class Snapshot(
    val incident: String,
    val version: Int = 0,
    val phase: String = "countdown",
    val sequence: Int = 0,
    val assignment: String = "unconfirmed",
    val unit: String = "",
    val owner: Boolean = false,
    val call: String = "",
    val desk: String = "",
    val disputed: Boolean = false,
    val voiceReply: String = "",
    val approach: String = "",
    val text: ContactText = ContactText(),
) {
    data class ContactText(
        val status: String = "", val masked: String = "", val at: String = "", val reason: String = "",
    )

    companion object {
        private fun JSONObject.text(name: String) = if (isNull(name)) "" else optString(name)

        fun from(json: JSONObject): Snapshot {
            val call = json.optJSONObject("call") ?: JSONObject()
            val detail = json.optJSONObject("sms_detail") ?: JSONObject()
            val contact = json.optJSONObject("contact_notifications") ?: JSONObject()
            val direction = json.optJSONObject("journey")?.optJSONObject("travel_direction") ?: JSONObject()
            return Snapshot(
                incident = json.getString("incident_id"),
                version = json.optInt("version"),
                phase = json.getString("activation_state"),
                sequence = json.optInt("status_sequence"),
                assignment = json.text("assignment").ifEmpty { "unconfirmed" },
                unit = json.text("unit"),
                owner = json.text("owner").isNotEmpty(),
                call = call.text("status"),
                desk = call.text("desk_name"),
                disputed = json.optBoolean("location_disputed"),
                voiceReply = json.text("voice_reply"),
                approach = direction.text("value"),
                text = ContactText(contact.text("sms"), detail.text("masked"), detail.text("at"), detail.text("reason")),
            )
        }
    }
}
