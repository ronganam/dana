# Android Auto and the "Dana" conversation

Phone flavor only (`src/phone/.../car/`, `src/phone/.../push/DanaConversation.kt`, `src/phone/res/xml/automotive_app_desc.xml`, `src/phone/res/values/car.xml`; kiosk and TV get a no-op `src/nopush/.../push/DanaConversation.kt`).

## The "Dana" conversation notification

When a run ends without an attached client stream, the server pushes `dana_reply` (`server/docs/live.md`, "Follow-up push"; wire contract `server/tests/fixtures/reply_push_web.json`). `PhoneEvents` dispatches it to `DanaConversation.show`, which maintains one `MessagingStyle` conversation per session (`ConversationModel`, persisted in `filesDir/conversations.json` by `ConversationStore`):

- **Tap**: in the car, opens the talk page, which says it whole and takes the answer (`CarLinks`); on the phone, opens the conversation, unless the reply's `open` is another Dana path (a job's run: `/jobs/<id>`), which opens that screen (`ConversationModel.openPath`, `LiveActivities.openIntent`).
- **Auto & watch ready**: `Person` for Dana (with the app icon), user as self, a long-lived conversation shortcut (`dana_conversation`), `CATEGORY_MESSAGE`, `CarAppExtender` (so Android Auto projects the conversation without declaring `<uses name="notification" />`), not local-only (so Wear OS and Android Auto bridge it).
- **Actions** (`ConversationReceiver`, non-exported, main process, `goAsync` with 9 s timeout):
  - **Reply**: `RemoteInput` with `SEMANTIC_ACTION_REPLY`, `showsUserInterface = false`, generated replies off — Android Auto reads Dana's message aloud and takes a spoken reply; the watch offers voice and keyboard. Posts `POST /api/followup/reply` with `input = "spoken"` and `surface = "car"` when Android Auto is projecting (`CarPresence`), else `input = "typed"` and `surface = "app"`. Dana's answer arrives as the next `dana_reply` push and appends to the same conversation.
  - **Mark as read** (invisible): `SEMANTIC_ACTION_MARK_AS_READ`, `showsUserInterface = false` — clears the stored conversation.
  - **Approve / Deny** (when `kind == "approval"` and `"approve"` is in `actions`): `SEMANTIC_ACTION_NONE` (`Approve` also sets `requiresAuth = true`) so Android Auto or smart replies never auto-invoke an approval. Posts `POST /api/followup/answer`. Approve only when the whole card fits what the notification shows (`ConversationModel.fitsNotification`: the card's line at most 160 characters and 4 lines of 40, at most 2 facts, well under the ~7 lines an expanded MessagingStyle notification draws); otherwise Deny and **Open** (the tap's own target: the Day for a held call, else the conversation), where the card opens whole before its yes. While an approval is open the notification carries `WearableExtender` actions without Approve (Deny, and Reply when it has one), so the watch never gets a bare Approve: it answers approvals on its own Waiting screen (`docs/wear.md`). Each Approve / Deny names its call (`c` in the broadcast's data): one whose approval is no longer open here (an outcome push, a reply, a newer approval) sends nothing and says "That was already answered." (a held call: "…, or it expired."; `ConversationModel.answerPlan`). The buttons say the server card's `yes` / `no` ("Send" / "Don't send"; Approve / Deny from an older server), and the user's line after answering is the word they chose.
- **A connected app's held call** (`held_id`, session `held-<id>`; server `docs/connector.md`, "Held calls"): Approve / Deny with the action token as above (the answer posts `session_id` `held-<id>` and `call_id` `<id>`), no Reply (the server takes none), and a tap opens the Day (its `open` is `/`: there is no conversation). Its question names the app ("Let Claude send a note to Maya?"). The push saying how it ended (`kind` `answer` with `status`) replaces it in the same conversation quietly, unless it `expired` unanswered (`ConversationModel.alerts`); a 409 `gone` says "That was already answered, or it expired." Redelivered pushes are told apart by `held_<id>_<kind>` (they carry no message id).
- **Words** (`../../docs/design.md`): an approval with a card reads as on every surface, the question naming the target and then the exact words and facts ("Send a WhatsApp to Gal? On my way To: Gal"; `ConversationModel.danaText`); a refused reply or answer becomes Dana's line "Couldn't send that: …".

## Android Auto app (`DanaCarService`)

Declared in `src/phone/AndroidManifest.xml` under `androidx.car.app.category.IOT` with `minCarApiLevel = 8` (tabs, sectioned lists, the floating button), the theme `CarTheme` (Dana's violet for what is on), and `res/xml/automotive_app_desc.xml` (`uses template` only: adding `uses notification` makes Android Auto open its built-in notification viewer instead of `DanaCarService`). Uses `androidx.car.app:app` and `androidx.car.app:app-projected` 1.8.0.

What it is for: a drive is short (often five to ten minutes) and the eyes are on the road. So everything is **said**, the screen only repeats it; every row is one tap or one sentence; anything that needs reading waits for the phone, and the app says so.

- **Three tabs (`CarRootScreen`)**, with the microphone button on each:
  - **Drive** (`CarDrive.rows`): Catch me up (an approval waiting in the thread first, else Dana says what matters most now, one thing at a time); what waits for a yes or no; what is due; the next event within 12 hours, with when to leave, and a tap starts the navigation there; reminders for the car, for a place on the way (with "Take me there") and for getting home; the shopping list, read aloud. Nothing Dana does by herself.
  - **People** (`CarPeople.rows`): who waits for an answer, those with an answer ready first. A person's page says what they wrote and Dana's prepared answer; Send says who it goes to and leaves 2.5 seconds to cancel, then `send_draft` (server `docs/notifications.md`, "Prepared answers"); Say something else (a message to Dana with that person's open loop on screen), Call (the loop's `phone`, in the car's dialer), No answer needed.
  - **Home** (`CarHome.tiles`): `GET /api/ha/car` as large buttons: what the user pinned, else the gate and the garage first, then the air conditioning. A tap asks for what the button said when it was drawn (`on`), never "the other one", so a button showing an old state can't do the opposite; a button can't be tapped again while it moves; without a connection nothing is switched and it says so.
- **Data (`CarData`)**: now, loops, home and places, each on its own, kept in memory and in the cache folder for a start without reception (Drive then says "this is from earlier"). What was answered or done leaves its list at once, and a read that was already on its way does not bring it back.
- **Reminder page (`CarReminderScreen`)**: Done, When I park (a snooze to getting out of the car), Take me there.

### Talking

One talk (`CarTalk`, drawn by `CarTalkScreen`) serves every way in: the microphone, a row, a person, a notification.

1. **Listening**: the car's microphone (`CarAudioRecord`), streamed to `/api/assistant/voice_stream?…&surface=car`. The app hears itself when the user stops talking (`Endpointer`: the level against the road's noise); Done ends it by hand. A car that lends no microphone: the phone's recognizer.
2. **The answer** is said sentence by sentence as it is written (`SentenceStream`, `CarSpeaker`, each part in its language) and shown. When it ends with a question, the car listens by itself, only while the page is in front.
3. **A yes or no**: the card's whole words are said (`CarWords.exact`: a link too, as "a link to shop.example"), then "Should I?", and the car listens. The answer names the call it is for (`answering`; server `docs/agent-actions.md`, "Answering by voice"). Heard without a tap, only a plain yes counts; an "ok" that may be a passenger's leaves the question on the screen. A card too long to say (`CarApprovals.SPOKEN_MAX`), or a connected app's, can only be refused here. Tapped buttons send `tool_call_id`, so an old card can't approve a newer call.
4. **What Dana opens**: the run event `car` starts the navigation at once, or the dialer after her last word (`geo:` and `tel:` only, `carUri`).

It holds the audio focus from the tap to her last word, so music pauses once. A phone call, or switching to the map while it listens, ends the turn: a question that was open comes back, and what was already asked of the server goes on ("I'm still on it"). **What the user said is not lost**: a recording that never reached the server is sent again (by itself once, then with a tap), one that may have reached it is not; a run that lost its line is picked up, else its answer comes as a notification. A message on its way out (`send`) finishes whatever happens to the screen, and how it ended is told (after the drive, as a notification).

### Steps

Android Auto allows five new pages per task and doesn't count a refresh. So every page is one template with one section and fixed titles (`CarUi.page`), and only its rows change: listening, thinking, an answer and an approval are one step together.

## Reminders while driving (`push/CarReminders.kt`)

A reminder that rings while Android Auto is on (`PhoneEvents`, `reminder`) is said once over lowered music and shown as a card in the car with Done and When I park, instead of the alarm and the full screen on the phone. It stays in the phone's notifications, and the watch rings as always. It is not said over a talk with Dana, and stops when the user starts one. What the server refuses stays where it was. No-op twin in `src/nopush`.

## The start of a drive (`CarBrief`)

When Android Auto connects (`CarConnection`, `PhoneSignals.watch`), the phone asks the server for the few words this drive can use (`POST /api/car/start`, server `docs/speak.md`, "Said aloud": at most three things, in the user's language, written to be heard) and says them once over lowered music, six seconds after connecting (before that the sound is still the phone's), not over a call or a talk with Dana (`CarSpeaker.once`). The same words are one card on the car's screen, unless Dana is open there; a tap opens Drive. It is a notification of its own (`car-brief`), silent on the phone, gone after three minutes or with the drive, and never a line of the conversation with Dana. The server says nothing when there is nothing new since the last drive; the user can have it only shown, or not at all ("How Dana tells you"). It tries again after 20 seconds and after a minute, because a car park has no reception.

## The language

What the car says, and shows while Dana talks, is in the language she speaks to the user in (the first of `/api/me`'s `languages`), whatever the phone's is: `CarLanguage.text(context)`, `values/car.xml` and its translations (`values-iw/car.xml`; another language is another file). The tabs, which are only seen, stay in the phone's. An approval is the server's card, in English, except the question of a WhatsApp, Telegram or mail message (`CarApprovals.ASKS`); its content is always said word for word. The words said last before the car listens must not be a yes in any translation (server `core/spoken_answer.py`).

Tests: `CarModelsTest` (rows, words, the endpointer, sentences), `CarContractTest` (the wire).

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

**Without a phone or a head unit**: the same screens run on an Android Automotive emulator image, whose template host is Google's. In a debug build only, swap `app-projected` for `androidx.car.app:app-automotive` and declare `androidx.car.app.activity.CarAppActivity`; never commit it. The host's microphone takes audio over the emulator's gRPC (`-grpc`, `injectAudio`).
