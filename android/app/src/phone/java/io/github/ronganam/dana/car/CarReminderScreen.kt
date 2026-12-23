package io.github.ronganam.dana.car

import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Template
import io.github.ronganam.dana.R
import io.github.ronganam.dana.push.CarReminders
import kotlinx.coroutines.launch

/** One reminder: done, again when the user parks, or the way to its place. */
class CarReminderScreen(carContext: CarContext, private val reminder: DriveTap.Reminder) : Screen(carContext) {
    private var busy = false

    override fun onGetTemplate(): Template = CarUi.page(carContext.getString(R.string.car_reminder), CarUi.rows(listOfNotNull(
        CarUi.row(carContext, short(reminder.title, 200)),
        CarUi.row(carContext, carContext.getString(R.string.car_done), icon = R.drawable.ic_car_check) { act(CarReminders.DONE) },
        CarUi.row(carContext, carContext.getString(R.string.car_when_parked), icon = R.drawable.ic_car_park) { act(CarReminders.PARK) },
        reminder.goTo?.let { uri ->
            CarUi.row(carContext, carContext.getString(R.string.car_take_me_there), icon = R.drawable.ic_car_navigate) { CarOpen.start(carContext, CarContext.ACTION_NAVIGATE, uri) }
        },
    )))

    private fun act(action: String) {
        if (busy) return
        busy = true
        // Goes on when the screen is left meanwhile.
        CarReminders.scope.launch {
            CarUi.toast(carContext, CarReminders.act(carContext, reminder.taskId, action))
            CarData.refresh(carContext)
        }
        screenManager.pop()
    }
}
