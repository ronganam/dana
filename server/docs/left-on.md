# Left on at home

"Bedroom AC and Kitchen light are still on", a few minutes after the last one left, with one button that turns it all off. `addons/homeassistant/left_on.py`; on for who has Home Assistant.

- **When**: the phone says that the user left Home (`docs/zones.md`), Home Assistant's `person.*` say that nobody is home, and the wait is over (setting `left_on_minutes`, 7; 0 to 30). A home whose own automation turns things off keeps doing so: Dana looks after it, and speaks only of what is still on. Somebody Home Assistant cannot place may be home, so nothing is said; with a single person there, only the user counts. After 45 minutes it is not looked at any more.
- **What counts**: the devices Dana may use (exposed in Home Assistant) of the domains in `left_on_domains` (lights, climate, fans, media players that are TVs), that were on when the user left and still are. Not what went on later, nor what is in `left_on_keep`. A group is left out when its own lights are among them.
- **Nothing on**: nothing is said.
- **The card** (`left_on:<id>`: the day, the phone, the watch): `off` turns off what is still on, with Undo; `keep` leaves it; `always` also adds these devices to `left_on_keep`. What goes off meanwhile leaves the card. It goes by itself once all is off, somebody is home, or after two hours; an old card never turns anything off on somebody who is home.
- **By voice**: `POST /api/chat/context {kind: "left_on", id}` opens a chat that knows the devices ("leave the AC, turn off the rest").
- **Said** as `homeassistant.left_on`, counted by itself, also while driving (it helps for 15 minutes). Never, or only shown: "How Dana tells you".

Kept in `ha_left_on`, 30 days: when they left, what was on, how it ended. Test: `addons/homeassistant/tests/test_left_on.py`.
