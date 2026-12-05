package io.github.ronganam.dana.data.models

/*
 * What the car (Android Auto, phone flavor `car/`) reads beyond Now, live activities, tasks and
 * the calendar: the Home buttons (server `GET /api/car/home`, `POST /api/shortcuts/{id}/run`;
 * fixture `server/tests/fixtures/car_home_web.json`) and open loops (`GET /api/loops`; fixture
 * `loops_web.json`). Parsed in data/network/CarApi.kt.
 */

/** One Home button: a learned phrase (server core/shortcuts.py) that runs its stored call without the model. */
data class CarPhrase(val id: String, val phrase: String, val does: String, val tool: String, val reply: String, val timesUsed: Int)

/** A phrase run: [reply] is the phrase's confirmation when it worked, else the tool's error. */
data class PhraseRun(val ok: Boolean, val reply: String, val undos: List<io.github.ronganam.dana.data.chat.UndoAction>)

/** An open loop (server addons/phone/loops.py): someone waits on the user ([waitingOnMe]) or the other way round. */
data class OpenLoop(
    val id: String,
    val waitingOnMe: Boolean,
    val who: String,
    val title: String,
    /** ISO date or datetime; "" without one. */
    val deadline: String,
    val count: Int,
    val nudged: Boolean,
)
