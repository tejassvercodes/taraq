package dev.taraq.guardian

import org.junit.Assert.*
import org.junit.Test

class SpeechTest {
    @Test fun anAssignmentAndItsCancellationAreEachSpokenOnce() {
        val gate = Speech()
        assertNull(gate.update(0, "unconfirmed", true))
        val first = gate.update(1, "verified", true)!!
        assertTrue(gate.valid(first, 1, "verified"))
        assertNull(gate.update(1, "verified", true))
        val second = gate.update(2, "cancelled", true)!!
        assertFalse("An overtaken prompt must not play", gate.valid(first, 1, "verified"))
        assertTrue(gate.valid(second, 2, "cancelled"))
    }

    @Test fun aCancellationMissedWhileOfflineIsSpokenOnReconnect() {
        val gate = Speech()
        gate.update(1, "verified", true)
        assertNull(gate.update(2, "cancelled", false))
        assertNotNull(gate.update(2, "cancelled", true))
        assertNull(gate.update(2, "cancelled", true))
    }

    @Test fun onlyTheLatestOfSeveralMissedChangesIsSpoken() {
        val gate = Speech()
        gate.update(0, "unconfirmed", true)
        gate.update(1, "verified", false)
        gate.update(2, "cancelled", false)
        val ticket = gate.update(2, "cancelled", true)!!
        assertTrue(gate.valid(ticket, 2, "cancelled"))
        assertNull(gate.update(2, "cancelled", true))
    }

    @Test fun anExpiredUnitIsSpokenAndAnUnchangedOneIsSilent() {
        val gate = Speech()
        gate.update(1, "verified", true)
        assertNull(gate.update(1, "verified", true))
        assertNotNull(gate.update(2, "stale", true))
        assertNotNull("Help that is confirmed again is worth hearing", gate.update(3, "verified", true))
    }

    @Test fun aPromptCutOffByALostConnectionIsRepeatedButAFinishedOneIsNot() {
        val gate = Speech()
        gate.update(2, "cancelled", true)
        gate.interrupted()
        val again = gate.update(2, "cancelled", true)!!
        gate.finished(again)
        gate.interrupted()
        assertNull(gate.update(2, "cancelled", true))
    }

    @Test fun finishingAnOvertakenPromptDoesNotSilenceTheNewOne() {
        val gate = Speech()
        val old = gate.update(1, "verified", true)!!
        gate.update(2, "cancelled", true)
        gate.finished(old)
        gate.interrupted()
        assertNotNull(gate.update(2, "cancelled", true))
    }

    @Test fun oldOrUnspokenStatusesStaySilent() {
        val gate = Speech()
        gate.update(3, "cancelled", true)
        assertNull("An out-of-order update", gate.update(2, "verified", true))
        assertNull("A dispute is shown, not spoken", gate.update(4, "disputed", true))
        gate.reset()
        assertNotNull(gate.update(1, "verified", true))
    }
}
