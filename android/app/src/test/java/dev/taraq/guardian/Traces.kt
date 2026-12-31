package dev.taraq.guardian

import java.io.File
import kotlin.math.*
import kotlin.random.Random

private const val R = 111_320.0

/** Made-up GPS traces over the real roads that ship with the app. */
object Traces {
    val map = RoadMap.parse(File("src/main/res/raw/roads.txt").readLines().asSequence())
    fun nh(side: String) = map.roads.filter { it.family == "NH-16" && it.side == side }

    /**
     * One fix a second along one road, with a slowly varying GPS bias plus jitter.
     * [shift] moves the whole trace sideways in metres, to the left of travel.
     */
    fun drive(
        road: Road, start: Double, speed: Double, acc: Double, rng: Random,
        n: Int = 12, forward: Boolean = true, shift: Double = 0.0, at: Long = 0,
    ): List<Fix>? {
        val p = if (forward) road.points else road.points.reversed()
        val k = cos(Math.toRadians(p[0][0]))
        val legs = p.zipWithNext { a, b -> hypot((b[1] - a[1]) * R * k, (b[0] - a[0]) * 110_600) }
        if (legs.sum() < start + speed * n) return null
        fun gauss() = sqrt(-2 * ln(1 - rng.nextDouble())) * cos(2 * PI * rng.nextDouble())
        // Android accuracy is a 68% radius, about 1.5 standard deviations per axis.
        val s = acc / 1.51
        val bx = gauss() * s * .95
        val by = gauss() * s * .95
        return List(n) { i ->
            var d = start + speed * i
            var j = 0
            while (d > legs[j]) d -= legs[j++]
            val t = d / legs[j]
            val east = (p[j + 1][1] - p[j][1]) * R * k / legs[j]
            val north = (p[j + 1][0] - p[j][0]) * 110_600 / legs[j]
            Fix(
                "f$at-$i", at + i * 1000L,
                p[j][0] + t * (p[j + 1][0] - p[j][0]) + (by + gauss() * s * .31 + east * shift) / 110_600,
                p[j][1] + t * (p[j + 1][1] - p[j][1]) + (bx + gauss() * s * .31 - north * shift) / (R * k), acc,
            )
        }
    }

    fun solve(trace: List<Fix>, after: Long = 2000) = Reconstruction.run(map, trace, trace.last().at + after)!!

    /** The simplest rule: always say NH-16, on whichever side is nearest. */
    fun nearestSide(trace: List<Fix>) =
        listOf("SW", "NE").minBy { s -> nh(s).minOf { Reconstruction.offset(it, trace.last(), null) } }

    /** A better simple rule: always say NH-16, on the side whose legal direction fits the car's heading best. */
    fun headingSide(trace: List<Fix>): String {
        val now = trace.last()
        val before = trace.last { Reconstruction.distance(it, now.lat, now.lon) >= 40 || it == trace.first() }
        val heading = bearing(before.lat, before.lon, now.lat, now.lon)
        return listOf("SW", "NE").minBy { side ->
            val (a, b) = nh(side).flatMap { it.points.zipWithNext() }
                .minBy { (a, b) -> Reconstruction.distance(now, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2) }
            abs((bearing(a[0], a[1], b[0], b[1]) - heading + 540) % 360 - 180)
        }
    }

    private fun bearing(lat1: Double, lon1: Double, lat2: Double, lon2: Double) =
        Math.toDegrees(atan2((lon2 - lon1) * cos(Math.toRadians(lat1)) * R, (lat2 - lat1) * 110_600))
}
