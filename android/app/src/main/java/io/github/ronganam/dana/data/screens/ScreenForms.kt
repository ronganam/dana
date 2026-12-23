package io.github.ronganam.dana.data.screens

import io.github.ronganam.dana.data.models.ScreenAction
import io.github.ronganam.dana.data.models.ScreenInput
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * The pure part of drawing an add-on screen's form and pressing its buttons
 * (server `docs/screens.md`, "Forms"): the values a form starts with, what is
 * still missing, and what an action sends — its own args plus the inputs'
 * values typed (a number as a number, a toggle as true / false), or, for an
 * `open`, the params of the next screen (all text; a toggle as "1" / "0").
 */
object ScreenForms {

    /** The input types the app draws; a newer server's other ones are left out of a form. */
    val TYPES = setOf("text", "multiline", "number", "choice", "toggle", "date", "time")

    /** The most characters a `multiline` input takes (server `core/screens.py`, MAX_LONG_TEXT). */
    const val MAX_LONG_TEXT = 4000

    /** The inputs of a form the app can draw. */
    fun drawn(inputs: List<ScreenInput>): List<ScreenInput> = inputs.filter { it.name.isNotBlank() && it.type in TYPES }

    /** Whether the form asks for something the app cannot draw: it cannot be sent from here ("Update the app to edit this"). */
    fun needsUpdate(inputs: List<ScreenInput>): Boolean = inputs.any { it.required && it !in drawn(inputs) }

    /** Each input's starting text, by name (a toggle as "true" / "false"). */
    fun initialValues(inputs: List<ScreenInput>): Map<String, String> = inputs.associate { i ->
        i.name to when (i.type) {
            "toggle" -> isOn(i.value).toString()
            else -> i.value.orEmpty()
        }
    }

    fun isOn(value: String?): Boolean = value != null && value.lowercase() in setOf("true", "1", "yes", "on")

    /** The labels of the required inputs still empty. */
    fun missing(inputs: List<ScreenInput>, values: Map<String, String>): List<String> =
        inputs.filter { it.required && it.type != "toggle" && values[it.name].isNullOrBlank() }.map { it.label }

    /** [action]'s args (its JSON object) with the [values] of [inputs] typed and added. */
    fun argsFor(action: ScreenAction, inputs: List<ScreenInput> = emptyList(), values: Map<String, String> = emptyMap()): JsonObject {
        val base = action.args?.let { runCatching { ApiJson.parseToJsonElement(it) as? JsonObject }.getOrNull() }.orEmpty()
        val typed = inputs.associate { i -> i.name to typed(i, values[i.name]) }
        return JsonObject(base + typed)
    }

    private fun typed(input: ScreenInput, raw: String?): JsonElement {
        val text = raw.orEmpty().trim()
        return when (input.type) {
            "toggle" -> JsonPrimitive(isOn(raw))
            "number" -> text.toLongOrNull()?.let(::JsonPrimitive) ?: text.toDoubleOrNull()?.let(::JsonPrimitive) ?: JsonPrimitive(text)
            else -> JsonPrimitive(raw.orEmpty())
        }
    }

    /** The screen an `open` [action] shows: its params plus the form's [values] (text). Null when it opens nothing. */
    fun openFor(addon: String, action: ScreenAction, inputs: List<ScreenInput> = emptyList(), values: Map<String, String> = emptyMap()): ScreenRef? {
        val open = action.open?.takeIf { it.screen.isNotBlank() } ?: return null
        val given = inputs.associate { i ->
            i.name to if (i.type == "toggle") (if (isOn(values[i.name])) "1" else "0") else values[i.name].orEmpty().trim()
        }
        return ScreenRef(addon, open.screen, open.params + given)
    }

    /** The screen a route or a path names ("screens/garden/bed?id=1", `ShellController.openRoute`), with its params; null for any other. */
    fun refOf(route: String): ScreenRef? {
        val parts = route.substringBefore('#').substringBefore('?').trim('/').split('/')
        if (parts.size != 3 || parts[0] != "screens" || parts.any { it.isBlank() }) return null
        val params = route.substringBefore('#').substringAfter('?', "").split('&').filter { '=' in it }.associate { kv ->
            decoded(kv.substringBefore('=')) to decoded(kv.substringAfter('='))
        }
        return ScreenRef(parts[1], parts[2], params.filterKeys { it.isNotBlank() })
    }

    private fun decoded(s: String): String = try {
        java.net.URLDecoder.decode(s, "UTF-8")
    } catch (e: IllegalArgumentException) {
        s
    }

    /** [ref] again with the filters' [values] merged over its params (a toggle as "1" / "0"). */
    fun filtered(ref: ScreenRef, inputs: List<ScreenInput>, values: Map<String, String>): ScreenRef {
        val given = inputs.associate { i ->
            i.name to if (i.type == "toggle") (if (isOn(values[i.name])) "1" else "0") else values[i.name].orEmpty().trim()
        }
        return ref.copy(params = ref.params + given)
    }

    /** The filters' values with the two [swap] inputs exchanged. */
    fun swapped(values: Map<String, String>, swap: List<String>): Map<String, String> {
        if (swap.size != 2) return values
        val (a, b) = swap
        return values + mapOf(a to values[b].orEmpty(), b to values[a].orEmpty())
    }

    /** A choice's options matching [query]: every word in the label, the hint or the value, ignoring case, dashes and quotes. */
    fun matching(options: List<io.github.ronganam.dana.data.models.ScreenOption>, query: String): List<io.github.ronganam.dana.data.models.ScreenOption> {
        val words = fold(query).split(' ').filter { it.isNotEmpty() }
        if (words.isEmpty()) return options
        return options.filter { o ->
            val hay = fold("${o.label} ${o.hint} ${o.value}")
            words.all { hay.contains(it) }
        }
    }

    private fun fold(text: String): String =
        text.lowercase().replace(Regex("['\"׳״`’]"), "").replace(Regex("[\\-.,()/]"), " ").replace(Regex("\\s+"), " ").trim()
}
