package dev.taraq.guardian

import java.io.File
import kotlin.math.*
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

class JourneyTest {
    private val map = RoadMap.parse(File("src/main/res/raw/roads.txt").readLines().asSequence())
    private val R = 111_320.0

    /** Points every second along one mapped way, with a slowly varying GPS bias plus jitter. */
    private fun drive(road: Road, start: Double, speed: Double, acc: Double, rng: Random, n: Int = 12, forward: Boolean = true): List<Fix>? {
        val p = if(forward) road.points else road.points.reversed()
        val k = cos(Math.toRadians(p[0][0]))
        val legs = p.zipWithNext { a,b -> hypot((b[1]-a[1])*R*k,(b[0]-a[0])*110_600) }
        if(legs.sum()<start+speed*n) return null
        fun gauss() = sqrt(-2*ln(1-rng.nextDouble()))*cos(2*PI*rng.nextDouble())
        // Android accuracy is a 68% radius, about 1.5 standard deviations per axis.
        val s = acc/1.51; val bx = gauss()*s*.95; val by = gauss()*s*.95
        return List(n) { i ->
            var d = start+speed*i; var j = 0
            while(d>legs[j]) d -= legs[j++]
            val t = d/legs[j]
            Fix("f$i",i*1000L,p[j][0]+t*(p[j+1][0]-p[j][0])+(by+gauss()*s*.31)/110_600,
                p[j][1]+t*(p[j+1][1]-p[j][1])+(bx+gauss()*s*.31)/(R*k),acc)
        }
    }
    private fun nh(side: String) = map.roads.filter { it.family=="NH-16" && it.side==side }
    private val long get() = { s: String -> nh(s).maxBy { it.points.size } }
    private fun solve(f: List<Fix>, after: Long = 2000) = Reconstruction.run(map,f,f.last().at+after)!!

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

    /** Synthetic traces over real OSM geometry. Development and held-out routes use different stretches. */
    @Test fun evaluation() {
        val report = StringBuilder("# Location reconstruction evaluation\n\nSynthetic GPS traces over real OpenStreetMap roads near Manguli. "+
            "Development and held-out traces use different 500 m stretches and seeds. These are simulations, not road tests.\n")
        for(split in listOf("development","held-out")) {
            val held = split=="held-out"; val rng = Random(if(held) 90210 else 7)
            report.append("\n## ${split.replaceFirstChar { it.uppercase() }}\n\n| Condition | Traces | Direction correct | Wrong | Withheld | Road wrong | Carriageway correct | Wrong | Withheld | Nearest-carriageway baseline wrong |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n")
            fun stretch(road: Road): Double? = List(20) { rng.nextDouble(0.0,7800.0) }.firstOrNull { ((it/500).toInt()%2==1)==held }
            for((label,acc,speed) in listOf(Triple("NH-16, 5 m accuracy, 80 km/h",5.0,22.0),Triple("NH-16, 12 m accuracy, 80 km/h",12.0,22.0),
                Triple("NH-16, 25 m accuracy, 80 km/h",25.0,22.0),Triple("NH-16, 8 m accuracy, 25 km/h",8.0,7.0))) {
                var ok=0; var bad=0; var road=0; var cok=0; var cbad=0; var naive=0; var n=0
                while(n<200) {
                    val side = if(n%2==0) "SW" else "NE"
                    val way = nh(side).random(rng)
                    val begin = stretch(way) ?: continue
                    val f = drive(way,begin,speed,acc,rng,20) ?: continue
                    n++
                    val r = solve(f)
                    when(r.direction) { Reconstruction.TOWARDS[side] -> ok++; null -> {}; else -> if(r.direction!!.startsWith("towards")) bad++ }
                    if(r.road!=null && r.road!="NH-16") road++
                    val want = if(side=="SW") "Cuttack-bound" else "Chandikhol-bound"
                    if(r.carriageway==want) cok++ else if(r.carriageway!=null) cbad++
                    if(listOf("SW","NE").minBy { s -> nh(s).minOf { Reconstruction.offset(it,f.last(),null) } }!=side) naive++
                }
                report.append("| $label | $n | $ok | $bad | ${n-ok-bad} | $road | $cok | $cbad | ${n-cok-cbad} | $naive |\n")
                if(held) { assertEquals("$label direction",0,bad) }
            }
            var n=0; var claimed=0; var withheld=0
            val locals = map.roads.filter { (it.family=="LOCAL" || it.family=="LINK") && it.points.size>3 }
            for(way in locals.shuffled(rng)) {
                val near = nh("SW")+nh("NE")
                val f = drive(way,0.0,9.0,8.0,rng,10,forward=way.oneway || rng.nextBoolean()) ?: continue
                if(near.minOf { Reconstruction.offset(it,f.last(),null) }>120) continue
                if((n++%2==1)!=held) continue
                val r = solve(f)
                if(r.road=="NH-16") claimed++ else withheld++
            }
            report.append("\nParallel, link and crossing roads within 120 m of NH-16: ${claimed+withheld} traces, $claimed wrongly called NH-16, $withheld withheld.\n")
        }
        File("build").mkdirs(); File("build/location-evaluation.md").writeText(report.toString())
        println(report)
    }
}
