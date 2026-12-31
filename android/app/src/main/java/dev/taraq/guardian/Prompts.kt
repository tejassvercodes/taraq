package dev.taraq.guardian

import android.content.Context
import android.media.MediaPlayer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

private val recordings = mapOf(
    Cue.IMPACT to R.raw.impact, Cue.CHECKIN to R.raw.checkin, Cue.WARNING to R.raw.warning,
    Cue.FINAL_FIVE to R.raw.finalfive, Cue.REQUESTED to R.raw.requested, Cue.ASSIGNED to R.raw.assigned,
    Cue.REVOKED to R.raw.revoked, Cue.STALE to R.raw.stale,
)

/** Plays one recorded prompt at a time. The newest always wins. */
class Prompts(private val context: Context, private val enabled: () -> Boolean) : Cues {
    // Loading audio can stall for seconds. One background lane owns the player so the countdown never waits.
    @OptIn(ExperimentalCoroutinesApi::class)
    private val lane = CoroutineScope(SupervisorJob() + Dispatchers.IO.limitedParallelism(1))
    private var player: MediaPlayer? = null
    @Volatile private var turn = 0

    override fun play(cue: Cue, stillValid: suspend () -> Boolean, finished: () -> Unit) {
        stop()
        if (!enabled()) return
        val mine = turn
        lane.launch {
            if (mine != turn) return@launch
            val next = runCatching { MediaPlayer.create(context, recordings.getValue(cue)) }.getOrNull()
                ?: return@launch
            next.setOnCompletionListener { finished() }
            if (stillValid() && mine == turn) {
                player = next
                runCatching { next.start() }
            } else next.release()
        }
    }

    override fun stop() {
        turn++
        lane.launch {
            player?.release()
            player = null
        }
    }
}
