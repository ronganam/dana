package io.github.ronganam.dana.ui.screens.now

import io.github.ronganam.dana.data.models.HaEntity
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.ui.components.isolate
import java.util.Locale

/*
 * Pure rules of Now's Home section (pinned Home Assistant tiles), tested in
 * HomeModelTest: a tile's state in words, what a tap turns it into
 * (optimistically), the receipt it leaves, how many columns fit, and the
 * edit sheet's list.
 */

/** What a tile's glyph shows (the screen maps it to an icon). */
enum class HomeGlyph { LIGHT, SWITCH, FAN, MEDIA, COVER, CLIMATE, SENSOR, LOCK, AUTOMATION, SCENE, OTHER }

/** The domains the edit sheet offers (the toggling ones, then climate). */
val PIN_DOMAINS = listOf("light", "switch", "fan", "input_boolean", "media_player", "cover", "climate", "automation", "lock", "scene")

object HomeModel {

    fun glyph(domain: String): HomeGlyph = when (domain) {
        "light" -> HomeGlyph.LIGHT
        "switch", "input_boolean" -> HomeGlyph.SWITCH
        "fan" -> HomeGlyph.FAN
        "media_player" -> HomeGlyph.MEDIA
        "cover" -> HomeGlyph.COVER
        "climate", "water_heater" -> HomeGlyph.CLIMATE
        "sensor", "binary_sensor", "weather" -> HomeGlyph.SENSOR
        "lock" -> HomeGlyph.LOCK
        "automation", "script" -> HomeGlyph.AUTOMATION
        "scene" -> HomeGlyph.SCENE
        else -> HomeGlyph.OTHER
    }

    /** "On", "Off", "Open", "Playing", "21.5 °C", "Cooling · 25.5°", "Not available". */
    fun stateWords(t: HomeTile): String {
        if (t.unavailable) return "Not available"
        val s = t.state.trim()
        return when (t.domain) {
            "sensor" -> listOfNotNull(number(s) ?: s, t.unit).joinToString(" ").trim().ifEmpty { "–" }
            "climate" -> {
                val mode = if (s == "off") "Off" else words(s)
                t.currentTemperature?.let { "$mode · ${number(it.toString())}°" } ?: mode
            }
            "cover" -> when (s) {
                "open" -> "Open"
                "closed" -> "Closed"
                "opening" -> "Opening…"
                "closing" -> "Closing…"
                else -> words(s)
            }
            "media_player" -> when (s) {
                "playing" -> "Playing"
                "paused" -> "Paused"
                "idle", "standby" -> "Idle"
                "on" -> "On"
                "off" -> "Off"
                else -> words(s)
            }
            "lock" -> when (s) {
                "locked" -> "Locked"
                "unlocked" -> "Unlocked"
                else -> words(s)
            }
            else -> when (s) {
                "on" -> "On"
                "off" -> "Off"
                else -> words(s)
            }
        }
    }

    /** "heat_cool" → "Heat cool". */
    private fun words(s: String): String = s.replace('_', ' ').trim().replaceFirstChar { it.titlecase(Locale.ENGLISH) }.ifEmpty { "–" }

    /** "21.50" → "21.5", "21.0" → "21"; null when it isn't a number. */
    private fun number(s: String): String? {
        val d = s.toDoubleOrNull() ?: return null
        return if (d == Math.floor(d) && kotlin.math.abs(d) < 1e9) d.toLong().toString() else "%.1f".format(Locale.ENGLISH, d)
    }

    /** The tile as a tap leaves it before Home Assistant answers: on ↔ off (open ↔ closed, playing ↔ paused). */
    fun toggled(t: HomeTile): HomeTile {
        val on = t.isOn != true
        val state = when (t.domain) {
            "cover" -> if (on) "open" else "closed"
            "media_player" -> if (t.state == "playing") "paused" else if (t.state == "paused") "playing" else if (on) "on" else "off"
            "lock" -> if (on) "locked" else "unlocked"
            else -> if (on) "on" else "off"
        }
        return t.copy(isOn = on, state = state)
    }

    /** The receipt after a tap that worked: "Turned on Hall", "Opened Blinds", "Paused Living room TV". */
    fun receipt(after: HomeTile): String {
        val name = isolate(after.name)
        return when (after.domain) {
            "cover" -> (if (after.isOn == true) "Opened " else "Closed ") + name
            "media_player" -> when (after.state) {
                "playing" -> "Playing $name"
                "paused" -> "Paused $name"
                else -> (if (after.isOn == true) "Turned on " else "Turned off ") + name
            }
            "lock" -> (if (after.isOn == true) "Locked " else "Unlocked ") + name
            else -> (if (after.isOn == true) "Turned on " else "Turned off ") + name
        }
    }

    /** The line when a tap failed: "Couldn't switch Hall: Home Assistant didn't answer." */
    fun failure(t: HomeTile, reason: String): String = "Couldn't switch ${isolate(t.name)}: $reason"

    /** Tiles per row: as many as keep each at least 180dp wide (8dp between), 2 at least (a phone, the cover), 6 at most. */
    fun columns(widthDp: Float): Int = ((widthDp + 8f) / 188f).toInt().coerceIn(2, 6)

    /** The payload with the tiles a tap changed laid over it (by entity id). */
    fun merged(base: HomeControls?, overrides: Map<String, HomeTile>): HomeControls? =
        base?.copy(pinned = base.pinned.map { overrides[it.entityId] ?: it })

    /**
     * The edit sheet's "Add" list: what Home Assistant has in the pinnable
     * domains that isn't pinned yet, by domain order then name.
     */
    fun addable(all: List<HaEntity>, pinned: List<String>): List<HaEntity> {
        val have = pinned.toSet()
        return all.filter { it.entityId !in have && it.domain in PIN_DOMAINS && it.state != "unavailable" }
            .sortedWith(compareBy<HaEntity>({ PIN_DOMAINS.indexOf(it.domain) }, { it.name.lowercase() }))
    }

    /** [ids] with the one at [from] moved by [by] (−1 up, +1 down); unchanged at the ends. */
    fun moved(ids: List<String>, from: Int, by: Int): List<String> {
        val to = from + by
        if (from !in ids.indices || to !in ids.indices) return ids
        return ids.toMutableList().apply { add(to, removeAt(from)) }
    }

    /** A domain's name in the edit sheet ("Lights", "Media"). */
    fun domainName(domain: String): String = when (domain) {
        "light" -> "Light"
        "switch", "input_boolean" -> "Switch"
        "fan" -> "Fan"
        "media_player" -> "Media"
        "cover" -> "Cover"
        "climate" -> "Climate"
        "automation" -> "Automation"
        "lock" -> "Lock"
        "scene" -> "Scene"
        "sensor" -> "Sensor"
        else -> words(domain)
    }

    /** A light's brightness 0–255 as a percent (1–100), null when unknown. */
    fun brightnessPercent(e: HaEntity?): Int? = e?.brightness?.let { ((it * 100f) / 255f).toInt().coerceIn(1, 100) }
}
