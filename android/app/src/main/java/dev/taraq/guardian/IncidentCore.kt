package dev.taraq.guardian

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull

enum class Link { CHECKING, REACHABLE, UNAVAILABLE, UNPAIRED, CONNECTED, OFFLINE, CHECK_PAIRING, REVIEW }

data class CoreState(
    val session: Session? = null,
    val loaded: Boolean = false,
    val counting: Boolean = false,
    val online: Boolean = false,
    val link: Link = Link.CHECKING,
    val latest: Snapshot? = null,
)

/** One incident from the impact to its end: countdown, delivery that survives failures, and spoken updates. */
class IncidentCore(
    private val store: SessionStore,
    private val api: IncidentApi,
    private val ticker: Ticker,
    private val cues: Cues,
    private val scope: CoroutineScope,
) {
    private val mutable = MutableStateFlow(CoreState())
    val state: StateFlow<CoreState> = mutable.asStateFlow()
    private val left = MutableStateFlow(Countdown.LENGTH)
    val remaining: StateFlow<Long> = left.asStateFlow()

    private val lock = Mutex()
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private val speech = Speech()
    private var origin = 0L
    private var lastStep: Int? = -1
    private var countdown: Job? = null
    private var following: Job? = null
    private var readAgain = false
    private var simulatedOffline = false
    private var visible = true
    private val session get() = mutable.value.session

    fun start() = scope.launch {
        val saved = store.load()
        origin = ticker.elapsed() - (ticker.wall() - (saved?.started ?: ticker.wall())).coerceAtLeast(0)
        mutable.update { it.copy(session = saved, loaded = true) }
        runCountdown()
        // A new incident interrupts the standby check, so it is sent without waiting.
        state.map { it.session?.id }.distinctUntilChanged().collectLatest { if (it == null) standby() else deliver() }
    }

    // --- What the driver and the car do ---

    /** Returns false when an incident is already open. */
    suspend fun trigger(alert: Alert): Boolean = lock.withLock {
        if (!state.value.loaded || session != null) return false
        speech.reset()
        lastStep = -1
        readAgain = false
        origin = ticker.elapsed()
        val row = Session.begin(alert, ticker.wall())
        mutable.update { it.copy(online = false, latest = null) }
        keep(row)
        runCountdown()
        describe(row, alert)
        true
    }

    fun decide(cancel: Boolean) = act { s ->
        tick()
        when {
            !state.value.counting -> s
            cancel && !s.attempted -> s.copy(phase = "cancelled")
            else -> s.copy(choice = if (cancel) "cancel_confirmed" else "help_now")
        }
    }

    /** After activation the driver can only ask for a review. */
    fun reportSafe() = act { s ->
        if (s.phase != "active" || s.choice == "cancel_confirmed") s
        else s.copy(choice = "cancel_confirmed", delivered = false)
    }

    fun withdrawTexts() {
        store.withdrawal = session?.id ?: return
        wake.trySend(Unit)
    }

    fun finish() = scope.launch {
        lock.withLock {
            if (session?.ended != true) return@withLock
            following?.cancel()
            store.clear()
            cues.stop()
            mutable.update { it.copy(session = null, online = false, latest = null) }
        }
    }

    fun simulateOffline(on: Boolean) {
        if (on == simulatedOffline) return
        simulatedOffline = on
        if (on) {
            following?.cancel()
            lost()
        }
        wake.trySend(Unit)
    }

    /** A hidden app checks the connection rarely. An open incident is always delivered at full speed. */
    fun setVisible(on: Boolean) {
        visible = on
        if (on) wake.trySend(Unit)
    }

    private fun act(change: (Session) -> Session) = scope.launch {
        lock.withLock {
            val before = session ?: return@withLock
            val after = change(before)
            if (after != before) keep(after)
            tick()
        }
        wake.trySend(Unit)
    }

    private suspend fun keep(row: Session) {
        store.save(row)
        mutable.update { it.copy(session = row) }
    }

    private suspend fun edit(id: String, change: (Session) -> Session) =
        lock.withLock { session?.takeIf { it.id == id }?.let { keep(change(it)) } }

    /** Runs beside the alert. A failure here only loses the extra context. */
    private fun describe(row: Session, alert: Alert) = scope.launch {
        val text = try {
            alert.approach(row.started)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }
        if (text == null) return@launch
        edit(row.id) { it.copy(journey = text) }
        wake.trySend(Unit)
    }

    // --- Countdown ---

    private fun runCountdown() {
        countdown?.cancel()
        tick()
        countdown = scope.launch {
            while (state.value.counting) {
                delay(left.value.coerceIn(1, TICK))
                tick()
            }
        }
    }

    private fun tick() {
        val s = session ?: return
        val elapsed = ticker.elapsed() - origin
        val waiting = s.phase == "countdown" && !s.manual && s.choice.isEmpty()
        left.value = if (waiting) (Countdown.LENGTH - elapsed).coerceIn(0, Countdown.LENGTH) else 0
        mutable.update { it.copy(counting = left.value > 0) }
        val step = when {
            s.phase != "countdown" || s.choice == "cancel_confirmed" -> null
            left.value == 0L -> Countdown.steps.lastIndex
            else -> Countdown.stepAt(elapsed)
        }
        if (step == lastStep) return
        if (step != null) cues.play(Countdown.steps[step].second)
        // "Help was requested" is still true once the alert is active, so it may finish.
        else if (s.phase != "active" || s.choice == "cancel_confirmed") cues.stop()
        lastStep = step
    }

    // --- Delivery. Each step returns null when it is done, or what went wrong. ---

    private suspend fun standby() {
        while (true) {
            sendWithdrawal()
            val health = if (simulatedOffline) Health.OFFLINE else api.health()
            mutable.update { it.copy(link = linkFor(health)) }
            withTimeoutOrNull(if (visible) STANDBY else HIDDEN) { wake.receive() }
        }
    }

    private suspend fun deliver() {
        var failures = 0
        while (true) {
            val problem = attempt()
            if (problem == null) failures = 0
            else {
                if (state.value.online) lost()
                mutable.update { it.copy(link = problem) }
            }
            val pause = if (problem == null) PACE else RETRIES[failures.coerceAtMost(RETRIES.lastIndex)]
            withTimeoutOrNull(pause) { wake.receive() }
            if (problem != null) failures++
        }
    }

    private suspend fun attempt(): Link? {
        if (simulatedOffline) return Link.OFFLINE
        if (session?.ended == true) {
            following?.cancel()
            sendWithdrawal()
            return null
        }
        upload()?.let { return it }
        // A failure here is tried again next time. It must never hold back the alert.
        sendWithdrawal()
        return sendDecision() ?: sendJourney() ?: refresh()
    }

    private suspend fun upload(): Link? {
        val id = session?.takeIf { !it.recorded }?.id ?: return null
        val health = api.health()
        if (health != Health.REACHABLE) return linkFor(health)
        edit(id) { s ->
            when {
                s.ended || s.attempted -> s
                store.withdrawal == id -> s.withoutConsent().copy(attempted = true)
                else -> s.copy(attempted = true)
            }
        }
        val row = session?.takeIf { it.attempted } ?: return null
        return problem(api.create(row)) ?: null.also { edit(id) { it.copy(recorded = true) } }
    }

    private suspend fun sendDecision(): Link? {
        val row = session?.takeIf { it.recorded && it.choice.isNotEmpty() && !it.delivered } ?: return null
        val reply = api.decide(row)
        readAgain = true
        if (reply is Reply.Refused && reply.code == 409) {
            // The case may have ended while offline. Adopt its final state, otherwise keep the decision.
            (api.read(row) as? Reply.Ok)?.let { apply(it.snapshot) }
            return if (session?.ended == true) null else Link.REVIEW
        }
        return problem(reply) ?: null.also {
            edit(row.id) { if (it.choice == row.choice) it.copy(delivered = true) else it }
        }
    }

    /** Refused context is dropped. */
    private suspend fun sendJourney(): Link? {
        val row = session?.takeIf { it.recorded && it.journey.isNotEmpty() && !it.journeySent } ?: return null
        val reply = api.journey(row)
        val refused = reply is Reply.Refused && reply.code in listOf(409, 422)
        if (!refused) problem(reply)?.let { return it }
        edit(row.id) { it.copy(journeySent = true) }
        return null
    }

    private suspend fun sendWithdrawal() {
        val id = store.withdrawal
        val open = session
        if (id.isEmpty() || simulatedOffline || (open?.id == id && !open.recorded && !open.ended)) return
        val reply = api.withdraw(id)
        if (reply !is Reply.Ok && reply != Reply.Refused(404)) return
        store.withdrawal = ""
        edit(id) { it.withoutConsent() }
    }

    private suspend fun refresh(): Link? {
        val row = session?.takeIf { it.recorded } ?: return null
        if (readAgain || !state.value.online || ticker.wall() - row.updated > FRESH) {
            when (val reply = api.read(row)) {
                is Reply.Ok -> apply(reply.snapshot)
                else -> return problem(reply)
            }
            readAgain = false
        }
        if (following?.isActive != true) following = scope.launch {
            api.updates(row.id).collect { apply(it) }
            lost()
        }
        return null
    }

    private suspend fun problem(reply: Reply): Link? = when (reply) {
        is Reply.Ok -> null
        Reply.Unreachable -> Link.OFFLINE
        is Reply.Refused -> when (reply.code) {
            401, 403 -> Link.CHECK_PAIRING
            409, 422 -> Link.REVIEW
            404 -> Link.OFFLINE.also { sendAgain() }
            else -> Link.OFFLINE
        }
    }

    /** The service has no record of this case. Send it again with its original IDs and trigger time. */
    private suspend fun sendAgain() {
        following?.cancel()
        val id = session?.id ?: return
        edit(id) { it.copy(recorded = false, delivered = false, journeySent = false, version = 0) }
    }

    private fun linkFor(health: Health) = when (health) {
        Health.REACHABLE -> Link.REACHABLE
        Health.UNPAIRED -> Link.UNPAIRED
        Health.UNAVAILABLE -> Link.UNAVAILABLE
        Health.OFFLINE -> Link.OFFLINE
    }

    // --- News from the service ---

    private suspend fun apply(news: Snapshot) = lock.withLock {
        val s = session ?: return@withLock
        if (news.incident != s.id || news.version < s.version) return@withLock
        val active = news.phase == "active"
        val ticket = speech.update(news.sequence, news.assignment, active)
        if ((!active && s.phase == "active") || news.assignment != s.assignment) cues.stop()
        keep(
            s.copy(
                phase = news.phase, version = news.version, owner = news.owner, assignment = news.assignment,
                call = news.call, desk = news.desk, disputed = news.disputed, updated = ticker.wall(),
            )
        )
        mutable.update { it.copy(online = true, link = Link.CONNECTED, latest = news) }
        tick()
        if (ticket != null) speak(ticket, s, news.assignment)
    }

    private fun speak(ticket: Int, row: Session, status: String) {
        val cue = when (status) {
            "verified" -> Cue.ASSIGNED
            "stale" -> Cue.STALE
            else -> Cue.REVOKED
        }
        val stillValid: suspend () -> Boolean = {
            val now = (api.read(row) as? Reply.Ok)?.snapshot
            now?.phase == "active" && speech.valid(ticket, now.sequence, now.assignment)
        }
        cues.play(cue, stillValid) { speech.finished(ticket) }
    }

    /** A status that can no longer be checked is not spoken. It is repeated after reconnecting. */
    private fun lost() {
        mutable.update { it.copy(online = false) }
        cues.stop()
        speech.interrupted()
    }

    private companion object {
        const val TICK = 80L
        const val STANDBY = 1_100L
        const val HIDDEN = 30_000L
        const val PACE = 400L
        val RETRIES = listOf(1_200L, 2_400L, 5_000L)
        const val FRESH = 4_000L
    }
}
