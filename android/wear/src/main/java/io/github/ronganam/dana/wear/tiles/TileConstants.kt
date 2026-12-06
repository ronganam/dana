package io.github.ronganam.dana.wear.tiles

// The tiles' colours: the watch's tokens (ui/theme/WearTheme.kt, docs/design.md → Tokens, dark values) on the
// system's black tile background. ProtoLayout has only the system font, which is what the app uses too.
/** Primary text (Ink). */
const val COLOR_INK = 0xFFF2EEF8.toInt()
/** Secondary text (Ink soft). */
const val COLOR_INK_SOFT = 0xFFB9B0C9.toInt()
/** Quiet text (Mute). */
const val COLOR_MUTE = 0xFF8C849C.toInt()
/** Dana: a tile's title, actions. */
const val COLOR_ACCENT = 0xFFB9A5FF.toInt()
/** The one filled button of a tile, and the text on it. */
const val COLOR_FILLED = 0xFFC9B8FF.toInt()
const val COLOR_ON_FILLED = 0xFF1C1726.toInt()
/** Tonal buttons. */
const val COLOR_ACCENT_CONTAINER = 0xFF3A2F55.toInt()
/** Needs the user: late, high priority, what is waiting on them. */
const val COLOR_WARM = 0xFFFFB27A.toInt()
/** Reminders (the kind's hue). */
const val COLOR_AMBER = 0xFFE8C66A.toInt()
/** Calendar events (the kind's hue). */
const val COLOR_SKY = 0xFF8DB6FF.toInt()

/** Tile text sizes (sp): a title, a line, the floor for anything a user reads. */
const val TILE_TITLE_SP = 14f
const val TILE_LINE_SP = 14f
const val TILE_SMALL_SP = 12f
