package io.github.ronganam.dana.data.models

/*
 * Pinned home controls (server docs/access.md, "Pinned home controls"): the
 * Home Assistant entities the owner keeps at hand as tiles on Now. Parsed in
 * data/network/HomeApi.kt.
 */

/**
 * One tile. [isOn] true / false (on, open, playing…), null for a reading (a
 * sensor) or something unavailable; [canToggle] for the domains a tap
 * switches (light, switch, fan, input_boolean, media_player, cover,
 * automation) while available.
 */
data class HomeTile(
    val entityId: String,
    val name: String,
    val domain: String,
    val state: String,
    val isOn: Boolean?,
    val canToggle: Boolean,
    /** Home Assistant's `mdi:` icon name, when it has one. */
    val icon: String? = null,
    /** A sensor's unit ("°C"). */
    val unit: String? = null,
    /** A climate's reading. */
    val currentTemperature: Double? = null
) {
    val unavailable: Boolean get() = state == "unavailable" || state == "unknown"
}

/** `home` on `/api/now` and `GET /api/ha/pinned`: [custom] = the owner chose them; [reachable] false = the last states read. */
data class HomeControls(val pinned: List<HomeTile>, val custom: Boolean, val reachable: Boolean)

/** One entity Home Assistant knows (`GET /api/ha/states?domains=…`), for picking what to pin. */
data class HaEntity(
    val entityId: String,
    val name: String,
    val domain: String,
    val state: String,
    /** A light's brightness 0–255, when Home Assistant says. */
    val brightness: Int? = null,
    val unit: String? = null,
    /** A climate's target. */
    val temperature: Double? = null,
    val currentTemperature: Double? = null,
    /** A cover's position 0–100. */
    val position: Int? = null,
    val mediaTitle: String? = null,
    /** What kind of cover or sensor it is ("gate", "garage"), when Home Assistant says. */
    val deviceClass: String? = null
)
