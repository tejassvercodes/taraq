package dev.taraq.guardian

import kotlin.math.*

/** One location observation. [at] is a monotonic time in milliseconds. */
data class Fix(val id: String, val at: Long, val lat: Double, val lon: Double, val accuracy: Double)

/** Recent observations held in memory only. Nothing is written to disk or sent from here. */
class JourneyBuffer(private val windowMs: Long = 30_000) {
    private val rows = ArrayDeque<Fix>()
    @Synchronized fun add(fix: Fix) {
        if(rows.isNotEmpty() && fix.at <= rows.last().at) return
        rows.addLast(fix)
        while(rows.first().at < fix.at-windowMs) rows.removeFirst()
    }
    @Synchronized fun clear() = rows.clear()
    /** Copies the observations that precede the trigger. */
    @Synchronized fun freeze(trigger: Long) = rows.filter { it.at in trigger-windowMs..trigger }
}

class Road(val family: String, val side: String, val oneway: Boolean, val points: List<DoubleArray>)
class Place(val name: String, val lat: Double, val lon: Double)

class RoadMap(val roads: List<Road>, val places: List<Place>) {
    companion object {
        const val VERSION = "nh16-manguli-osm-20261219"
        fun parse(lines: Sequence<String>): RoadMap {
            val roads = mutableListOf<Road>(); val places = mutableListOf<Place>()
            for(line in lines) {
                val c = line.split("|")
                when(c[0]) {
                    "W" -> roads += Road(c[1],c[2],c[3]=="1",c[4].split(";").map { p ->
                        val (a,b) = p.split(","); doubleArrayOf(a.toDouble(),b.toDouble()) })
                    "L" -> places += Place(c[1],c[2].toDouble(),c[3].toDouble())
                }
            }
            return RoadMap(roads,places)
        }
    }
}

/** A null field is unknown. Every stated field is an estimate, never a verified scene fact. */
data class Journey(
    val last: Fix, val ageSeconds: Double, val support: List<String>,
    val road: String? = null, val landmark: String? = null,
    val direction: String? = null, val carriageway: String? = null, val reason: String
)

/** Estimates how the vehicle approached. It never claims where the vehicle came to rest. */
object Reconstruction {
    // Chosen on development routes, then fixed before the held-out evaluation.
    const val MAX_AGE_MS = 10_000L
    const val MAX_ACCURACY = 30.0
    const val MAX_SPEED = 60.0
    const val MIN_TRAVEL = 40.0
    const val HEADING_TOLERANCE = 35.0
    const val LANDMARK_RANGE = 1500.0
    val TOWARDS = mapOf("SW" to "towards Cuttack", "NE" to "towards Chandikhol")

    fun run(map: RoadMap, fixes: List<Fix>, trigger: Long): Journey? {
        val last = fixes.lastOrNull() ?: return null
        val age = trigger-last.at
        val near = if(last.accuracy<=100) map.places.map { it.name to distance(last,it.lat,it.lon) }.minByOrNull { it.second } else null
        val base = Journey(last,age/1000.0,listOf(last.id),
            landmark=near?.takeIf { it.second<=LANDMARK_RANGE }?.first,reason="")
        if(age>MAX_AGE_MS) return base.copy(reason="stale_fix")

        val path = recent(fixes) ?: return base.copy(reason="insufficient_movement")
        val travelled = path.zipWithNext { a,b -> distance(a,b.lat,b.lon) }.sum()
        val span = distance(path.first(),last.lat,last.lon)
        if(travelled>span*1.4) return base.copy(reason="inconsistent_path")
        val heading = bearing(path.first(),last)
        val accuracy = path.map { it.accuracy }.sorted()[path.size/2]
        val known = base.copy(support=path.map { it.id })
        val compass = "heading "+COMPASS[((heading+22.5)/45).toInt()%8]

        // Mean distance from the trace to each road family that runs the way the vehicle moved.
        val scores = map.roads.groupBy { it.family }.mapValues { (_,ways) ->
            path.map { fix -> ways.minOf { offset(it,fix,heading) } }.average()
        }.filterValues { it.isFinite() }
        val best = scores.minByOrNull { it.value }
        if(best==null || best.value>max(15.0,accuracy*1.5))
            return known.copy(direction=compass,reason="off_mapped_roads")
        val rivals = scores.filterValues { it<=best.value+max(8.0,accuracy) }
        if(rivals.size>1) return known.copy(direction=compass,reason="ambiguous_roads")
        if(best.key=="LOCAL" || best.key=="LINK") return known.copy(direction=compass,reason="unnamed_road")
        if(best.key!="NH-16") return known.copy(road=best.key,direction=compass,reason="matched")

        val sides = TOWARDS.keys.associateWith { side ->
            val ways = map.roads.filter { it.family=="NH-16" && it.side==side }
            path.map { fix -> ways.minOf { offset(it,fix,null) } }.average()
        }
        val side = TOWARDS.keys.firstOrNull { key ->
            map.roads.any { it.family=="NH-16" && it.side==key && offset(it,last,heading)<=max(15.0,accuracy*1.5)+accuracy }
        } ?: return known.copy(road="NH-16",direction=compass,reason="side_unclear")
        val other = if(side=="SW") "NE" else "SW"
        // Opposing carriageways are only 20 to 30 m apart. Heading alone must not settle this.
        val separate = sides.getValue(other)-sides.getValue(side)>accuracy*1.5
        return known.copy(road="NH-16",direction=TOWARDS[side],reason="matched",
            carriageway=if(separate) (if(side=="SW") "Cuttack-bound" else "Chandikhol-bound") else null)
    }

    /** Latest plausible stretch long enough to show real movement. */
    private fun recent(fixes: List<Fix>): List<Fix>? {
        val usable = fixes.filter { it.accuracy<=MAX_ACCURACY }
        if(usable.lastOrNull()!=fixes.last()) return null
        val path = ArrayDeque<Fix>()
        for(fix in usable.asReversed()) {
            val next = path.firstOrNull()
            if(next!=null) {
                val gap = (next.at-fix.at)/1000.0
                val step = distance(fix,next.lat,next.lon)
                if(gap>10 || step>MAX_SPEED*gap+fix.accuracy+next.accuracy) return null
            }
            path.addFirst(fix)
            if(path.size>=4 && distance(fix,path.last().lat,path.last().lon)>=max(MIN_TRAVEL,4*path.maxOf { it.accuracy }))
                return path
        }
        return null
    }

    private val COMPASS = listOf("north","north-east","east","south-east","south","south-west","west","north-west")
    private fun metres(fix: Fix, lat: Double, lon: Double) =
        (lon-fix.lon)*111_320*cos(Math.toRadians(fix.lat)) to (lat-fix.lat)*110_600
    fun distance(fix: Fix, lat: Double, lon: Double) = metres(fix,lat,lon).let { hypot(it.first,it.second) }
    private fun bearing(a: Fix, b: Fix) = metres(a,b.lat,b.lon).let { (Math.toDegrees(atan2(it.first,it.second))+360)%360 }

    /** Distance to the nearest part of a road, optionally only where it runs along [heading]. */
    fun offset(road: Road, fix: Fix, heading: Double?): Double {
        var best = Double.POSITIVE_INFINITY
        for(i in 1 until road.points.size) {
            val (ax,ay) = metres(fix,road.points[i-1][0],road.points[i-1][1])
            val (bx,by) = metres(fix,road.points[i][0],road.points[i][1])
            val dx = bx-ax; val dy = by-ay
            val length = dx*dx+dy*dy
            if(length==0.0) continue
            if(heading!=null) {
                var turn = abs(Math.toDegrees(atan2(dx,dy))-heading)%360
                if(turn>180) turn = 360-turn
                if(!road.oneway) turn = min(turn,180-turn)
                if(turn>HEADING_TOLERANCE) continue
            }
            val t = (-(ax*dx+ay*dy)/length).coerceIn(0.0,1.0)
            best = min(best,hypot(ax+t*dx,ay+t*dy))
        }
        return best
    }
}
