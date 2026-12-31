package dev.taraq.guardian

import dev.taraq.guardian.Traces.drive
import dev.taraq.guardian.Traces.headingSide
import dev.taraq.guardian.Traces.map
import dev.taraq.guardian.Traces.nearestSide
import dev.taraq.guardian.Traces.nh
import dev.taraq.guardian.Traces.solve
import java.io.File
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

/** Synthetic traces over real road geometry. Development and held-out routes use different stretches and seeds. */
class LocationEvaluationTest {
    /** [truth] is the side the car really travelled along, or null when it was not on NH-16. */
    private class Tally(val label: String) {
        var traces = 0; var right = 0; var wrong = 0; var nearestWrong = 0; var headingWrong = 0
        var roadWrong = 0; var sideRight = 0; var sideWrong = 0

        fun add(trace: List<Fix>, truth: String?, carriageway: String? = truth) {
            val found = solve(trace)
            val said = found.direction?.takeIf { it.startsWith("towards") }
            traces++
            if (said != null) { if (said == Reconstruction.TOWARDS[truth]) right++ else wrong++ }
            if (found.road != null && (found.road == "NH-16") != (truth != null)) roadWrong++
            val name = mapOf("SW" to "Cuttack-bound", "NE" to "Chandikhol-bound")[carriageway]
            if (found.carriageway != null) { if (found.carriageway == name) sideRight++ else sideWrong++ }
            if (nearestSide(trace) != truth) nearestWrong++
            if (headingSide(trace) != truth) headingWrong++
        }

        fun row() = "| $label | $traces | $right | $wrong | ${traces - right - wrong} | $nearestWrong | $headingWrong | " +
            "$roadWrong | $sideRight | $sideWrong |\n"
    }

    private class Condition(val label: String, val accuracy: Double, val speed: Double)

    private fun Random.stretch(held: Boolean) =
        List(20) { nextDouble(0.0, 7800.0) }.firstOrNull { ((it / 500).toInt() % 2 == 1) == held }

    /** Keeps trying random routes until there are enough usable ones. */
    private fun tally(label: String, count: Int, attempt: Tally.() -> Unit) = Tally(label).apply {
        var tries = 0
        while (traces < count && tries++ < count * 600) attempt()
        assertEquals(label, count, traces)
    }

    private fun ordinary(held: Boolean): List<Tally> {
        val rng = Random(if (held) 90210 else 7)
        return listOf(
            Condition("5 m accuracy, 80 km/h", 5.0, 22.0), Condition("12 m accuracy, 80 km/h", 12.0, 22.0),
            Condition("25 m accuracy, 80 km/h", 25.0, 22.0), Condition("8 m accuracy, 25 km/h", 8.0, 7.0),
        ).map { c ->
            tally("NH-16, ${c.label}", 200) {
                val side = if (traces % 2 == 0) "SW" else "NE"
                val way = nh(side).random(rng)
                val start = rng.stretch(held) ?: return@tally
                drive(way, start, c.speed, c.accuracy, rng, 20)?.let { add(it, side) }
            }
        }
    }

    private fun hard(held: Boolean): List<Tally> {
        val rng = Random(if (held) 4711 else 11)
        val other = map.roads.filter { !it.family.startsWith("NH-16") }
        val nh = nh("SW") + nh("NE")
        fun toHighway(fix: Fix) = nh.minOf { Reconstruction.offset(it, fix, null) }
        fun side() = if (rng.nextBoolean()) "SW" else "NE"
        fun Tally.onHighway(run: (Road, Double, String) -> Unit) {
            val side = side()
            rng.stretch(held)?.let { run(nh(side).random(rng), it, side) }
        }
        fun local(label: String, wanted: (Road, List<Fix>) -> Boolean) = tally(label, 100) {
            val way = other.random(rng)
            val length = way.points.zipWithNext { a, b -> Reconstruction.distance(fix(a), b[0], b[1]) }.sum()
            if (length < 100 || (map.roads.indexOf(way) % 2 == 1) != held) return@tally
            val trace = drive(way, rng.nextDouble(0.0, length - 90), 9.0, 8.0, rng, 10, way.oneway || rng.nextBoolean())
            if (trace != null && wanted(way, trace)) add(trace, null)
        }
        return listOf(
            tally("Unmapped service road 35 m beside NH-16", 100) {
                onHighway { way, start, _ -> drive(way, start, 11.0, 8.0, rng, 15, shift = 35.0)?.let { add(it, null) } }
            },
            local("Mapped roads ending within 120 m of NH-16") { _, trace -> toHighway(trace.last()) in 20.0..120.0 },
            local("Roads crossing or meeting NH-16") { _, trace -> toHighway(trace.last()) < 20.0 },
            tally("U-turn within the last 30 s", 100) {
                onHighway { way, start, side ->
                    val back = if (side == "SW") "NE" else "SW"
                    val first = drive(way, start, 15.0, 8.0, rng, 12) ?: return@onHighway
                    val turn = first.last()
                    val (next, from) = nh(back).mapNotNull { road ->
                        along(road, turn)?.let { road to it }
                    }.minByOrNull { (road, _) -> Reconstruction.offset(road, turn, null) } ?: return@onHighway
                    val second = drive(next, from + 20, 12.0, 8.0, rng, 12, at = 17_000) ?: return@onHighway
                    add(first + second, back)
                }
            },
            tally("Driving the wrong way", 100) {
                onHighway { way, start, side ->
                    val travelled = if (side == "SW") "NE" else "SW"
                    drive(way, start, 15.0, 8.0, rng, 15, forward = false)?.let { add(it, travelled, side) }
                }
            },
            tally("GPS drifted 30 m, reported as 8 m", 100) {
                onHighway { way, start, side ->
                    val drift = if (rng.nextBoolean()) 30.0 else -30.0
                    drive(way, start, 22.0, 8.0, rng, 20, shift = drift)?.let { add(it, side) }
                }
            },
        )
    }

    private fun fix(p: DoubleArray) = Fix("", 0, p[0], p[1], 5.0)

    /** How far along [road] its closest corner to [at] is, or null when it is not close. */
    private fun along(road: Road, at: Fix): Double? {
        val nearest = road.points.indices.minBy { Reconstruction.distance(at, road.points[it][0], road.points[it][1]) }
        if (Reconstruction.offset(road, at, null) > 60) return null
        return road.points.take(nearest + 1).zipWithNext { a, b -> Reconstruction.distance(fix(a), b[0], b[1]) }.sum()
    }

    @Test fun evaluation() {
        val head = "| Route | Traces | TARAQ right | TARAQ wrong | TARAQ says unknown | Nearest-side rule wrong | " +
            "Heading rule wrong | Road wrong | Carriageway right | Carriageway wrong |\n" +
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
        val report = StringBuilder()
        val results = listOf(false, true).associateWith { held -> ordinary(held) to hard(held) }
        for ((held, tables) in results) {
            val name = if (held) "Held-out" else "Development"
            report.append("## $name: ordinary drives on NH-16\n\n$head").append(tables.first.joinToString("") { it.row() })
            report.append("\n## $name: routes chosen to be hard\n\n$head").append(tables.second.joinToString("") { it.row() })
            report.append("\n")
        }
        File("build").mkdirs()
        File("build/location-evaluation.md").writeText(report.toString())
        println(report)
        val (ordinary, hard) = results.getValue(true)
        assertEquals("wrong directions", 0, ordinary.sumOf { it.wrong } + hard.sumOf { it.wrong })
        assertTrue("too many unknowns: ${ordinary.sumOf { it.right }}", ordinary.sumOf { it.right } >= 720)
    }
}
