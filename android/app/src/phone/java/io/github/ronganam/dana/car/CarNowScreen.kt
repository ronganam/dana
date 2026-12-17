package io.github.ronganam.dana.car

import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.launch

/**
 * Now in the car (`GET /api/now`): a connected app's held calls and approvals first, then what needs the user, capped to the host's
 * driving list limit. Tapping an item opens [CarNowDetailScreen] to confirm or act.
 */
class CarNowScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var loading = true
    private var rows: List<NowRow> = emptyList()
    private var error: String? = null

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onResume(owner: LifecycleOwner) { load() }
        })
    }

    override fun onGetTemplate(): Template {
        if (!ServerConfig.load(carContext).isConfigured) return CarUi.notPaired(carContext, R.string.car_now)
        val title = carContext.getString(R.string.car_now)
        if (loading) return CarUi.applyHeader(carContext, ListTemplate.Builder(), title).setLoading(true).build()
        error?.let { return CarUi.message(carContext, R.string.car_now, it) }
        if (rows.isEmpty()) return CarUi.message(carContext, R.string.car_now, carContext.getString(R.string.car_now_empty))

        val list = ItemList.Builder()
        rows.take(CarUi.listLimit(carContext)).forEach { item ->
            val b = Row.Builder().setTitle(item.title)
            if (item.detail.isNotBlank()) b.addText(item.detail)
            if (item.actions.isNotEmpty()) {
                b.setBrowsable(true).setOnClickListener { screenManager.push(CarNowDetailScreen(carContext, item)) }
            }
            list.addItem(b.build())
        }
        return CarUi.applyHeader(carContext, ListTemplate.Builder(), title).setSingleList(list.build()).build()
    }

    private fun load() {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { loading = false; invalidate(); return }
        scope.launch {
            loading = rows.isEmpty()
            error = null
            invalidate()
            runCatching { CarNow.rows(NowApi.parse(cfg.api().now.nowText()), CarUi.listLimit(carContext)) }
                .onSuccess { rows = it }
                .onFailure { e ->
                    Log.w(TAG, "Couldn't load Now", e)
                    error = carContext.getString(R.string.car_couldnt_load, e.message ?: carContext.getString(R.string.conversation_offline))
                }
            loading = false
            invalidate()
        }
    }

    companion object {
        private const val TAG = "CarNowScreen"
    }
}

/** One Now item's detail and up to two actions (e.g. Approve / Deny). */
class CarNowDetailScreen(carContext: CarContext, private val item: NowRow) : Screen(carContext) {
    private val scope = screenScope()
    private var acting = false

    override fun onGetTemplate(): Template {
        val body = item.fullDetail.ifBlank { item.title }
        val shown = if (item.kind == "approval" && body.length <= CarLive.MAX_COMMAND) body else short(body, CarLive.MAX_COMMAND)
        val builder = CarUi.applyHeader(carContext, MessageTemplate.Builder(shown), short(item.title, 40))
        if (acting) return builder.setLoading(true).build()
        item.actions.take(2).forEachIndexed { idx, act ->
            val ab = Action.Builder()
                .setTitle(short(act.label, 24))
                .setOnClickListener { runAction(act) }
            if (idx == 0 && act.action != "deny") ab.setFlags(Action.FLAG_PRIMARY)
            builder.addAction(ab.build())
        }
        return builder.build()
    }

    private fun runAction(act: NowAction) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured || acting) return
        acting = true
        invalidate()
        scope.launch {
            runCatching {
                if (item.id.startsWith(CarNow.HELD_PREFIX)) {
                    // A connected app's held call: its own route; answered elsewhere first, or expired, says so.
                    val id = item.id.removePrefix(CarNow.HELD_PREFIX)
                    val outcome = cfg.api().held.answer(HeldCalls.answerPath(id), approve = act.action == "approve")
                    carContext.getString(if (outcome.already) R.string.conversation_held_gone else R.string.car_done)
                } else {
                    cfg.api().now.act(item.id, act.action, act.args).message
                }
            }
                .onSuccess { message ->
                    CarUi.toast(carContext, message.takeIf { it.isNotBlank() } ?: carContext.getString(R.string.car_done))
                    screenManager.pop()
                }
                .onFailure { e ->
                    Log.w(TAG, "Now action ${act.action} failed", e)
                    acting = false
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_act, CarWords.failedVerb(act.label), e.message.orEmpty()))
                    invalidate()
                }
        }
    }

    companion object {
        private const val TAG = "CarNowDetailScreen"
    }
}
