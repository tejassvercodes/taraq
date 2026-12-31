package dev.taraq.guardian

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.consumeAsFlow
import kotlinx.coroutines.test.TestCoroutineScheduler
import org.json.JSONObject

/** Survives a restart of the car, like the database it stands for. */
class MemoryStore : SessionStore {
    var saved: Session? = null
    override var withdrawal = ""
    override suspend fun load() = saved
    override suspend fun save(session: Session) { saved = session }
    override suspend fun clear() { saved = null }
}

@OptIn(ExperimentalCoroutinesApi::class)
class FakeClock(private val scheduler: TestCoroutineScheduler) : Ticker {
    override fun elapsed() = scheduler.currentTime
    override fun wall() = 1_800_000_000_000 + scheduler.currentTime
}

/** A small service: it keeps one incident, and can be switched off or told to fail. */
class FakeService(private val clock: Ticker) : IncidentApi {
    class Request(val at: Long, val kind: String, val body: JSONObject)

    val requests = mutableListOf<Request>()
    val healthChecks = mutableListOf<Long>()
    var reachable = true
    var case: Snapshot? = null
    var losesNextReply = false
    var journeyAnswer: Reply? = null
    var decisionAnswer: Reply? = null
    private var line: Channel<Snapshot>? = null

    fun of(kind: String) = requests.filter { it.kind == kind }

    /** The dispatcher or coordinator changes the case. */
    fun change(edit: Snapshot.() -> Snapshot) {
        case = case!!.let { it.edit().copy(version = it.version + 1) }
        line?.trySend(case!!)
    }

    fun disconnect() {
        reachable = false
        line?.close()
        line = null
    }

    private fun answer(kind: String, body: String, act: () -> Reply): Reply {
        if (!reachable) return Reply.Unreachable
        requests += Request(clock.elapsed(), kind, JSONObject(body))
        val reply = act()
        if (!losesNextReply) return reply
        losesNextReply = false
        return Reply.Unreachable
    }

    private fun current() = case?.let { Reply.Ok(it) } ?: Reply.Refused(404)

    override suspend fun health(): Health {
        healthChecks += clock.elapsed()
        return if (reachable) Health.REACHABLE else Health.OFFLINE
    }

    override suspend fun create(session: Session) = answer("create", session.payload) {
        if (case == null) case = Snapshot(session.id, version = 1, phase = if (session.manual) "active" else "countdown")
        current()
    }

    override suspend fun decide(session: Session) = answer("decide", """{"decision":"${session.choice}"}""") {
        decisionAnswer ?: when {
            case == null -> current()
            case!!.phase != "countdown" -> current()
            else -> {
                change { copy(phase = if (session.choice == "help_now") "active" else "cancelled") }
                current()
            }
        }
    }

    override suspend fun journey(session: Session) = answer("journey", session.journey) { journeyAnswer ?: current() }
    override suspend fun read(session: Session) = answer("read", "{}") { current() }
    override suspend fun withdraw(incident: String) = answer("withdraw", "{}") { current() }

    override fun updates(incident: String): Flow<Snapshot> {
        val channel = Channel<Snapshot>(Channel.UNLIMITED)
        if (reachable) line = channel else channel.close()
        return channel.consumeAsFlow()
    }
}

/** Remembers what the driver would have heard. */
class HeardCues(private val clock: Ticker, private val ask: (suspend () -> Boolean) -> Boolean) : Cues {
    val heard = mutableListOf<Pair<Long, Cue>>()
    var stops = 0
    override fun play(cue: Cue, stillValid: suspend () -> Boolean, finished: () -> Unit) {
        if (!ask(stillValid)) return
        heard += clock.elapsed() to cue
        finished()
    }
    override fun stop() { stops++ }
}
