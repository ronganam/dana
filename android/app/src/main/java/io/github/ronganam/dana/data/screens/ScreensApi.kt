package io.github.ronganam.dana.data.screens

import io.github.ronganam.dana.data.models.AddonScreen
import io.github.ronganam.dana.data.models.AddonScreenEntry
import io.github.ronganam.dana.data.models.AddonScreenList
import io.github.ronganam.dana.data.models.ScreenActResult
import io.github.ronganam.dana.data.models.ScreenAction
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** What pressing a screen action came to. */
sealed interface ScreenActAnswer {
    /** Done: say [result]'s message (with Undo when it has an id), then show its next screen or draw this one again. */
    data class Done(val result: ScreenActResult) : ScreenActAnswer
    /** The tool asks first: ask [question], then send it again confirmed. */
    data class Confirm(val question: String) : ScreenActAnswer
    /** Refused, in the add-on's own words. */
    data class Refused(val message: String) : ScreenActAnswer
}

/**
 * Add-on screens (server `core/screens_api.py`): the user's list, one screen,
 * an action. Throws [ApiException] (403 `not_connected`, 404 gone, 502 a
 * screen the add-on cannot draw) or [java.io.IOException] when unreachable.
 */
class ScreensApi(private val http: ApiClient) {

    /** `GET /api/screens`: the screens in the user's navigation, in order. */
    suspend fun list(): List<AddonScreenEntry> =
        http.jsonOrThrow(http.request("/api/screens"), "Couldn't load add-on screens", AddonScreenList.serializer())
            .screens.filter { it.addon.isNotBlank() && it.id.isNotBlank() && it.title.isNotBlank() }

    /** `GET /api/screens/{addon}/{id}?params`: what the screen shows now. */
    suspend fun screen(ref: ScreenRef): AddonScreen = screenWithJson(ref).first

    /** [screen], with the server's JSON as text (what [ScreenCache] keeps). */
    suspend fun screenWithJson(ref: ScreenRef): Pair<AddonScreen, String> {
        val query = ref.params.entries.joinToString("&") { "${enc(it.key)}=${enc(it.value)}" }
        val path = "/api/screens/${enc(ref.addon)}/${enc(ref.id)}" + if (query.isNotEmpty()) "?$query" else ""
        val r = http.result(http.request(path))
        if (!r.ok) throw ApiException(r.code, r.json().text("message") ?: r.error.ifBlank { "Couldn't open it (HTTP ${r.code})" })
        val json = r.json()
        return ApiJson.decodeFromJsonElement(AddonScreen.serializer(), json) to json.toString()
    }

    /** `POST /api/screens/{addon}/act`: run [action] (a screen action or a tool) with [args]. */
    suspend fun act(addon: String, action: ScreenAction, args: JsonObject, confirmed: Boolean = false): ScreenActAnswer {
        val body = buildJsonObject {
            action.action?.let { put("action", JsonPrimitive(it)) }
            action.tool?.let { put("tool", JsonPrimitive(it)) }
            put("args", args)
            if (confirmed) put("confirmed", JsonPrimitive(true))
        }
        val r = http.result(http.request("/api/screens/${enc(addon)}/act") { post(jsonBody(body)) })
        val json = r.json()
        return when {
            r.ok -> ScreenActAnswer.Done(ApiJson.decodeFromJsonElement(ScreenActResult.serializer(), json))
            r.code == 409 && r.error == "needs_confirmation" -> ScreenActAnswer.Confirm(json.text("confirm") ?: "Go ahead?")
            r.error == "refused" -> ScreenActAnswer.Refused(json.text("message") ?: "That didn't work.")
            else -> throw ApiException(r.code, r.error.ifBlank { "Couldn't do that (HTTP ${r.code})" })
        }
    }

    companion object {
        /** Read a screen's JSON (a test fixture, a cached copy). */
        fun parse(json: JsonElement): AddonScreen = ApiJson.decodeFromJsonElement(AddonScreen.serializer(), json)
    }
}
