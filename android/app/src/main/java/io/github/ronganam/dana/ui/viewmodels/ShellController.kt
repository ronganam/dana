package io.github.ronganam.dana.ui.viewmodels

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import io.github.ronganam.dana.data.screens.ScreenForms

/**
 * The main screen's places, in the nav's order (server docs/day.md, "The
 * places"). MESSAGES is the phone's notifications and chats (the "inbox" and
 * "notifications" routes); LIBRARY lists every other screen ([LibraryItem]).
 */
enum class Place(val label: String) {
    DAY("Day"), MESSAGES("Messages"), LIBRARY("Library")
}

/** Settings' sub-pages (Settings' first screen links to each; [APP_RULE] is one app of [APP_RULES]). */
enum class SettingsPage(val title: String) {
    SERVER("Server & pairing"), NOTIFICATIONS("Notifications"), APP_RULES("Apps in Messages"), APP_RULE("App"),
    ASSISTANT("Assistant & voice"), CALLS("Calls"), DISPLAY("Display & theme"), UPDATE("App update"), CONNECTED_APPS("Connected apps"),
    HIDDEN_CARDS("Hidden cards")
}

/**
 * What the Library can open. REMINDERS, WATCHING, SHOPPING (the `shopping`
 * addon), MONEY (`money`), PROJECTS (`knowledge`), BROWSER, JOBS, PEOPLE and
 * CALLS take over the whole place with their own list and stage, with a way
 * back to the Library. Not rows of its list: SIGNALS and SETUP (Settings
 * opens them), MEMORY (the old Settings link) and LOOPS (Open loops live in
 * Messages; the "loops" route opens them there). BRIEFING opens a
 * full page over the shell ([FullPage]).
 */
enum class LibraryItem(val label: String) {
    REMINDERS("Reminders"), WATCHING("Watching"),
    SHOPPING("Shopping"), MONEY("Money"), PROJECTS("Projects"), BROWSER("Browser"), JOBS("Jobs"), CALLS("Calls"), PEOPLE("People"), LOOPS("Waiting"),
    ACTIONS("What Dana did"), ABOUT("About you"), HOME("Home controls"),
    SETTINGS("Settings"), SIGNALS("Signals"), MEMORY("Memory"), BRIEFING("Today's briefing"), IDEAS("Dana suggests"), SETUP("Dana's setup"),
    /** An add-on's screen ([ShellController.addonScreen] says which; server docs/screens.md). */
    ADDON("Add-on");

    /** Items that open as a full page over the shell instead of the Library's stage. */
    val fullPage: FullPage? get() = when (this) {
        BRIEFING -> FullPage.MORNING
        else -> null
    }
}

/** The pages drawn over the whole shell ([ShellController.fullPage]). */
enum class FullPage { MORNING }

/**
 * Something the thread is opened about ("Ask Dana about this"): it goes with
 * the next messages as on-screen context (`screen: {kind, id}`; kinds: task,
 * call, suggestion, notification, person, idea). [title] is for the
 * "On screen · …" line; empty = looked up from what the app has loaded.
 */
data class ThreadContext(val kind: String, val id: String, val title: String = "")

/**
 * Navigation state of the main screen ([io.github.ronganam.dana.ui.shell.DanaShell]):
 * which place is shown, what is picked in each place, and whether the thread
 * sheet is open. It lives in the ViewModel, so a fold/unfold (which swaps the
 * layout tree) keeps all of it.
 *
 * Selection rule: a non-null pick means the stage shows it. On the cover
 * screen that is a drill-down (Back clears it); unfolded, the list and the
 * stage are side by side. Picks made by the layout itself (unfolded shows the
 * first reminder when nothing is picked) are marked `auto` and don't drill
 * down when the phone is folded again.
 */
class ShellController(
    /** A title for a pinned item that came without one (from the lists the app has loaded). */
    private val titleFor: (kind: String, id: String) -> String = { _, _ -> "" },
    /** The thread was opened (re-read it: the watch or the Mac may have added to it). */
    private val onThreadOpened: () -> Unit = {},
    /** The idea a link leads to is the open one on its page (null: the first). */
    private val onIdea: (id: String?) -> Unit = {}
) {
    private val _place = MutableStateFlow(Place.DAY)
    val place: StateFlow<Place> = _place.asStateFlow()

    private val _threadOpen = MutableStateFlow(false)
    /** The conversation is open: a sheet over the place folded, the second pane unfolded. */
    val threadOpen: StateFlow<Boolean> = _threadOpen.asStateFlow()

    /** A picked item: [id] plus whether the layout picked it rather than the user. */
    data class Pick(val id: String, val auto: Boolean = false)

    private val _reminder = MutableStateFlow<Pick?>(null)
    val reminder: StateFlow<Pick?> = _reminder.asStateFlow()

    private val _library = MutableStateFlow<LibraryItem?>(null)
    /** What the Library has open; null: its list. */
    val library: StateFlow<LibraryItem?> = _library.asStateFlow()

    private val _now = MutableStateFlow<Pick?>(null)
    /** The Day's page or card the owner opened (a card opens the page it is on), or a waiting run. */
    val now: StateFlow<Pick?> = _now.asStateFlow()

    private val _notifItem = MutableStateFlow<Pick?>(null)
    /** The notification open in Messages' detail (its id). */
    val notifItem: StateFlow<Pick?> = _notifItem.asStateFlow()

    private val _notifSuggestion = MutableStateFlow<String?>(null)
    /** The suggestion open in Messages' detail (its id): the stage unfolded, a page folded. */
    val notifSuggestion: StateFlow<String?> = _notifSuggestion.asStateFlow()

    private val _notifLoopsOpen = MutableStateFlow(false)
    /** Messages: Waiting is open on the stage. */
    val notifLoopsOpen: StateFlow<Boolean> = _notifLoopsOpen.asStateFlow()

    private val _loopFocus = MutableStateFlow<String?>(null)
    /** The one a link led to on Waiting: it stands first there, open. */
    val loopFocus: StateFlow<String?> = _loopFocus.asStateFlow()

    private val _doneOpen = MutableStateFlow(false)
    val doneOpen: StateFlow<Boolean> = _doneOpen.asStateFlow()

    /** What is typed in the ask bar; kept here so it survives fold/unfold. */
    var askDraft by mutableStateOf(TextFieldValue(""))

    /** Bumped to put the cursor in the ask bar (the docked field opens the conversation with the keyboard). */
    var askFocus by mutableStateOf(0)

    /** What is typed in the Library's search field (`GET /api/search`); kept here so it survives fold/unfold. */
    var searchDraft by mutableStateOf(TextFieldValue(""))

    /**
     * A place's own text field has the keyboard (Shopping's add field): the
     * ask bar steps aside meanwhile, so there is one field and one voice input.
     */
    var askHidden by mutableStateOf(false)

    /** Space a place keeps at the bottom of its content (Shopping's add bar): snackbars show above it. */
    var snackbarLift by mutableStateOf(0.dp)

    // --- On-screen context (what Dana sees with the next message) ---

    /** The cover screen arrangement (set by the shell): only a pinned item counts there. */
    @Volatile var stacked: Boolean = true

    private val _live = MutableStateFlow<ScreenRef?>(null)
    /** What the open place shows right now (set by the shell from its state). */
    val live: StateFlow<ScreenRef?> = _live.asStateFlow()

    private val _pinned = MutableStateFlow<ScreenRef?>(null)
    /** What the thread was opened about ("Ask Dana about this", a deep link, sending from an open item on the cover). */
    val pinned: StateFlow<ScreenRef?> = _pinned.asStateFlow()
    private var liveAtPin: ScreenRef? = null

    private val _dropped = MutableStateFlow<ScreenRef?>(null)

    private val _placeRef = MutableStateFlow<ScreenRef?>(null)
    /**
     * What a place that keeps its own picks (Projects, Money) has open, as
     * on-screen context; set by its destination, null when nothing is open.
     */
    val placeRef: StateFlow<ScreenRef?> = _placeRef.asStateFlow()
    fun setPlaceRef(ref: ScreenRef?) { _placeRef.value = ref }

    private val _screen = MutableStateFlow<ScreenRef?>(null)
    /** The context the next message carries ([ScreenContext.effective]); shown as "On screen · …". */
    val screen: StateFlow<ScreenRef?> = _screen.asStateFlow()

    private fun recompute() {
        _screen.value = ScreenContext.effective(stacked, _live.value, _pinned.value, liveAtPin, _dropped.value)
    }

    fun setLive(ref: ScreenRef?) {
        if (ref == _live.value) return
        _live.value = ref
        if (_dropped.value != null && _dropped.value != ref) _dropped.value = null
        recompute()
    }

    fun setStackedLayout(isStacked: Boolean) {
        if (stacked == isStacked) return
        stacked = isStacked
        recompute()
    }

    private fun pin(ref: ScreenRef?) {
        _pinned.value = ref?.let { if (it.title.isBlank()) it.copy(title = titleFor(it.kind, it.id)) else it }
        liveAtPin = _live.value
        _dropped.value = null
        recompute()
    }

    /** The × on "On screen · …": the next messages go without it. */
    fun dropScreen() {
        val shown = _screen.value
        _pinned.value = null
        liveAtPin = null
        _dropped.value = shown
        recompute()
    }

    /** What the owner opened on the Day: one thing ([ITEM]), or a screen with its list ([LIST]). */
    enum class DayReturn { ITEM, LIST }

    /** What is open was opened on the Day, so Back returns there ([backToDay]); any other way of getting somewhere forgets it. */
    var dayReturn by mutableStateOf<DayReturn?>(null)
        private set

    /** What on the Day (a page's id) the open thing was opened from: it stays marked there while the pane beside shows it. */
    var dayFrom by mutableStateOf<String?>(null)
        private set

    /** The Day is what the user is in: shown, or beside what was opened on it ([dayReturn]). */
    val inDay: Boolean get() = _place.value == Place.DAY || dayReturn != null

    /** Open something of the Day's ([open]) elsewhere in the shell; [item]: one thing, not a list. */
    fun fromDay(item: Boolean = true, from: String? = null, open: () -> Unit) {
        val here = inDay
        open()
        if (here && _place.value != Place.DAY) {
            dayReturn = if (item) DayReturn.ITEM else DayReturn.LIST
            dayFrom = from
        }
    }

    /** Back to the Day from what was opened on it; false when it was opened another way. */
    fun backToDay(): Boolean {
        if (dayReturn == null) return false
        if (_place.value == Place.LIBRARY) {
            _reminder.value = null
            _library.value = null
            openedFrom = null
        }
        moveTo(Place.DAY)
        return true
    }

    private fun moveTo(place: Place) {
        dayReturn = null
        dayFrom = null
        _place.value = place
    }

    fun go(place: Place) {
        closeThread()
        dayReturn = null
        if (place == _place.value) {
            // Tapping the current place again goes back to its list.
            clearPick(place)
        }
        moveTo(place)
    }

    /**
     * Open the thread. With [context] it is about that item. On the cover
     * screen, opening it while an item is open (Ask, the peek, sending from
     * the ask bar) pins that item, shown at the top of the sheet.
     */
    fun openThread(context: ThreadContext? = null) {
        when {
            context != null -> pin(ScreenRef(context.kind, context.id, context.title))
            stacked && !_threadOpen.value -> pin(_live.value)
        }
        if (!_threadOpen.value) {
            _threadOpen.value = true
            onThreadOpened()
        }
    }

    fun closeThread() {
        _threadOpen.value = false
        // On the cover the pin belongs to the open sheet.
        if (stacked && _pinned.value != null) pin(null)
    }

    fun toggleThread() { if (_threadOpen.value) closeThread() else openThread() }

    fun selectReminder(id: String?, auto: Boolean = false) {
        _reminder.value = id?.let { Pick(it, auto) }
    }


    private val _fullPage = MutableStateFlow<FullPage?>(null)
    /**
     * A page drawn over the whole shell (no bottom bar): the Morning
     * page. ✕ / Back closes it and the place under it is
     * as it was.
     */
    val fullPage: StateFlow<FullPage?> = _fullPage.asStateFlow()

    fun openFullPage(page: FullPage) {
        closeThread()
        _fullPage.value = page
    }

    fun closeFullPage() { _fullPage.value = null }

    private val _addonScreen = MutableStateFlow<io.github.ronganam.dana.data.models.ScreenRef?>(null)
    /** The add-on screen the Library shows ([LibraryItem.ADDON]): which add-on, which of its screens. */
    val addonScreen: StateFlow<io.github.ronganam.dana.data.models.ScreenRef?> = _addonScreen.asStateFlow()

    /** Open an add-on's screen in the Library (its row, a "/screens/<addon>/<id>" link). */
    fun openAddonScreen(ref: io.github.ronganam.dana.data.models.ScreenRef) {
        _addonScreen.value = ref
        selectLibrary(LibraryItem.ADDON)
    }

    /** A job to open (a route, a push, a Now card): [id] null = the list; [focusAsk] puts the cursor in its box; [n] makes each request new. */
    data class JobRequest(val id: String?, val focusAsk: Boolean, val n: Int)

    private val _jobRequest = MutableStateFlow<JobRequest?>(null)
    /** The last job asked for; the Jobs screen opens it ([io.github.ronganam.dana.ui.viewmodels.JobsController.open]). */
    val jobRequest: StateFlow<JobRequest?> = _jobRequest.asStateFlow()

    /** Library → Jobs with job [id] open (null: the list); [focusAsk]: its box takes the cursor (a Now card's "Answer"). */
    fun openJob(id: String?, focusAsk: Boolean = false) {
        openLibrary(LibraryItem.JOBS)
        _jobRequest.value = JobRequest(id, focusAsk, (_jobRequest.value?.n ?: 0) + 1)
    }

    /** The Jobs screen took the request (so coming back to Jobs later doesn't replay it). */
    fun consumeJobRequest(n: Int) {
        if (_jobRequest.value?.n == n) _jobRequest.value = null
    }

    private val _browserFocus = MutableStateFlow(0)
    /** Counts "browser" routes (the live activity, a push, the chat's Watch): the Browser screen shows the session that needs you. */
    val browserFocus: StateFlow<Int> = _browserFocus.asStateFlow()

    fun selectLibrary(item: LibraryItem?) {
        // Today's briefing is a full page, not the Library's stage.
        item?.fullPage?.let { openFullPage(it); return }
        openedFrom = null
        dayReturn = null
        if (item != _library.value) openSettingsPage(null)
        _library.value = item
    }

    /** The Settings sub-page open (null = Settings' first screen); kept here so fold/unfold keeps it. */
    var settingsPage by mutableStateOf<SettingsPage?>(null)
        private set

    /** The app (package name) [SettingsPage.APP_RULE] is about. */
    var settingsApp by mutableStateOf<String?>(null)
        private set

    fun openSettingsPage(page: SettingsPage?, app: String? = null) {
        settingsPage = page
        settingsApp = app
    }

    /** Back from a Settings sub-page: one app's rule → the apps; any other → Settings' first screen. */
    private fun popSettingsPage() {
        if (settingsPage == SettingsPage.APP_RULE) openSettingsPage(SettingsPage.APP_RULES) else openSettingsPage(null)
    }

    /** The page [library] was opened from (What Dana did and Dana's setup from Settings, the setup from About you): Back returns there. */
    var openedFrom: LibraryItem? = null
        private set

    fun openFrom(from: LibraryItem, item: LibraryItem) {
        dayReturn = null
        _library.value = item
        openedFrom = from
    }

    /** Put [item] on the Library's place (a route, a search result, something tapped on the Day). */
    private fun openLibrary(item: LibraryItem) {
        closeThread()
        moveTo(Place.LIBRARY)
        selectLibrary(item)
    }

    /** Open a card or a page of the Day (null closes it), also while something opened on it shows beside it. */
    fun selectNow(id: String?, auto: Boolean = false) {
        if (id != null && _place.value != Place.DAY && dayReturn != null) backToDay()
        _now.value = id?.let { Pick(it, auto) }
    }

    /** The day strip's Now cell: the Day, nothing open. */
    fun showToday() {
        closeThread()
        moveTo(Place.DAY)
        _now.value = null
    }

    /** The notification [id] in Messages' detail ([auto]: the layout picked it, unfolded), or none. */
    fun selectNotifItem(id: String?, auto: Boolean = false) {
        if (id != null) { _notifLoopsOpen.value = false; _notifSuggestion.value = null }
        _notifItem.value = id?.let { Pick(it, auto) }
    }

    /** Open or close Waiting on Messages' stage, at the loop [focus]. */
    fun selectNotifLoops(open: Boolean, focus: String? = null) {
        _notifLoopsOpen.value = open
        _loopFocus.value = focus
        if (open) { _notifItem.value = null; _notifSuggestion.value = null }
    }

    /** Open Dana's suggestion [id] in Messages' detail (null closes it). */
    fun selectNotifSuggestion(id: String?) {
        _notifSuggestion.value = id
        if (id != null) { _notifLoopsOpen.value = false; _notifItem.value = null }
    }

    /** Open notification [id] in Messages (from search, Money, Now). */
    fun openNotifItem(id: String) {
        closeThread()
        moveTo(Place.MESSAGES)
        _notifLoopsOpen.value = false
        _notifItem.value = Pick(id)
    }

    /** Open reminder [id] in the Reminders editor (from search). */
    fun openReminder(id: String) {
        openLibrary(LibraryItem.REMINDERS)
        _reminder.value = Pick(id)
    }

    fun toggleDone() { _doneOpen.value = !_doneOpen.value }

    fun clearPick(place: Place = _place.value) {
        when (place) {
            Place.DAY -> _now.value = null
            Place.MESSAGES -> {
                _notifItem.value = null
                _notifLoopsOpen.value = false
                _notifSuggestion.value = null
                backToDay()
            }
            Place.LIBRARY -> if (_library.value == LibraryItem.SETTINGS && settingsPage != null) popSettingsPage() else if (!backToDay()) {
                if (_library.value == LibraryItem.REMINDERS) _reminder.value = null
                _library.value = when (_library.value) {
                    // The pages Settings and About you open come back to them.
                    LibraryItem.SIGNALS -> LibraryItem.SETTINGS
                    LibraryItem.MEMORY -> LibraryItem.ABOUT
                    LibraryItem.ACTIONS, LibraryItem.SETUP -> openedFrom
                    else -> null
                }
                openedFrom = null
            }
        }
    }

    /**
     * Routes used by deep links, notifications, widgets and shortcuts
     * (`MainViewModel.navigateTo`): "chat", "now", "inbox" / "notifications",
     * "now/<card>" (one card of the Day; "now/needs" all that needs the user), "loops" / "loops/<id>" (Waiting, in Messages); the Library's items: "tasks" /
     * "reminders", "watching" / "watches", "shopping", "money", "projects",
     * "browser" (the session that needs you or runs in front), "calls",
     * "people", "actions" (What Dana did), "memory", "about", "settings",
     * "signals", "setup" (Dana's setup checks), "jobs" / "jobs/<id>",
     * "screens/<addon>/<id>?<params>"; "ideas" / "ideas/<id>" (what Dana suggests,
     * on the Day); "briefing" / "morning" open a full page ([FullPage]).
     */
    fun openRoute(route: String) {
        // "screens/<addon>/<id>?<params>": an add-on's screen (a live activity's, a push's or a card's link).
        ScreenForms.refOf(route)?.let {
            closeThread()
            moveTo(Place.LIBRARY)
            openAddonScreen(it)
            return
        }
        // "jobs" / "jobs/<id>": the list or one job (pushes, live activities, answers with UI).
        val path = route.substringBefore('?').trim('/').split('/')
        if (path[0] == "jobs" && path.size <= 2) {
            openJob(path.getOrNull(1)?.ifBlank { null })
            return
        }
        if (path[0] == "ideas" && path.size <= 2) {
            closeFullPage()
            closeThread()
            moveTo(Place.DAY)
            onIdea(path.getOrNull(1)?.ifBlank { null })
            _now.value = Pick(IDEAS_PAGE)
            return
        }
        if (path[0] == "loops" && path.size <= 2) {
            // Who waits lives in Messages (it comes from messages and calls).
            closeFullPage()
            closeThread()
            moveTo(Place.MESSAGES)
            selectNotifLoops(true, path.getOrNull(1)?.ifBlank { null })
            return
        }
        if (path[0] == "now" && path.size == 2 && path[1].isNotBlank()) {
            closeFullPage()
            closeThread()
            moveTo(Place.DAY)
            _now.value = Pick(if (path[1] == "needs") NEEDS_PAGE else path[1])
            return
        }
        when (route) {
            "chat" -> openThread()
            "now" -> { closeThread(); moveTo(Place.DAY) }
            "inbox", "notifications" -> { closeThread(); moveTo(Place.MESSAGES) }
            "briefing", "morning" -> openFullPage(FullPage.MORNING)
            else -> LIBRARY_ROUTES[route]?.let { item ->
                if (item == LibraryItem.BROWSER) _browserFocus.value++
                openLibrary(item)
            }
        }
    }

    private companion object {
        const val NEEDS_PAGE = io.github.ronganam.dana.ui.screens.day.DayPages.NEEDS
        const val IDEAS_PAGE = io.github.ronganam.dana.ui.screens.day.DayPages.IDEAS
        val LIBRARY_ROUTES = mapOf(
            "tasks" to LibraryItem.REMINDERS, "reminders" to LibraryItem.REMINDERS,
            "watching" to LibraryItem.WATCHING, "watches" to LibraryItem.WATCHING,
            "calls" to LibraryItem.CALLS, "people" to LibraryItem.PEOPLE, "actions" to LibraryItem.ACTIONS,
            "shopping" to LibraryItem.SHOPPING, "money" to LibraryItem.MONEY, "projects" to LibraryItem.PROJECTS,
            "browser" to LibraryItem.BROWSER, "memory" to LibraryItem.MEMORY, "about" to LibraryItem.ABOUT,
            "settings" to LibraryItem.SETTINGS, "signals" to LibraryItem.SIGNALS, "setup" to LibraryItem.SETUP
        )
    }
}
