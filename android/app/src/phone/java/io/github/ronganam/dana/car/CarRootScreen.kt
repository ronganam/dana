package io.github.ronganam.dana.car

import android.os.SystemClock
import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.constraints.ConstraintManager
import androidx.car.app.model.Action
import androidx.car.app.model.CarColor
import androidx.car.app.model.GridItem
import androidx.car.app.model.GridSection
import androidx.car.app.model.Row
import androidx.car.app.model.Section
import androidx.car.app.model.SectionedItemTemplate
import androidx.car.app.model.Tab
import androidx.car.app.model.TabContents
import androidx.car.app.model.TabTemplate
import androidx.car.app.model.Template
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.ui.screens.now.HomeGlyph
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.LocalTime
import java.time.ZoneId

/**
 * Dana in the car (docs/car.md): three tabs, each one glance, with the microphone on all of them.
 * Drive is what this drive can use, People who waits for an answer, Home the way in and the house.
 * Tapping a row either does the thing or starts talking about it ([CarTalkScreen]).
 */
class CarRootScreen(carContext: CarContext, private val talk: CarTalk) : Screen(carContext) {
    private enum class TabId(val title: Int, val icon: Int) {
        DRIVE(R.string.car_tab_drive, R.drawable.ic_car_navigate),
        PEOPLE(R.string.car_tab_people, R.drawable.ic_car_people),
        HOME(R.string.car_tab_home, R.drawable.ic_live_house),
    }

    private var tab = TabId.DRIVE
    /** Home buttons just tapped: what each is doing, until Home Assistant answers and it had time to move. */
    private val moving = mutableMapOf<String, String>()
    private val tappedAt = mutableMapOf<String, Long>()

    init {
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch { CarData.snapshot.collect { invalidate() } }
                launch { LiveRefresh.pings.collect { CarData.refresh(carContext) } }
                launch { while (true) { CarData.refresh(carContext); delay(REFRESH_MS) } }
            }
        }
    }

    override fun onGetTemplate(): Template {
        val s = CarData.snapshot.value
        val section: Section<*> = when {
            !ServerConfig.load(carContext).isConfigured -> CarUi.rows(emptyList(), carContext.getString(R.string.car_not_paired))
            tab == TabId.DRIVE -> CarUi.rows(drive(s))
            !s.loaded -> CarUi.rows(emptyList(), carContext.getString(if (s.offline) R.string.car_offline else R.string.car_loading))
            tab == TabId.PEOPLE -> CarUi.rows(people(s), carContext.getString(R.string.car_people_empty))
            else -> home(s)
        }
        val content = SectionedItemTemplate.Builder().addSection(section).addAction(CarUi.mic(carContext) { talk { listenFresh() } }).build()
        return TabTemplate.Builder(object : TabTemplate.TabCallback {
            override fun onTabSelected(tabContentId: String) {
                tab = TabId.entries.firstOrNull { it.name == tabContentId } ?: TabId.DRIVE
                invalidate()
            }
        }).setHeaderAction(Action.APP_ICON).apply {
            TabId.entries.forEach { addTab(Tab.Builder().setTitle(carContext.getString(it.title)).setIcon(CarUi.icon(carContext, it.icon)).setContentId(it.name).build()) }
        }.setActiveTabContentId(tab.name).setTabContents(TabContents.Builder(content).build()).build()
    }

    // --- Drive ----------------------------------------------------------------------------

    private fun drive(s: CarSnapshot): List<Row> {
        val max = CarUi.limit(carContext, ConstraintManager.CONTENT_LIMIT_TYPE_LIST, MAX_ROWS)
        return CarDrive.rows(s.now, s.loops, s.zones, LocalTime.now(), System.currentTimeMillis(), max).map { r ->
            val detail = when {
                r.kind != DriveKind.CATCH_UP -> r.detail
                s.offline && s.loaded -> carContext.getString(R.string.car_from_earlier)
                s.offline -> carContext.getString(R.string.car_offline)
                else -> r.detail
            }
            CarUi.row(carContext, r.title, detail, icon(r.kind), r.tap?.let { { open(it) } })
        }
    }

    private fun icon(kind: DriveKind): Int = when (kind) {
        DriveKind.CATCH_UP -> R.drawable.ic_car_message
        DriveKind.APPROVAL -> R.drawable.ic_car_check
        DriveKind.REMINDER -> R.drawable.ic_live_bell
        DriveKind.EVENT -> R.drawable.ic_car_calendar
        DriveKind.PLACE -> R.drawable.ic_live_map_pin
        DriveKind.SHOPPING -> R.drawable.ic_live_shopping_cart
    }

    private fun open(tap: DriveTap) = when (tap) {
        DriveTap.CatchUp -> talk { catchUp(said(R.string.car_catch_me_up)) }
        is DriveTap.Approve -> talk { pending(tap.sessionId) }
        is DriveTap.Held -> talk { held(tap.call) }
        is DriveTap.Say -> talk { readOut(tap.text) }
        is DriveTap.Reminder -> screenManager.push(CarReminderScreen(carContext, tap))
        is DriveTap.Navigate -> CarOpen.start(carContext, CarContext.ACTION_NAVIGATE, tap.uri)
    }

    // --- People ---------------------------------------------------------------------------

    private fun people(s: CarSnapshot): List<Row> {
        val max = CarUi.limit(carContext, ConstraintManager.CONTENT_LIMIT_TYPE_LIST, MAX_ROWS)
        return CarPeople.rows(s.loops, System.currentTimeMillis(), ZoneId.systemDefault(), CarLanguage.seen(carContext), max).map { p ->
            CarUi.row(carContext, p.name, p.detail, if (p.loop.source == "missed_call") R.drawable.ic_car_phone else R.drawable.ic_car_message) { talk { person(p.loop) } }
        }
    }

    private fun talk(start: CarTalk.() -> Unit) {
        talk.start()
        if (screenManager.top !is CarTalkScreen) screenManager.push(CarTalkScreen(carContext, talk))
    }

    // --- Home -----------------------------------------------------------------------------

    private fun home(s: CarSnapshot): Section<*> {
        val tiles = CarHome.tiles(s.home, CarUi.limit(carContext, ConstraintManager.CONTENT_LIMIT_TYPE_GRID, MAX_HOME))
        return GridSection.Builder().setItemSize(GridSection.ITEM_SIZE_LARGE).setItems(tiles.map(::tile)).apply {
            if (tiles.isEmpty()) setNoItemsMessage(carContext.getString(R.string.car_home_empty))
        }.build()
    }

    private fun tile(t: CarTile): GridItem = GridItem.Builder()
        .setTitle(t.name)
        .setText(moving[t.entityId] ?: t.state)
        .setImage(CarUi.icon(carContext, glyph(t.glyph), if (t.on) CarColor.PRIMARY else null), GridItem.IMAGE_TYPE_ICON)
        .apply { if (t.canTap) setOnClickListener { toggle(t) } }
        .build()

    private fun glyph(g: HomeGlyph): Int = when (g) {
        HomeGlyph.LIGHT -> R.drawable.ic_car_light
        HomeGlyph.COVER, HomeGlyph.LOCK -> R.drawable.ic_car_gate
        HomeGlyph.CLIMATE, HomeGlyph.FAN, HomeGlyph.SENSOR -> R.drawable.ic_car_climate
        HomeGlyph.MEDIA -> R.drawable.ic_car_tv
        else -> R.drawable.ic_car_power
    }

    /** Do what the button [t] said when it was drawn, not the opposite of what the thing is by now. */
    private fun toggle(t: CarTile) {
        val entityId = t.entityId
        if (CarData.snapshot.value.offline) {
            // What it shows is from earlier: don't switch on a guess, but look again now.
            CarUi.toast(carContext, carContext.getString(R.string.car_offline))
            lifecycleScope.launch { CarData.refresh(carContext) }
            return
        }
        val now = SystemClock.elapsedRealtime()
        // A second tap while a gate is still moving would close it again on the car.
        if (entityId in moving || now - (tappedAt[entityId] ?: -CarHome.SETTLE_MS) < CarHome.SETTLE_MS) return
        tappedAt[entityId] = now
        moving[entityId] = CarHome.doing(entityId, !t.on)
        invalidate()
        lifecycleScope.launch {
            try {
                ServerConfig.load(carContext).api().home.toggle(entityId, on = !t.on)?.let(CarData::put)
            } catch (e: Exception) {
                Log.w(TAG, "Switching $entityId failed", e)
                // A command that may have been taken is not one to press again at once.
                CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_switch, t.name))
            } finally {
                moving.remove(entityId)
                invalidate()
            }
            delay(CarHome.SETTLE_MS)
            CarData.refresh(carContext)
        }
    }

    private companion object {
        const val TAG = "CarRootScreen"
        const val REFRESH_MS = 60_000L
    }
}
