package io.github.ronganam.dana.car

import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.ApplicationInfo
import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import androidx.car.app.CarAppService
import androidx.car.app.CarContext
import androidx.car.app.CarToast
import androidx.car.app.Screen
import androidx.car.app.Session
import androidx.car.app.constraints.ConstraintManager
import androidx.car.app.model.Action
import androidx.car.app.model.ActionStrip
import androidx.car.app.model.CarIcon
import androidx.car.app.model.GridTemplate
import androidx.car.app.model.Header
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Template
import androidx.car.app.validation.HostValidator
import androidx.car.app.versioning.CarAppApiLevels
import androidx.core.graphics.drawable.IconCompat
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel

/**
 * Dana's Android Auto entry point (`androidx.car.app.category.IOT`, phone flavor only).
 * Debug builds allow any host (for the Desktop Head Unit); release builds trust the Car App
 * Library's official Android Auto host allowlist.
 */
class DanaCarService : CarAppService() {
    @SuppressLint("PrivateResource")
    override fun createHostValidator(): HostValidator =
        if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0) {
            HostValidator.ALLOW_ALL_HOSTS_VALIDATOR
        } else {
            HostValidator.Builder(applicationContext)
                .addAllowedHosts(androidx.car.app.R.array.hosts_allowlist_sample)
                // Android Auto 18+ V3 signing certificate (rotated after hosts_allowlist_sample in 1.7.0).
                .addAllowedHost(
                    "com.google.android.projection.gearhead",
                    "1ca8dcc0bed3cbd872d2cb791200c0292ca9975768a82d676b8b424fb65b5295"
                )
                .build()
        }

    override fun onCreateSession(): Session = DanaCarSession()
}

/** One Android Auto session: marks [CarPresence.sessionOpen], triggers the hourly [CarBrief], and opens [CarHomeScreen]. */
class DanaCarSession : Session() {
    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onCreate(owner: LifecycleOwner) { CarPresence.sessionOpen = true }
            override fun onDestroy(owner: LifecycleOwner) { CarPresence.sessionOpen = false }
        })
    }

    override fun onCreateScreen(intent: Intent): Screen {
        CarBrief.onCarConnected(carContext)
        return CarHomeScreen(carContext)
    }
}

/** Shared Car App Library UI helpers for Dana's car screens. */
internal object CarUi {
    fun icon(carContext: CarContext, @DrawableRes res: Int): CarIcon =
        CarIcon.Builder(IconCompat.createWithResource(carContext, res)).build()

    fun toast(carContext: CarContext, text: String) {
        if (text.isNotBlank()) CarToast.makeText(carContext, text, CarToast.LENGTH_SHORT).show()
    }

    fun listLimit(carContext: CarContext, type: Int = ConstraintManager.CONTENT_LIMIT_TYPE_LIST): Int {
        if (carContext.carAppApiLevel < CarAppApiLevels.LEVEL_2) return MAX_ROWS
        val host = runCatching { carContext.getCarService(ConstraintManager::class.java).getContentLimit(type) }.getOrDefault(MAX_ROWS)
        return minOf(host.coerceAtLeast(1), MAX_ROWS)
    }

    fun header(title: String, start: Action = Action.BACK, endActions: List<Action> = emptyList()): Header =
        Header.Builder().apply {
            setTitle(title)
            setStartHeaderAction(start)
            endActions.forEach { addEndHeaderAction(it) }
        }.build()

    @Suppress("DEPRECATION")
    fun applyHeader(
        carContext: CarContext,
        builder: GridTemplate.Builder,
        title: String,
        start: Action = Action.BACK,
        endActions: List<Action> = emptyList(),
    ): GridTemplate.Builder =
        if (carContext.carAppApiLevel >= CarAppApiLevels.LEVEL_7) {
            builder.setHeader(header(title, start, endActions))
        } else {
            builder.setTitle(title).setHeaderAction(start).apply {
                if (endActions.isNotEmpty()) {
                    setActionStrip(ActionStrip.Builder().apply { endActions.forEach { addAction(it) } }.build())
                }
            }
        }

    @Suppress("DEPRECATION")
    fun applyHeader(
        carContext: CarContext,
        builder: ListTemplate.Builder,
        title: String,
        start: Action = Action.BACK,
        endActions: List<Action> = emptyList(),
    ): ListTemplate.Builder =
        if (carContext.carAppApiLevel >= CarAppApiLevels.LEVEL_7) {
            builder.setHeader(header(title, start, endActions))
        } else {
            builder.setTitle(title).setHeaderAction(start).apply {
                if (endActions.isNotEmpty()) {
                    setActionStrip(ActionStrip.Builder().apply { endActions.forEach { addAction(it) } }.build())
                }
            }
        }

    @Suppress("DEPRECATION")
    fun applyHeader(
        carContext: CarContext,
        builder: MessageTemplate.Builder,
        title: String,
        start: Action = Action.BACK,
        endActions: List<Action> = emptyList(),
    ): MessageTemplate.Builder =
        if (carContext.carAppApiLevel >= CarAppApiLevels.LEVEL_7) {
            builder.setHeader(header(title, start, endActions))
        } else {
            builder.setTitle(title).setHeaderAction(start).apply {
                if (endActions.isNotEmpty()) {
                    setActionStrip(ActionStrip.Builder().apply { endActions.forEach { addAction(it) } }.build())
                }
            }
        }

    fun message(carContext: CarContext, @StringRes title: Int, body: String, actions: List<Action> = emptyList()): Template =
        applyHeader(carContext, MessageTemplate.Builder(body.ifBlank { "…" }), carContext.getString(title))
            .apply { actions.take(2).forEach { addAction(it) } }
            .build()

    fun notPaired(carContext: CarContext, @StringRes title: Int): Template =
        message(carContext, title, carContext.getString(R.string.car_not_paired))
}

/** Coroutine scope cancelled automatically when this [Screen] is destroyed. */
internal fun Screen.screenScope(): CoroutineScope {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lifecycle.addObserver(object : DefaultLifecycleObserver {
        override fun onDestroy(owner: LifecycleOwner) { scope.cancel() }
    })
    return scope
}
