package dev.taraq.guardian

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.*
import org.junit.Test

class CountdownTest {
    /** Seconds until the last sound louder than background hiss. */
    private fun audible(cue: Cue): Double {
        val bytes = File("src/main/res/raw/${cue.file}.wav").readBytes()
        val header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        val rate = header.getInt(24)
        val start = String(bytes, Charsets.ISO_8859_1).indexOf("data") + 8
        val sound = ByteBuffer.wrap(bytes, start, bytes.size - start).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
        return (0 until sound.limit()).last { kotlin.math.abs(sound.get(it).toInt()) > 300 } / rate.toDouble()
    }

    @Test fun everyPromptFinishesBeforeTheNextOneStarts() {
        val steps = Countdown.steps
        for((step, next) in steps.zipWithNext()) {
            val slot = (next.first - step.first) / 1000.0
            assertTrue("${step.second} needs ${audible(step.second)} s of $slot s", audible(step.second) <= slot)
        }
    }

    @Test fun theRightPromptPlaysAtEachMoment() {
        val expected = listOf(0L to Cue.IMPACT, 4_999L to Cue.IMPACT, 5_000L to Cue.CHECKIN, 25_000L to Cue.WARNING,
            30_000L to Cue.FINAL_FIVE, 34_999L to Cue.FINAL_FIVE, 35_000L to Cue.REQUESTED)
        for((elapsed, cue) in expected) assertEquals(cue, Countdown.steps[Countdown.stepAt(elapsed)].second)
        assertNotEquals("The question is asked twice", Countdown.stepAt(5_000), Countdown.stepAt(15_000))
    }

    @Test fun everyPromptHasARecording() =
        Cue.entries.forEach { assertTrue(it.name, File("src/main/res/raw/${it.file}.wav").isFile) }
}
