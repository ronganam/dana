# Leave on time

"Leave by 14:10 (35 min)" for a calendar event at a real place: about 15 minutes before, once more when it is time, and only when Dana knows. When she does not know where the event is, where the user leaves from or how long the way takes, she says nothing and the page says why. An add-on, `addons/travel`, off until the user turns it on; it needs Google Calendar. No model takes part.

| File | What |
|---|---|
| `places.py` | Which events count, where an event is, where the user is and leaves from |
| `drives.py` | How long the user's own drives between two of their places took |
| `google.py` | The question to Google's Routes API |
| `plan.py` | `trips()` (what is known of each event, asking nobody), when to look, saying it (`tick`, every minute) |
| `store.py`, `migrations/` | The tables, the settings |
| `hooks.py`, `screens.py` | The jobs, `still_true`, the day's line, the self-check; the page |

Tests: `addons/travel/tests/test_travel.py`.

## What leaves the server

With a Google key, **the addresses of the user's events and the place they leave from** (its address, or the coordinates of their zone, Home included) go to `routes.googleapis.com`. Never an event's title, notes, guests or the user's name. Without a key nothing is sent. The add-on's description, what it touches and its page say so. A way the user drove at least 4 times is not asked about.

## Which events

Timed events of the calendars the user chose to see, from `events_near` (read at most every 5 minutes; an event carries `free` and `online` for this). Left out, each with its reason on the page:

| Not | How it is told |
|---|---|
| All day, declined | Not on the page either |
| Free time | The event does not block the time |
| Online | A meeting link, or words like Zoom, Teams, Meet, "phone call" (Hebrew too), and no address beside them |
| No full address | A name alone ("Riverside Clinic") could be anywhere: it must be one of the user's zones by name, have two parts ("Riverside Clinic, Rivertown"), or a number with a street and a town. Rooms and floors are not places |
| They are there | It is the zone they are in, or lies in it; or the place of the event just before |
| Right by, too far | Under 4 minutes, over 3 hours |
| Google is not sure | It matched only a part of the address, or took it for a town or an area |

A zone wider than 1 km is an area, not a place.

## From where

1. Driving (the last car signal is "enter", under 3 hours ago): nothing is said.
2. An event at a real place still to come, over by this one's start and less than an hour before it: its place.
3. The zone they are in by the phone's arrivals and departures.
4. The place of such an event that began already.
5. Home, when that is the last place they arrived at (up to 3 days) and never left.

Otherwise nothing is said. Whoever left Home and is at none of their places is on the way, or somewhere Dana does not know.

## How long

1. **Their own drives** (by car, between two zones): from getting in the car to getting out, where the first place left is the one and the last one arrived at is the other, over the kept history (90 days). The median of those within 90 minutes of the same time of the day when there are 4, else of all when there are 4.
2. **Google**, when a key is set.
3. Neither: nothing is said.

### Google

`POST https://routes.googleapis.com/directions/v2:computeRoutes`, the key in `X-Goog-Api-Key`, the fields wanted in `X-Goog-FieldMask`:

- By car `DRIVE` with `routingPreference: TRAFFIC_AWARE` and `departureTime` about when they will leave; walking `WALK`; public transport `TRANSIT` with `arrivalTime`, and the first departure is asked for too, because a bus leaves at its time, not a journey's length before.
- Only `routes.duration` is asked for. The first time an address is asked about, also what it was taken for (`geocodingResults`) and where that is: its place id, or that Google is not sure, is kept 90 days, and which of the user's zones it lies in. Its coordinates are not kept. A change of the zones forgets them all.
- At most **30 questions a day** for each user, failed ones too. The same way is not asked twice in 8 minutes.
- The key is the server setting `google_key` (Addons page, stored encrypted) or `GOOGLE_ROUTES_KEY`. In Google Cloud: turn on Routes API, make a key restricted to it. Traffic puts a question in Google's Pro price group, which has a number of free ones each month.

## When

`leave = start - way - minutes to spare` (setting, 5; 0 to 30), in real minutes, also on the night the clock changes. Dana first looks 4 hours before the event, then 180, 90, 60, 45, 30, 20, 10 and 0 minutes before the leaving time, and at once when the event moved, when they are somewhere else, or when the way of travelling or the key changed. A failed look waits for the next one; what was known of the same way stays, but a time from Google older than 40 minutes is not said.

It is said through `core.speak` as `travel.leave` (`speak.md`), about 15 minutes before leaving: "Leave by 14:10 (35 min)", helpful until the leaving time, worth nothing after the start. A leaving time that passed already when it is first known: "Leave now: 35 min to Dentist". When the leaving time comes and they are still there: "Leave now: 35 min to Dentist", with a fresh time, once for each event and its start (`plan.goes`, up to 10 minutes after it). Both are one notification (tag `leave-<event>`), which goes when they leave, are there, or the event is gone or began. Again only when the leaving time became 10 minutes or more earlier, or the event itself moved by 10 minutes or more or to another place. Right before something that waited is said: the event is still where and when it was, and they have not left.

### An early start

"Leave by 05:40", said at 05:25, reaches nobody who sleeps. So an event the user leaves for before 08:00 (or before their
wake window starts, `people.md`, when that is later) is also said the evening before, once for each event and its start:
`travel.early`, "Tomorrow: leave by about 05:40 for Flight" ("Tonight" before 04:00), at a good moment, helpful until
21:45 (`speak.md`). From 18:00 Dana looks at the way to tomorrow's early events, only while the user is at Home, for the
time they will leave; a way that could not be found out is asked about again after half an hour. Nothing is said when
the way is not known. `travel.leave` in the morning stays as it is. Right before something that waited is said: the event is
still where and when it was.

## Where it shows

- **The day's line**: "Leave for Dentist" at the leaving time, by Dana, opening the event; only once it is known (`@addon.day_items`).
- **The morning briefing**: "Leave at 08:20 for Dentist", for the first of today's events whose way is known (`@addon.briefing("travel")`).
- **The watch** (`docs/wrist.md`): softly the first time, over the whole face when it is time, with "Navigate" (the phone's map app: the address, or the point of a place of their own) and a chat about it by voice (`{kind: "trip", id}`: "tell them I'm running late").
- **The page** `/screens/travel/leave`: today's events, each with its time, where from, how long, by "your own drives" or "Google, with traffic", and the leaving time, or why not; what is missing (the calendar, the phone's location, Home, a key); how they travel (car, public transport, walking) and the minutes to spare; what Google gets.
- **The self-check** fails when Google refuses the key, or has not answered for 3 hours.

## What is kept

- `travel_events`: for each event looked at, its id hashed, its start and place (hashed), the minutes and their source, when Dana looks again, what was said. Deleted 2 days after the start. A restart goes on from here.
- `travel_places`: an address's hash, Google's place id, the zone it lies in. 90 days.
- `travel_calls`: questions to Google each day.

No title and no address is in them. Rows go with the user; the first two tables are emptied when the add-on is turned off. Nothing here is offered to connected apps.
