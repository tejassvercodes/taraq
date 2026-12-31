package dev.taraq.guardian

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class IncidentCoreTest {
    /** One car, its saved state and the service. A restart keeps the saved state only. */
    private class Car(private val test: TestScope) {
        val clock = FakeClock(test.testScheduler)
        val store = MemoryStore()
        val service = FakeService(clock)
        val cues = HeardCues(clock) { ask -> runBlocking { ask() } }
        private var life = Job()
        var core = start()

        private fun start(): IncidentCore {
            life = Job(test.backgroundScope.coroutineContext[Job])
            val core = IncidentCore(store, service, clock, cues, CoroutineScope(test.backgroundScope.coroutineContext + life))
            core.start()
            test.runCurrent()
            return core
        }

        fun switchOff() = life.cancel()
        fun switchOn() { core = start() }
        fun after(ms: Long) { test.testScheduler.advanceTimeBy(ms); test.runCurrent() }
        val state get() = core.state.value
        val phase get() = state.session?.phase
        fun heard(vararg cues: Cue) = this.cues.heard.map { it.second }.filter { it in cues }
        fun ids() = service.of("create").map { it.body.getString("incident_id") + it.body.getString("occurred_at") }
    }

    private fun drive(body: suspend Car.() -> Unit) = runTest { Car(this).body() }

    @Test fun countdownActivatesAt35Seconds() = drive {
        assertTrue(core.trigger(Alert(manual = false)))
        after(34_900)
        assertTrue(state.counting)
        after(100)
        assertFalse(state.counting)
        assertEquals(35_000L to Cue.REQUESTED, cues.heard.last())
    }

    @Test fun imSafeJustBeforeTheEndCancels() = drive {
        core.trigger(Alert(manual = false))
        after(34_900)
        core.decide(cancel = true)
        after(1_000)
        assertEquals("cancelled", phase)
        assertEquals("cancelled", service.case!!.phase)
        assertTrue(heard(Cue.REQUESTED).isEmpty())
    }

    @Test fun helpNowSkipsTheRestOfTheCountdown() = drive {
        core.trigger(Alert(manual = false))
        after(3_000)
        core.decide(cancel = false)
        after(100)
        assertEquals("active", phase)
        assertEquals(1, heard(Cue.REQUESTED).size)
    }

    @Test fun anSosStartsUploadingAtOnce() = drive {
        after(5_300)
        core.trigger(Alert(manual = true))
        after(100)
        assertEquals(1, service.of("create").size)
        assertTrue(service.of("create")[0].at - 5_300 <= 100)
    }

    @Test fun offlineTriggerUploadsOnceWithTheSameIds() = drive {
        service.reachable = false
        core.trigger(Alert(manual = false))
        after(20_000)
        assertEquals(Link.OFFLINE, state.link)
        val id = state.session!!.id
        service.reachable = true
        after(5_000)
        assertEquals(1, service.of("create").size)
        assertEquals(id, service.of("create")[0].body.getString("incident_id"))
        assertEquals(Link.CONNECTED, state.link)
    }

    @Test fun lostReplyIsResentWithTheSameIds() = drive {
        service.losesNextReply = true
        core.trigger(Alert(manual = true))
        after(5_000)
        assertEquals(2, ids().size)
        assertEquals(1, ids().toSet().size)
        assertEquals("active", phase)
    }

    @Test fun missingCaseOnServerIsSentAgain() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        service.disconnect()
        service.case = null
        after(1_000)
        service.reachable = true
        after(6_000)
        assertEquals(2, ids().size)
        assertEquals(1, ids().toSet().size)
        assertTrue(state.online)
    }

    @Test fun restartDuringCountdownKeepsTheDeadline() = drive {
        core.trigger(Alert(manual = false))
        after(20_000)
        switchOff()
        after(5_000)
        switchOn()
        after(9_900)
        assertTrue(state.counting)
        after(100)
        assertFalse(state.counting)
        assertEquals(35_000L, cues.heard.last { it.second == Cue.REQUESTED }.first)
    }

    @Test fun restartWhileOfflineThenCancelledIsSpokenOnce() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        service.change { copy(assignment = "verified", unit = "U1", sequence = 1) }
        after(1_000)
        assertEquals(listOf(Cue.ASSIGNED), heard(Cue.ASSIGNED, Cue.REVOKED))
        service.disconnect()
        switchOff()
        service.change { copy(assignment = "cancelled", sequence = 2) }
        switchOn()
        after(5_000)
        assertFalse("Old news must not look current", state.online)
        service.reachable = true
        after(10_000)
        assertEquals(listOf(Cue.ASSIGNED, Cue.REVOKED), heard(Cue.ASSIGNED, Cue.REVOKED))
        assertEquals("cancelled", state.session!!.assignment)
    }

    @Test fun cancelWhileOfflineIsDeliveredLater() = drive {
        core.trigger(Alert(manual = false))
        after(1_000)
        service.disconnect()
        after(1_000)
        core.decide(cancel = true)
        after(3_000)
        assertFalse(state.session!!.delivered)
        service.reachable = true
        after(5_000)
        assertEquals("cancel_confirmed", service.of("decide").single().body.getString("decision"))
        assertEquals("cancelled", phase)
    }

    @Test fun cancelBeforeAnythingWasSentNeedsNoService() = drive {
        service.reachable = false
        core.trigger(Alert(manual = false))
        core.decide(cancel = true)
        after(100)
        assertEquals("cancelled", phase)
        service.reachable = true
        after(5_000)
        assertTrue(service.of("create").isEmpty())
    }

    @Test fun aRefusedDecisionAdoptsTheFinalState() = drive {
        core.trigger(Alert(manual = false))
        after(1_000)
        service.disconnect()
        core.decide(cancel = true)
        service.case = service.case!!.copy(phase = "closed", version = 9)
        service.decisionAnswer = Reply.Refused(409)
        service.reachable = true
        after(5_000)
        assertEquals("closed", phase)
    }

    @Test fun failedJourneyNeverBlocksTheAlert() = drive {
        core.trigger(Alert(manual = true, approach = { error("no map") }))
        after(1_000)
        assertEquals("active", phase)
        assertTrue(state.online)
    }

    @Test fun aRefusedJourneyIsDroppedAndTheAlertGoesOn() = drive {
        core.trigger(Alert(manual = true, approach = { """{"kind":"journey_context"}""" }))
        service.journeyAnswer = Reply.Refused(422)
        after(3_000)
        assertEquals(1, service.of("journey").size)
        assertTrue(state.online && state.session!!.journeySent)
    }

    @Test fun theDriverHearsThatHelpWasRequestedToTheEnd() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        assertEquals("active", phase)
        assertEquals(listOf(Cue.REQUESTED), heard(Cue.REQUESTED))
        assertEquals("Nothing may cut the prompt short", 0, cues.stops)
    }

    @Test fun duplicateTriggerIsRejected() = drive {
        assertTrue(core.trigger(Alert(manual = false)))
        val id = state.session!!.id
        assertFalse(core.trigger(Alert(manual = true)))
        after(2_000)
        assertEquals(id, state.session!!.id)
        assertEquals(1, service.of("create").size)
    }

    @Test fun aLateSafeReportAsksForReview() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        core.reportSafe()
        after(1_000)
        assertEquals("cancel_confirmed", service.of("decide").single().body.getString("decision"))
        assertEquals("active", phase)
    }

    @Test fun losingTheLineIsShownAtOnceAndRecovers() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        assertTrue(state.online)
        service.disconnect()
        after(100)
        assertFalse(state.online)
        service.reachable = true
        after(5_000)
        assertTrue(state.online)
    }

    @Test fun aRefusedPairingIsNamed() = drive {
        core.trigger(Alert(manual = true))
        after(1_000)
        service.decisionAnswer = Reply.Refused(401)
        core.reportSafe()
        after(500)
        assertEquals(Link.CHECK_PAIRING, state.link)
    }

    @Test fun aWithdrawnContactIsNeverSentWithConsent() = drive {
        service.reachable = false
        core.trigger(Alert(manual = true, number = "+919000000000", consent = true, key = ByteArray(32)))
        core.withdrawTexts()
        after(2_000)
        service.reachable = true
        after(5_000)
        assertFalse(service.of("create").single().body.getBoolean("sms_consent"))
        assertEquals("", store.withdrawal)
    }

    @Test fun stoppingTextsWhileOfflineReachesTheServiceLater() = drive {
        core.trigger(Alert(manual = true, number = "+919000000000", consent = true, key = ByteArray(32)))
        after(1_000)
        service.disconnect()
        core.withdrawTexts()
        after(3_000)
        assertTrue(service.of("withdraw").isEmpty())
        service.reachable = true
        after(5_000)
        assertEquals(1, service.of("withdraw").size)
        assertFalse(JSONObject(state.session!!.payload).getBoolean("sms_consent"))
    }

    @Test fun retriesWaitLongerButNeverMoreThanFiveSeconds() = drive {
        service.reachable = false
        after(100)
        core.trigger(Alert(manual = true))
        after(30_000)
        val sent = service.healthChecks.filter { it >= 100 }
        assertEquals(listOf(1_200L, 2_400L, 5_000L, 5_000L), sent.zipWithNext { a, b -> b - a }.take(4))
        service.reachable = true
        after(5_000)
        assertEquals(1, service.of("create").size)
    }

    @Test fun aHiddenAppHardlyAsksWhileNothingIsHappening() = drive {
        core.setVisible(false)
        after(1_200)
        service.healthChecks.clear()
        after(60_000)
        assertTrue(service.healthChecks.size <= 2)
        core.setVisible(true)
        after(100)
        assertTrue(service.healthChecks.size <= 3)
        assertTrue(clock.elapsed() - service.healthChecks.last() <= 100)
    }

    @Test fun aHiddenAppStillDeliversAnAlert() = drive {
        core.setVisible(false)
        core.trigger(Alert(manual = true))
        after(100)
        assertEquals(1, service.of("create").size)
    }

    @Test fun theSimulatorIsReadQuicklyOnlyWhileItIsDriving() {
        assertEquals(260L, signalPause(0))
        assertEquals(260L, signalPause(5_000))
        assertEquals(1_000L, signalPause(5_001))
    }

    @Test fun digestVector() = assertEquals(
        "8667eaf4147c4ff893b308fc523ea47c0cf220680ad10da447d6802c81475090",
        contactDigest("+15550100000", ByteArray(32) { it.toByte() }),
    )

    @Test fun theNumberItselfNeverLeavesTheCar() {
        val alert = Alert(manual = true, number = "+15550100000", consent = true, key = ByteArray(32))
        assertFalse(Session.begin(alert, 1_800_000_000_000).payload.contains("5550100000"))
        val unpaired = Alert(manual = true, number = "+15550100000", consent = true, key = null)
        assertFalse(Session.begin(unpaired, 1_800_000_000_000).payload.contains("contact_digest"))
    }

    @Test fun returningToStandbyWorksOnlyAfterTheIncidentEnded() = drive {
        core.trigger(Alert(manual = false))
        core.finish()
        after(100)
        assertNotNull(state.session)
        core.decide(cancel = true)
        after(1_000)
        core.finish()
        after(100)
        assertNull(state.session)
        assertNull(store.saved)
        assertTrue(core.trigger(Alert(manual = true)))
    }
}
