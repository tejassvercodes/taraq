package dev.taraq.guardian

import android.content.Context
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONException
import org.json.JSONObject

/** The local TARAQ service over HTTP and one WebSocket. */
class Service(private val context: Context) : IncidentApi {
    private class Answer(val code: Int, val body: String) {
        val ok get() = code in 200..299
    }

    private val client = OkHttpClient.Builder().connectTimeout(2, TimeUnit.SECONDS)
        .callTimeout(4, TimeUnit.SECONDS).pingInterval(3, TimeUnit.SECONDS).build()

    private fun token() =
        runCatching { File(context.filesDir, "vehicle.token").readText().trim() }.getOrDefault("")

    private suspend fun ask(path: String, body: String? = null): Answer {
        val request = Request.Builder().url("http://$HOST$path").header("Authorization", "Bearer " + token())
        if (body != null) request.post(body.toRequestBody(JSON))
        return client.newCall(request.build()).answer()
    }

    /** Cancelling the coroutine also ends the request, so an alert never waits for an old one. */
    private suspend fun Call.answer(): Answer = suspendCancellableCoroutine { waiting ->
        waiting.invokeOnCancellation { cancel() }
        enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                if (waiting.isActive) waiting.resumeWithException(e)
            }

            override fun onResponse(call: Call, response: Response) {
                val answer = runCatching { response.use { Answer(it.code, it.body?.string().orEmpty()) } }
                if (waiting.isActive) answer.fold({ waiting.resume(it) }, { waiting.resumeWithException(it) })
            }
        })
    }

    private suspend fun reply(session: String, path: String, body: String? = null): Reply = try {
        val answer = ask("/incidents$path", body)
        when {
            !answer.ok -> Reply.Refused(answer.code)
            path.endsWith("/withdraw-sms") -> Reply.Ok(Snapshot(session))
            else -> Reply.Ok(Snapshot.from(JSONObject(answer.body)))
        }
    } catch (_: IOException) {
        Reply.Unreachable
    } catch (_: JSONException) {
        Reply.Unreachable
    }

    /** Only a server that says it is for training may receive a drill. */
    override suspend fun health(): Health {
        if (token().isEmpty()) return Health.UNPAIRED
        return try {
            val answer = ask("/health")
            val training = answer.ok && JSONObject(answer.body).optString("mode") == "training"
            if (training) Health.REACHABLE else Health.UNAVAILABLE
        } catch (_: IOException) {
            Health.OFFLINE
        } catch (_: JSONException) {
            Health.UNAVAILABLE
        }
    }

    override suspend fun create(session: Session) = reply(session.id, "", session.payload)
    override suspend fun journey(session: Session) =
        reply(session.id, "/${session.id}/observations", session.journey)
    override suspend fun read(session: Session) = reply(session.id, "/${session.id}")
    override suspend fun withdraw(incident: String) = reply(incident, "/$incident/withdraw-sms", "{}")
    override suspend fun decide(session: Session): Reply {
        val body = JSONObject().put("event_id", "driver-${session.choice}").put("channel", "touch")
            .put("decision", session.choice).put("activation_revision", 1)
        return reply(session.id, "/${session.id}/decision", body.toString())
    }

    override fun updates(incident: String): Flow<Snapshot> = callbackFlow {
        val request = Request.Builder().url("ws://$HOST/incidents/$incident/updates").build()
        val socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { webSocket.send(token()) }
            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching { Snapshot.from(JSONObject(text)) }.onSuccess { trySend(it) }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { close() }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { close() }
        })
        awaitClose { socket.cancel() }
    }

    // --- Crash simulator ---

    /** The newest made-up sensor reading, or null when the simulator is quiet. */
    suspend fun signal(): JSONObject? {
        val answer = ask("/signals")
        return if (answer.ok) JSONObject(answer.body).takeIf { it.has("id") } else null
    }

    /** Returns false when the service could not be reached and it is worth trying again. */
    suspend fun reportImpact(id: String, result: String, reason: String): Boolean = try {
        ask("/signals/$id/result", JSONObject().put("result", result).put("reason", reason).toString())
        true
    } catch (_: IOException) {
        false
    }

    private companion object {
        const val HOST = "127.0.0.1:8040"
        val JSON = "application/json".toMediaType()
    }
}
