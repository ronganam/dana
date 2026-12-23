package io.github.ronganam.dana.data.models

import io.github.ronganam.dana.data.network.JsonText
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.push.LiveActivities
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.nullable
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.JsonDecoder

/**
 * Add-on screens (server `core/screens.py`, `docs/screens.md`; fixture
 * `server/tests/fixtures/screens_web.json`): a page an add-on describes as
 * data and the phone draws with its own components — no add-on code runs
 * here. These classes are their own wire form: omitted fields take the
 * defaults, unknown keys are ignored, a malformed row or action is dropped
 * (a newer server's additions never break an older app).
 */

/** The wire schema the app knows; a newer screen still draws what this version has. */
const val SCREEN_SCHEMA_VERSION = 4

/** A screen in the user's navigation (`GET /api/screens`): Library lists one row each. */
@Serializable
data class AddonScreenEntry(
    val addon: String = "",
    val id: String = "",
    val title: String = "",
    val icon: String = "",
    val text: String = "",
    val order: Int = 100,
) {
    val ref: ScreenRef get() = ScreenRef(addon, id)
}

/**
 * A page of the web app with a place in its navigation (`GET /api/addons`: an
 * add-on's `web` pages with a `nav`): where it stands in the Library ([order])
 * and the few words under its name ([text], may be ""). The phone draws those
 * it has a screen for (`LibraryPlaces`).
 */
data class NavPage(val id: String, val order: Int, val text: String)

@Serializable
data class AddonScreenList(val version: Int = SCREEN_SCHEMA_VERSION, val screens: LenientList<AddonScreenEntry> = emptyList())

/** Which screen, with which params (what an [ScreenOpen] or a form asked for). */
data class ScreenRef(val addon: String, val id: String, val params: Map<String, String> = emptyMap())

/** Opens another screen of the same add-on. */
@Serializable
data class ScreenOpen(val screen: String = "", val params: Map<String, String> = emptyMap())

/** A button's `open` in a shape this build doesn't know (a newer server's) is no `open`: its row and screen still read. */
object OpenOrNullSerializer : KSerializer<ScreenOpen?> {
    private val known = ScreenOpen.serializer()
    override val descriptor: SerialDescriptor = known.nullable.descriptor

    override fun deserialize(decoder: Decoder): ScreenOpen? {
        val json = decoder as? JsonDecoder ?: return known.nullable.deserialize(decoder)
        val element = json.decodeJsonElement()
        return runCatching { json.json.decodeFromJsonElement(known, element) }.getOrNull()
    }

    override fun serialize(encoder: Encoder, value: ScreenOpen?) = known.nullable.serialize(encoder, value)
}

/**
 * A button: exactly one of [action] (the add-on's screen action), [tool] (one
 * of its tools), [open] or [link] (version 4: a path in Dana, "/money"). [args]
 * is its JSON object as text. [confirm]: ask this before doing it.
 */
@Serializable
data class ScreenAction(
    val label: String = "",
    val action: OptString = null,
    val tool: OptString = null,
    @Serializable(with = OpenOrNullSerializer::class) val open: ScreenOpen? = null,
    val link: OptString = null,
    val args: JsonText = null,
    val confirm: String = "",
    val destructive: Boolean = false,
) {
    /** [link], when it names a place in the app (read as a push's `open` is); null for anything else. */
    val path: String? get() = link?.takeIf { LiveActivities.inApp(it) != null }

    /** Something the app can do with it (an unknown kind from a newer server is not drawn). */
    val usable: Boolean get() = label.isNotBlank() && (action != null || tool != null || open?.screen?.isNotBlank() == true || path != null)
}

/** A row's one trailing thing: a [value], a [state] word in a [tone], or one button. */
@Serializable
data class ScreenTrailing(
    val value: OptString = null,
    val state: OptString = null,
    val tone: String = "neutral",
    val action: ScreenAction? = null,
)

@Serializable
data class ScreenRow(
    val title: String = "",
    val text: String = "",
    val icon: String = "",
    val initials: String = "",
    val trailing: ScreenTrailing? = null,
    val open: ScreenOpen? = null,
    val menu: LenientList<ScreenAction> = emptyList(),
)

@Serializable
data class ScreenOption(val value: String = "", val label: String = "", val hint: String = "")

/** A form field; [value] is its text ("2", "false", "08:30"); [type] text / multiline / number / choice / toggle / date / time (`ScreenForms.TYPES`). */
@Serializable
data class ScreenInput(
    val name: String = "",
    val label: String = "",
    val type: String = "text",
    val value: OptString = null,
    val placeholder: String = "",
    val options: LenientList<ScreenOption> = emptyList(),
    val required: Boolean = false,
)

@Serializable
data class ScreenForm(val inputs: LenientList<ScreenInput> = emptyList(), val submit: ScreenAction? = null)

/**
 * The screen's filters (version 2), drawn under its header: changing one opens
 * the same screen again with every filter's value as its params. [swap]: two
 * inputs' names one button exchanges (from ⇄ to).
 */
@Serializable
data class ScreenFilters(val inputs: LenientList<ScreenInput> = emptyList(), val swap: List<String> = emptyList())

@Serializable
data class ScreenSection(
    val title: String = "",
    val text: String = "",
    val rows: LenientList<ScreenRow> = emptyList(),
    val empty: String = "",
    val form: ScreenForm? = null,
)

@Serializable
data class AddonScreen(
    val version: Int = SCREEN_SCHEMA_VERSION,
    val addon: String = "",
    val id: String = "",
    val title: String = "",
    val subtitle: String = "",
    val icon: String = "",
    val refresh: Int = 0,
    val primary: ScreenAction? = null,
    val sections: LenientList<ScreenSection> = emptyList(),
    val filters: ScreenFilters? = null,
)

/** What an action answered: its [message], an Undo id, a screen to show next. */
@Serializable
data class ScreenActResult(
    val ok: Boolean = true,
    val message: String = "",
    val undoId: OptString = null,
    val open: ScreenOpen? = null,
)
