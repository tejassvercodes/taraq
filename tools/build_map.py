"""Turns a saved Overpass response into the compact road extract packaged with the app.

python tools/build_map.py roads.json android/app/src/main/res/raw/roads.txt
Data (c) OpenStreetMap contributors, ODbL. https://www.openstreetmap.org/copyright
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

LABELS = {"NH16": "NH-16", "NH55": "NH-55", "SH9A": "SH-9A"}
Points = list[tuple[float, float]]


def family(tags: dict[str, str]) -> str:
    if tags["highway"].endswith("_link"):
        return "LINK"
    refs = tags.get("ref", "").replace(" ", "").split(";")
    return next((label for code, label in LABELS.items() if code in refs), "LOCAL")


def side(points: Points) -> str:
    """NH-16 runs south-west to north-east through this extract."""
    (lat1, lon1), (lat2, lon2) = points[0], points[-1]
    bearing = math.degrees(math.atan2((lon2 - lon1) * math.cos(math.radians(lat1)), lat2 - lat1))
    return "SW" if math.cos(math.radians(bearing - 225)) > 0 else "NE"


def way(item: dict[str, Any]) -> str:
    tags = item["tags"]
    points = [(point["lat"], point["lon"]) for point in item["geometry"]]
    if tags.get("oneway") == "-1":
        points.reverse()
    road, oneway = family(tags), tags.get("oneway") in ("yes", "-1")
    direction = side(points) if road == "NH-16" and oneway else ""
    line = ";".join(f"{lat:.6f},{lon:.6f}" for lat, lon in points)
    return "|".join(("W", road, direction, "1" if oneway else "0", line))


def convert(source: dict[str, Any]) -> list[str]:
    rows = ["# (c) OpenStreetMap contributors, ODbL. Snapshot " + source["osm3s"]["timestamp_osm_base"]]
    for item in source["elements"]:
        if item["type"] == "way" and "geometry" in item:
            rows.append(way(item))
        elif item["type"] == "node" and item["tags"].get("place"):
            rows.append(f"L|{item['tags']['name']}|{item['lat']:.6f}|{item['lon']:.6f}")
    return rows


if __name__ == "__main__":
    saved, output = map(Path, sys.argv[1:3])
    rows = convert(json.loads(saved.read_text(encoding="utf8")))
    output.write_bytes(("\n".join(rows) + "\n").encode())
    print(len(rows), "rows")
