package dev.taraq.guardian

/** Every recorded prompt. The wording is in data/prompts.json. */
enum class Cue(val file: String) {
    IMPACT("impact"), CHECKIN("checkin"), WARNING("warning"), FINAL_FIVE("finalfive"), REQUESTED("requested"),
    ASSIGNED("assigned"), REVOKED("revoked"), STALE("stale")
}

object Countdown {
    const val LENGTH = 35_000L

    /** Milliseconds after the impact, and the prompt that starts then. */
    val steps = listOf(
        0L to Cue.IMPACT, 5_000L to Cue.CHECKIN, 15_000L to Cue.CHECKIN,
        25_000L to Cue.WARNING, 30_000L to Cue.FINAL_FIVE, LENGTH to Cue.REQUESTED
    )

    fun stepAt(elapsed: Long) = steps.indexOfLast { elapsed >= it.first }.coerceAtLeast(0)
}
