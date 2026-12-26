# The watch face (`:watchface` + `:wear` package `face`)

A Watch Face Format face (version 2, Wear OS 5 and later): XML only, no code. All it shows of the day comes from the watch app's complications.

## What it shows

| Part | What | Tap |
|---|---|---|
| Ring | The next twelve hours, read like a clock's hour hand: an arc for each event (one that overlaps another runs inside it), an amber dot for each reminder with a time. The accent mark is now | Coming up |
| Top | The weekday and date, the temperature when the watch's weather knows it, the time, and a warm badge with how many things need you (nothing for none) | Needs you |
| Card | What is on ("40m left · until 16:22"), or next ("in 25m · 16:07–17:07"; a countdown from three hours before). The next event takes it ten minutes before it starts, also while another is on. With no event: the first reminder | Coming up / Reminders |
| Four lines | The coming events (sky; another day's in grey with its day), then the reminders (amber; warm when late), half each; what one leaves free the other takes. The narrow column says when: a time, `late`, `today`, `home`, `wake`, `car`, a weekday, or a ring for none | Coming up / Reminders |
| Bottom | The first glance of an add-on (server `@addon.glance`): "17:42 home +4 · 12m" | Coming up, its lines first |

**Coming up** (`AgendaActivity`) lists what has no room on the face: every event of the coming week under its day, and all the glances. Every slot can be given to another complication in the face's editor, and the accent colour is picked there. Always-on keeps everything but the card's background, the badge's disc and the ring's track, dimmed.

## How it stays right

`WatchAgenda` (`protocol/.../WearAgenda.kt`), inside `DanaSnapshot.agenda`, holds a week of events, twelve reminders and twelve glances with their times. The phone fills it on each widget refresh (every 30 minutes, when the app opens, on pushes; `data/wear/WatchAgendas.kt`). What is on, next or late is decided on the watch by `FaceModel` (pure, `FaceModelTest`), and every service answers with a **timeline** (`FaceComplicationService`): what to show now and at each of `FaceModel.changes`. So the face moves from one event or train to the next to the minute, with the phone away and without waking the app; countdowns tick by themselves (`TimeDifferenceComplicationText`). Anything new that depends on the time must add its moments to `changes`; `FaceModelTest` walks a day minute by minute and fails when it doesn't.

- A line is a `RANGED_VALUE`: `TEXT` the narrow column, `TITLE` the title, the value its `LineKind`, by which `watchface.xml` colours it. Keep the two in step.
- Titles are wrapped so that Hebrew and English start at the same edge (`Bidi`).
- The ring's arcs are a picture `FaceRing` draws at the screen's own size, as compressed data (a raw bitmap is too large for a complication); the track, the hours and the moving mark are the face's own.
- A face may have at most eight slots. Slot ids are 20–27: ids of the first Dana face are not reused, or a watch that had it would keep its old choice in them.

## Trying it

On an emulator (`:wear` and `:watchface` debug builds installed): send a snapshot with an `agenda` through `DebugShoppingReceiver --es phone ok --es snapshot_b64 …` (`wear.md`, "Shopping"), and show the face with `adb shell am broadcast -a com.google.android.wearable.app.DEBUG_SURFACE --es operation set-watchface --es watchFaceId io.github.ronganam.dana.watchface`.
