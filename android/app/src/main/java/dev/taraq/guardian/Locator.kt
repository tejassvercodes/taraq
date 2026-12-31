package dev.taraq.guardian

import android.annotation.SuppressLint
import android.content.Context
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.withContext

const val SIMULATOR = "simulator"
private const val SIMULATED_LASTS = 4_000L

/** Where the car is and how it got there. The last 30 seconds stay in memory only. */
class Locator(context: Context, scope: CoroutineScope, private val sharing: () -> Boolean) {
    var scene by mutableStateOf<Scene?>(null)
        private set
    private val manager = context.getSystemService(LocationManager::class.java)
    private val buffer = JourneyBuffer()
    private var listener: LocationListener? = null
    private var simulatedAt = -SIMULATED_LASTS
    private val map = scope.async(Dispatchers.IO, CoroutineStart.LAZY) {
        context.resources.openRawResource(R.raw.roads).bufferedReader().useLines { RoadMap.parse(it) }
    }

    /** Reads the road map ahead of time, so a crash does not have to wait for it. */
    fun prepare() = map.start()

    /** Copies the recent positions now, and returns the slower work for later. */
    fun approach(): suspend (Long) -> String? {
        val trigger = SystemClock.elapsedRealtime()
        val recent = if (sharing()) buffer.freeze(trigger) else emptyList()
        return { startedAt ->
            if (recent.isEmpty()) null
            else withContext(Dispatchers.Default) {
                Reconstruction.run(map.await(), recent, trigger)?.payload(startedAt)
            }
        }
    }

    fun forget() = buffer.clear()

    fun simulate(lat: Double, lon: Double, accuracy: Double) {
        val now = SystemClock.elapsedRealtime()
        if (scene?.source != SIMULATOR || now - simulatedAt > SIMULATED_LASTS) buffer.clear()
        simulatedAt = now
        see(Scene(lat, lon, accuracy, System.currentTimeMillis(), SIMULATOR), now)
    }

    fun endSimulation() {
        if (scene?.source != SIMULATOR) return
        scene = null
        buffer.clear()
    }

    private fun see(new: Scene, at: Long) {
        scene = new
        if (sharing()) buffer.add(Fix("fix-$at", at, new.lat, new.lon, new.accuracy))
    }

    private fun Location.scene() =
        if (hasAccuracy()) Scene(latitude, longitude, accuracy.toDouble(), time, "android") else null

    @SuppressLint("MissingPermission")
    fun start() {
        stop()
        val provider = manager.getProviders(true).firstOrNull { it == "gps" || it == "network" } ?: return
        val gps = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                val simulating = SystemClock.elapsedRealtime() - simulatedAt < SIMULATED_LASTS
                if (!simulating) location.scene()?.let { see(it, location.elapsedRealtimeNanos / 1_000_000) }
            }

            override fun onProviderDisabled(provider: String) {
                scene = null
                buffer.clear()
            }

            override fun onProviderEnabled(provider: String) = Unit

            @Deprecated("Older Android versions still call this")
            override fun onStatusChanged(provider: String, status: Int, extras: Bundle?) = Unit
        }
        runCatching {
            listener = gps
            scene = manager.getLastKnownLocation(provider)?.scene()
            manager.requestLocationUpdates(provider, 1000L, 0f, gps)
        }.onFailure { scene = null }
    }

    fun stop() {
        listener?.let { manager.removeUpdates(it) }
        listener = null
        scene = null
        buffer.clear()
    }
}
