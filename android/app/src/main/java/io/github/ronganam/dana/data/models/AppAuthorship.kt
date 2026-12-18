package io.github.ronganam.dana.data.models

/**
 * Who wrote a row: a task, a shopping item, a knowledge entry or a person a connected app wrote
 * some text of carries `added_by_app`, the app's name ("a connected app" once it is removed; null
 * for the user's own: server docs/connector.md, "Whose words"). The app shows it in the row's
 * detail as one secondary line ([line]).
 */
object AppAuthorship {
    /**
     * `app_text` read leniently (`{column: app id}`, "" for none): the columns an app wrote, each
     * with its app's id; anything that is not a JSON object, or a value that is not a text, is none.
     */
    fun columns(appText: kotlinx.serialization.json.JsonElement?): Map<String, String> =
        (appText as? kotlinx.serialization.json.JsonObject).orEmpty().mapNotNull { (k, v) ->
            ((v as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.content?.trim()?.takeIf { it.isNotEmpty() })?.let { k to it }
        }.toMap()

    /** "Added by ‹app›", or null when no app wrote it. */
    fun line(app: String?): String? = app?.trim()?.takeIf { it.isNotEmpty() }?.let { "Added by $it" }
}
