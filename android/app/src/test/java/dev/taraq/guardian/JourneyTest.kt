package dev.taraq.guardian

import dev.taraq.guardian.Traces.drive
import dev.taraq.guardian.Traces.map
import dev.taraq.guardian.Traces.nh
import dev.taraq.guardian.Traces.solve
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

class JourneyTest {
    private val long get() = { s: String -> nh(s).maxBy { it.points.size } }

    @Test fun approachToManguli() {
        val sw = solve(drive(long("SW"),6500.0,22.0,5.0,Random(1))!!)
        assertEquals("NH-16",sw.road); assertEquals("towards Cuttack",sw.direction)
        val ne = solve(drive(long("NE"),300.0,22.0,5.0,Random(1))!!)
        assertEquals("towards Chandikhol",ne.direction)
        assertEquals("Manguli Square",ne.landmark)
    }

    @Test fun abstainsWithoutUsableEvidence() {
        val rng = Random(2); val good = drive(long("SW"),3000.0,20.0,5.0,rng)!!
        assertNull(Reconstruction.run(map,emptyList(),0))
        val parked = good.map { it.copy(lat=good[0].lat,lon=good[0].lon) }
        val jump = good.dropLast(2)+good.takeLast(2).map { it.copy(lat=it.lat+.02) }
        val vague = good.map { it.copy(accuracy=60.0) }
        for((name,result) in listOf("parked" to solve(parked),"jump" to solve(jump),"vague" to solve(vague),
            "stale" to solve(good,11_000),"two" to solve(good.take(2)))) {
            assertNull(name,result.road); assertNull(name,result.direction); assertNull(name,result.carriageway)
        }
    }

    @Test fun bufferKeepsThirtySecondsAndOnlyThePast() {
        val b = JourneyBuffer()
        for(i in 0..60) b.add(Fix("$i",i*1000L,20.5,85.9,5.0))
        b.add(Fix("late",1000,20.5,85.9,5.0))
        // Samples older than 30 s before the newest are already gone, and nothing after the trigger counts.
        assertEquals((30..58).map { "$it" },b.freeze(58_000).map { it.id })
        b.clear(); assertTrue(b.freeze(60_000).isEmpty())
    }
}
