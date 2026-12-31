# TARAQ 4.0 · Tesseract · TRAINING DRILL

## 1. Theme and problem
Track 3, Emergency Care that Saves Crash Victims. After an incident on NH-16 near Manguli a driver might mistake a promise for a unit assignment or miss a cancellation. A coordinator needs to know when to check again.

## 2. Solution overview
Native Android Automotive OS app plus a local incident service, vehicle simulator, dispatcher role-play and coordinator console. No real emergency service is integrated. No medical assessment or actual dispatch.

## 3. How it works
Enter applies a simulator sample. AAOS classifies the signal and reports the result. I’m Safe cancels, Help Now activates immediately and a 35-second timeout activates automatically. SOS bypasses the timer. The car reconstructs the approach. Voice and contact workers operate independently. Only the dispatcher page can confirm a unit. A cancellation invalidates prior speech. If the unit is not reconfirmed in time, the car and the desks say so and stop treating it as help on the way. A coordinator accepts an incident with a name, and an overdue incident shows who must act. Close it on the console, then return to standby.

## 4. Setup and run
Windows, Python 3.10, JDK 21, Android SDK 35, platform tools and an already booted Android Automotive virtual device with an active driver. A clean archive does not include an emulator image. Use a fresh virtual environment in PowerShell.

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    .\Start-Taraq.ps1 simulate -Serial emulator-5576

Replace the serial with your emulator from adb devices. Set ANDROID_HOME if needed. To rebuild after edits, run .\gradlew.bat :app:assembleDrill inside android first. For backend only use python run.py --simulate instead of the launcher. The server binds to 127.0.0.1 on port 8040. Open /simulator, /dispatcher and /console. In a second shell run each command privately and paste the short code into the matching tab.

    .\Pair-Taraq.ps1 simulator
    .\Pair-Taraq.ps1 dispatcher
    .\Pair-Taraq.ps1 console

Optional USB dispatcher phone: pass -Phone with its adb serial to the launcher. Open http://127.0.0.1:8040/dispatcher there and use .\Pair-Taraq.ps1 dispatcher -Phone. Close with Ctrl+C. Use python preflight.py to check readiness without sending. Default simulation ignores .env. Do not use --live or standalone send utilities without separate approval, consent and verified training disclosure. Never contact hospitals or emergency lines.

## 5. Data and components
Kotlin, Compose, Room, FastAPI, SQLite, WebSockets, browser pages and local synthetic signals. See data/, tools/build_map.py and docs/location-evaluation.md. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. The 3D simulator view uses [Three.js](https://threejs.org) r160, MIT licence, included in backend/web/vendor. No custom model weights. Optional Sarvam and Fast2SMS access is external. See .env.example and docs/SARVAM-AGENT.md and docs/FAST2SMS.md.

## 6. Results and where it fails
This repository has changed since the version submitted on 20 December 2026. The live drills, the video and the emulator runs used the submitted version. The later changes were tested automatically, not on an emulator or in a live drill.

    python -m pip install -r requirements-dev.txt
    python -m pytest -q -n 4
    npm test

Inside android run `.\gradlew.bat :app:testDebugUnitTest`. For the browser tests run `npm ci`, `npx playwright install chromium` and `npm test` inside e2e. Full detail is in docs/RESULTS.md.

| Test | Result |
|---|---|
| Server tests, with providers mocked | 303 passed |
| Car tests, without an emulator | 43 passed |
| Web page tests | 12 passed, and 15 in a real browser |
| Safety limits removed on purpose | 18 of 18 noticed by the tests |
| Simulated drives on real NH-16 map data, 800 held-out traces | 734 directions correct, 0 wrong, 66 withheld |
| Nearest-side rule on the same traces | 134 wrong |
| Heading rule on the same traces | 0 wrong, but wrong on all 300 traces off the highway, where TARAQ named no highway direction |
| Live drill calls through Sarvam, 19 and 20 December 2026 | 4 completed, 4 failed |
| Live drill texts through Fast2SMS | 12 accepted by the provider. Acceptance is not delivery. |

Where it fails. Four of eight live drill calls failed, mostly during setup. Without a usable location the call is blocked until a coordinator chooses a desk. Without GPS movement the direction is unknown. A road missing from the map can be mistaken for NH-16. The map covers only the area around Manguli. Offline alerts wait until a connection returns. Texts can be held by the provider. There is no road test, night or rain trial, or evidence of reduced injury or response time.

Simulated: crash signals, GPS route and hospital desks. Role-played: ambulance dispatcher. No real emergency service was contacted.

## 7. Demo and pitch links
- Demo video (1 minute 58 seconds): https://drive.google.com/file/d/1nJ5z5KF8aUb7fFXscdb5kZ9Ec--RDxlC/view?usp=sharing
- Pitch deck (PDF): https://drive.google.com/file/d/1tn8u4KBxjCHAoCkZBipDKxufcOClvm4e/view?usp=sharing

In the video the dispatcher's spoken answer is shown as "reported by phone". It is not a verified assignment. The cancellation correction is implemented and tested but is not shown in the video.

## 8. Team
Team Tesseract. All members are second-year BE CSE students at Chennai Institute of Technology.

| Member | Role |
|---|---|
| Tejassver Rishi (Team Lead) | Backend and safety |
| Shri Adhithya | Product and automotive |
| Pooja | AI and voice |
