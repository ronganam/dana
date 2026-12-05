package io.github.ronganam.dana.car

import android.content.Intent
import android.net.Uri
import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.core.net.toUri
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * On the way: the next calendar event (tap to navigate when it has a location), car reminders,
 * place reminders, and people waiting on the user to call back.
 */
class CarWayScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var loading = true
    private var items: List<WayItem> = emptyList()

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onResume(owner: LifecycleOwner) { load() }
        })
    }

    override fun onGetTemplate(): Template {
        if (!ServerConfig.load(carContext).isConfigured) return CarUi.notPaired(carContext, R.string.car_on_the_way)
        val title = carContext.getString(R.string.car_on_the_way)
        if (loading) return CarUi.applyHeader(carContext, ListTemplate.Builder(), title).setLoading(true).build()
        if (items.isEmpty()) return CarUi.message(carContext, R.string.car_on_the_way, carContext.getString(R.string.car_way_empty))

        val zone = ZoneId.systemDefault()
        val list = ItemList.Builder()
        items.take(CarUi.listLimit(carContext)).forEach { item ->
            val iconRes = when (item.kind) {
                WayKind.EVENT -> R.drawable.ic_live_clock
                WayKind.CAR -> R.drawable.ic_live_car
                WayKind.PLACE -> R.drawable.ic_live_map_pin
                WayKind.LOOP -> R.drawable.ic_live_bell
            }
            val sub = when (item.kind) {
                WayKind.EVENT -> {
                    val time = item.at?.let { TIME_FMT.format(Instant.ofEpochMilli(it).atZone(zone)) }.orEmpty()
                    listOf(carContext.getString(R.string.car_way_next), time, item.detail)
                        .filter { it.isNotBlank() }
                        .joinToString(" · ")
                }
                WayKind.CAR -> carContext.getString(R.string.car_way_reminder)
                WayKind.PLACE -> item.detail.ifBlank { carContext.getString(R.string.car_way_place) }
                WayKind.LOOP -> listOf(carContext.getString(R.string.car_way_call_back), item.detail.ifBlank { carContext.getString(R.string.car_way_waiting) })
                    .filter { it.isNotBlank() }
                    .joinToString(" · ")
            }
            val row = Row.Builder()
                .setTitle(item.title)
                .setImage(CarUi.icon(carContext, iconRes))
            if (sub.isNotBlank()) row.addText(short(sub))
            item.navigateTo?.let { dest ->
                row.setOnClickListener { navigate(dest) }
            }
            list.addItem(row.build())
        }
        return CarUi.applyHeader(carContext, ListTemplate.Builder(), title).setSingleList(list.build()).build()
    }

    private fun navigate(destination: String) {
        val intent = Intent(CarContext.ACTION_NAVIGATE, "geo:0,0?q=${Uri.encode(destination)}".toUri())
        runCatching { carContext.startCarApp(intent) }
            .onFailure { e ->
                Log.w(TAG, "Couldn't open navigation for $destination", e)
                CarUi.toast(carContext, destination)
            }
    }

    private fun load() {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { loading = false; invalidate(); return }
        scope.launch {
            loading = items.isEmpty()
            invalidate()
            val api = cfg.api()
            val (tasks, events, loops) = coroutineScope {
                val t = async { runCatching { api.tasks.tasksDueSoon() }.getOrDefault(emptyList()) }
                val e = async { runCatching { api.tasks.calendarEvents() }.getOrDefault(emptyList()) }
                val l = async { runCatching { api.car.openLoops() }.getOrDefault(emptyList()) }
                Triple(t.await(), e.await(), l.await())
            }
            items = CarWay.items(tasks, events, loops, System.currentTimeMillis(), ZoneId.systemDefault(), CarUi.listLimit(carContext))
            loading = false
            invalidate()
        }
    }

    companion object {
        private const val TAG = "CarWayScreen"
        private val TIME_FMT = DateTimeFormatter.ofPattern("HH:mm")
    }
}
