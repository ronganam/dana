package io.github.ronganam.dana.car

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.net.Uri
import androidx.annotation.DrawableRes
import androidx.car.app.CarAppService
import androidx.car.app.CarContext
import androidx.car.app.CarToast
import androidx.car.app.Screen
import androidx.car.app.ScreenManager
import androidx.car.app.Session
import androidx.car.app.constraints.ConstraintManager
import androidx.car.app.model.Action
import androidx.car.app.model.CarColor
import androidx.car.app.model.CarIcon
import androidx.car.app.model.Header
import androidx.car.app.model.Row
import androidx.car.app.model.RowSection
import androidx.car.app.model.Section
import androidx.car.app.model.SectionedItemTemplate
import androidx.car.app.notification.CarPendingIntent
import androidx.car.app.validation.HostValidator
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
                // Android Auto 18+ V3 signing certificate (rotated after hosts_allowlist_sample was made).
                .addAllowedHost(
                    "com.google.android.projection.gearhead",
                    "1ca8dcc0bed3cbd872d2cb791200c0292ca9975768a82d676b8b424fb65b5295"
                )
                .build()
        }

    override fun onCreateSession(): Session = DanaCarSession()
}

/**
 * One Android Auto session: the three tabs ([CarRootScreen]), one talk ([CarTalk]) shared by every way
 * into it, and the links a notification opens ([CarLinks]).
 */
class DanaCarSession : Session() {
    private val talk by lazy { CarTalk(carContext) }

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onCreate(owner: LifecycleOwner) { CarPresence.sessionOpen = true }
            override fun onDestroy(owner: LifecycleOwner) {
                CarPresence.sessionOpen = false
                CarPresence.talking = false
                talk.close()
            }
        })
    }

    override fun onCreateScreen(intent: Intent): Screen {
        val root = CarRootScreen(carContext, talk)
        val session = CarLinks.talkSession(intent.data) ?: return root
        // Back from the talk leads to the tabs, as if it had been opened there.
        carContext.getCarService(ScreenManager::class.java).push(root)
        talk.conversation(session)
        return CarTalkScreen(carContext, talk)
    }

    override fun onNewIntent(intent: Intent) {
        val screens = carContext.getCarService(ScreenManager::class.java)
        val session = CarLinks.talkSession(intent.data)
        if (session == null) {
            if (CarLinks.isDrive(intent.data)) screens.popToRoot()
            return
        }
        talk.conversation(session)
        if (screens.top !is CarTalkScreen) { screens.popToRoot(); screens.push(CarTalkScreen(carContext, talk)) }
    }
}

/** What Dana's notifications open on the car's screen: a conversation, or the Drive tab. */
object CarLinks {
    private const val SCHEME = "dana-car"

    fun talkIntent(context: Context, sessionId: String): PendingIntent =
        open(context, Uri.Builder().scheme(SCHEME).authority("talk").appendQueryParameter("s", sessionId).build())

    fun driveIntent(context: Context): PendingIntent = open(context, Uri.Builder().scheme(SCHEME).authority("drive").build())

    fun talkSession(uri: Uri?): String? =
        uri?.takeIf { it.scheme == SCHEME && it.host == "talk" }?.getQueryParameter("s")?.takeIf { it.isNotBlank() }

    fun isDrive(uri: Uri?): Boolean = uri?.scheme == SCHEME && uri.host == "drive"

    private fun open(context: Context, uri: Uri): PendingIntent = CarPendingIntent.getCarApp(
        context.applicationContext, uri.toString().hashCode(),
        Intent(Intent.ACTION_VIEW, uri).setComponent(ComponentName(context, DanaCarService::class.java)),
        PendingIntent.FLAG_UPDATE_CURRENT,
    )
}

/** Shared pieces of the car screens. Every list is one section with fixed titles, so its rows change without spending one of a task's five steps (docs/car.md, "Steps"). */
internal object CarUi {
    /** Dana's violet under a white icon, day and night (the theme's lighter one is for icons on the dark page). */
    private val VIOLET = CarColor.createCustom(0xFF5F45C2.toInt(), 0xFF5F45C2.toInt())

    fun icon(carContext: CarContext, @DrawableRes res: Int, color: CarColor? = null): CarIcon =
        CarIcon.Builder(IconCompat.createWithResource(carContext, res)).apply { color?.let { setTint(it) } }.build()

    fun toast(carContext: CarContext, text: String) {
        if (text.isNotBlank()) CarToast.makeText(carContext, text, CarToast.LENGTH_LONG).show()
    }

    fun limit(carContext: CarContext, type: Int, most: Int): Int {
        val host = runCatching { carContext.getCarService(ConstraintManager::class.java).getContentLimit(type) }.getOrDefault(most)
        return minOf(host.coerceAtLeast(1), most)
    }

    /** A row; without [onClick] it only says something. */
    fun row(carContext: CarContext, title: String, detail: String = "", @DrawableRes icon: Int? = null, onClick: (() -> Unit)? = null): Row =
        Row.Builder().setTitle(title.ifBlank { "…" }).apply {
            if (detail.isNotBlank()) addText(detail)
            icon?.let { setImage(icon(carContext, it), Row.IMAGE_TYPE_ICON) }
            onClick?.let { setOnClickListener(it) }
        }.build()

    fun rows(rows: List<Row>, empty: String = ""): RowSection = RowSection.Builder().setItems(rows).apply { if (rows.isEmpty()) setNoItemsMessage(empty) }.build()

    /** The round microphone button of every screen where talking is a way on. */
    fun mic(carContext: CarContext, onClick: () -> Unit): Action = Action.Builder()
        .setIcon(icon(carContext, R.drawable.ic_car_mic))
        .setBackgroundColor(VIOLET)
        .setOnClickListener(onClick)
        .build()

    fun page(title: String, section: Section<*>, fab: Action? = null): SectionedItemTemplate = SectionedItemTemplate.Builder()
        .setHeader(Header.Builder().setTitle(title).setStartHeaderAction(Action.BACK).build())
        .addSection(section)
        .apply { fab?.let { addAction(it) } }
        .build()
}

/** Coroutine scope cancelled automatically when this [Screen] is destroyed. */
internal fun Screen.screenScope(): CoroutineScope {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lifecycle.addObserver(object : DefaultLifecycleObserver {
        override fun onDestroy(owner: LifecycleOwner) { scope.cancel() }
    })
    return scope
}
