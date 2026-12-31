# Stage 5 operations and demo

## Laptop

Run `python run.py` from the TARAQ folder and open [the local console](http://127.0.0.1:8040/console). If the backend is already running, reuse it. Keep the operator API on loopback. Copy the one role token you need from `.local/tokens.json` into the console. Tokens stay in the browser tab’s memory. Use separate browser tabs for coordinator, dispatcher, intake, hospital and supervisor roles.

The console shows the active queue, attributed evidence timeline, estimated vehicle approach and a local OpenStreetMap snapshot. It labels coordinates as a reported fix and shows its age at activation. Assignment, intake, readiness, contact SMS and Sarvam submission have separate status fields. Server-side permissions apply to every action. The console disables controls when its connection is stale.

## Crash simulator

Start with TARAQ at standby on the paired AAOS emulator. From TARAQ, run:

```powershell
.\android\crash-simulator.ps1 -Serial emulator-5576
```

The script opens the existing developer control. Press Enter once when prompted. The simulator injects one fixture through that control and the normal 35-second countdown starts. This keyboard bridge uses ADB and the local AAOS emulator. It has no physical crash sensor input.

## Dispatcher phone

For a live supervised call, use the approved test number and committed English agent. Start the backend with `--enable-desk-exercise` and the desk settings described in [Stage 4](STAGE4-PROVIDERS.md). Accept the incident in the coordinator console, select or release the eligible fictional desk as needed, and press **Place exercise desk call**. Press **Check call outcome** after the call to reconcile provider analytics. Only an authenticated dispatcher action records a simulated ambulance assignment. Keep automatic contact calls disabled if both paths use the same phone.

## Contact phone

Before starting the incident, open a separate PowerShell window and run:

```powershell
python run_inbox.py --host <laptop-private-Wi-Fi-IP>
```

Open the URL printed by the script on a phone connected to the same private Wi-Fi and enter the short-lived inbox key. The key expires after 45 minutes. The viewer only displays notices created after it launches for the single approved test contact stored in local configuration. On activation, the phone browser should show **SMS simulated**. This is an open browser inbox with polling. It sends no SMS or push alert.

The inbox listener has no staff actions or raw incident details. Use trusted private Wi-Fi and exercise data. The local HTTP demo is for rehearsal. A hosted or production deployment needs HTTPS and participant identity management.
