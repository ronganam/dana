# The watch face (`:watchface` + `:wear` package `face`)

A Watch Face Format face (version 2, Wear OS 5 and later): XML only, no code. All it shows of the day comes from the watch app's complications.

## What it shows

| Part | What | Tap |
|---|---|---|
| Ruler | Today from 6 to 24, straight, with its hours written under it: a block for each event as long as it lasts (one that overlaps another runs under it), an amber dot for each reminder with a time. The accent mark is now; what is behind it is dimmed | The Day |
| Top | The weekday and date, the temperature when the watch's weather knows it, the time, and a warm badge with how many things need you (nothing for none) | Needs you |
| Card | What is on ("40m left · until 16:22"), or next ("in 25m · 16:07–17:07"; a countdown from three hours before). The next event takes it ten minutes before it starts, also while another is on. With no event: the first reminder | The Day / Reminders |
| Three lines | The coming events (sky; another day's in grey with its day), then the reminders (amber; warm when late), one of them at least; what one leaves free the other takes. The narrow column says when: a time, `late`, `today`, `home`, `wake`, `car`, a weekday, or a ring for none | The Day / Reminders |
| Bottom | The first glance of an add-on (server `@addon.glance`): "17:42 home +4 · 12m" | The Day, its lines first |

**The Day** (`day/DayActivity.kt`, `wear.md`) has what has no room on the face. Every slot can be given to another complication in the face's editor, and the accent colour is picked there. Always-on keeps everything but the card's background, the badge's disc and the ruler's track, dimmed.

## How it stays right

`WatchAgenda` (`protocol/.../WearAgenda.kt`), inside `DanaSnapshot.agenda`, holds a week of events, twelve reminders and twelve glances with their times. The phone fills it on each widget refresh (every 30 minutes, when the app opens, on pushes; `data/wear/WatchAgendas.kt`). What is on, next or late is decided on the watch by `FaceModel` (pure, `FaceModelTest`), and every service answers with a **timeline** (`FaceComplicationService`): what to show now and at each of `FaceModel.changes`. So the face moves from one event or train to the next to the minute, with the phone away and without waking the app; countdowns tick by themselves (`TimeDifferenceComplicationText`). Anything new that depends on the time must add its moments to `changes`; `FaceModelTest` walks a day minute by minute and fails when it doesn't.

- A line is a `RANGED_VALUE`: `TEXT` the narrow column, `TITLE` the title, the value its `LineKind`, by which `watchface.xml` colours it. Keep the two in step.
- Titles are wrapped so that Hebrew and English start at the same edge (`Bidi`).
- The ruler's blocks and dots are a picture `FaceHours` draws at the screen's own size (360×20 of the 450 the face counts), as compressed data (a raw bitmap is too large for a complication); the track, the hours, the dimming and the moving mark are the face's own. `FaceModel.hours`, `hourPoints` and `hourNow` place them; the Today tile draws the same ruler.
- A face may have at most eight slots; it has seven (ids 20–25 and 27).
- **An update that adds, removes or reorders slots loses the owner's choices**: the watch keeps them by place, not by id, so each slot after the change gets another's source or none. After such an update the face is to be removed and installed again (or picked again in the face list): then every slot takes its default. `SAFE_WATCH_FACES` on the watch app's services lets the defaults fill without asking for a permission. A service's class name is what a slot remembers: `FaceRingService` serves the ruler under its old name.

## Trying it

On an emulator (`:wear` and `:watchface` debug builds installed): send a snapshot with an `agenda` through `DebugShoppingReceiver --es phone ok --es snapshot_b64 …` (`wear.md`, "Shopping"), and show the face with `adb shell am broadcast -a com.google.android.wearable.app.DEBUG_SURFACE --es operation set-watchface --es watchFaceId io.github.ronganam.dana.watchface`.
