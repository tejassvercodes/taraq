package dev.taraq.guardian

/** Decides when a change of the unit's status is spoken: once each, and again if it was cut off. */
class Speech {
    private val spokenStatuses = setOf("verified", "cancelled", "stale")
    private var latest = -1
    private var status = ""
    private var issued = -1
    private var heard = -1
    private var epoch = 0

    @Synchronized fun reset() {
        latest = -1
        issued = -1
        heard = -1
        status = ""
        epoch++
    }

    /** Returns a ticket when this status should be spoken now. */
    @Synchronized fun update(seq: Int, newStatus: String, ready: Boolean): Int? {
        if(seq < latest) return null
        if(seq != latest || newStatus != status) {
            latest = seq
            status = newStatus
            epoch++
        }
        if(!ready || status !in spokenStatuses || seq <= issued) return null
        issued = seq
        return epoch
    }

    /** A prompt overtaken by a newer status must not play. */
    @Synchronized fun valid(ticket: Int, seq: Int, status: String) =
        ticket == epoch && seq == latest && status == this.status

    @Synchronized fun finished(ticket: Int) { if(ticket == epoch) heard = latest }

    /** Anything not heard to the end is spoken again after reconnecting. */
    @Synchronized fun interrupted() { issued = heard }
}
