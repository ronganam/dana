package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.HaEntity
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.network.HomeApi
import io.github.ronganam.dana.data.network.HomeException
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.now.HomeModel
import io.github.ronganam.dana.ui.screens.now.PIN_DOMAINS
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/**
 * Now's Home section: the owner's pinned Home Assistant tiles (`home` on
 * `/api/now`, server docs/access.md "Pinned home controls").
 *
 * - A tap toggles at once ([overrides]), then `POST /api/ha/pinned/toggle`;
 *   the answer's tile replaces the guess, a failure puts the tile back and
 *   says why. A tap that worked leaves a receipt with Undo (a tap back).
 * - The long-press sheet reads one entity ([detail]) and may set a light's
 *   brightness.
 * - The edit sheet loads what Home Assistant has ([entities]) and saves the
 *   pinned list in order (`PUT /api/ha/pinned`); [saved] stands in for the
 *   payload's list until Now refreshes.
 */
class HomeController(private val ctx: ControllerContext, private val onChanged: () -> Unit) {

    private val _overrides = MutableStateFlow<Map<String, HomeTile>>(emptyMap())
    /** Tiles a tap changed, by entity id, laid over the payload's. */
    val overrides: StateFlow<Map<String, HomeTile>> = _overrides.asStateFlow()

    private val _saved = MutableStateFlow<HomeControls?>(null)
    /** The pinned list just saved from the edit sheet (until Now's next answer). */
    val saved: StateFlow<HomeControls?> = _saved.asStateFlow()

    private val inFlight = mutableSetOf<String>()

    /** Now answered again: its tiles are the truth, except the ones still on their way. */
    fun payloadArrived() {
        _saved.value = null
        _overrides.value = _overrides.value.filterKeys { it in inFlight }
    }

    /** What the section shows: [base] (Now's `home`), or what was just saved, with the taps laid over it. */
    fun shown(base: HomeControls?): HomeControls? = HomeModel.merged(_saved.value ?: base, _overrides.value)

    /** A tile tapped: switch it now, then ask Home Assistant. */
    fun toggle(tile: HomeTile, withReceipt: Boolean = true) {
        if (!tile.canToggle) return
        val guess = HomeModel.toggled(tile)
        inFlight += tile.entityId
        _overrides.value = _overrides.value + (tile.entityId to guess)
        ctx.scope.launch {
            try {
                val after = ctx.api.home.toggle(tile.entityId) ?: guess
                _overrides.value = _overrides.value + (tile.entityId to after)
                if (withReceipt) ctx.messages.postUndoable(HomeModel.receipt(after), onUndo = { toggle(after, withReceipt = false) })
                onChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _overrides.value = _overrides.value + (tile.entityId to tile)
                ctx.messages.post(HomeModel.failure(tile, reason(e)))
            } finally {
                inFlight -= tile.entityId
            }
        }
    }

    // --- The long-press sheet -------------------------------------------------------------------

    private val _detail = MutableStateFlow<HaEntity?>(null)
    /** The entity the long-press sheet shows (null while loading or closed). */
    val detail: StateFlow<HaEntity?> = _detail.asStateFlow()

    fun loadDetail(entityId: String) {
        _detail.value = null
        ctx.scope.launch { _detail.value = ctx.load("Home") { ctx.api.home.state(entityId) } }
    }

    /** A light's brightness (1–100 %) from the sheet's slider. */
    fun setBrightness(tile: HomeTile, percent: Int) {
        _overrides.value = _overrides.value + (tile.entityId to tile.copy(isOn = true, state = "on"))
        ctx.scope.launch {
            try {
                ctx.api.home.service("light", "turn_on", tile.entityId, buildJsonObject { put("brightness_pct", JsonPrimitive(percent.coerceIn(1, 100))) })
                ctx.messages.post("${isolate(tile.name)} at $percent%")
                onChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _overrides.value = _overrides.value + (tile.entityId to tile)
                ctx.messages.post("Couldn't set ${isolate(tile.name)}: ${reason(e)}")
            }
        }
    }

    // --- The edit sheet ----------------------------------------------------------------------------

    private val _entities = MutableStateFlow<List<HaEntity>?>(null)
    /** What Home Assistant has in the pinnable domains (null while loading). */
    val entities: StateFlow<List<HaEntity>?> = _entities.asStateFlow()

    private val _entitiesFailed = MutableStateFlow(false)
    val entitiesFailed: StateFlow<Boolean> = _entitiesFailed.asStateFlow()

    fun loadEntities() {
        _entitiesFailed.value = false
        ctx.scope.launch {
            val list = ctx.load("Home") { ctx.api.home.states(PIN_DOMAINS) }
            _entities.value = list ?: _entities.value
            _entitiesFailed.value = list == null
        }
    }

    /** Save the pinned list in this order (null: back to Dana's picks). */
    fun savePinned(ids: List<String>?) {
        ctx.scope.launch {
            try {
                _saved.value = ctx.api.home.setPinned(ids)
                ctx.messages.post(if (ids == null) "Home shows Dana's picks again" else "Home controls saved")
                onChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't save your home controls: ${reason(e)}")
            }
        }
    }

    private fun reason(e: Exception): String = when (e) {
        is HomeException -> e.message ?: HomeApi.HA_DOWN
        is java.io.IOException -> "Dana isn't reachable."
        else -> ctx.texts.reason(e)
    }
}
