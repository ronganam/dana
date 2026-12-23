# AGENTS.md

Android clients of **Dana** (the assistant). The server is `../server` (its `AGENTS.md` / `docs/` cover the APIs); the repository map is `../AGENTS.md`. This file is the map — read the matching `docs/` file before changing an area. Your own server, devices (serials), TV defaults, Firebase config and publish token are not in the repository: they live in your site (`../site/android.env`, `tv-defaults.json`, `google-services.json`; `../docs/site.md`), and `../site/AGENTS.md` describes the deployment when it exists.

## Modules and variants

| Variant | Package | Source sets | Target devices | Build / deploy |
|---|---|---|---|---|
| `:app` **phone** flavor | `io.github.ronganam.dana` | `main` + `phone` | Android 8+ phones, foldables included | `bin/deploy-app.sh` publishes; install `adb -s <phone> install -r app/build/outputs/apk/phone/release/app-phone-release.apk` |
| `:app` **kiosk** flavor ("Dana Kiosk") | `io.github.ronganam.dana.kiosk` | `main` + `kiosk` + `wake` + `nopush` | a wall-mounted Android tablet | `bin/deploy-kiosk.sh` |
| `:app` **tv** flavor ("Dana TV") | `io.github.ronganam.dana.tv` | `main` + `tv` + `wake` + `nopush` | Google TV / Android TV | `bin/deploy-tv.sh` |
| `:wear` | `io.github.ronganam.dana` (same id + **same signing key** as phone) | `wear/` | Wear OS 3+ watches | `bin/deploy-app.sh --watch-ip <ip:port \| serial>` |
| `:watchface` | `io.github.ronganam.dana.watchface` (same signing key) | `watchface/` | Wear OS 4+ (Watch Face Format, resources only) | `bin/deploy-app.sh --watch-ip …` installs it too; its slots default to `:wear`'s complications (events / tasks 1–4) |
| `:protocol` | Android library `io.github.ronganam.dana.protocol` | `protocol/` | | the phone ↔ watch Data Layer paths (`WearPaths`) and payloads (`WearPayloads.kt`), and what both apps need to pair (`Pairing.kt`), used by `:app` and `:wear` |

- Flavor rules (by addition): `main` holds what every flavor has — code, and in `src/main/AndroidManifest.xml` only the permissions and components all three use. Phone-only manifest entries (call recordings, watch bridge, system assistant, notification listener, pop-ups, push, widgets, in-app updates, the launcher entry) are in `src/phone/AndroidManifest.xml`; the kiosk and TV manifests only add their own. Never add a component to `main` and strip it with `tools:node="remove"`. Phone-only code with its own dependencies or no shared callers goes in `src/phone` (push: FCM and UnifiedPush, widgets, the voice-interaction services), with a no-op twin in `src/nopush` for kiosk/TV when shared code calls it; wake word + hands-free session in `src/wake` (kiosk + TV). `BuildConfig.KIOSK` / `BuildConfig.TV` for small runtime differences. Every permission and why: `docs/permissions.md`.
- `docs/kiosk.md`, `docs/tv.md` and `docs/wear.md` name the device each flavor was tuned on and its quirks; check a change on your own hardware (or an emulator of the same form factor) for each flavor it touches.
- Several devices or emulators may be attached at once: always pass `-s <serial>` to `adb` and the scripts.

## Build, test, publish

**Setup**: the Android SDK (`ANDROID_HOME=~/Android/Sdk`, or `sdk.dir=/path/to/sdk` in a gitignored `local.properties` here) and a JDK 21 for the Gradle daemon; without one, Gradle downloads it (foojay). Details: `docs/release.md` → Setup.

> [!WARNING]
> Never run bare `./gradlew installDebug`: it runs for every module and can put the Wear APK on the phone. Always name the module and flavor.

**Fast loop** (edit → build → run, emulators only — the script refuses any serial that isn't `emulator-*`):

```bash
bin/dev-install.sh phone --boot    # :app phone debug → emulator-5554 (AVD $PHONE_AVD, default "dana_phone"; set it in ../site/android.env); --boot starts the AVD if needed
bin/dev-install.sh watch --boot    # :wear debug → emulator-5556 (AVD "dana_watch"; booted alone by other means it is emulator-5554: pass -s)
bin/dev-install.sh kiosk|tv        # the other flavors, same emulator-5554
# by hand: ./gradlew :app:assemblePhoneDebug && adb -s emulator-5554 install -r -t app/build/outputs/apk/phone/debug/app-phone-debug.apk \
#   && adb -s emulator-5554 shell am start -n io.github.ronganam.dana/.MainActivity
# watch:   ./gradlew :wear:assembleDebug && adb -s emulator-5556 install -r -t wear/build/outputs/apk/debug/wear-debug.apk \
#   && adb -s emulator-5556 shell am start -n io.github.ronganam.dana/io.github.ronganam.dana.wear.MainActivity
```

Build only the variant you need (`:app:assemblePhoneDebug`, not `assembleDebug`). With a warm daemon a one-line change rebuilds the phone APK in ~3 s and a no-change build is <1 s (configuration cache); a clean phone debug build ~30 s. Boot one emulator at a time and stop it after (`adb -s <serial> emu kill`); `./gradlew --stop` frees the daemons (Gradle `-Xmx4g` + Kotlin daemon `-Xmx3g` in `gradle.properties`: measured peak RSS ~7.5 GB for the phone + watch release build, ~9 GB building all eight variants at once). The first compile after the Kotlin daemon starts is slower (~45 s clean) than with a warm one (~26 s).

```bash
./gradlew :app:compilePhoneDebugKotlin :app:compileKioskDebugKotlin :app:compileTvDebugKotlin   # compile all flavors
./gradlew :app:testPhoneDebugUnitTest      # JVM unit tests (app/src/test; contract tests read ../server/tests/fixtures directly); no instrumentation tests
./gradlew :wear:testDebugUnitTest          # the watch's JVM unit tests (wear/src/test: the shopping model)
./gradlew :protocol:testDebugUnitTest      # the phone ↔ watch payloads round-trip
./gradlew :app:lintPhoneDebug :wear:lintDebug   # lint; :app's known issues are in app/lint-baseline.xml, so only new ones fail

# Publish phone + watch APKs to the server (bumps versionName/Code of :app and :wear; notes without semicolons).
# SERVER_URL and the publish token (or APP_PUBLISH_TOKEN_CMD) come from ../site/android.env.
bin/deploy-app.sh --bump X.Y.Z --notes "What changed"
```

CI (`../.github/workflows/ci.yml`, the `android` job, on changes under `android/` or `server/tests/fixtures/`) runs the unit tests, `:app:assemblePhoneDebug`, `:wear:assembleDebug`, both lint tasks and the kiosk / TV compiles, and fails when a copy of a server fixture (`*_web.json`, `golden.sse`) sits anywhere under `android/` and differs from the server's. The phone also offers published versions in Settings → App Update. Commit the version bump (`app/` and `wear/build.gradle.kts`) with the change.

**Critical rules** (details in `docs/release.md`):
- `:app` and `:wear` must be signed with the **same key**, or every watch→phone message is silently dropped.
- Release builds run R8 (phone flavor: pass-through via `proguard-phone.pro`); kiosk/TV deploy scripts also force AOT compilation.
- The Gradle daemon runs on JDK 21 (`gradle/gradle-daemon-jvm.properties`, downloaded through its `toolchainUrl.*` entries when the machine has none; regenerate them with `./gradlew updateDaemonJvm --jvm-version=21`); `gradle.properties` turns on the build cache, configuration cache and parallel builds; keep build logic configuration-cache safe (no `project` access at execution time).
- Release builds reach the server over **HTTPS only**; debug builds also allow plain http (`src/debug`). A LAN server without TLS: `ALLOW_CLEARTEXT=true` in your site's `android.env` (`docs/release.md` → HTTPS).
- A deployment's setup lives in its site, which the build reads when present: `../site/android.env` (`LAN_DNS_SERVERS`, `ALLOW_CLEARTEXT`; `SERVER_URL` only for publishing), `tv-defaults.json`, `google-services.json` (direct push through FCM; without it the phone uses UnifiedPush). No build has a server or token built in: the phone and the watch pair with a code (`docs/phone.md` → Pairing). Release signing stays in the gitignored `keystore.properties` — `docs/release.md` → Your site.

## Architecture (shared)

- **ViewModel + controllers**: `MainViewModel` (an `AndroidViewModel`) is a thin composition root. Feature logic lives in plain controller classes in `ui/viewmodels/`: `ConversationsController` (every conversation from any device, `GET /api/conversations`, for the thread's "All conversations" sheet), `ChatController` (the shared thread / sessions and the requests that start or follow a run; it composes `ChatTranscript`, `ChatRunRenderer`, `ChatPrompts`, `ThreadView`, `RunStreamClient`, `ChatVoice`, `ChatUndos`, `ChatCache` — `docs/phone.md` → Chat stream), `AboutController`, `TasksController`, `MemoryController`, `ProjectsController`, `CallsController` (call recordings/upload), `NotificationsController` (Messages), `RealtimeCallController`, `ShellController` (main-screen place, picks, thread open/closed, ask-bar draft), `DayController` (today's calendar events for the day view), `NowController` (`/api/now`: the Day's line and cards, act + Undo, hidden cards, disk cache), `DraftsController` (the answers Dana prepared, on the Open loops card and page: what the user typed and chose in each, Send only of the text on screen, the server alone knowing to whom; `docs/phone.md`, "A prepared answer"), `HeldController` (a connected app's held calls from `/api/now`'s `held`, answered on their own route, an approve only with the card's proof it was read: `ApprovalReading.Read`; `data/connector/`, server `docs/connector.md`), `ConnectorController` (Settings → Connected apps: the apps and the switch that pauses them all; `docs/phone.md`), `NotificationOverviewController` (Messages' counts, an app's rule), `SearchController` (ask-bar search), `MoneyController` (Money: core, with `MoneyDashState` / `MoneyLedgerState` for its views; `data/money/`), `BrowserController` (Browser: `docs/browser.md`; `data/browser/`), `ShoppingController` (Shopping: live stream, adds, editor, invitations, sharing; its data lives in `data/shopping/`), `JobsController` (Jobs, the `jobs` add-on: the list, a job's page, tell / answer / act and following the job's run; `data/jobs/`, `../server/docs/jobs.md`). Screens use a controller directly (`viewModel.chatController`, `viewModel.tasksController`, …); `MainViewModel` keeps only the wiring between them. New feature code goes in a controller, not in `MainViewModel`. No DI.
- **Errors**: controllers run mutations through `ControllerContext.action("Couldn't …") { … }`. Failures go to `MainViewModel.messages` and show as a Snackbar. Don't add empty `catch {}` blocks. Background loads use `ctx.load(...)` (logged, not shown).
- **Networking**: OkHttp + kotlinx.serialization (no Retrofit, no Gson/Moshi). All clients come from `data/network/HttpClients.kt` (one shared pool). Don't build new `OkHttpClient`s. `ApiService` is one typed client per area (`api.chat`, `api.tasks`, `api.calls`, `api.notifications`, `api.now`, `api.people`, `api.about`, `api.devices`, `api.live`, `api.money`, `api.shopping`, `api.signals`, `api.browser`) over one `ApiClient` transport, which closes responses and throws `ApiException` (HTTP status) or `IOException` (unreachable). JSON is parsed only in the data layer: wire classes (`@Serializable`, private to their `*Api.kt`) decode with `ApiJson` (snake_case names, unknown keys ignored, lenient values) and map to the models with `toModel()`; screens and controllers never see `JsonObject`. Payloads must match the server exactly: the contract tests decode the server's own fixtures (`server/tests/fixtures/*_web.json`, `golden.sse`, on the unit-test classpath through `app/build.gradle.kts`), so a server change that breaks the app fails here. A 403 `not_connected` names its `addon`; `Me.dropIfNotConnected` forgets it.
- **Server reachability**: `data/network/ServerStatusMonitor` probes `GET /api/health` (server ≥ 6.3.0; older servers answer 404, which still counts as reachable). It probes on network changes (VPN up/down) and while the UI is visible (`start()`/`stop()` in `MainActivity` and the voice session). `ServerStatusBanner` shows it. Sending and push-to-talk refuse to start while it's OFFLINE.
- **Data layer**: `data/network/ApiService.kt` and its `*Api.kt` areas wrap all HTTP calls; `data/models/` has the data classes. `/api/me` (`Me`) gives the user's `addons`, `languages` and `currency`. **Money** is written only through `data/money/MoneyFormat` (the user's currency, the phone's locale; amounts from the server are in minor units).
- **Chat cache**: `data/chat/ChatHistoryStore` keeps one JSON file per session in `filesDir/chat_history/` (newest 40). It's only a fallback; the server is the source of truth. Don't put transcripts in SharedPreferences.
- **Main screen (phone)**: `ui/shell/DanaShell` — three places: **Day** (home: the day as one line, `ui/screens/day/`, from `/api/now`'s `line`; `../server/docs/day.md`), **Messages** (the phone's notifications; routes "inbox" / "notifications") and **Library** (every other screen, in the web's order (`ui/shell/LibraryPlaces`): Reminders, Shopping, Money, Jobs, Watching, People, Projects, About you, Browser, Calls, the add-ons' own screens among them (`../server/docs/screens.md`), Home controls, then What Dana did and Settings; each with its addon in `/api/me`); a bottom bar folded, a rail unfolded; the docked "Ask Dana" field with its microphone (`AskDock`) above the navigation on every place, and one shared thread with Dana (`session_id: "main"`, server `docs/agent-actions.md`; a sheet folded, a pane at the end unfolded; Undo under replies, "On screen" context). Each place is a `Destination` (list + stage) in `ui/shell/destinations/`. Server pings that should refresh what's on screen go through `data/sync/LiveRefresh`. Details in `docs/phone.md`, layout in `DESIGN.md`.
- **UI**: design system is "Circuit" (`docs/redesign-circuit.md`, being rolled out by phase) — see `DESIGN.md` (tokens in `ui/theme/`, shared bits in `ui/components/DesignSystem.kt`, window tiers/panes in `ui/adaptive/`). Screens adapt COMPACT/MEDIUM/EXPANDED via `windowTier()` (a phone or a foldable's cover screen = COMPACT, a foldable's inner screen or a tablet = EXPANDED with the rail — sizes to test at in `docs/phone.md`); the nav rail only appears from 720dp. Three panes need ~900dp of content width, so a foldable's inner screen in portrait gets two (Calls, Reminders). The power-button assistant sheet is `ui/components/FloatingAssistantOverlay.kt` + `ui/components/assistant/`. Answers with UI (charts, lists, tables, facts, buttons under a reply; `../server/docs/answer-ui.md`) are `data/answerui/` + `ui/components/answerui/`, previewed in debug builds by `AnswerUiPreviewActivity` (`DESIGN.md`, "Answer UI"). Its opt-in **Screen** chip (screen as context for one message, off by default, `data/screen/` + `ScreenShareController`) is described in `docs/phone.md`. Debug builds allow cleartext HTTP (mock servers at `http://10.0.2.2:PORT`). Compose screens in `ui/screens/` (the Projects screen is split across `ui/screens/projects/`), shared components in `ui/components/`. No XML layouts. The reminder alarm is `ReminderActivity` (window, ringing; one instance for the set that rings now, `RingingReminders`) + `ReminderScreen` (one reminder) / `ReminderListScreen` (several) + `SnoozeDial` (the dial's tree and geometry) + `ReminderActions` (complete / snooze through `TaskActionQueue`).
- **State**: Kotlin `StateFlow` / `MutableStateFlow` throughout.
- **Prefs**: one `SharedPreferences` file (`ServerConfig.prefs(context)`, file `DanaPrefs`): server config and small flags only (the phone, the overlay, the watch, kiosk and TV all talk in the thread `main`).
- **Name & icon**: the assistant is **Dana** in every user-facing string (the package is `io.github.ronganam.dana`; the `"Assistant"` chat sender stays as it is). The launcher icon (phone + watch, adaptive with monochrome) is the italic Instrument Serif "d" in paper (#F2EBDD) with a vermilion full stop (#FF6A3D) on ink (#13100E). Its vector paths are generated from `res/font/instrument_serif_italic.ttf` with fontTools; don't hand-edit them.
- **Offline queues** (`data/sync/`): reminder Complete/Snooze (phone alarm and watch) go through `TaskActionQueue`. It tries once (6s), queues to `filesDir/pending_task_actions.json` if the server is unreachable or answers 5xx, and `PendingSyncWorker` (WorkManager) or the server coming back ONLINE flushes it. Shopping changes have their own ordered queue (`data/shopping/ShoppingStore`, `filesDir/pending_shopping.json`) flushed the same ways (`docs/shopping.md`). The watch keeps its own shopping requests while the phone is out of reach (`DanaWearPrefs` `shopping_pending`, sent when a snapshot arrives or the screen opens; `docs/wear.md` → Shopping). Call-recording uploads run in `CallUploadWorker` (network constraint, backoff, foreground `dataSync` job, Retry action), with handled recordings remembered in `filesDir/call_uploads.json` and the file being handled copied into `filesDir/call_recordings` (from the picked folder, through `RecordingsFolder`) so an upload can retry. App icons go to the server in `AppIconSyncWorker` (`data/notifications/AppIconSync.kt`; `docs/notifications.md`). WorkManager is the only library that brings Room, and only internally. **WorkManager starts on demand** from `DanaApp` (`Configuration.Provider`, default process = the package; the androidx.startup initializer is removed in the manifest) so it also works in the assistant sheet's `:session` process — content providers only run in the main process, and the sheet's `MainViewModel.initialize` → Inbox sync crashed there with "WorkManager is not initialized" (7.4.1–7.8.0). The TV flavor's `DanaTvApplication` extends `DanaApp`. Still no codegen in this project.

## Key services

| Service | Purpose |
|---|---|
| `DanaVoiceInteractionService` | System-level voice interaction (BIND_VOICE_INTERACTION) |
| `DanaVoiceInteractionSessionService` | Voice session handling, runs in `:session` process |
| `DanaRecognitionService` | Custom speech recognition service |
| `RecordingScanWorker` | WorkManager scan of the recordings folder the user picked (`data/sync/RecordingsFolder`, Storage Access Framework): every 15 min, when the app opens and after a call ends; matches each file to its call (`CallMatch`, `FolderScan`); no foreground service |
| `ShareAudioActivity` | Share to Dana for audio from any app (`src/phone/.../share/`): upload as a call recording or save as a project note |
| `DanaNotificationListener` | Notification access → Messages, plus bank sign-in codes / bank and card notifications for the `money` addon (`data/money/`; phone flavor only) |
| `DanaUnifiedPushService` | UnifiedPush endpoints and wake-up pings from the distributor app (ntfy) → `PushPing` → `PhoneEvents.catchUp` (phone flavor; builds without Firebase, the released APKs among them; see `docs/notifications.md`) |
| `DanaMessagingService` | FCM wake-up pings → `PushPing` → `PhoneEvents.catchUp` (phone flavor, only a build with your own `google-services.json`) |
| `SuggestionsPopupActivity` | New suggestions pop-up (server push → `SuggestionsReceiver.show`) |
| `CallDebriefActivity` / `ShortCallActivity` | Native call screens opened from notifications (Debrief; short-call upload prompt) |

## Conventions

- Toolchain: Gradle 9.9.1, AGP 9.5.1 (built-in Kotlin: modules apply no `kotlin-android` plugin; versions in the root `build.gradle.kts`), Kotlin 2.4.21 (K2) with the Compose compiler Gradle plugin, kotlinx.serialization 1.13. JVM 17, compileSdk 37; app targetSdk 36 / minSdk 26 (Android 8: the kiosk tablet runs Android 10 — guard newer APIs with `SDK_INT` checks rather than raising it), watch targetSdk 34 / minSdk 30; Compose BOM 2026.09.00, Material3, Navigation 2.10. The build has no compiler warnings; keep it so. Lint: `app/lint-baseline.xml` holds the remaining known issues (style and a few deliberate ones); the watch has no baseline. `android.r8.strictFullModeForKeepRules=false` keeps the AGP 8 meaning of the libraries' keep rules.
- Extra source dirs in `app/build.gradle.kts` go in `kotlin.directories` (AGP 9: Kotlin files added to `java.directories` are not compiled).
- No annotation processing, no Hilt/Dagger/Room, no Retrofit/Gson; kotlinx.serialization (its compiler plugin is the only codegen) + OkHttp. `org.json` remains only in `CallUploads`' state file, `RealtimeCallEngine`, and the TV flavor's local config/HA client.
- User-visible text: the watch's strings, and the phone's notification channels, toasts and manifest labels, live in `res/values/strings.xml` (counts in `<plurals>`); new text there goes in resources too. The phone's Compose screens and the pure models their tests pin (`data/money/`, `ProjectsCore`, the watch's `ShopModel`) still hold English literals.
- Packages: `io.github.ronganam.dana.{data,ui}.{models,network,screens,components,theme,viewmodels}`, plus `push/`, `wake/`, `tv/`, `kiosk/`.
- Hebrew/RTL: text direction is decided per message/line by script, never assumed. Mixed " · " kicker lines go through `isolatedParts()` (each part isolated, LTR dots) so a Hebrew name can't reorder them.
- Server URL and device token: only through `data/network/ServerConfig` (`load` / `save`; the URL is normalized — scheme, no trailing slash), written by a pairing: `data/pairing/` (`PairingClient` = `POST /api/pair`, read itself back, remove itself, start a pairing for the watch; `DevicePairing` keeps the device next to the config, `store` / `unpair`; `PairingFlow` is the code-entry state every pairing screen uses), with the code's shape, the wire and the refusals (`PairingCode`, `PairAnswer`, `PairError`) in `:protocol` (`Pairing.kt`), shared with the watch. Nothing is built in: an unpaired phone, tablet or TV shows its pairing screen (`docs/phone.md` → Pairing, `docs/kiosk.md`, `docs/tv.md`). The ViewModel holds one (`MainViewModel.serverConfig`, changed by `useServerConfig`; `paired` says whether it is set); background code uses `ServerConfig.load(context).api()`. No composable builds its own API client; the user's zones (`/api/zones`) come from `data/network/Zones`.
- **Signals** (`data/signals/`): the models, `api.signals` and the persisted queue (`SignalQueue`, flushed by `SignalSendWorker`) in `main`; the phone-only sources (unlocks + screen time, car by Bluetooth / Android Auto / driving detection, geofences on the user's zones, sleep from Health Connect) in `src/phone`, with a no-op twin in `src/nopush`; the Settings → Signals page (`docs/phone.md` → Signals).

## Gotchas

- An activity calls `edgeToEdge()` (`ui/theme/Theme.kt`), never `enableEdgeToEdge()`: the library picks the system bars' icons again on every fold and rotation from the phone's night mode, not from Dana's own theme.
- No early `return` inside a `@Composable` (crashed the app twice): branch into a child composable.

- The assistant sheet runs in the `:session` process: no content providers there (WorkManager is initialised on demand in `DanaApp`; push setup only runs in the main process). It has its own `MainViewModel`, so it re-reads the thread from the server; it never creates a session.
- Voice services need the app to be the device's assist app (`BIND_VOICE_INTERACTION`).

## Docs index

| Doc | Read before touching |
|---|---|
| `docs/phone.md` | Pairing (first run, the `dana://pair` link, Settings → Unpair / Pair again), main screen (shell, the Day, thread, Reminders list / board / editor, day view), chat stream / voice, offline queues, reminders + alarm screen, call recordings + Debrief, foldable sizes, Signals (unlocks, screen time, car, driving, geofences, sleep, the Signals page) |
| `../server/docs/day.md` | The day (`/api/now`'s `line`): what each surface shows of it. Read by `ui/screens/day/` (phone, the assistant sheet's `AssistantNow`), `car/CarModels`, `data/wear/WatchLiveBridge` → the watch's idle screen and Today tile, `tv/TvDay`; contract test `DayContractTest` (reads `day_web.json`) |
<<<<<<< HEAD
| `../server/docs/speak.md` | What Dana says unasked (`data.say` on a `notify` push): `push/Says.kt` makes its answers the notification's buttons and posts them to `POST /api/says/{id}` (kept and sent later when the server is away); test `SaysTest` (reads `say_push_web.json`) |
| `../server/docs/screens.md` | Add-on screens (Library → Add-ons): the server-described screens the phone draws (`ui/screens/addons/`, `AddonScreensController`, `data/screens/`), their contract test (`AddonScreensTest`, reads `screens_web.json`) |
=======
| `../server/docs/screens.md` | Add-on screens (among the Library's rows): the server-described screens the phone draws (`ui/screens/addons/`, `AddonScreensController`, `data/screens/`), their contract test (`AddonScreensTest`, reads `screens_web.json`) |
>>>>>>> pro-phone4
| `docs/projects.md` | Projects place: the new model (sections, decisions compared, files, budget), its data layer `data/projects/`, panes folded / unfolded |
| `docs/money.md` | Money (Library → Money): `MoneyController` core, dashboards, Transactions / Accounts / Save, the panes |
| `docs/browser.md` | Browser (Library → Browser, the `browser` add-on): sessions, tasks, profiles, the live view (WebSocket frames, touch → mouse, the keyboard), entry points (live activity, push, the chat's Watch) |
| `../server/docs/jobs.md` | Jobs (Library → Jobs, the jobs on the Day and their cards, `dana_reply` pushes that open a job): `data/jobs/`, `ui/screens/jobs/`, `JobsController`, `JobsDestination`; contract test `JobsContractTest` (reads `jobs_web.json`), previewed in debug builds by `debug/JobsPreviewActivity` |
| `docs/shopping.md` | Shopping (in Library), offline store + queue, live stream / push, widget + quick add, the watch's shopping data and actions (the watch screen itself: `docs/wear.md`) |
| `docs/notifications.md` | Messages, direct push (UnifiedPush / FCM, Settings → Push), urgent alerts, suggestion pop-up, buttons, snooze |
| `docs/people.md` | Caller card, People / weekly review screens, briefing / meeting / review pushes, home-screen widgets |
| `docs/wear.md` | Watch app: pairing (its own device, through the phone or a typed code), performance rules, hands-free turns, phone bridge, alarm, tiles / complications, live activities, approvals, spoken replies, phone hand-off, the Shopping screen (and its debug fake phone) |
| `docs/car.md` | Android Auto app (`DanaCarService`, Ask Dana, Home quick actions, Today, On the way, Live), car connection brief (`CarBrief`), the "Dana" conversation notification (`DanaConversation`), Unknown sources & DHU testing |
| `docs/kiosk.md` | Wall-tablet kiosk, wake word, voice turn tuning |
| `docs/tv.md` | Dana TV: home override, key service, camera PiP, Dashboard row, TCL/MTK quirks |
| `docs/hardware.md` | Tablets and TVs Dana is tested on, which flavor to install, what the wake word needs (mic, always-on power, Android 8+) |
| `docs/permissions.md` | Every permission and special access, per flavor; distribution (sideload / your server, not Play); call recordings opt-in |
| `docs/release.md` | Releases (the tag workflow, signing secrets, release assets, `versions.json`), setup (SDK, JDK), HTTPS / cleartext, signing, in-app updates, R8/AOT, local defaults (Firebase config, server URL, TV defaults) |
| `DESIGN.md` | "Circuit" design system (tokens, line-and-node components) |

Keep docs current in the same commit as the code; add new areas as a doc + one line here rather than growing this file.
