package io.github.ronganam.dana.car

import android.util.Log
import androidx.annotation.DrawableRes
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.GridItem
import androidx.car.app.model.GridTemplate
import androidx.car.app.model.ItemList
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.launch

/**
 * Dana's root screen on Android Auto: five large driving-safe tiles — Ask Dana, Home, Today (with
 * the count in its title only), On the way, and Live.
 */
class CarHomeScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private var nowCount = 0

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onResume(owner: LifecycleOwner) { refreshNowCount() }
        })
    }

    override fun onGetTemplate(): Template {
        val nowTitle = if (nowCount > 0) carContext.getString(R.string.car_now_count, nowCount)
        else carContext.getString(R.string.car_now)

        val grid = ItemList.Builder()
            .addItem(tile(carContext.getString(R.string.car_ask), R.drawable.ic_live_sparkles) {
                screenManager.push(CarAskScreen(carContext))
            })
            .addItem(tile(carContext.getString(R.string.car_home), R.drawable.ic_live_house) {
                screenManager.push(CarHomeControlsScreen(carContext))
            })
            .addItem(tile(nowTitle, R.drawable.ic_live_bell) {
                screenManager.push(CarNowScreen(carContext))
            })
            .addItem(tile(carContext.getString(R.string.car_on_the_way), R.drawable.ic_live_car) {
                screenManager.push(CarWayScreen(carContext))
            })
            .addItem(tile(carContext.getString(R.string.car_live), R.drawable.ic_live_zap) {
                screenManager.push(CarLiveScreen(carContext))
            })
            .build()

        return CarUi.applyHeader(
            carContext,
            GridTemplate.Builder(),
            carContext.getString(R.string.car_app_name),
            start = Action.APP_ICON,
        )
            .setSingleList(grid)
            .build()
    }

    private fun tile(title: String, @DrawableRes iconRes: Int, onClick: () -> Unit): GridItem =
        GridItem.Builder()
            .setTitle(title)
            .setImage(CarUi.icon(carContext, iconRes), GridItem.IMAGE_TYPE_ICON)
            .setOnClickListener(onClick)
            .build()

    private fun refreshNowCount() {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) return
        scope.launch {
            runCatching { CarNow.count(NowApi.parse(cfg.api().now.nowText())) }
                .onSuccess { count ->
                    if (count != nowCount) {
                        nowCount = count
                        invalidate()
                    }
                }
                .onFailure { Log.w(TAG, "Couldn't refresh Now count", it) }
        }
    }

    companion object {
        private const val TAG = "CarHomeScreen"
    }
}
