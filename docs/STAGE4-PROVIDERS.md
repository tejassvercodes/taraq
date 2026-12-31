# Stage 4 provider setup

Run these commands from the TARAQ folder. Set the listed variables in the local terminal or through your secret manager. Keep secrets out of chat, the APK and version control.

## Sarvam Voice Agents

Create a dedicated test agent and publish a version. Connect a telephony number to the workspace. Have the agent identify the call as a TARAQ connectivity test and avoid requesting personal or medical information. Use your own number or an opted-in tester's number for the destination.

- `SARVAM_API_KEY`, `SARVAM_ORG_ID`, `SARVAM_WORKSPACE_ID`
- `SARVAM_AGENT_ID` and `SARVAM_AGENT_VERSION` for the published agent
- `SARVAM_CONNECTION_ID`, `SARVAM_FROM_NUMBER`, `TARAQ_CALL_TEST_TO`

Run `python tools/test_communications.py call` for local validation. Add `--send` to place one real test call.

## Twilio SMS

Create a Twilio API key and configure an SMS-capable sender. Verify a consenting test recipient in Twilio if using a trial. Trials may restrict custom text, so use the Console's approved test message if the trial rejects the harness body.

- `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY` (key SID), `TWILIO_API_SECRET`
- `TWILIO_FROM_NUMBER`, `TARAQ_SMS_TEST_TO`

Run `python tools/test_communications.py sms` for local validation. Add `--send` to submit one real test message. Use full international phone numbers for all sender and recipient settings.

Provider acceptance indicates submission only. Confirm the call or message outcome in the provider console and on the recipient device.

## Use the contact saved in TARAQ

On the debug AAOS emulator, save a consenting test contact with a full international number. Configure the corresponding `TARAQ_CALL_TEST_TO` or `TARAQ_SMS_TEST_TO` to exactly that number. Run `python tools/test_communications.py call --emulator emulator-5576` or the same command with `sms`. Use the emulator serial reported by ADB if different. The tool checks the active driver's saved contact against that channel's approved recipient. Add `--send` only when the recipient is expecting a call or text.

## Enable calls from alert activation

Put the Sarvam variables above in `TARAQ/.env`. Set `TARAQ_CALL_TEST_TO` to your own or a consenting tester's number. Install the updated APK and save that same number in TARAQ Settings. From the TARAQ folder, start the server with `python run.py --enable-contact-calls`. Use `python run.py` to run with contact calls disabled.

Manual SOS, Help Now, and crash countdown expiry can each activate one incident. A call is attempted once only when the saved number matches the approved server number. An alert cancelled before activation creates no contact notification. The app sends a matching digest rather than the phone number to the local backend. The provider receives only the approved destination and agent configuration. Use the dedicated test agent.

SMS is simulated locally and never sent. Contact calls appear independently from the simulated response desk and unit assignment. Submitted means Sarvam accepted the request. A timeout, restart around submission, or ambiguous response is shown as unconfirmed and will not automatically redial.

## Supervised dispatch desk exercise

Use the English dispatch drill agent with three Sarvam input variables enabled for model context: `taraq_case`, `taraq_trigger`, and `taraq_scene`. In its instructions, tell it to read these as exercise facts and disclose unknowns. Commit the agent and set `SARVAM_AGENT_VERSION` accordingly. The server supplies the incident reference, activation reason and availability of location evidence. It withholds coordinates and other personal details from this exercise.

Set `TARAQ_DESK_TEST_ID=SIM-DESK-A` in `.env`. The fictional desk routes to the separately approved recipient in `TARAQ_CALL_TEST_TO`. Start the server with `python run.py --enable-desk-exercise`. Keep automatic contact calls disabled during this exercise if both paths use the same test phone.

1. Start an incident on the emulator. Wait for activation and run `python android/coordinator.py list`.
2. Run `python android/coordinator.py accept INCIDENT_ID`. If the incident has no eligible desk, use `python android/coordinator.py select-desk INCIDENT_ID --desk-id SIM-DESK-A` after reviewing the exercise location. Resolve any dispute or cancellation review before starting a fresh exercise.
3. Run `python android/coordinator.py desk-call INCIDENT_ID` once. The server checks ownership, location revision, holds and desk mapping before reserving one outbound attempt.
4. After the call ends, run `python android/coordinator.py desk-status INCIDENT_ID`. This checks Sarvam analytics for the exact submitted attempt and records provider connectivity and reported language when available. It does not update ambulance assignment. If analytics is pending, run only the status check again.

The supervised exercise is tested with a mocked Sarvam response. Live exercise input variables and provider analytics have yet to be verified together. Automatic calls to participating hospitals and in-car voice cancellation require further implementation and validation.
