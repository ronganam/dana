package io.github.ronganam.dana.ui.theme

import androidx.compose.material3.ColorScheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance

/**
 * The colour of a part of the day (server docs/day.md, "Moment"): the phone app takes it from top to bottom, so
 * every screen, sheet and card looks like the same moment. [key] is the server's `tone`.
 */
enum class Tone(val key: String, val colors: ToneColors) {
    MORNING("morning", ToneColors(0xFFFFCBA8, 0xFFFF7F57, 0xFFF9AC8B, 0xFF8A3557, 0xFF3A1226, 0xFFA82C4E, 0xFFFFE1D2, 0xFFFFF5EF, 0xFF2B1620, 0xFF735863, 0xFFFFD9A0)),
    DAY("day", ToneColors(0xFFA5DBFF, 0xFFFFD643, 0xFF7DC1F0, 0xFF1B5AA5, 0xFF0A2748, 0xFF1557B0, 0xFFD6EAFF, 0xFFF0F7FF, 0xFF10233B, 0xFF52647A, 0xFFFFE28A)),
    EVENING("evening", ToneColors(0xFF7B50E3, 0xFFFF9C6E, 0xFF6338CC, 0xFF2C1570, 0xFFFFFFFF, 0xFF5429D6, 0xFFE6DEFC, 0xFFF6F3FD, 0xFF1B1528, 0xFF645D73, 0xFFFFD5C4)),
    WEEKEND("weekend", ToneColors(0xFFBFECCF, 0xFFFFD643, 0xFF63BF8B, 0xFF277F54, 0xFF0D3322, 0xFF1A7048, 0xFFD7F2E1, 0xFFF0FAF4, 0xFF12261C, 0xFF53695D, 0xFFFFE28A)),
    EVENT("event", ToneColors(0xFFFFDF80, 0xFFFF9436, 0xFFF8C450, 0xFFB8400E, 0xFF43180A, 0xFFB13B0B, 0xFFFFE8C2, 0xFFFFF8EA, 0xFF2C1A10, 0xFF75604F, 0xFFFFD0B5)),
    NIGHT("night", ToneColors(0xFF1B1848, 0xFFFFE8A3, 0xFF2B2768, 0xFF0D0B28, 0xFFFFFFFF, 0xFF6A61E0, 0xFFE6DEFC, 0xFFF6F3FD, 0xFF1B1528, 0xFF645D73, 0xFFFFD5C4));

    internal val light: ToneScheme by lazy { lightTone(colors) }
    internal val dark: ToneScheme by lazy { darkTone(this) }

    companion object {
        fun of(key: String?): Tone? = entries.firstOrNull { it.key == key }

        /** Without the server's word (not reached yet): the clock's. */
        fun at(hour: Int): Tone = when {
            hour < 5 || hour >= 21 -> NIGHT
            hour < 10 -> MORNING
            hour < 17 -> DAY
            else -> EVENING
        }
    }
}

/** What a scene is drawn with ([sky], [sun], [back], [front], [onSky] for words on it) and what its light theme is made of. */
class ToneColors(
    sky: Long, sun: Long, back: Long, front: Long, onSky: Long, accent: Long, tint: Long, panel: Long, text: Long, soft: Long, person: Long
) {
    val sky = Color(sky)
    val sun = Color(sun)
    val back = Color(back)
    val front = Color(front)
    val onSky = Color(onSky)
    val accent = Color(accent)
    val tint = Color(tint)
    val panel = Color(panel)
    val text = Color(text)
    val soft = Color(soft)
    val person = Color(person)

    /** Dark words on it (the status bar's icons follow). */
    val lightSky: Boolean get() = this.sky.luminance() > 0.4f
}

/** A tone in one theme: Material's scheme, the Circuit roles, and the block colour of the day's track. */
class ToneScheme(val material: ColorScheme, val circuit: CircuitColors)

private fun lightTone(t: ToneColors): ToneScheme {
    val high = lerp(t.panel, t.tint, 0.55f)
    // The night's indigo is made for dark: deeper on white, to be read as text.
    val accent = if (t.accent.luminance() > 0.15f) lerp(t.accent, Color.Black, 0.2f) else t.accent
    val outline = lerp(t.soft, t.tint, 0.35f)
    val soft = lerp(t.tint, t.soft, 0.18f)
    return ToneScheme(
        lightColorScheme(
            primary = accent, onPrimary = Color.White, primaryContainer = t.tint, onPrimaryContainer = t.text,
            secondary = t.soft, onSecondary = Color.White, secondaryContainer = t.tint, onSecondaryContainer = accent,
            tertiary = Hue.SKY.light, onTertiary = Color.White, tertiaryContainer = high, onTertiaryContainer = t.soft,
            background = Color.White, onBackground = t.text, surface = Color.White, onSurface = t.text,
            surfaceVariant = t.panel, onSurfaceVariant = t.soft, surfaceTint = accent,
            surfaceContainerLowest = Color.White, surfaceContainerLow = t.panel, surfaceContainer = t.panel,
            surfaceContainerHigh = high, surfaceContainerHighest = t.tint,
            inverseSurface = t.text, inverseOnSurface = t.panel, inversePrimary = t.sky,
            outline = outline, outlineVariant = soft,
            error = Hue.ROSE.light, onError = Color.White, errorContainer = Color(0xFFFFDAE3), onErrorContainer = Color(0xFF3E0018)
        ),
        CircuitColors(
            accent = accent, accentFilled = accent, onAccentFilled = Color.White, accentTonal = t.tint, onAccentTonal = t.text,
            indicator = t.tint, onIndicator = accent,
            warm = WarmLight, onWarm = Color.White, warmSurface = WarmSurfaceLight, warmSurfaceHigh = WarmSurfaceHighLight,
            wire = soft, wireRaised = outline, wireDim = t.tint, node = outline, nodeDim = soft,
            ink = t.text, inkSoft = t.soft, mute = t.soft
        )
    )
}

/** The night's own indigo; another tone's dark is the same night leaning to its colour. */
private fun darkTone(tone: Tone): ToneScheme {
    val t = tone.colors
    val lean = if (tone == Tone.NIGHT) 0f else 0.45f
    fun n(night: Long, light: Float) = lerp(Color(night), lerp(Color.Black, t.front, light), lean)
    val canvas = n(0xFF121030, 0.22f)
    val panel = n(0xFF1D1A42, 0.38f)
    val high = n(0xFF252152, 0.5f)
    val tint = n(0xFF2F2B68, 0.66f)
    val outline = n(0xFF6F69A8, 1f).let { lerp(it, Color.White, 0.25f) }
    val soft = n(0xFF3D3876, 0.9f)
    val accent = if (tone == Tone.NIGHT) Color(0xFFB9B3FF) else lerp(t.accent, Color.White, 0.62f)
    val filled = if (tone == Tone.NIGHT) t.accent else lerp(t.accent, Color.Black, 0.08f)
    val ink = Color(0xFFF3F1FF)
    val inkSoft = Color(0xFFB9B4DC)
    return ToneScheme(
        darkColorScheme(
            primary = accent, onPrimary = canvas, primaryContainer = tint, onPrimaryContainer = ink,
            secondary = inkSoft, onSecondary = canvas, secondaryContainer = tint, onSecondaryContainer = ink,
            tertiary = Hue.SKY.dark, onTertiary = canvas, tertiaryContainer = high, onTertiaryContainer = inkSoft,
            background = canvas, onBackground = ink, surface = canvas, onSurface = ink,
            surfaceVariant = panel, onSurfaceVariant = inkSoft, surfaceTint = accent,
            surfaceContainerLowest = canvas, surfaceContainerLow = panel, surfaceContainer = panel,
            surfaceContainerHigh = high, surfaceContainerHighest = tint,
            inverseSurface = ink, inverseOnSurface = canvas, inversePrimary = t.accent,
            outline = outline, outlineVariant = soft,
            error = Hue.ROSE.dark, onError = canvas, errorContainer = Color(0xFF4D1F33), onErrorContainer = Color(0xFFFFD9E3), scrim = Color.Black
        ),
        CircuitColors(
            accent = accent, accentFilled = filled, onAccentFilled = Color.White, accentTonal = tint, onAccentTonal = ink,
            indicator = tint, onIndicator = ink,
            warm = WarmDark, onWarm = Color(0xFF3A1E0B), warmSurface = lerp(panel, WarmDark, 0.10f), warmSurfaceHigh = lerp(high, WarmDark, 0.16f),
            wire = soft, wireRaised = outline, wireDim = high, node = outline, nodeDim = soft,
            ink = ink, inkSoft = inkSoft, mute = Color(0xFF9A94C4)
        )
    )
}
