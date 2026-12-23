# Android Auto and the "Dana" conversation

Phone flavor only (`src/phone/.../car/`, `src/phone/.../push/DanaConversation.kt`, `src/phone/res/xml/automotive_app_desc.xml`, `src/phone/res/values/car.xml`; kiosk and TV get a no-op `src/nopush/.../push/DanaConversation.kt`).

## The "Dana" conversation notification

When a run ends without an attached client stream, the server pushes `dana_reply` (`server/docs/live.md`, "Follow-up push"; wire contract `server/tests/fixtures/reply_push_web.json`). `PhoneEvents` dispatches it to `DanaConversation.show`, which maintains one `MessagingStyle` conversation per session (`ConversationModel`, persisted in `filesDir/conversations.json` by `ConversationStore`):

- **Tap**: opens the conversation, unless the reply's `open` is another Dana path (a job's run: `/jobs/<id>`), which opens that screen (`ConversationModel.openPath`, `LiveActivities.openIntent`).
- **Auto & watch ready**: `Person` for Dana (with the app icon), user as self, a long-lived conversation shortcut (`dana_conversation`), `CATEGORY_MESSAGE`, `CarAppExtender` (so Android Auto projects the conversation without declaring `<uses name="notification" />`), not local-only (so Wear OS and Android Auto bridge it).
- **Actions** (`ConversationReceiver`, non-exported, main process, `goAsync` with 9 s timeout):
  - **Reply**: `RemoteInput` with `SEMANTIC_ACTION_REPLY`, `showsUserInterface = false`, generated replies off — Android Auto reads Dana's message aloud and takes a spoken reply; the watch offers voice and keyboard. Posts `POST /api/followup/reply` with `input = "spoken"` and `surface = "car"` when Android Auto is projecting (`CarPresence`), else `input = "typed"` and `surface = "app"`. Dana's answer arrives as the next `dana_reply` push and appends to the same conversation.
  - **Mark as read** (invisible): `SEMANTIC_ACTION_MARK_AS_READ`, `showsUserInterface = false` — clears the stored conversation.
  - **Approve / Deny** (when `kind == "approval"` and `"approve"` is in `actions`): `SEMANTIC_ACTION_NONE` (`Approve` also sets `requiresAuth = true`) so Android Auto or smart replies never auto-invoke an approval. Posts `POST /api/followup/answer`. Approve only when the whole card fits what the notification shows (`ConversationModel.fitsNotification`: the card's line at most 160 characters and 4 lines of 40, at most 2 facts, well under the ~7 lines an expanded MessagingStyle notification draws); otherwise Deny and **Open** (the tap's own target: the Day for a held call, else the conversation), where the card opens whole before its yes. While an approval is open the notification carries `WearableExtender` actions without Approve (Deny, and Reply when it has one), so the watch never gets a bare Approve: it answers approvals on its own Waiting screen (`docs/wear.md`). Each Approve / Deny names its call (`c` in the broadcast's data): one whose approval is no longer open here (an outcome push, a reply, a newer approval) sends nothing and says "That was already answered." (a held call: "…, or it expired."; `ConversationModel.answerPlan`). The buttons say the server card's `yes` / `no` ("Send" / "Don't send"; Approve / Deny from an older server), and the user's line after answering is the word they chose.
- **A connected app's held call** (`held_id`, session `held-<id>`; server `docs/connector.md`, "Held calls"): Approve / Deny with the action token as above (the answer posts `session_id` `held-<id>` and `call_id` `<id>`), no Reply (the server takes none), and a tap opens the Day (its `open` is `/`: there is no conversation). Its question names the app ("Let Claude send a note to Maya?"). The push saying how it ended (`kind` `answer` with `status`) replaces it in the same conversation quietly, unless it `expired` unanswered (`ConversationModel.alerts`); a 409 `gone` says "That was already answered, or it expired." Redelivered pushes are told apart by `held_<id>_<kind>` (they carry no message id).
- **Words** (`../../docs/design.md`): an approval with a card reads as on every surface, the question naming the target and then the exact words and facts ("Send a WhatsApp to Gal? On my way To: Gal"; `ConversationModel.danaText`); a refused reply or answer becomes Dana's line "Couldn't send that: …".

## Android Auto app (`DanaCarService`)

Declared in `src/phone/AndroidManifest.xml` under `androidx.car.app.category.IOT` with `minCarApiLevel = 1` and `res/xml/automotive_app_desc.xml` (`uses template` only — adding `uses notification` causes Android Auto to open its built-in notification-only viewer instead of `DanaCarService`). Uses `androidx.car.app:app` and `androidx.car.app:app-projected`. Lists are capped to `min(ConstraintManager limit, 6)` rows and single-line short text (`CarModels.kt`), and template headers fall back from `Header` (Car API 7+) to `setTitle` / `setHeaderAction` / `ActionStrip` on older hosts.

- **Home (`CarHomeScreen`)**: 5-tile `GridTemplate` — **Ask Dana**, **Home**, **Today** (how many things can be answered from the car in the tile title, only when > 0), **On the way**, **Live**.
- **Ask Dana (`CarAskScreen`, `CarAskEngine`, `CarSpeaker`)**:
  - On Car API level 5+ hosts, records 16 kHz mono PCM from the car microphone (`CarAudioRecord`, transient exclusive audio focus) with `Endpointer` silence detection and streams over `/api/assistant/voice_stream?session_id=main&device=phone&surface=car` (which adds the server's concise driving context).
  - Falls back to the phone's `DeviceSpeech` (`SpeechRecognizer`) → `POST /api/assistant/message` (`input = "spoken"`, `surface = "car"`) when `CarAudioRecord` is unavailable.
  - Displays short answers in `MessageTemplate` and reads them aloud via `TextToSpeech` (`USAGE_ASSISTANT`, `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, Hebrew/default locale detection). Offers **Reply**, the approval when the run waits for confirmation (`CarApprovals`, the words of every surface: the header is the question naming the target from the server's `card`, the body the exact words and facts, the actions the card's `yes` / `no`, e.g. **Send** / **Don't send**; only the no, with "answer on the phone when it's safe", when the words are longer than 240 characters or cut), and **Ask anyway** (`POST /api/assistant/run_anyway`) when the speech check ignores an utterance.
- **Home (`CarHomeControlsScreen`)**: a `ListTemplate` of two sections. **Controls**: the pinned home controls (`GET /api/ha/pinned`, server `docs/access.md` "Pinned home controls"; the same tiles as the Day on the phone and the web, in the owner's order): a row toggle switches what can switch (`POST /api/ha/pinned/toggle`, shown at once as "Turning on…"; a refusal puts it back and toasts "Couldn't switch Kitchen: Home Assistant didn't answer."), the rest show their state in words (`CarHome.controls`); toggles only in list rows, as the IoT category allows while driving. Without Home Assistant (403) or with it down the section is left out. **Phrases**: `GET /api/car/home` (contract `server/tests/fixtures/car_home_web.json`), the rows that fit under the controls. Tapping a learned phrase runs `POST /api/shortcuts/{id}/run`, toasts the reply, and shows an **Undo** header action (`POST /api/undo/{id}`) when returned.
- **Today (`CarNowScreen`, `CarNowDetailScreen`)**: `GET /api/now`: first what can be answered from here (a connected app's held calls first, `CarNow.heldRow`, answered with its no only, `POST /api/connector/held/<id>` through `HeldApi.deny` (approving takes the card's proof it was read, which the car never has: `docs/phone.md` → "Approve only on the card"); then approvals and the cards of `line.queue.first`, server actions only, with the server's words: an approval's actions are its card's `yes` / `no`; a card that takes a keyboard and everything that can wait stay on the phone) → `POST /api/now/act`; then what is still ahead today (`DayModel.ahead`: the title and its time or moment), as rows without actions. "Nothing needs you, and nothing more today." when both are empty. Tests: `CarModelsTest`.
- **Words**: sentence case; a failed load reads "Couldn't load this: …", a failed action "Couldn't <the button's verb>: …" (`CarWords.failedVerb`: "Couldn't send: …", "Couldn't answer: …" for a no). Every task is within five templates of the launcher (Home → a toggle: 2; Ask Dana → an approval: 2; Today → an item → its action: 3). No animation.
- **On the way (`CarWayScreen`)**: next timed calendar event (tapping launches `CarContext.ACTION_NAVIGATE` when it has a location), car-trigger reminders, place-trigger reminders, and waiting-on-me open loops (`GET /api/loops?state=open`).
- **Live (`CarLiveScreen`, `CarPermissionScreen`)**: `GET /api/live` (countdowns, server actions). Coding-agent permission prompts open a `MessageTemplate` showing the exact command verbatim before **Allow**; commands longer than 240 characters or marked `(cut:…)` offer **Deny** only.

## Car connection brief (`CarBrief`)

`PhoneSignals.watch` observes `CarConnection(context).type` (and `DanaCarSession` triggers it on open). On transition to `CONNECTION_TYPE_PROJECTION`, Dana checks for waiting approvals, car reminders, a calendar event within 2 hours, and due open loops. If any exist — and at least one hour has passed since the last brief (`CarBriefRules.INTERVAL_MS`) — it posts a short local "Dana" conversation notification; otherwise it stays quiet.

## Showing Dana in Android Auto (it is not on Google Play)

In a car, Android Auto (read from 18.2) lists a template app only when it takes it for a Play Store install:

- It reads `InstallSourceInfo.initiatingPackageName`; only when that is the system's package installer (`com.google.android.packageinstaller`) does it read `installingPackageName` instead. The result must be `com.android.vending`.
- `adb install`, also with `-i com.android.vending`, never passes: the initiating package stays `com.android.shell`.
- **Unknown sources** in Android Auto's developer settings covers media, messaging and the like, not template apps. It does not help.

So Dana is installed by its own update (Settings → App update): `UpdateManager.installApk` hands the APK to the system's installer with `EXTRA_INSTALLER_PACKAGE_NAME` = the Play Store. After any other install (adb, a browser) that page has an **Android Auto** row whose **Show** installs the same version again this way. The row goes by the same rule (`UpdateManager.hiddenInAndroidAuto`). Then disconnect the phone from the car and connect it again.

This relies on the installer keeping the name an ordinary app gives it; one that refuses leaves Dana hidden and the row in place. To check a phone: `adb shell dumpsys package io.github.ronganam.dana | grep -E 'initiatingPackageName|installerPackageName'`.

## Testing with the Desktop Head Unit (DHU)

The DHU skips the install check above: Dana showing there says nothing about a real car.

Debug builds use `HostValidator.ALLOW_ALL_HOSTS_VALIDATOR`; release builds trust `androidx.car.app.R.array.hosts_allowlist_sample` plus the Android Auto 18+ V3 Gearhead signing certificate.

1. Install **Android Auto Desktop Head Unit Emulator** (`extras;google;auto`) from the Android SDK Manager.
2. In Android Auto Developer settings on the phone, open **⋮ → Start head unit server**.
3. Forward the head-unit port over USB:
   ```bash
   adb -s <serial> forward tcp:5277 tcp:5277
   ```
4. Launch `$ANDROID_HOME/extras/google/auto/desktop-head-unit` (and use the DHU mic / notification controls to test voice turns, conversation replies, and car brief projection).
