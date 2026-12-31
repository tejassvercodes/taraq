# TARAQ 4.0 results · TRAINING DRILL

## After the submission · 31 December 2026

These are automated tests of the current code. It has not been run on an emulator or in a live drill. Everything below this section describes the version submitted on 20 December 2026.

| Test | Result |
|---|---|
| Server tests, with providers mocked | 303 passed |
| Lines and branches of the server covered | 97% |
| Car tests, without an emulator | 43 passed |
| Web page logic | 12 passed |
| Browser tests: a full drill, typing kept during updates, sign-out, page checks for accessibility, 320 px width | 15 passed |
| Safety limits removed one at a time | 18 of 18 noticed (15 server, 3 car) |

What changed: a confirmed unit must be reconfirmed or the car and desks are told it is no longer certain. An incident has a named owner and an overdue alarm. Sessions, request limits and page protections were added. The server and car code were split into smaller parts. The local phone inbox and USB gateway were removed. The car screens were not redesigned, and large text, screen readers and other languages have not been tested there.

## Live drills · 19 and 20 December 2026

Counted from the local live database. Crash signals were simulated and the dispatcher was a consenting role-player.

| Channel | Outcome | Count |
|---|---|---:|
| Sarvam drill calls | Completed | 4 |
| Sarvam drill calls | Failed | 4 |
| Fast2SMS texts | Accepted by the provider | 12 |

Two further call requests were setup diagnostics, one rejected and one submitted, and are not counted as drills. Three later cases were stopped by the local call limit. Accepted texts are not confirmed deliveries. One text is shown arriving in the demo video.

In the recorded drill the spoken answer was stored as a report and the assignment stayed unconfirmed. Two live cases had a unit confirmed on the dispatcher page. Cancelling an assigned unit has been tested in simulation, not in a live drill.

## Automated tests · 20 December 2026

89 backend tests passed with provider requests mocked.

## Simulated evaluation · 19 December 2026

81 backend tests passed after extracting the scanned source archive, with one dependency deprecation warning. A local TestClient opened /health and all three browser pages with both live channels disabled. Android debug build passed and eight Android JVM tests passed (four journey, one impact and three speech). Provider requests were mocked.

## Emulator and browser

Pothole and hard braking returned below threshold. Severe impact entered the countdown. I’m Safe cancelled. SOS activated a manual case with a blocked call when location was unavailable and one simulated SMS. Browser simulator, coordinator and dispatcher layouts checked at 1366 and 390 px without page-level horizontal overflow.

After earlier stale state, automation timing failures and an emulator stall, the emulator was restarted with a single QA client. Three consecutive runs then completed using an isolated database, three distinct synthetic contact fingerprints, Playwright, the AAOS emulator and simulated providers.

| Speed | Voice approach | Unit | Crash to activation | Simulated SMS |
|---|---|---|---|---|
|82 km/h|towards Chandikhol, NH-16 near Manguli Square|QA-24|35.11 s|3|
|83 km/h|towards Cuttack, NH-16|QA-25|35.08 s|3|
|84 km/h|towards Chandikhol, NH-16 near Manguli Square|QA-26|35.10 s|3|

All three activated at countdown expiry, received a unit, were accepted, cancelled and closed. All nine simulated message bodies differed. The timings are activated_at minus crash_time and do not measure ambulance response. Vehicle and coordinator captures show the drill state. See location-evaluation.md for the separate synthetic route study.

## Limits

Not run in this simulated evaluation: live call or SMS (see above). Not run at all: real-world GPS, weather, cabin audio timing before/during/after cancellation, supervised human timing study, clinical outcomes or public dispatch integration. Server restart and provider failures are covered only to the extent exercised by automated tests. An interrupted provider attempt can remain unknown.
SOS activated without GPS and the call was blocked. Offline Help Now recovered one incident and one simulated text after app restart and reconnection.
