package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.HaEntity
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.put

/*
 * Pinned home controls and the few Home Assistant calls their tiles make
 * (server docs/access.md, "Pinned home controls"; the wire form is
 * server/tests/fixtures/ha_pinned_web.json). `/api/now` carries the same
 * payload as `home` (decoded with [HomeWire] in NowApi).
 */

@Serializable
internal data class HomeTileWire(
    val entityId: OptString = null,
    val name: OptString = null,
    val domain: OptString = null,
    val state: OptString = null,
    val isOn: Boolean? = null,
    val canToggle: Boolean = false,
    val icon: OptString = null,
    val unit: OptString = null,
    val currentTemperature: Double? = null
) {
    fun toModel(): HomeTile? = entityId?.let { id ->
        HomeTile(
            entityId = id, name = name ?: id, domain = domain ?: id.substringBefore('.'), state = state ?: "unavailable",
            isOn = isOn, canToggle = canToggle, icon = icon, unit = unit, currentTemperature = currentTemperature
        )
    }
}

@Serializable
internal data class HomeWire(val pinned: LenientList<HomeTileWire> = emptyList(), val custom: Boolean = false, val reachable: Boolean = true) {
    fun toModel() = HomeControls(pinned.mapNotNull { it.toModel() }, custom, reachable)
}

@Serializable
private data class ToggleWire(val ok: Boolean = false, val tile: HomeTileWire? = null)

@Serializable
private data class EntityWire(
    val entityId: OptString = null,
    val domain: OptString = null,
    val state: OptString = null,
    val name: OptString = null,
    val attributes: JsonObject = JsonObject(emptyMap())
) {
    fun toModel(): HaEntity? = entityId?.let { id ->
        fun num(key: String) = (attributes[key] as? JsonPrimitive)?.doubleOrNull
        HaEntity(
            entityId = id, name = name ?: id, domain = domain ?: id.substringBefore('.'), state = state ?: "unavailable",
            brightness = num("brightness")?.toInt(), unit = attributes.text("unit_of_measurement"),
            temperature = num("temperature"), currentTemperature = num("current_temperature"),
            position = num("current_position")?.toInt(), mediaTitle = attributes.text("media_title"),
            deviceClass = attributes.text("device_class")
        )
    }
}

/** Home Assistant's answer was a refusal or nothing: [message] is a plain sentence. */
class HomeException(message: String) : Exception(message)

/** The owner's pinned Home Assistant tiles (`homeassistant` addon). */
class HomeApi(private val http: ApiClient) {

    /** `GET /api/ha/pinned`. */
    suspend fun pinned(): HomeControls = parse(http.text(http.request("/api/ha/pinned"), "Couldn't load your home controls", "{}"))

    /** `GET /api/ha/car` as sent: the controls of the car's Home tab, the way in first; read with [parse]. */
    suspend fun carText(): String = http.text(http.request("/api/ha/car"), "Couldn't load your home controls", "{}")

    /** Pin exactly [entityIds] in that order (null: back to the defaults); the new payload. */
    suspend fun setPinned(entityIds: List<String>?): HomeControls {
        val body = buildJsonObject {
            if (entityIds == null) put("entity_ids", JsonNull)
            else put("entity_ids", buildJsonArray { entityIds.forEach { add(JsonPrimitive(it)) } })
        }
        val r = http.call("PUT", "/api/ha/pinned", body)
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "Couldn't save your home controls" })
        return parse(r.body)
    }

    /**
     * Switch [entityId] on / off ([on]: to exactly that, whatever it is by now); its tile afterwards. Home Assistant down or
     * refusing (502) throws [HomeException] with the server's plain sentence.
     */
    suspend fun toggle(entityId: String, on: Boolean? = null): HomeTile? {
        val r = http.call("POST", "/api/ha/pinned/toggle", buildJsonObject { put("entity_id", entityId); on?.let { put("on", it) } })
        if (!r.ok) throw HomeException(failure(r))
        return parseToggle(r.body)
    }

    /** Every entity of [domains] (for picking what to pin), sorted by domain and name. */
    suspend fun states(domains: List<String>): List<HaEntity> =
        parseStates(http.text(http.request("/api/ha/states?domains=${enc(domains.joinToString(","))}"), "Couldn't read Home Assistant", "[]"))

    /** One entity's details (a light's brightness, a climate's target…); null when Home Assistant doesn't know it. */
    suspend fun state(entityId: String): HaEntity? =
        parseStates(http.text(http.request("/api/ha/states?ids=${enc(entityId)}"), "Couldn't read Home Assistant", "[]")).firstOrNull()

    /** A service call (`light.turn_on` with `brightness_pct`…); a refusal throws [HomeException]. */
    suspend fun service(domain: String, service: String, entityId: String, data: JsonObject = JsonObject(emptyMap())) {
        val body = buildJsonObject {
            put("domain", domain); put("service", service); put("entity_id", entityId)
            if (data.isNotEmpty()) put("service_data", data)
        }
        val r = http.call("POST", "/api/ha/service", body)
        if (!r.ok) throw HomeException(if (r.code >= 500) HA_DOWN else "Home Assistant refused that.")
    }

    companion object {
        const val HA_DOWN = "Home Assistant didn't answer."

        /** A pinned payload (`GET` / `PUT /api/ha/pinned`, or `home` on `/api/now`). */
        fun parse(text: String): HomeControls = ApiJson.decodeFromString(HomeWire.serializer(), text.ifBlank { "{}" }).toModel()

        /** A toggle's answer: the tile afterwards. */
        fun parseToggle(text: String): HomeTile? = ApiJson.decodeFromString(ToggleWire.serializer(), text.ifBlank { "{}" }).tile?.toModel()

        /** `GET /api/ha/states`: a list of compact states. */
        fun parseStates(text: String): List<HaEntity> =
            decodeListLenient(ApiJson.parseToJsonElement(text.ifBlank { "[]" }), EntityWire.serializer()).mapNotNull { it.toModel() }

        /** The plain sentence for a refused toggle: the server's `detail` on 502, never an internal error. */
        internal fun failure(r: HttpResult): String {
            val detail = r.json().text("detail")?.trim()
            return when {
                r.code == 502 && !detail.isNullOrEmpty() && detail.length < 120 && !detail.contains("Exception") -> detail
                r.code >= 500 -> HA_DOWN
                r.code == 403 -> "Home Assistant isn't connected."
                else -> "That can't be switched from here."
            }
        }
    }
}
