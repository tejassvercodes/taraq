# Stage 3: location reconstruction and desk selection

Training only. Desks are fictional and no call is placed.

## Location reconstruction (vehicle)

With separate permission, off by default, the app keeps the last 30 seconds of GPS fixes in memory. A trigger freezes those fixes, and the first alert is sent without waiting for them. `Journey.kt` then compares the path with a packaged road extract and sends only a derived summary.

- A field is an estimate or unknown. Access is always unknown. The summary never claims where the vehicle came to rest.
- Direction needs at least four recent fixes, accuracy of 30 m or better and at least 40 m of consistent movement. Parked, stale or jumping traces give no direction.
- The road is withheld when another road fits almost as well. A compass heading may still be given.
- The carriageway is stated only when the fixes are clearly closer to one side. The two sides are 20 to 30 m apart, so it is often withheld.
- Cuttack and Bhubaneswar lie the same way from Manguli. Chandikhol and Bhadrak lie the opposite way.

## Desk selection (server)

`backend/selection.py` removes desks without emergency service, consent or availability, then picks the nearest by straight-line distance. A landmark uses a configured coverage desk and is never described as nearest. Without a usable location within 50 km of a desk, the call is blocked and the coordinator is asked to choose.

A read-back that contradicts the recorded road or direction marks the location as disputed, holds the call and disputes any assigned unit. A corrected read-back clears that dispute, but the coordinator must release the held call with POST /incidents/{iid}/desk.

## Evaluation

See [location-evaluation.md](location-evaluation.md). Regenerate with `gradlew :app:testDebugUnitTest` in android; the report is written to android/app/build. Server rules are covered by tests/test_location.py.

## Limits

- Synthetic traces over real map geometry, not road tests. Real GPS errors can be larger.
- A road missing from OpenStreetMap, such as an unmapped service road, can be mistaken for NH-16.
- The map covers about 10 km around Manguli. Elsewhere only a compass heading is available.
- Direction names are configured for this corridor only. Road connectivity is not modelled.
- Distance is a straight line, not travel time. Desk coordinates are invented.
- The 100 m, 60 second and 50 km limits are exercise settings.

## Map data

Roads and places (c) OpenStreetMap contributors, available under the [Open Database License](https://www.openstreetmap.org/copyright). Extracted on 19 December 2026 with `tools/build_map.py`.

## Left for later stages

Telephone numbers and the call itself belong to Stage 4. The operator map belongs with the Stage 5 dashboard.
