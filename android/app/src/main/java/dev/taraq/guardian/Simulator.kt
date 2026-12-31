package dev.taraq.guardian

import android.content.SharedPreferences
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import org.json.JSONException
import org.json.JSONObject

private const val DRIVING_LASTS = 5_000L

/** Often enough to follow a simulated drive, and once a second while nothing changes. */
internal fun signalPause(sinceLastSample: Long) = if (sinceLastSample <= DRIVING_LASTS) 260L else 1_000L

/** Reads made-up sensor values from the crash simulator page and decides about them as the car would. */
class Simulator(
    private val service: Service,
    private val core: IncidentCore,
    private val locator: Locator,
    private val prefs: SharedPreferences,
    private val scope: CoroutineScope,
    private val crash: suspend (vehicle: JSONObject) -> Boolean,
) {
    var line by mutableStateOf("")
        private set

    private var sampledAt = -DRIVING_LASTS - 1

    /** Nothing is read while the app is hidden. */
    suspend fun run(visible: StateFlow<Boolean>) {
        while (true) {
            visible.first { it }
            try {
                sample()
            } catch (_: IOException) {
                // The next reading comes in a moment.
            } catch (_: JSONException) {
                // An unreadable reading is ignored, as a car would ignore a faulty sensor.
            } catch (_: IllegalArgumentException) {
                // So is an impossible one.
            }
            delay(signalPause(SystemClock.elapsedRealtime() - sampledAt))
        }
    }

    private fun report(id: String, result: String, reason: String) = scope.launch {
        repeat(3) {
            if (service.reportImpact(id, result, reason)) return@launch
            delay(400)
        }
    }

    private suspend fun sample() {
        val signal = service.signal()
        val standby = core.state.value.session == null
        if (signal == null) {
            if (standby && line.isNotEmpty()) {
                line = ""
                locator.endSimulation()
                core.simulateOffline(false)
            }
            return
        }
        val id = signal.getString("id")
        if (id == prefs.getString("lastSample", "")) return
        sampledAt = SystemClock.elapsedRealtime()
        val speed = signal.getDouble("speed")
        val accuracy = signal.getDouble("accuracy")
        require(accuracy > 0 && accuracy <= 1000 && speed in 0.0..240.0)
        prefs.edit().putString("lastSample", id).apply()
        core.simulateOffline(!signal.getBoolean("network"))
        val impact = signal.getBoolean("impact")
        if (!standby) {
            if (impact) report(id, "rejected", "Existing incident. Return to standby first.")
            return
        }
        locator.simulate(signal.getDouble("lat"), signal.getDouble("lon"), accuracy)
        line = "Simulated · ${speed.toInt()} km/h · ${signal.getDouble("g")} g · ${signal.getString("direction")}"
        if (impact) judge(id, signal)
    }

    private suspend fun judge(id: String, signal: JSONObject) {
        val threshold = signal.getDouble("threshold")
        val airbag = signal.getBoolean("airbag")
        val rollover = signal.getBoolean("rollover")
        val reason = when {
            !triggers(signal.getDouble("g"), threshold, airbag, rollover) -> {
                line += " · No alert"
                report(id, "below threshold", "Below $threshold g, no airbag or rollover")
                return
            }
            rollover -> "Rollover signal"
            airbag -> "Airbag signal"
            else -> "Impact at or above $threshold g"
        }
        if (crash(vehicle(signal))) report(id, "possible crash", reason)
        else report(id, "rejected", "Car not in standby")
    }

    private fun vehicle(signal: JSONObject): JSONObject {
        val names = mapOf(
            "g" to "impact_g", "direction" to "impact_direction", "speed" to "pre_event_speed_kmh",
            "airbag" to "airbag_signal", "response" to "driver_response",
            "engine" to "engine", "belt" to "belt", "rollover" to "rollover",
        )
        val body = JSONObject().put("source", SIMULATOR)
        names.forEach { (from, to) -> body.put(to, signal.get(from)) }
        return body
    }
}
