package io.github.ronganam.dana.ui.theme

import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.data.network.ServerConfig
import android.app.Activity
import android.content.Context
import android.content.res.Configuration
import android.content.res.Resources
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.foundation.LocalIndication
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import androidx.core.content.edit

/** [DAY] (the phone's own): light by day and dark at night, as the day's tone says. */
enum class ThemeMode(val label: String) { DAY("Like the day"), SYSTEM("System"), LIGHT("Light"), DARK("Dark") }

/** The wall tablet and the TV keep Circuit's own night violet; the phone takes the day's [Tone]. */
private val toned = !(BuildConfig.TV || BuildConfig.KIOSK)

/** User theme preference, persisted in DanaPrefs ("theme_mode"). Observable from Compose. */
object ThemeSettings {
    private const val KEY = "theme_mode"
    private const val KEY_TONE = "theme_tone"
    private const val KEY_TONE_AT = "theme_tone_at"
    /** A tone the server said longer ago than this says nothing about now: the clock does. */
    private const val TONE_MS = 90 * 60_000L
    private val DEFAULT = if (toned) ThemeMode.DAY else ThemeMode.DARK

    var mode by mutableStateOf(DEFAULT)
        private set

    /** The day's tone: the server's word for it, else the clock's. */
    var tone by mutableStateOf(clockTone())
        private set

    /** Whether what shows now is drawn dark, for colours picked outside composition (the money charts). */
    var darkNow by mutableStateOf(DEFAULT == ThemeMode.DARK)
        internal set

    private fun clockTone() = Tone.at(java.time.LocalTime.now().hour)

    fun load(context: Context) {
        val prefs = ServerConfig.prefs(context)
        val raw = prefs.getString(KEY, null)
        mode = ThemeMode.entries.firstOrNull { it.name == raw && (toned || it != ThemeMode.DAY) } ?: DEFAULT
        val fresh = System.currentTimeMillis() - prefs.getLong(KEY_TONE_AT, 0L) in 0..TONE_MS
        tone = Tone.of(prefs.getString(KEY_TONE, null)).takeIf { fresh } ?: clockTone()
    }

    /** What the server says the moment is (null: nothing new). Kept, so what opens over other apps has it too. */
    fun follow(context: Context, key: String?) {
        val said = Tone.of(key) ?: return
        tone = said
        ServerConfig.prefs(context).edit { putString(KEY_TONE, said.key).putLong(KEY_TONE_AT, System.currentTimeMillis()) }
    }

    fun set(context: Context, value: ThemeMode) {
        mode = value
        ServerConfig.prefs(context).edit { putString(KEY, value.name) }
    }

    /** Whether Dana is drawn dark in a phone set as [resources] say. */
    fun isDark(resources: Resources): Boolean = when (mode) {
        ThemeMode.SYSTEM -> resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
        ThemeMode.DAY -> tone == Tone.NIGHT
    }

    /** The colours of now in [dark] or light, for what is drawn without Compose. */
    fun circuit(dark: Boolean): CircuitColors = if (!toned) (if (dark) DarkCircuit else LightCircuit) else (if (dark) tone.dark else tone.light).circuit
    internal fun scheme(dark: Boolean): androidx.compose.material3.ColorScheme =
        if (!toned) (if (dark) DarkScheme else LightScheme) else (if (dark) tone.dark else tone.light).material
}

/**
 * Draw behind the system bars, their icons as Dana's theme needs them. The
 * library decides them again on every fold and rotation, by itself from the
 * phone's own night mode: dark icons on a dark Dana when the phone is light.
 */
fun ComponentActivity.edgeToEdge() = enableEdgeToEdge(
    SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT, ThemeSettings::isDark),
    SystemBarStyle.auto(Color.argb(0xE6, 0xFF, 0xFF, 0xFF), Color.argb(0x80, 0x1B, 0x1B, 0x1B), ThemeSettings::isDark)  // the library's own
)

private val DarkScheme = darkColorScheme(
    primary = AccentDark, onPrimary = OnAccentDark,
    primaryContainer = AccentContainerDark, onPrimaryContainer = OnAccentContainerDark,
    secondary = DarkInkSoft, onSecondary = DarkCanvas,
    // Material's NavigationBar / NavigationRail draw their pill in secondaryContainer.
    secondaryContainer = IndicatorDark, onSecondaryContainer = OnIndicatorDark,
    tertiary = Hue.SKY.dark, onTertiary = DarkCanvas,
    tertiaryContainer = DarkSurfaceHigh, onTertiaryContainer = DarkInkSoft,
    background = DarkCanvas, onBackground = DarkInk,
    surface = DarkCanvas, onSurface = DarkInk,
    surfaceVariant = DarkSurface, onSurfaceVariant = DarkInkSoft,
    surfaceTint = AccentDark,
    surfaceContainerLowest = DarkCanvas,
    surfaceContainerLow = DarkSurface,
    surfaceContainer = DarkSurface,
    surfaceContainerHigh = DarkSurfaceHigh,
    surfaceContainerHighest = DarkSurfaceHighest,
    inverseSurface = DarkInk, inverseOnSurface = DarkCanvas, inversePrimary = AccentLight,
    outline = DarkOutline, outlineVariant = DarkOutlineSoft,
    error = Hue.ROSE.dark, onError = DarkCanvas,
    errorContainer = androidx.compose.ui.graphics.Color(0xFF4D1F33),
    onErrorContainer = androidx.compose.ui.graphics.Color(0xFFFFD9E3),
    scrim = androidx.compose.ui.graphics.Color.Black
)

private val LightScheme = lightColorScheme(
    primary = AccentLight, onPrimary = OnAccentLight,
    primaryContainer = AccentContainerLight, onPrimaryContainer = OnAccentContainerLight,
    secondary = LightInkSoft, onSecondary = LightSurface,
    secondaryContainer = IndicatorLight, onSecondaryContainer = OnIndicatorLight,
    tertiary = Hue.SKY.light, onTertiary = LightSurface,
    tertiaryContainer = LightSurfaceHigh, onTertiaryContainer = LightInkSoft,
    background = LightCanvas, onBackground = LightInk,
    surface = LightCanvas, onSurface = LightInk,
    surfaceVariant = LightSurface, onSurfaceVariant = LightInkSoft,
    surfaceTint = AccentLight,
    surfaceContainerLowest = LightCanvas,
    surfaceContainerLow = LightSurface,
    surfaceContainer = LightSurface,
    surfaceContainerHigh = LightSurfaceHigh,
    surfaceContainerHighest = LightSurfaceHighest,
    inverseSurface = LightInk, inverseOnSurface = LightCanvas, inversePrimary = AccentDark,
    outline = LightOutline, outlineVariant = LightOutlineSoft,
    error = Hue.ROSE.light, onError = androidx.compose.ui.graphics.Color.White,
    errorContainer = androidx.compose.ui.graphics.Color(0xFFFFDAE3),
    onErrorContainer = androidx.compose.ui.graphics.Color(0xFF3E0018)
)


private val DarkHues = DanaHues(dark = true)
private val LightHues = DanaHues(dark = false)

/** Hairline strokes for cards: soft in both themes. */
val androidx.compose.material3.ColorScheme.hairline get() = outlineVariant

@Composable
fun DanaTheme(
    darkTheme: Boolean = when (ThemeSettings.mode) {
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
        ThemeMode.DAY -> ThemeSettings.tone == Tone.NIGHT
    },
    content: @Composable () -> Unit
) {
    val colorScheme = ThemeSettings.scheme(darkTheme)
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            ThemeSettings.darkNow = darkTheme
            var ctx = view.context
            while (ctx is android.content.ContextWrapper) {
                if (ctx is Activity) {
                    val window = ctx.window
                    val controller = WindowCompat.getInsetsController(window, view)
                    controller.isAppearanceLightStatusBars = !darkTheme
                    controller.isAppearanceLightNavigationBars = !darkTheme
                    break
                }
                ctx = ctx.baseContext
            }
        }
    }
    MaterialTheme(colorScheme = colorScheme, shapes = DanaShapes, typography = DanaTypography) {
        // Inside MaterialTheme: it would otherwise put its ripple back as the indication.
        CompositionLocalProvider(
            LocalHues provides if (darkTheme) DarkHues else LightHues,
            LocalCircuitColors provides ThemeSettings.circuit(darkTheme),
            LocalRichMotion provides !(BuildConfig.TV || BuildConfig.KIOSK),
            LocalIndication provides PressIndication,
            content = content
        )
    }
}
