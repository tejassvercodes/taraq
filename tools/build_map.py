"""Convert a saved Overpass response into the compact road extract packaged with the app.

python tools/build_map.py roads.json android/app/src/main/res/raw/roads.txt
Data (c) OpenStreetMap contributors, ODbL. https://www.openstreetmap.org/copyright
"""
import json
import math
import sys


def family(tags):
    kind, ref = tags["highway"], tags.get("ref", "").replace(" ", "")
    if kind.endswith("_link"):
        return "LINK"
    for code, label in (("NH16", "NH-16"), ("NH55", "NH-55"), ("SH9A", "SH-9A")):
        if code in ref.split(";"):
            return label
    return "LOCAL"


def side(points):
    """NH-16 runs south-west to north-east through this extract."""
    (a, b), (c, d) = points[0], points[-1]
    bearing = math.degrees(math.atan2((d - b) * math.cos(math.radians(a)), c - a))
    return "SW" if math.cos(math.radians(bearing - 225)) > 0 else "NE"


source = json.load(open(sys.argv[1], encoding="utf8"))
rows = ["# (c) OpenStreetMap contributors, ODbL. Snapshot " + source["osm3s"]["timestamp_osm_base"]]
for item in source["elements"]:
    tags = item["tags"]
    if item["type"] == "way" and "geometry" in item:
        points = [(p["lat"], p["lon"]) for p in item["geometry"]]
        if tags.get("oneway") == "-1":
            points.reverse()
        road = family(tags)
        oneway = tags.get("oneway") in ("yes", "-1")
        rows.append("|".join(("W", road, side(points) if road == "NH-16" and oneway else "",
                              "1" if oneway else "0",
                              ";".join("%.6f,%.6f" % p for p in points))))
    elif item["type"] == "node" and tags.get("place"):
        rows.append("|".join(("L", tags["name"], "%.6f" % item["lat"], "%.6f" % item["lon"])))
open(sys.argv[2], "w", encoding="utf8", newline="\n").write("\n".join(rows) + "\n")
print(len(rows), "rows")
