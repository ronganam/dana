# Home-screen widgets (`src/phone/.../widgets/`, Glance, phone flavor only)

A widget is read in a second and never wrong about the time. Each one answers one question, is drawn in the tone of the moment (the Day's colours, `docs/design.md`), and does its one thing without opening the app.

| Widget (receiver) | Answers | What it does by itself |
|---|---|---|
| **Now** (`InboxWidgetReceiver`) | What about now? | The Day's sentence over its scene. Within the hour the next thing counts down; what is on shows how much is left. One button: Directions, Join or Open. Otherwise the next departure an add-on keeps at hand, or the first thing Dana suggests (a tap opens it) |
| **Your day** (`TodayWidgetReceiver`) | How does the rest look? | The day to scale from now on, free time as blocks. A free block offers one reminder that fits, "At 14:30" gives it that time. One row high: a strip |
| **Needs you** (`WaitingWidgetReceiver`) | What waits for me? | One thing at a time, "1 of 4 ›". Dana's prepared answer in full, with Send; else its own button; an approval only opens |
| **Coming up** (`NextWidgetReceiver`) | When do I leave? | The next departure, or the next thing of the day, counting down, and the ones after it |
| **Keep an answer** (`KeptWidgetReceiver`) | Anything you ask once | Asked in `KeptSetupActivity`; the server keeps the answer current without a model (server `docs/kept.md`) |
| **Ask Dana**, **People**, **Shopping** | | Ask: `AskDanaActivity` (`DanaVoiceInteractionService.openSession()` when Dana is the default assistant, else the chat). People: the pinned ones and a call. Shopping: `docs/shopping.md` |

The receivers of Now, Your day and Needs you keep the class names they had as Messages, Today and Waiting, so a widget placed before 10.24 became the new one where it stood. Do not rename a receiver: the launcher would drop the placed widget.

## Files

- `WidgetDay.kt`: every rule, pure (`WidgetDayTest`): the rest of the track for a minute, the moment, next things, needs, which answer may be sent, when something changed.
- `WidgetStore.kt`: the state all day widgets draw from; the last `/api/now` whole in `files/widget_now.json`.
- `WidgetKit.kt`: look (`W`, three text sizes), card, pill, countdown, pictures; `lineCount` measures real text.
- `NowWidget`, `DayWidget`, `NeedsWidget`, `NextWidget`, `KeptWidget` + `KeptStore`, `Widgets.kt` (Ask, People, receivers), `ShoppingWidget`. `WidgetData.kt`: the snapshot for the watch and People, and `DanaWidgetsImpl` (what is redrawn when).
- `WidgetSample.kt`: the made-up day in the widget picker (`GlanceAppWidgetManager.setWidgetPreviews`, Android 15+).
- Kiosk and TV have a no-op `DanaWidgets` in `src/nopush`.

## Staying right about the time

- `WidgetStore.watch` (registered with the unlock watcher, in the process the notification listener keeps bound) hears the system's minute tick, which only comes with the screen on. It redraws every fifth minute and at the minute something begins or ends (`WidgetDay.changed`). No alarm, no wake-up, no request.
- Unlocking reads the server again when the day is older than 3 minutes. Besides that: every 30 minutes (`WidgetRefreshWorker`), at app start, after a widget's action, and when what needs the owner changes (`DanaWidgets.needsChanged`).
- Countdowns under an hour are a `Chronometer` the launcher runs. Over an hour they are words.
- Offline, the kept day goes on: what passed leaves, and after midnight its `tomorrow` is the day. With nothing left to say it says so, never an old line.

## Sending from the home screen

Send appears only when the whole answer is readable on the widget (`WidgetDay.sendable`: it fits, there is one version of it, nothing is missing); otherwise "See the answer" opens it. The first tap turns the button to "Tap again to send" for six seconds, the second sends exactly the words shown. If the prepared answer changed meanwhile nothing is sent and the new one is shown. A thing answered here leaves at once; if it did not go (`DanaWidgets.notAnswered`) it is back, with the usual notification.

## Rules

- Glance keeps a session alive after a tap: read state inside `provideContent` (`collectAsState`), never before it.
- At most ten children in a Glance container. Pictures are drawn in dp (`picture`) at the widget's own size. `SizeMode.Exact`.
- Three text sizes; titles in sentence case; targets at least 40dp high; people's initials on their hue.
- Another pairing: `DanaWidgets.pairingChanged` drops the kept day, the kept answers and the snapshot, and draws the widgets empty, so a widget never keeps another account's day.

## Looking at them

Debug builds have `debug/WidgetPreviewActivity`, which draws them at several sizes for any minute:

```bash
adb shell am start -S -n io.github.ronganam.dana/.debug.WidgetPreviewActivity --es at 2026-12-15T18:32 --es mode DARK
```

`at`: the minute; `read`: when the day was read; `mode`: DAY, LIGHT, DARK or SYSTEM (it changes the app's theme setting); `set`: `all`, `small`, `kept`, or `host` (the installed widgets with working buttons; needs `adb shell appwidget grantbind --package io.github.ronganam.dana --user 0`). It reads `files/widget_preview.json` (a `/api/now` answer) and `files/kept_preview.json`. The buttons in `host` are real: point the app at a made-up server first.
