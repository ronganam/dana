package io.github.ronganam.dana.data.signals

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.location.Location
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.gate.FixPace
import io.github.ronganam.dana.data.gate.GateButton
import io.github.ronganam.dana.data.gate.GateRide
import io.github.ronganam.dana.data.gate.GateSettings
import io.github.ronganam.dana.data.gate.GateStep

/**
 * The gate button ("Gate button on the watch", Settings → Signals → Car): while the owner is in the car, where the car
 * is against home, and with it when [GateButton] shows ([GateRide] decides). The place stays on the phone. A geofence
 * may come two minutes late, so the ride is followed: rarely while far, every 2 seconds near home. [GateRideService]
 * only keeps Android from slowing that down. Everything runs on the main thread.
 */
object GateWatch {
    private const val TAG = "GateWatch"
    /** Longer than any drive: a car whose leaving was never heard. */
    private const val MAX_MS = 8 * 3600_000L

    private val main = Handler(Looper.getMainLooper())
    private var ride: GateRide? = null
    private var pace: FixPace? = null
    private var callback: LocationCallback? = null
    private var startedAt = 0L
    internal val following: Boolean get() = ride != null

    /** Getting in or out of the car, however it was noticed. The car's own Bluetooth has the last word on leaving. */
    fun onCar(context: Context, inCar: Boolean, via: CarVia) {
        val app = context.applicationContext
        if (inCar) main.post { start(app) }
        else if (via == CarVia.BLUETOOTH || SignalSettings.carState(app, CarVia.BLUETOOTH) != true) main.post { stop(app) }
    }

    fun turnedOff(context: Context) {
        val app = context.applicationContext
        main.post { stop(app) }
    }

    fun ready(context: Context): Boolean =
        SignalSettings.car(context) && GateSettings.on(context) && GateSettings.gate(context) != null &&
            GateSettings.home(context) != null && PhoneSignals.locationAccess(context) == LocationAccess.ALWAYS

    @SuppressLint("MissingPermission") // [ready] has it
    internal fun start(app: Context) {
        if (ride != null || !ready(app)) return
        ride = GateRide(GateSettings.distanceM(app))
        startedAt = System.currentTimeMillis()
        GateButton.onOpened = { main.post { ride?.opened(System.currentTimeMillis()) } }
        Log.i(TAG, "In the car: following the ride")
        // Where the phone last was is enough to show it at once when leaving; the first fix corrects it.
        LocationServices.getFusedLocationProviderClient(app).lastLocation.addOnSuccessListener { l -> if (l != null) at(app, l) }
        follow(app, GateRide.pace(null, GateSettings.distanceM(app)))
        GateRideService.start(app)
        tick(app)
    }

    internal fun stop(app: Context) {
        if (ride == null) return
        Log.i(TAG, "Out of the car")
        ride = null
        pace = null
        main.removeCallbacksAndMessages(TAG)
        callback?.let { LocationServices.getFusedLocationProviderClient(app).removeLocationUpdates(it) }
        callback = null
        GateButton.over(app)
        GateRideService.stop(app)
    }

    /** The button's time runs out also without a new place (a car park). */
    private fun tick(app: Context) {
        main.postAtTime({
            val r = ride ?: return@postAtTime
            if (System.currentTimeMillis() - startedAt > MAX_MS) return@postAtTime stop(app)
            act(app, r.time(System.currentTimeMillis()))
            tick(app)
        }, TAG, android.os.SystemClock.uptimeMillis() + 10_000)
    }

    private fun at(app: Context, l: Location) {
        val r = ride ?: return
        val home = GateSettings.home(app) ?: return
        val d = FloatArray(1).also { Location.distanceBetween(l.latitude, l.longitude, home.first, home.second, it) }[0].toDouble()
        act(app, r.at(d, if (l.hasAccuracy()) l.accuracy.toDouble() else 0.0, System.currentTimeMillis()))
        val next = GateRide.pace(d, GateSettings.distanceM(app))
        // Parked in reach of home with the button gone: no need to keep looking this often.
        follow(app, if (next.everyMs < 10_000 && d < GateSettings.distanceM(app) && !r.shown) next.copy(everyMs = 10_000) else next)
    }

    private fun act(app: Context, step: GateStep) = when (step) {
        GateStep.SHOW -> { Log.i(TAG, "Gate button on the watch"); GateButton.show(app) }
        GateStep.OVER -> GateButton.over(app)
        GateStep.NONE -> Unit
    }

    @SuppressLint("MissingPermission")
    private fun follow(app: Context, next: FixPace) {
        if (next == pace) return
        pace = next
        val client = LocationServices.getFusedLocationProviderClient(app)
        callback?.let { client.removeLocationUpdates(it) }
        val c = object : LocationCallback() {
            override fun onLocationResult(result: LocationResult) { result.lastLocation?.let { at(app, it) } }
        }
        callback = c
        val request = LocationRequest.Builder(if (next.precise) Priority.PRIORITY_HIGH_ACCURACY else Priority.PRIORITY_BALANCED_POWER_ACCURACY, next.everyMs)
            .setMinUpdateIntervalMillis(next.everyMs / 2)
            .setMaxUpdateDelayMillis(0)
            .build()
        client.requestLocationUpdates(request, c, Looper.getMainLooper()).addOnFailureListener { Log.w(TAG, "No location: ${it.message}") }
    }
}

/** Keeps the location of [GateWatch] coming during a ride, with the quiet notification Android asks for. */
class GateRideService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        } catch (e: Exception) {
            Log.w(TAG, "Not allowed to stay: the location may come late", e)
            stopSelf()
            return START_NOT_STICKY
        }
        // Android restarted it in the middle of a ride.
        if (intent != null) {
            up = true
            if (!GateWatch.following) stopSelf() // out of the car before it was up
        } else {
            up = true
            if (CarVia.entries.any { SignalSettings.carState(this, it) == true } && GateWatch.ready(this)) GateWatch.start(applicationContext) else stopSelf()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        up = false
        super.onDestroy()
    }

    private fun notification(): Notification {
        getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.channel_gate), NotificationManager.IMPORTANCE_MIN).apply {
                description = getString(R.string.channel_gate_description)
                setShowBadge(false)
            }
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dana)
            .setContentTitle(getString(R.string.gate_ride_title))
            .setContentText(getString(R.string.gate_ride_text))
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setLocalOnly(true)
            .setSilent(true)
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val TAG = "GateRideService"
        private const val CHANNEL = "gate_ride"
        private const val NOTIFICATION_ID = 7610
        /** Stopping one that hasn't come to the foreground yet would crash the app: it stops itself then. */
        private var up = false

        fun start(context: Context) {
            // Allowed from the background: the car's Bluetooth or a driving transition just woke the app.
            runCatching { ContextCompat.startForegroundService(context, Intent(context, GateRideService::class.java)) }
                .onFailure { Log.w(TAG, "Couldn't start: the location may come late", it) }
        }

        fun stop(context: Context) {
            if (up) context.stopService(Intent(context, GateRideService::class.java))
        }
    }
}
