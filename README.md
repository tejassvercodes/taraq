# TARAQ

**TARAQ takes back a promise of help when it stops being true.**

After a crash, someone may say "an ambulance is coming". TARAQ is an in-car app and response desk that keep that promise separate from a confirmed unit. If the unit is cancelled, or nobody confirms it again in time, the driver is told.

> **Training only.** Every crash signal, ambulance and hospital desk is simulated. TARAQ is not connected to any emergency service. In a real emergency call your local emergency number (112 in India).

![The crash simulator](docs/images/simulator.png)

## What it does

- **Asks first.** After a possible crash the car asks "Are you okay?" and counts down 35 seconds. The driver can press I'm Safe or Help Now. With no answer the alert starts. SOS skips the wait.
- **Works out the direction of travel.** On a divided highway the side of the road matters. The car compares its last 30 seconds of GPS with a map, and says "unknown" when it isn't sure.
- **Keeps words and facts apart.** What a call taker says is stored as a report. Only the dispatcher page can confirm a unit.
- **Lets confirmations expire.** A unit that isn't confirmed again in time is shown and spoken as not confirmed.
- **Makes someone responsible.** A coordinator accepts each incident by name. If something is late, the desks show who must act, with a sound.
- **Survives a lost connection.** Alerts wait in the car and are sent once, with their original time.

![The coordinator console with an overdue incident](docs/images/console.png)

## How it is built

| Part | Folder | Made with |
|---|---|---|
| Car app | `android/` | Kotlin, Jetpack Compose, Room, Android Automotive OS |
| Server | `backend/` | Python, FastAPI, SQLite, WebSockets |
| Simulator, dispatcher and coordinator pages | `backend/web/` | JavaScript, Three.js |
| Roads, desks and prompts | `data/` | OpenStreetMap extract, fictional desks |
| Tests | `tests/`, `e2e/`, `android/app/src/test/` | pytest, Playwright, JUnit |

The server listens only on this computer (127.0.0.1). Phone calls (Sarvam) and texts (Fast2SMS) are optional and off by default.

## Run it

You need Windows and Python 3.10. In PowerShell:

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    python run.py --simulate

Open these pages on the same computer:

- http://127.0.0.1:8040/simulator
- http://127.0.0.1:8040/dispatcher
- http://127.0.0.1:8040/console

Each page asks for a short code. Get one in a second PowerShell window:

    .\Pair-Taraq.ps1 simulator
    .\Pair-Taraq.ps1 dispatcher
    .\Pair-Taraq.ps1 console

### With the car app

You also need JDK 21, Android SDK 35 and a running Android Automotive emulator. Build the app once, then start everything together. Replace the serial with yours from `adb devices`.

    cd android
    .\gradlew.bat :app:assembleDrill
    cd ..
    .\Start-Taraq.ps1 simulate -Serial emulator-5576

More detail is in [android/README.md](android/README.md). `python preflight.py` checks that the computer is ready and sends nothing.

### Real calls and texts

Leave these off unless everyone who could be contacted has agreed. Never use an emergency or hospital number. See [the voice agent](docs/SARVAM-AGENT.md) and [texts](docs/FAST2SMS.md).

## Tests

    python -m pip install -r requirements-dev.txt
    python -m pytest -q -n 4
    npm test

Car tests: `.\gradlew.bat :app:testDebugUnitTest` inside `android`. Browser tests: `npm ci`, `npx playwright install chromium` and `npm test` inside `e2e`.

| Test | Result |
|---|---|
| Server, with calls and texts mocked | 303 passed |
| Car, without an emulator | 43 passed |
| Web pages | 12 passed, and 15 in a real browser |
| Safety limits removed on purpose | 18 of 18 noticed by the tests |
| Direction of travel, 800 simulated drives on NH-16 | 734 right, 0 wrong, 66 "unknown" |

More results are in [docs/RESULTS.md](docs/RESULTS.md) and [docs/location-evaluation.md](docs/location-evaluation.md).

## Limits

- The current version has been tested automatically, not on an emulator or in a live drill. An earlier version was. Four of its eight live drill calls failed.
- It has never been tested on a real road, and there is no evidence that it shortens response times or reduces injuries.
- The map covers only the area around Manguli, near Cuttack in Odisha.
- On NH-16 itself, a simple rule using only the car's heading was right on all 800 drives. TARAQ's method helps off the highway, where that rule names the wrong road.
- Without a usable location the call is blocked until a coordinator chooses a desk.
- The car app and its spoken prompts are in English only.

## Credits

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. 3D view uses [Three.js](https://threejs.org) r160, MIT licence, included in `backend/web/vendor`.
