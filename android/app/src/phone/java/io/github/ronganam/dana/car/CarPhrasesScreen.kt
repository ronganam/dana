package io.github.ronganam.dana.car

import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.chat.UndoAction
import io.github.ronganam.dana.data.models.CarPhrase
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.launch

/**
 * Home quick actions (`GET /api/car/home`): the user's most-used learned phrases. Tapping runs the
 * stored call directly (`POST /api/shortcuts/{id}/run`), toasts the reply, and shows an Undo action
 * in the header whenever the server returned one.
 */
class CarPhrasesScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var loading = true
    private var phrases: List<CarPhrase> = emptyList()
    private var error: String? = null
    private var lastUndo: UndoAction? = null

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
        error?.let { return CarUi.message(carContext, R.string.car_home, it) }
        if (phrases.isEmpty()) {
            return CarUi.message(carContext, R.string.car_home, carContext.getString(R.string.car_no_phrases))
        }

        val limit = CarUi.listLimit(carContext)
        val list = ItemList.Builder()
        phrases.take(limit).forEach { phrase ->
            val row = Row.Builder()
                .setTitle(short(phrase.phrase))
                .setOnClickListener { runPhrase(phrase) }
            if (phrase.does.isNotBlank()) row.addText(short(phrase.does))
            list.addItem(row.build())
        }
        return CarUi.applyHeader(carContext, ListTemplate.Builder(), title, endActions = endActions).setSingleList(list.build()).build()
    }

    private fun load() {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { loading = false; invalidate(); return }
        scope.launch {
            loading = phrases.isEmpty()
            error = null
            invalidate()
            runCatching { cfg.api().car.phrases() }
                .onSuccess { phrases = it }
                .onFailure { e ->
                    Log.w(TAG, "Couldn't load car home phrases", e)
                    error = carContext.getString(R.string.car_failed, e.message ?: carContext.getString(R.string.conversation_offline))
                }
            loading = false
            invalidate()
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
                    CarUi.toast(carContext, carContext.getString(R.string.car_failed, e.message.orEmpty()))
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
                    CarUi.toast(carContext, carContext.getString(R.string.car_failed, e.message.orEmpty()))
                }
        }
    }

    companion object {
        private const val TAG = "CarPhrasesScreen"
    }
}
