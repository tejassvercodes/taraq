# TARAQ automotive UI verification

## Design
Native Compose interface with a 60/40 landscape composition: current situation on the left, readiness or response facts on the right. Countdown replaces the right panel during the existing 35-second window. Persistent bottom actions stay separate from scrolling content. Neutral day/night surfaces, 22 dp panel corners, 14 dp controls, restrained line icons and 17–56 sp type. Primary actions are 65–86 dp high; header and theme controls are 52–56 dp. Red identifies emergency actions. Settings retain local-only fictional contacts, optional location, offline prompts and Auto/Light/Dark appearance.

Uizze workflow used for inspection, generated visual target, implementation and emulator review. No licensed Uizze assets or authenticated library resources were available. The 21st search returned generic web dashboards, none suitable for this native automotive interface; no component code was imported.

Target: screenshots/design-target.png, 1836 × 856. Emulator screenshots: 1600 × 960 including automotive system bars; application viewport 1600 × 745. Visual comparison used the same landscape proportions. Native font metrics, stacked status values and OS chrome differ from the generated target; this is not a pixel-identical reproduction. All UI is native text and controls, not a raster backdrop.

## Verified
- Gradle :app:assembleDebug and :app:lintDebug successful. Lint: 0 errors, 22 warnings (dependency/API age and existing project warnings). Explicit includeSubdomains=false added to the existing loopback network domain; its default behavior is unchanged.
- Python backend suite: 8 passed; one pytest plugin deprecation warning.
- AAOS API 35 emulator driver display: light and dark standby, Settings, crash countdown, cancellation, manual SOS, safe-for-review, coordinator closure and return to standby.
- App restart during a disconnected countdown recovered the saved session. Service offline was visible. Reconnection and timeout produced one active training case; the case was subsequently closed through the coordinator.
- Density 200 and 250, with font scale 1.0 and 1.3. At the larger setting, readiness content scrolls; primary actions remain fixed and readable.
- Keyboard Tab reached a theme control in the accessibility hierarchy. Headings, native buttons, selected theme semantics and named prompt switch remain available.
- Auto appearance restored after inspection. Its unchanged schedule is light from 06:00 to 18:00 device-local time; manual overrides persist. A live clock-boundary transition was not exercised.
- Guardian.kt and Incident.kt SHA256 hashes unchanged from before redesign. No timer, SOS, cancellation, delivery, retry, persistence, authorization or training routing implementation changed.

## Evidence
premium-light.png, premium-dark.png, premium-countdown.png, premium-cancelled.png, premium-active.png, premium-review.png, premium-settings.png, premium-large-text.png and premium-offline.png in screenshots/. Countdown, cancellation and active screenshots were captured before final neutral Settings polish and the empty call-label fallback; layout and behavior in those screens are unchanged except the fallback now says Not started instead of a blank value.

Desktop APK: TARAQ-v4.0-Training.apk
SHA256: 8CDAA9CD54DBA88C61345D91D65B6F7993CF6A5705EAB4F46353C33F54B85C91

## Limits
Emulator verification only; no physical vehicle, driver-distraction certification, TalkBack session or rotary-controller validation. Very narrow portrait layouts and extreme accessibility scaling still need device coverage. Loading and server rejection messages were inspected in code, not individually fault-injected. No real emergency services are called. Android screencap intermittently emitted a native mutex warning but produced valid PNG captures; this is not an app crash. No exact 1:1 screenshot comparison at the generated target's native resolution is claimed.

## Update after the redesign
Guardian.kt has since changed, so the unchanged-hash statement and APK hash above describe the earlier build. Two faults were found on the emulator and fixed: a case closed while the vehicle was offline left the app stuck on a pending decision, and loading a voice prompt could freeze the main thread. Audio now loads on a background lane. Cancellation, Help Now, assignment display, timeout, restart recovery, late safety report, closure while offline, offline SOS delivery and prompt stop were rechecked on the API 35 emulator with no freezes or crashes recorded.

Current APK SHA256 (Stage 3 build): F04010E7FA20678B104820FC0C255460FA5E21232007FEE13D2ED897C2F03268
