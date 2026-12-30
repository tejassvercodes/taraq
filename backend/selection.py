"""Deterministic desk choice and read-back comparison. No model is involved."""
import math
import re

MAX_ACCURACY_M = 100
MAX_AGE_S = 60
MAX_RANGE_KM = 50

# Around Manguli, Cuttack and Bhubaneswar lie the same way along NH-16.
SIDES = {"SW": ("cuttack", "bhubaneswar", "jagatpur", "puri"),
         "NE": ("chandikhol", "bhadrak", "balasore", "jajpur", "kolkata", "paradip")}


def distance_km(a, b, c, d):
    p, q = math.radians(a), math.radians(c)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(d - b) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def eligible(desk):
    return desk.emergency_capable and desk.consented and desk.available


def choose(desks, location, disputed=False):
    """Pick one desk, or explain why a coordinator must."""
    def none(reason):
        return dict(selection="none", desk_id=None, desk_name=None, distance_km=None,
                    reason=reason, alternatives=[])

    if disputed:
        return none("location_disputed")
    usable = [d for d in desks if eligible(d)]
    if location["status"] == "landmark_only":
        name = location["landmark"].casefold()
        found = sorted((d for d in usable if any(re.search(rf"\b{re.escape(c.casefold())}\b", name)
                                                  for c in d.coverage)), key=lambda d: d.desk_id)
        if not found:
            return none("no_coverage_desk")
        # A landmark is not a coordinate, so this desk is never described as nearest.
        return dict(selection="configured_coverage", desk_id=found[0].desk_id, desk_name=found[0].name,
                    distance_km=None, reason=None, alternatives=[
                        dict(desk_id=d.desk_id, desk_name=d.name, distance_km=None) for d in found[1:]])
    if location["status"] != "fix":
        return none("location_missing")
    if location["accuracy_m"] > MAX_ACCURACY_M:
        return none("location_inaccurate")
    if location["age_at_trigger_s"] is None or location["age_at_trigger_s"] > MAX_AGE_S:
        return none("location_stale")
    ranked = sorted((round(distance_km(location["latitude"], location["longitude"], d.latitude, d.longitude), 3),
                     d.desk_id, d.name) for d in usable)
    ranked = [row for row in ranked if row[0] <= MAX_RANGE_KM]
    if not ranked:
        return none("no_desk_in_range")
    options = [dict(desk_id=i, desk_name=n, distance_km=round(km, 1)) for km, i, n in ranked]
    return dict(selection="nearest", reason=None, alternatives=options[1:], **options[0])


def side(text):
    words = set(re.findall(r"[a-z]+", (text or "").casefold()))
    found = [key for key, places in SIDES.items() if words & set(places)]
    return found[0] if len(found) == 1 else None


def road(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper()) or None


def compare(journey, heard):
    """Return (result, conflicting field). Unrecognised words are never treated as a match."""
    if not journey or not heard:
        return None, None
    checks = []
    for field, normal in (("road", road), ("travel_direction", side)):
        key = "direction" if field == "travel_direction" else field
        if not heard.get(key):
            continue
        ours, theirs = normal(journey[field]["value"]), normal(heard[key])
        if not ours or not theirs:
            checks.append(None)
        elif ours != theirs:
            return "conflict", field
        else:
            checks.append(True)
    return ("matched", None) if checks and all(checks) else ("unverified", None)
