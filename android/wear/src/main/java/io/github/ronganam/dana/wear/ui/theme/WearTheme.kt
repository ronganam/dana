package io.github.ronganam.dana.wear.ui.theme

import android.animation.ValueAnimator
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.Colors
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Typography

/**
 * The watch's tokens: Dana's shared design language (`docs/design.md` → Tokens, dark values) on a true-black canvas
 * for OLED. One accent (violet) for Dana, actions and selection; warm only for "needs you" and late; error only for
 * failures and destructive actions; done only where something must read as done. The named hues mark kinds the user
 * can learn (a reminder list, calendar events), never decoration.
 */
object DanaWear {
    val Canvas = Color(0xFF000000)
    /** Groups, rows, chips. */
    val Surface = Color(0xFF1C1726)
    /** Inner rooms, a row pressed or raised. */
    val SurfaceHigh = Color(0xFF241E30)
    val SurfaceHighest = Color(0xFF2E2740)
    val Ink = Color(0xFFF2EEF8)
    val InkSoft = Color(0xFFB9B0C9)
    val Mute = Color(0xFF8C849C)
    val Hairline = Color(0xFF3A3249)
    /** Controls' borders (3:1 on the canvas). */
    val Outline = Color(0xFF6E6684)

    /** Dana: live things, actions, selection, focus. */
    val Accent = Color(0xFFB9A5FF)
    /** Tonal buttons and the user's own bubbles. */
    val AccentContainer = Color(0xFF3A2F55)
    /** The one filled button of a screen. */
    val Filled = Color(0xFFC9B8FF)
    /** Text and icons on [Filled] or on a filled hue. */
    val OnFilled = Color(0xFF1C1726)

    /** Needs you, late, approvals: text and icons. */
    val Warm = Color(0xFFFFB27A)
    /** The approval card's surface. */
    val WarmSurface = Color(0xFF2A1F27)
    /** The exact words inside an approval card. */
    val WarmRaised = Color(0xFF3A2A31)

    /** Failed, destructive. */
    val Error = Color(0xFFF58EB0)
    /** Done, ticked. */
    val Done = Color(0xFF7FD3A2)

    // The named hues (dark values, the same on web, phone, TV and watch): kinds only.
    val Amber = Color(0xFFE8C66A)
    val Sage = Color(0xFF7FD3A2)
    val Teal = Color(0xFF6CCFC6)
    /** Calendar events. */
    val Sky = Color(0xFF8DB6FF)
    val Plum = Color(0xFFE09CEB)
    val Rose = Color(0xFFF58EB0)

    /** A hue as a fill behind a row or a chip: 14% on the dark canvas. */
    fun tint(hue: Color): Color = hue.copy(alpha = 0.14f)

    private val groupHues = listOf(Amber, Sage, Teal, Sky, Plum, Rose)

    /**
     * The hue of a reminder group. The watch is not sent the group's stored colour, so it is picked by a stable hash
     * of the name; ungrouped reminders are amber.
     */
    fun groupHue(name: String?): Color =
        if (name.isNullOrBlank()) Amber else groupHues[Math.floorMod(name.trim().lowercase().hashCode(), groupHues.size)]
}

/**
 * Type: the system sans (Roboto on Wear), sentence case, never letter-spaced. Sizes follow Wear's Material 3 scale;
 * nothing a user needs is under 12sp. Content text takes its own direction ([TextDirection.Content]); chrome keeps
 * the interface's.
 */
object DanaType {
    private val Sans = FontFamily.Default

    /** The idle screen's first name: the one large thing at a glance. */
    val Name = TextStyle(fontFamily = Sans, fontWeight = FontWeight.SemiBold, fontSize = 30.sp, lineHeight = 34.sp, textDirection = TextDirection.Content)
    /** A screen's title ("Reminders", "Shopping", an approval's question). */
    val Title = TextStyle(fontFamily = Sans, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, lineHeight = 20.sp)
    /** A row's title. */
    val Row = TextStyle(fontFamily = Sans, fontWeight = FontWeight.Medium, fontSize = 15.sp, lineHeight = 19.sp, textDirection = TextDirection.Content)
    /** Messages, paragraphs. */
    val Body = TextStyle(fontFamily = Sans, fontSize = 14.sp, lineHeight = 18.sp, textDirection = TextDirection.Content)
    /** A row's one supporting line, a screen's line under its title. */
    val Supporting = TextStyle(fontFamily = Sans, fontSize = 13.sp, lineHeight = 16.sp)
    /** Times, counts, a group's name: the floor for anything a user reads. */
    val Label = TextStyle(fontFamily = Sans, fontWeight = FontWeight.Medium, fontSize = 12.sp, lineHeight = 15.sp)
    /** Button labels. */
    val Button = TextStyle(fontFamily = Sans, fontWeight = FontWeight.Medium, fontSize = 15.sp, lineHeight = 19.sp)
}

/**
 * Screen insets from the Wear guidelines: 5.2% of the width at the sides, 10% at the top and bottom (a round screen
 * loses its corners), and the 225dp breakpoint between small and large watches.
 */
object DanaInsets {
    const val LARGE_SCREEN_DP = 225

    @Composable
    fun screen(extraBottom: Dp = 0.dp): PaddingValues {
        val w = LocalConfiguration.current.screenWidthDp
        val h = LocalConfiguration.current.screenHeightDp
        val side = (w * 0.052f).dp
        val vertical = (h * 0.10f).dp
        return PaddingValues(start = side, end = side, top = vertical, bottom = vertical + extraBottom)
    }

    @Composable
    fun side(): Dp = (LocalConfiguration.current.screenWidthDp * 0.052f).dp

    @Composable
    fun large(): Boolean = LocalConfiguration.current.screenWidthDp >= LARGE_SCREEN_DP
}

/**
 * The shared motion tokens. Compose animations follow the system animator duration scale on their own; [enabled] is
 * for the one custom loop (the listening ring), which must not run at all when motion is off.
 */
object DanaMotion {
    const val FAST = 120
    const val BASE = 200
    const val SLOW = 320
    val Standard = CubicBezierEasing(0.2f, 0f, 0f, 1f)
    val Decelerate = CubicBezierEasing(0.05f, 0.7f, 0.1f, 1f)
    val Accelerate = CubicBezierEasing(0.3f, 0f, 0.8f, 0.15f)

    /** False when the animator duration scale is 0 (motion turned off). */
    fun enabled(): Boolean = ValueAnimator.areAnimatorsEnabled()
}

private val WearColors = Colors(
    primary = DanaWear.Accent,
    primaryVariant = DanaWear.AccentContainer,
    // Headings / status text: the soft ink, not a second hue.
    secondary = DanaWear.InkSoft,
    secondaryVariant = DanaWear.Mute,
    background = DanaWear.Canvas,
    surface = DanaWear.Surface,
    error = DanaWear.Error,
    onPrimary = DanaWear.OnFilled,
    onSecondary = DanaWear.OnFilled,
    onBackground = DanaWear.Ink,
    onSurface = DanaWear.Ink,
    onSurfaceVariant = DanaWear.InkSoft,
    onError = DanaWear.OnFilled
)

/** Wear Material's styles mapped onto [DanaType]: the system sans, and nothing under the 12sp floor. */
private val WearTypography = Typography(defaultFontFamily = FontFamily.Default).let { t ->
    t.copy(
        title3 = DanaType.Title,
        body1 = DanaType.Body.copy(fontSize = 15.sp, lineHeight = 19.sp, textDirection = TextDirection.Unspecified),
        body2 = DanaType.Body.copy(textDirection = TextDirection.Unspecified),
        button = DanaType.Button,
        caption1 = DanaType.Supporting,
        caption2 = DanaType.Label.copy(fontWeight = FontWeight.Normal),
        caption3 = DanaType.Label.copy(fontWeight = FontWeight.Normal),
    )
}

@Composable
fun DanaWearTheme(content: @Composable () -> Unit) {
    MaterialTheme(colors = WearColors, typography = WearTypography, content = content)
}
