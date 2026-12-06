package io.github.ronganam.dana.car

import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.SectionedItemList
import androidx.car.app.model.Template
import androidx.car.app.model.Toggle
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.chat.UndoAction
import io.github.ronganam.dana.data.models.CarPhrase
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.launch

/**
 * Home in the car, two steps from the launcher (Dana → Home → a toggle):
 *
 * - **Controls**: the owner's pinned home controls (`GET /api/ha/pinned`, the same tiles as Now
 *   on the phone and the web; server docs/access.md "Pinned home controls"). A row toggle switches
 *   what can switch (`POST /api/ha/pinned/toggle`, optimistic; a refusal puts it back and says
 *   "Couldn't switch …"); the rest show their state in words.
 * - **Phrases**: the user's most-used learned home phrases (`GET /api/car/home`). Tapping runs
 *   the stored call (`POST /api/shortcuts/{id}/run`), toasts the reply, and offers Undo in the
 *   header whenever the server returned one.
 *
 * Without Home Assistant (or before anything is pinned) only the phrases show.
 */
class CarHomeControlsScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var loading = true
    private var home: HomeControls? = null
    private var phrases: List<CarPhrase> = emptyList()
    private var error: String? = null
    private var lastUndo: UndoAction? = null
    /** What the user just switched, shown at once until Home Assistant answers. */
    private val pending = mutableMapOf<String, Boolean>()

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onResume(owner: LifecycleOwner) { load() }
        })
    }

    override fun onGetTemplate(): Template {
        if (!ServerConfig.load(carContext).isConfigured) return CarUi.notPaired(carContext, R.string.car_home)

        val endActions = lastUndo?.let { undo ->
            listOf(
                Action.Builder()
                    .setTitle(carContext.getString(R.string.car_undo))
                    .setOnClickListener { runUndo(undo) }
                    .build()
            )
        }.orEmpty()
        val title = carContext.getString(R.string.car_home)
        if (loading) {
            return CarUi.applyHeader(carContext, ListTemplate.Builder(), title, endActions = endActions).setLoading(true).build()
        }
        val limit = CarUi.listLimit(carContext)
        val controls = CarHome.controls(home, limit)
        val shownPhrases = phrases.take((limit - controls.size).coerceAtLeast(0))
        if (controls.isEmpty() && shownPhrases.isEmpty()) {
            return CarUi.message(carContext, R.string.car_home, error ?: carContext.getString(R.string.car_home_empty))
        }

        val template = CarUi.applyHeader(carContext, ListTemplate.Builder(), title, endActions = endActions)
        if (controls.isNotEmpty()) {
            val list = ItemList.Builder()
            controls.forEach { control -> list.addItem(controlRow(control)) }
            template.addSectionedList(SectionedItemList.create(list.build(), carContext.getString(R.string.car_home_controls)))
        }
        if (shownPhrases.isNotEmpty()) {
            val list = ItemList.Builder()
            shownPhrases.forEach { phrase ->
                val row = Row.Builder()
                    .setTitle(short(phrase.phrase))
                    .setOnClickListener { runPhrase(phrase) }
                if (phrase.does.isNotBlank()) row.addText(short(phrase.does))
                list.addItem(row.build())
            }
            template.addSectionedList(SectionedItemList.create(list.build(), carContext.getString(R.string.car_home_phrases)))
        }
        return template.build()
    }

    /** A control: its name and state in words; a toggle at the end when it switches (driving-safe: in the row only). */
    private fun controlRow(control: CarControl): Row {
        val on = pending[control.entityId] ?: control.on
        val row = Row.Builder().setTitle(control.name)
        val words = if (control.entityId in pending) carContext.getString(if (on) R.string.car_turning_on else R.string.car_turning_off) else control.state
        if (words.isNotBlank()) row.addText(short(words, 40))
        if (control.toggle) {
            row.setToggle(Toggle.Builder { checked -> toggle(control, checked) }.setChecked(on).build())
        }
        return row.build()
    }

    private fun load() {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { loading = false; invalidate(); return }
        scope.launch {
            loading = home == null && phrases.isEmpty()
            error = null
            invalidate()
            val api = cfg.api()
            // Without Home Assistant (403) or with it down, the controls are simply left out.
            home = runCatching { api.home.pinned() }.onFailure { Log.i(TAG, "No home controls: ${it.message}") }.getOrNull()
            runCatching { api.car.phrases() }
                .onSuccess { phrases = it }
                .onFailure { e ->
                    Log.w(TAG, "Couldn't load car home phrases", e)
                    if (home?.pinned.isNullOrEmpty()) {
                        error = carContext.getString(R.string.car_couldnt_load, e.message ?: carContext.getString(R.string.conversation_offline))
                    }
                }
            loading = false
            invalidate()
        }
    }

    private fun toggle(control: CarControl, checked: Boolean) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) return
        pending[control.entityId] = checked
        invalidate()
        scope.launch {
            runCatching { cfg.api().home.toggle(control.entityId) }
                .onSuccess { tile ->
                    pending.remove(control.entityId)
                    val current = home
                    if (tile != null && current != null) {
                        home = current.copy(pinned = current.pinned.map { if (it.entityId == tile.entityId) tile else it })
                    }
                    invalidate()
                }
                .onFailure { e ->
                    Log.w(TAG, "Toggle ${control.entityId} failed", e)
                    pending.remove(control.entityId)
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_switch, control.name, e.message.orEmpty()))
                    invalidate()
                }
        }
    }

    private fun runPhrase(phrase: CarPhrase) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) return
        scope.launch {
            runCatching { cfg.api().car.run(phrase.id) }
                .onSuccess { res ->
                    CarUi.toast(carContext, res.reply.ifBlank { carContext.getString(R.string.car_done) })
                    lastUndo = res.undos.firstOrNull()
                    invalidate()
                }
                .onFailure { e ->
                    Log.w(TAG, "Phrase ${phrase.id} failed", e)
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_act, "run “" + short(phrase.phrase, 40) + "”", e.message.orEmpty()))
                }
        }
    }

    private fun runUndo(undo: UndoAction) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) return
        scope.launch {
            runCatching { cfg.api().now.undo(undo.id) }
                .onSuccess { outcome ->
                    lastUndo = null
                    val msg = if (outcome == UndoOutcome.DONE) carContext.getString(R.string.car_undone)
                    else carContext.getString(R.string.conversation_gone)
                    CarUi.toast(carContext, msg)
                    invalidate()
                }
                .onFailure { e ->
                    Log.w(TAG, "Undo ${undo.id} failed", e)
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_act, "undo", e.message.orEmpty()))
                }
        }
    }

    companion object {
        private const val TAG = "CarHomeControls"
    }
}
