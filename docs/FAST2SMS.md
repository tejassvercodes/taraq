# Fast2SMS Quick · TRAINING DRILL

Use only for a supervised, provider-permitted exercise with prior consent. Never use emergency lines, real hospitals or arbitrary recipients. No change to an account or recharge is part of setup.

## Configure privately

Work in the TARAQ project root. Add these names to your existing .env. Keep voice settings intact. Never post credentials or phone numbers in chat or screenshots.

| Name | Local value |
| --- | --- |
| SMS_PROVIDER | fast2sms for Quick. Defaults to simulated. The phone option skips sending. |
| LIVE_SMS | false during checks. true only after explicit approval for live operation. |
| FAST2SMS_API_KEY | Private authorization key from the provider’s API panel. |
| SMS_APPROVED_RECIPIENTS | Comma-separated consenting mobiles, each +91 and ten ASCII digits beginning with 6–9. |
| SMS_MAX_PER_INCIDENT | 3 by default, lower to 0–2 to restrict. |
| SMS_MAX_TOTAL | 10 by default, lower to 0–9 to restrict. |

The call allowlist is separate. Quotes and external whitespace are stripped. Restart the updated server after changes. The simulation command ignores .env. Use one server per database. For a private check leave LIVE_CALLS off. Ensure that another process is not already handling the same exercise database. Check /health before starting the car. Never start live mode as a way to test settings.

## Verify before authorising

Check Quick API Access, IP restrictions, DLT eligibility, the per-part Quick rate, applicable charges, wallet balance and recharge requirements in the panel. Confirm provider rules permit the use case. Quick SMS comes from a random sender number or ID, not the rented voice number. Manual review can delay a message or lead to rejection. See the [Quick guide](https://www.fast2sms.com/help/quick-sms-api-guide/) and [POST reference](https://docs.fast2sms.com/reference/quick-sms-post).

Save a consenting test contact in the updated car APK. Enable “Contact agreed to drill SMS” and save. The operator tool reads the paired debug emulator's local settings privately. Substitute its serial if necessary. The local check does not contact the provider or verify balance or account eligibility.

    python tools/test_communications.py fast2sms

Only after separate approval for a billable text, set LIVE_SMS true locally. Keep the automatic live server off while performing a single isolated test. Verify the masked suffix, then type SEND ONE at the prompt to approve one message. Any other input cancels.

    python tools/test_communications.py fast2sms --emulator emulator-5576 --send

Turn LIVE_SMS off again before any unapproved run. For authorised automation start the updated backend only with explicit approval via .\Start-Taraq.ps1 live. This uses .env with preflight and typed confirmation and can automatically send on activation, dispatcher assignment and its cancellation. The phone gateway is disabled under this policy. No gateway app is required. The former separately launched backend does not gain these changes automatically.

## Outbox and privacy

The contact stays in the car. The server matches its SHA-256 digest to the approved list in memory and submits a single mobile to the provider. Editing the saved number resets consent. In an active alert scroll the status pane and tap Stop further SMS. This stops later work once the server receives the withdrawal. Offline changes cannot recall a request already submitted or in flight. A cancelled countdown never queues a text.

An incident, update kind and assignment event identify one durable reservation. The worker rechecks state, revision sequence, age, consent and quotas before reserving. Jobs older than 60 seconds are skipped. Approval holds, unknowns and failed attempts count toward the budget, including operator tests. Limits are per exercise database, not a provider-wide cap. The service uses fixed English GSM-safe templates up to 160 characters. Alert time is IST. No transcript is copied into a message.

Queued and sending are local states. Submitted means a positive response and request ID. Awaiting approval means held for review. Failed and skipped show local reasons. An interrupted request becomes unknown. Never automatically resend an unknown result. No delivery-report integration is included. Review the provider panel privately.

411 indicates a mobile format problem. 412–414 indicate an API key or IP restriction. 416 means low balance. 427 means the number is blocked. 428 means Quick API Access is disabled. 998 means DLT-only access. 999 indicates a Rs 100 recharge requirement. Check current provider terms before any expenditure.
