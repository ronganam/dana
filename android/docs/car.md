# Android Auto and the "Dana" conversation

Phone flavor only (`src/phone/.../car/`, `src/phone/.../push/DanaConversation.kt`, `src/phone/res/xml/automotive_app_desc.xml`, `src/phone/res/values/car.xml`; kiosk and TV get a no-op `src/nopush/.../push/DanaConversation.kt`).

## The "Dana" conversation notification

When a run ends without an attached client stream, the server pushes `dana_reply` (`server/docs/live.md`, "Follow-up push"; wire contract `server/tests/fixtures/reply_push_web.json`). `PhoneEvents` dispatches it to `DanaConversation.show`, which maintains one `MessagingStyle` conversation per session (`ConversationModel`, persisted in `filesDir/conversations.json` by `ConversationStore`):

- **Auto & watch ready**: `Person` for Dana (with the app icon), user as self, a long-lived conversation shortcut (`dana_conversation`), `CATEGORY_MESSAGE`, `CarAppExtender` (so Android Auto projects the conversation without declaring `<uses name="notification" />`), not local-only (so Wear OS and Android Auto bridge it).
- **Actions** (`ConversationReceiver`, non-exported, main process, `goAsync` with 9 s timeout):
  - **Reply**: `RemoteInput` with `SEMANTIC_ACTION_REPLY`, `showsUserInterface = false`, generated replies off — Android Auto reads Dana's message aloud and takes a spoken reply; the watch offers voice and keyboard. Posts `POST /api/followup/reply` with `input = "spoken"` and `surface = "car"` when Android Auto is projecting (`CarPresence`), else `input = "typed"` and `surface = "app"`. Dana's answer arrives as the next `dana_reply` push and appends to the same conversation.
  - **Mark as read** (invisible): `SEMANTIC_ACTION_MARK_AS_READ`, `showsUserInterface = false` — clears the stored conversation.
  - **Approve / Deny** (when `kind == "approval"` and `"approve"` is in `actions`): `SEMANTIC_ACTION_NONE` (`Approve` also sets `requiresAuth = true`) so Android Auto or smart replies never auto-invoke an approval. Posts `POST /api/followup/answer`.

## Android Auto app (`DanaCarService`)

Declared in `src/phone/AndroidManifest.xml` under `androidx.car.app.category.IOT` with `minCarApiLevel = 1` and `res/xml/automotive_app_desc.xml` (`uses template` only — adding `uses notification` causes Android Auto to open its built-in notification-only viewer instead of `DanaCarService`). Uses `androidx.car.app:app` and `androidx.car.app:app-projected`. Lists are capped to `min(ConstraintManager limit, 6)` rows and single-line short text (`CarModels.kt`), and template headers fall back from `Header` (Car API 7+) to `setTitle` / `setHeaderAction` / `ActionStrip` on older hosts.

- **Home (`CarHomeScreen`)**: 5-tile `GridTemplate` — **Ask Dana**, **Home**, **Now** (count in the tile title only when > 0), **On the way**, **Live**.
- **Ask Dana (`CarAskScreen`, `CarAskEngine`, `CarSpeaker`)**:
  - On Car API level 5+ hosts, records 16 kHz mono PCM from the car microphone (`CarAudioRecord`, transient exclusive audio focus) with `Endpointer` silence detection and streams over `/api/assistant/voice_stream?session_id=main&device=phone&surface=car` (which adds the server's concise driving context).
  - Falls back to the phone's `DeviceSpeech` (`SpeechRecognizer`) → `POST /api/assistant/message` (`input = "spoken"`, `surface = "car"`) when `CarAudioRecord` is unavailable.
  - Displays short answers in `MessageTemplate` and reads them aloud via `TextToSpeech` (`USAGE_ASSISTANT`, `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, Hebrew/default locale detection). Offers **Reply**, **Approve / Deny** when the run waits for confirmation, and **Ask anyway** (`POST /api/assistant/run_anyway`) when the speech check ignores an utterance.
- **Home (`CarPhrasesScreen`)**: `GET /api/car/home` (contract `server/tests/fixtures/car_home_web.json`). Tapping a learned phrase runs `POST /api/shortcuts/{id}/run`, toasts the reply, and shows an **Undo** header action (`POST /api/undo/{id}`) when returned.
- **Now (`CarNowScreen`, `CarNowDetailScreen`)**: `GET /api/now` (approvals first, server actions only) → `POST /api/now/act`.
- **On the way (`CarWayScreen`)**: next timed calendar event (tapping launches `CarContext.ACTION_NAVIGATE` when it has a location), car-trigger reminders, place-trigger reminders, and waiting-on-me open loops (`GET /api/loops?state=open`).
- **Live (`CarLiveScreen`, `CarPermissionScreen`)**: `GET /api/live` (countdowns, server actions). Coding-agent permission prompts open a `MessageTemplate` showing the exact command verbatim before **Allow**; commands longer than 240 characters or marked `(cut:…)` offer **Deny** only.

## Car connection brief (`CarBrief`)

`PhoneSignals.watch` observes `CarConnection(context).type` (and `DanaCarSession` triggers it on open). On transition to `CONNECTION_TYPE_PROJECTION`, Dana checks for waiting approvals, car reminders, a calendar event within 2 hours, and due open loops. If any exist — and at least one hour has passed since the last brief (`CarBriefRules.INTERVAL_MS`) — it posts a short local "Dana" conversation notification; otherwise it stays quiet.

## Enabling Dana in Android Auto (sideloaded builds)

Dana is distributed outside Google Play (`docs/permissions.md`). Android Auto hides sideloaded template apps unless **Unknown sources** is enabled on the phone and the APK carries Play Store installer provenance (`bin/deploy-app.sh` passes `adb install -i com.android.vending -r`):

1. Open phone **Settings → Connected devices → Connection preferences → Android Auto** (or **Settings → Apps → Android Auto → Configure in Android Auto**).
2. Scroll to **Version**, tap it 10 times, and accept enabling developer settings.
3. Open the **⋮** menu → **Developer settings** and enable **Unknown sources**.

## Testing with the Desktop Head Unit (DHU)

Debug builds use `HostValidator.ALLOW_ALL_HOSTS_VALIDATOR`; release builds trust `androidx.car.app.R.array.hosts_allowlist_sample` plus the Android Auto 18+ V3 Gearhead signing certificate.

1. Install **Android Auto Desktop Head Unit Emulator** (`extras;google;auto`) from the Android SDK Manager.
2. In Android Auto Developer settings on the phone, open **⋮ → Start head unit server**.
3. Forward the head-unit port over USB:
   ```bash
   adb -s <serial> forward tcp:5277 tcp:5277
   ```
4. Launch `$ANDROID_HOME/extras/google/auto/desktop-head-unit` (and use the DHU mic / notification controls to test voice turns, conversation replies, and car brief projection).
