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
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.push.LiveActivities
import kotlinx.coroutines.launch

/**
 * Live activities in the car (`GET /api/live`): trains with countdowns, coding-agent sessions with
 * Allow / Deny (opening [CarPermissionScreen] to show the exact command before Allow, or Deny-only
 * for long commands), and other live items with server actions.
 */
class CarLiveScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var loading = true
    private var rows: List<LiveRow> = emptyList()
    private var error: String? = null

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onResume(owner: LifecycleOwner) { load() }
        })
    }

    override fun onGetTemplate(): Template {
        if (!ServerConfig.load(carContext).isConfigured) return CarUi.notPaired(carContext, R.string.car_live)
        val title = carContext.getString(R.string.car_live)
        if (loading) return CarUi.applyHeader(carContext, ListTemplate.Builder(), title).setLoading(true).build()
        error?.let { return CarUi.message(carContext, R.string.car_live, it) }
        if (rows.isEmpty()) return CarUi.message(carContext, R.string.car_live, carContext.getString(R.string.car_live_empty))

        val list = ItemList.Builder()
        rows.take(CarUi.listLimit(carContext)).forEach { item ->
            val b = Row.Builder()
                .setTitle(item.title)
                .setImage(CarUi.icon(carContext, LiveActivities.icon(item.icon)))
            val countdown = item.endsInMinutes?.let { mins ->
                val duration = if (mins >= 60) "${mins / 60}h ${mins % 60}m" else "${mins}m"
                val label = item.countdownLabel.ifBlank { carContext.getString(R.string.car_live) }
                carContext.getString(R.string.car_live_ends, label, duration)
            }.orEmpty()
            val line = listOf(countdown, item.detail).filter { it.isNotBlank() }.joinToString(" · ")
            if (line.isNotBlank()) b.addText(short(line))

            val perm = item.permission
            if (perm != null) {
                b.setBrowsable(true).setOnClickListener { screenManager.push(CarPermissionScreen(carContext, item.id, perm)) }
            } else if (item.serverActions.isNotEmpty()) {
                b.setBrowsable(true).setOnClickListener { screenManager.push(CarLiveActionScreen(carContext, item)) }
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
            runCatching { CarLive.rows(cfg.api().live.list(), System.currentTimeMillis(), CarUi.listLimit(carContext)) }
                .onSuccess { rows = it }
                .onFailure { e ->
                    Log.w(TAG, "Couldn't load live activities", e)
                    error = carContext.getString(R.string.car_couldnt_load, e.message ?: carContext.getString(R.string.conversation_offline))
                }
            loading = false
            invalidate()
        }
    }

    companion object {
        private const val TAG = "CarLiveScreen"
    }
}

/**
 * Coding-agent permission prompt in the car: shows the exact command verbatim before Allow; if the
 * command was cut or is too long to verify while driving ([Permission.checkable] == false), only
 * Deny is offered.
 */
class CarPermissionScreen(
    carContext: CarContext,
    private val activityId: String,
    private val permission: Permission,
) : Screen(carContext) {
    private val scope = screenScope()
    private var acting = false

    override fun onGetTemplate(): Template {
        val body = if (permission.checkable) permission.command else carContext.getString(R.string.car_command_too_long)
        val builder = CarUi.applyHeader(
            carContext,
            MessageTemplate.Builder(body.ifBlank { carContext.getString(R.string.car_command_too_long) }),
            carContext.getString(R.string.car_command),
        )
        if (acting) return builder.setLoading(true).build()

        if (permission.checkable && permission.allow != null) {
            builder.addAction(
                Action.Builder()
                    .setTitle(carContext.getString(R.string.car_allow))
                    .setFlags(Action.FLAG_PRIMARY)
                    .setOnClickListener { decide(permission.allow) }
                    .build()
            )
        }
        builder.addAction(
            Action.Builder()
                .setTitle(carContext.getString(R.string.car_deny))
                .setOnClickListener { decide(permission.deny) }
                .build()
        )
        return builder.build()
    }

    private fun decide(actionId: String) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured || acting) return
        acting = true
        invalidate()
        scope.launch {
            runCatching { cfg.api().live.act(activityId, actionId) }
                .onSuccess {
                    CarUi.toast(carContext, carContext.getString(R.string.car_done))
                    screenManager.pop()
                }
                .onFailure { e ->
                    Log.w(TAG, "Permission action $actionId failed", e)
                    acting = false
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_act, "answer", e.message.orEmpty()))
                    invalidate()
                }
        }
    }

    companion object {
        private const val TAG = "CarPermissionScreen"
    }
}

/** Non-permission live activity with up to two server actions. */
class CarLiveActionScreen(carContext: CarContext, private val item: LiveRow) : Screen(carContext) {
    private val scope = screenScope()
    private var acting = false

    override fun onGetTemplate(): Template {
        val builder = CarUi.applyHeader(
            carContext,
            MessageTemplate.Builder(short(item.detail.ifBlank { item.title }, 240)),
            short(item.title, 40),
        )
        if (acting) return builder.setLoading(true).build()
        item.serverActions.take(2).forEachIndexed { idx, act ->
            val ab = Action.Builder()
                .setTitle(short(act.label, 24))
                .setOnClickListener { runAct(act.id) }
            if (idx == 0) ab.setFlags(Action.FLAG_PRIMARY)
            builder.addAction(ab.build())
        }
        return builder.build()
    }

    private fun runAct(actionId: String) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured || acting) return
        acting = true
        invalidate()
        scope.launch {
            runCatching { cfg.api().live.act(item.id, actionId) }
                .onSuccess {
                    CarUi.toast(carContext, carContext.getString(R.string.car_done))
                    screenManager.pop()
                }
                .onFailure { e ->
                    Log.w(TAG, "Live action $actionId failed", e)
                    acting = false
                    CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_act, "do that", e.message.orEmpty()))
                    invalidate()
                }
        }
    }

    companion object {
        private const val TAG = "CarLiveActionScreen"
    }
}
