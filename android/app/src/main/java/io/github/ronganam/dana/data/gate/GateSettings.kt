package io.github.ronganam.dana.data.gate

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.CancellationException

/** The gate the watch's button opens: a Home Assistant cover. */
data class GateChoice(val entityId: String, val name: String)

/** The gate button's settings (Settings → Signals → Car), in the app's prefs; home's place stays here for a start without a network. */
object GateSettings {
    const val DEFAULT_M = 200
    /** The distances offered. */
    val DISTANCES = listOf(100, 150, 200, 250, 300, 400, 500)

    private const val ON = "gate_button"
    private const val ENTITY = "gate_entity"
    private const val NAME = "gate_name"
    private const val DISTANCE = "gate_distance_m"
    private const val HOME = "gate_home"

    private fun prefs(context: Context) = ServerConfig.prefs(context)

    fun on(context: Context): Boolean = prefs(context).getBoolean(ON, false)
    fun setOn(context: Context, on: Boolean) = prefs(context).edit { putBoolean(ON, on) }

    fun gate(context: Context): GateChoice? = prefs(context).let { p ->
        p.getString(ENTITY, null)?.let { GateChoice(it, p.getString(NAME, null).orEmpty().ifBlank { it }) }
    }

    fun setGate(context: Context, gate: GateChoice) = prefs(context).edit { putString(ENTITY, gate.entityId); putString(NAME, gate.name) }

    fun distanceM(context: Context): Int = prefs(context).getInt(DISTANCE, DEFAULT_M)
    fun setDistanceM(context: Context, m: Int) = prefs(context).edit { putInt(DISTANCE, m) }

    /** The Home zone's latitude and longitude, as last read. */
    fun home(context: Context): Pair<Double, Double>? = prefs(context).getString(HOME, null)?.split(",")?.mapNotNull { it.toDoubleOrNull() }
        ?.takeIf { it.size == 2 }?.let { it[0] to it[1] }

    /** Read the Home zone again (blocks on the network: off the main thread). */
    suspend fun refreshHome(context: Context) {
        if (!on(context)) return
        try {
            val home = ServerConfig.load(context).api().tasks.zones().firstOrNull { it.isHome } ?: return
            val lat = home.latitude ?: return
            val lon = home.longitude ?: return
            prefs(context).edit { putString(HOME, "$lat,$lon") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.d("GateSettings", "Home not refreshed: ${e.message}")
        }
    }
}
