# TARAQ Guardian · the car app

Native Kotlin and Jetpack Compose training APK for a parked Android Automotive OS emulator. No real emergency response. Live drill calls and SMS are possible only on an explicitly configured server. See the root README for current instructions. Manual SOS and simulated impacts exercise the local FastAPI service only. Use fictional data. Keep the active app in the foreground.

## Run on Windows

On the original development PC the AAOS test device is already configured. Start the backend in the parent directory, then run `.\start-device.ps1` from this folder. After the car launcher appears, run `.\install.ps1 -Serial emulator-5576` in another terminal here. This reuses the built APK. For GPS checks enable the emulator's system location setting as well as the app permission. Use only synthetic coordinates.

Use JDK 21, SDK Platform 35, Android SDK Build Tools 35, platform-tools and a running AAOS emulator. The Gradle 8.14.3 wrapper downloads build dependencies on the first run. Set JAVA_HOME and ANDROID_HOME to the installed JDK and SDK. Use a landscape automotive device. For the API 35 emulator, host GPU rendering with Vulkan disabled worked best on the development PC.

1. In the TARAQ root start the server with `python run.py` and leave it running on 127.0.0.1 port 8040. See the parent README for Python dependencies.
2. In another PowerShell terminal in this android folder run the commands below. Substitute the serial from the device list.

~~~powershell
.\gradlew.bat :app:assembleDrill
& "$env:ANDROID_HOME\platform-tools\adb.exe" devices
.\install.ps1 -Serial emulator-5576
~~~

The installer targets a virtual automotive device, installs the drill build, reverses port 8040 and places only the local vehicle identity into the driver's private app directory via run-as. No provider key or role token is compiled into the package. Repeat pairing after a device reset, server token change or loss of the ADB tunnel. A standalone APK opens unpaired. The server health check describes reachability only. A confirmed case read establishes a connected incident.

## Exercise

- In Settings, configure an optional fictional contact and offline speech preferences. The app stores one alias and optional number locally. It has no messaging permissions. Allow location for synthetic emulator fixes if desired. An incident includes a fix only if it has accuracy and is at most 60 seconds old. With separate permission in Settings, a summary of the last 30 seconds of travel is added. See ../docs/location-and-desks.md.
- Simulate crash opens the 35-second instrument. Tap I’m Safe before expiry for cancellation or Help Now for immediate activation. Manual SOS bypasses the timer. Confirmed cancellation returns to standby. A late safety report holds pending work for coordinator review.
- Active drills stay visible until a coordinator closes the training case. From this directory use the helper below, replacing CASE_ID with the full identifier from list.

~~~powershell
python coordinator.py list
python coordinator.py accept CASE_ID --name "Your name"
python coordinator.py close CASE_ID
~~~

- The client uses Room for the current session, OkHttp HTTP and authenticated WebSockets plus periodic snapshots. A disconnected client suppresses live status and retries. Keep the same installed app data until the service has reconciled the case. A server deadline can still activate if a cancellation cannot reach it. Reopening the app resumes saved work. A force-stopped app cannot transmit new information.
- The car uses packaged English WAV prompts generated locally with Windows speech synthesis. Spoken input, Hindi and Hinglish conversation and provider integration are outside this build. Test with sound enabled before relying on audio in a supervised exercise.

## Structure

MainActivity.kt contains the Compose screens and Instrument.kt the colours, icons and countdown clock. IncidentCore.kt holds one incident from the impact to its end: countdown, delivery that survives failures, and spoken updates. It reaches the outside only through the interfaces in Ports.kt, so it is tested without a car. Guardian.kt connects it to this car: Service.kt (server), Session.kt (saved incident), Locator.kt and Journey.kt (position and direction), Prompts.kt (sound) and Simulator.kt (made-up signals). Only loopback cleartext traffic is permitted for the local training tunnel. No production vehicle permissions, automatic crash sensing, background operation or road-use approval are implied.
