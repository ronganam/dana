package io.github.ronganam.dana.ui.viewmodels

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** The places of the main screen. PROJECTS only for a user with the `knowledge` addon. */
/**
 * The main screen's places, in the nav's order. INBOX is the phone's
 * notifications per app (the "notifications" and "inbox" routes); Projects
 * lives under More ([MoreItem.PROJECTS]).
 */
enum class Place(val label: String) {
    NOW("Now"), REMINDERS("Reminders"), WATCHING("Watching"), INBOX("Inbox"), MORE("More")
}

/**
 * What More can open. SHOPPING (the `shopping` addon), MONEY (`money`) and
 * PROJECTS (`knowledge`) take over the whole place with their own list and
 * stage, with a way back to More. ACTIONS (What Dana did) is a row of the
 * list too and also opens from Settings. LOOPS is not a row any more: Open
 * loops live in the Inbox (the "loops" route opens them there).
 * SETTINGS opens from About you, SIGNALS from Settings, MEMORY only
 * from the old Settings link (previous layout): none of them are rows of the list. BRIEFING and REVIEW
 * are rows that open a full page over the shell ([FullPage]).
 */
/** Settings' sub-pages (Settings' first screen links to each; [APP_RULE] is one app of [APP_RULES]). */
enum class SettingsPage(val title: String) {
    SERVER("Server & pairing"), NOTIFICATIONS("Notifications & Inbox"), APP_RULES("Apps in the Inbox"), APP_RULE("App"),
    ASSISTANT("Assistant & voice"), CALLS("Calls"), DISPLAY("Display & theme"), UPDATE("App update"), CONNECTED_APPS("Connected apps")
}

enum class MoreItem(val label: String) {
    SHOPPING("Shopping"), MONEY("Money"), PROJECTS("Projects"), BROWSER("Browser"), JOBS("Jobs"), CALLS("Calls"), PEOPLE("People"), LOOPS("Open loops"),
    ACTIONS("What Dana did"), ABOUT("About you"), HOME("Home controls"),
    SETTINGS("Settings"), SIGNALS("Signals"), MEMORY("Memory"), BRIEFING("Today's briefing"), REVIEW("Weekly review"), SETUP("Dana's setup"),
    /** An add-on's screen ([ShellController.addonScreen] says which; server docs/screens.md). */
    ADDON("Add-on");

    /** Items with their own list + stage, shown in place of More's list. */
    val takesOver: Boolean get() = this == SHOPPING || this == MONEY || this == PROJECTS || this == JOBS

    /** Items that open as a full page over the shell instead of More's stage. */
    val fullPage: FullPage? get() = when (this) {
        BRIEFING -> FullPage.MORNING
        REVIEW -> FullPage.REVIEW
        else -> null
    }
}

/** The pages drawn over the whole shell ([ShellController.fullPage]). */
enum class FullPage { MORNING, REVIEW }

/**
 * Something the thread is opened about ("Ask Dana about this"): it goes with
 * the next messages as on-screen context (`screen: {kind, id}`; kinds: task,
 * call, suggestion, notification, person, review). [title] is for the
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
    private val onThreadOpened: () -> Unit = {}
) {
    private val _place = MutableStateFlow(Place.NOW)
    val place: StateFlow<Place> = _place.asStateFlow()

    private val _threadOpen = MutableStateFlow(false)
    /** The thread sheet (cover screen / unfolded portrait). Unfolded landscape always shows the thread. */
    val threadOpen: StateFlow<Boolean> = _threadOpen.asStateFlow()

    /** A picked item: [id] plus whether the layout picked it rather than the user. */
    data class Pick(val id: String, val auto: Boolean = false)

    private val _reminder = MutableStateFlow<Pick?>(null)
    val reminder: StateFlow<Pick?> = _reminder.asStateFlow()

    private val _more = MutableStateFlow<MoreItem?>(null)
    val more: StateFlow<MoreItem?> = _more.asStateFlow()

    private val _now = MutableStateFlow<Pick?>(null)
    /**
     * The Now row that is open: expanded in place on the cover screen (user
     * picks only), shown in the stage unfolded.
     */
    val now: StateFlow<Pick?> = _now.asStateFlow()

    private val _nowDay = MutableStateFlow(false)
    /** Unfolded Now shows "the rest of today" instead of auto-picking the first row (the strip's Now cell). */
    val nowDay: StateFlow<Boolean> = _nowDay.asStateFlow()

    private val _notifItem = MutableStateFlow<Pick?>(null)
    /** The notification open in the Inbox's detail (its id). */
    val notifItem: StateFlow<Pick?> = _notifItem.asStateFlow()

    private val _notifSuggestion = MutableStateFlow<String?>(null)
    /** The suggestion open in the Inbox's detail (its id): the stage unfolded, a page folded. */
    val notifSuggestion: StateFlow<String?> = _notifSuggestion.asStateFlow()

    private val _notifLoopsOpen = MutableStateFlow(false)
    /** Inbox: Open loops is open on the stage (they live in the Inbox, not in More). */
    val notifLoopsOpen: StateFlow<Boolean> = _notifLoopsOpen.asStateFlow()

    private val _quietOpen = MutableStateFlow(false)
    /** Now: the "quieter suggestions" fold is open. */
    val quietOpen: StateFlow<Boolean> = _quietOpen.asStateFlow()

    private val _doneOpen = MutableStateFlow(false)
    val doneOpen: StateFlow<Boolean> = _doneOpen.asStateFlow()

    /** What is typed in the ask bar; kept here so it survives fold/unfold. */
    var askDraft by mutableStateOf(TextFieldValue(""))

    /** Bumped to put the cursor in the ask bar (Now's "Ask Dana anything" field opens the conversation with the keyboard). */
    var askFocus by mutableStateOf(0)

    /** What is typed in More's search field (`GET /api/search`); kept here so it survives fold/unfold. */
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

    fun go(place: Place) {
        closeThread()
        if (place == _place.value) {
            // Tapping the current place again goes back to its list.
            clearPick(place)
        }
        _place.value = place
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
     * A page drawn over the whole shell (no rail, no bottom bar): the Morning
     * page or the weekly review. ✕ / Back closes it and the place under it is
     * as it was.
     */
    val fullPage: StateFlow<FullPage?> = _fullPage.asStateFlow()

    /** The Morning page's edition: `morning`, or `evening` (the page then speaks for tomorrow). */
    var morningEdition by mutableStateOf("morning")
        private set

    fun openFullPage(page: FullPage, edition: String = "morning") {
        if (page == FullPage.MORNING) morningEdition = edition
        closeThread()
        _fullPage.value = page
    }

    fun closeFullPage() { _fullPage.value = null }

    private val _addonScreen = MutableStateFlow<io.github.ronganam.dana.data.models.ScreenRef?>(null)
    /** The add-on screen More shows ([MoreItem.ADDON]): which add-on, which of its screens. */
    val addonScreen: StateFlow<io.github.ronganam.dana.data.models.ScreenRef?> = _addonScreen.asStateFlow()

    /** Open an add-on's screen in More (its row, a "/screens/<addon>/<id>" link). */
    fun openAddonScreen(ref: io.github.ronganam.dana.data.models.ScreenRef) {
        _addonScreen.value = ref
        selectMore(MoreItem.ADDON)
    }

    /** A job to open (a route, a push, a Now card): [id] null = the list; [focusAsk] puts the cursor in its box; [n] makes each request new. */
    data class JobRequest(val id: String?, val focusAsk: Boolean, val n: Int)

    private val _jobRequest = MutableStateFlow<JobRequest?>(null)
    /** The last job asked for; the Jobs screen opens it ([io.github.ronganam.dana.ui.viewmodels.JobsController.open]). */
    val jobRequest: StateFlow<JobRequest?> = _jobRequest.asStateFlow()

    /** More → Jobs with job [id] open (null: the list); [focusAsk]: its box takes the cursor (a Now card's "Answer"). */
    fun openJob(id: String?, focusAsk: Boolean = false) {
        closeThread()
        _place.value = Place.MORE
        _more.value = MoreItem.JOBS
        _jobRequest.value = JobRequest(id, focusAsk, (_jobRequest.value?.n ?: 0) + 1)
    }

    /** The Jobs screen took the request (so coming back to Jobs later doesn't replay it). */
    fun consumeJobRequest(n: Int) {
        if (_jobRequest.value?.n == n) _jobRequest.value = null
    }

    private val _browserFocus = MutableStateFlow(0)
    /** Counts "browser" routes (the live activity, a push, the chat's Watch): the Browser screen shows the session that needs you. */
    val browserFocus: StateFlow<Int> = _browserFocus.asStateFlow()

    fun selectMore(item: MoreItem?) {
        // Today's briefing and the weekly review are full pages, not More's stage.
        item?.fullPage?.let { openFullPage(it); return }
        actionsFromSettings = false
        setupFromAbout = false
        if (item != _more.value) openSettingsPage(null)
        _more.value = item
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

    /** What Dana did was opened from Settings: Back returns there (from More's row it returns to More). */
    var actionsFromSettings: Boolean = false
        private set

    fun openActionsFromSettings() {
        _more.value = MoreItem.ACTIONS
        actionsFromSettings = true
    }

    /** Dana's setup was opened from About you: Back returns there (from Now's row it returns to More). */
    var setupFromAbout: Boolean = false
        private set

    fun openSetupFromAbout() {
        _more.value = MoreItem.SETUP
        setupFromAbout = true
    }

    fun selectNow(id: String?, auto: Boolean = false) {
        _now.value = id?.let { Pick(it, auto) }
        if (id != null) _nowDay.value = false
    }

    /** The day strip's Now cell: Now, nothing picked, the rest of today in the stage. */
    fun showToday() {
        closeThread()
        _place.value = Place.NOW
        _now.value = null
        _nowDay.value = true
    }

    /** The notification [id] in the Inbox's detail ([auto]: the layout picked it, unfolded), or none. */
    fun selectNotifItem(id: String?, auto: Boolean = false) {
        if (id != null) { _notifLoopsOpen.value = false; _notifSuggestion.value = null }
        _notifItem.value = id?.let { Pick(it, auto) }
    }

    /** Open or close Open loops on the Inbox's stage. */
    fun selectNotifLoops(open: Boolean) {
        _notifLoopsOpen.value = open
        if (open) { _notifItem.value = null; _notifSuggestion.value = null }
    }

    /** Open Dana's suggestion [id] in the Inbox's detail (null closes it). */
    fun selectNotifSuggestion(id: String?) {
        _notifSuggestion.value = id
        if (id != null) { _notifLoopsOpen.value = false; _notifItem.value = null }
    }

    /** Open notification [id] in the Inbox (from search, Money, Now). */
    fun openNotifItem(id: String) {
        closeThread()
        _place.value = Place.INBOX
        _notifLoopsOpen.value = false
        _notifItem.value = Pick(id)
    }

    /** Open reminder [id] in the Reminders editor (from search). */
    fun openReminder(id: String) {
        closeThread()
        _place.value = Place.REMINDERS
        _reminder.value = Pick(id)
    }

    fun toggleQuiet() { _quietOpen.value = !_quietOpen.value }

    fun toggleDone() { _doneOpen.value = !_doneOpen.value }

    fun clearPick(place: Place = _place.value) {
        when (place) {
            Place.NOW -> _now.value = null
            Place.REMINDERS -> _reminder.value = null
            Place.INBOX -> {
                _notifItem.value = null
                _notifLoopsOpen.value = false
                _notifSuggestion.value = null
            }
            // Phase 2 gives Watching its picks.
            Place.WATCHING -> Unit
            Place.MORE -> if (_more.value == MoreItem.SETTINGS && settingsPage != null) popSettingsPage()
            else _more.value = when (_more.value) {
                // Settings is a row of More: Back returns there; the pages opened from it come back to it.
                MoreItem.SIGNALS -> MoreItem.SETTINGS
                MoreItem.MEMORY -> MoreItem.ABOUT
                MoreItem.ACTIONS -> if (actionsFromSettings) MoreItem.SETTINGS else null
                MoreItem.SETUP -> if (setupFromAbout) MoreItem.ABOUT else null
                else -> null
            }.also { actionsFromSettings = false; setupFromAbout = false }
        }
    }

    /**
     * Routes used by deep links, notifications and older code
     * (`MainViewModel.navigateTo`): "chat", "now", "tasks" / "reminders", "inbox" /
     * "notifications", "watching" / "watches", "shopping", "money", "projects"
     * (under More), "browser" (More → Browser, the session that needs you or runs in front), "calls", "people", "loops" (Open loops), "actions" (What Dana did),
     * "memory", "about", "settings", "signals", "setup" (Dana's setup checks), "jobs" / "jobs/<id>" (More → Jobs); "review", "briefing" / "morning", "evening" open a full page ([FullPage]).
     */
    fun openRoute(route: String) {
        // "screens/<addon>/<id>": an add-on's screen (a live activity's or a card's link).
        val parts = route.trim('/').split('/')
        if (parts.size == 3 && parts[0] == "screens" && parts[1].isNotBlank() && parts[2].isNotBlank()) {
            closeThread()
            _place.value = Place.MORE
            openAddonScreen(io.github.ronganam.dana.data.models.ScreenRef(parts[1], parts[2]))
            return
        }
        // "jobs" / "jobs/<id>": More → Jobs, the list or one job (pushes, live activities, answers with UI).
        val path = route.substringBefore('?').trim('/').split('/')
        if (path[0] == "jobs" && path.size <= 2) {
            openJob(path.getOrNull(1)?.ifBlank { null })
            return
        }
        when (route) {
            "chat" -> openThread()
            "tasks", "reminders" -> { closeThread(); _place.value = Place.REMINDERS }
            "inbox", "notifications" -> { closeThread(); _place.value = Place.INBOX }
            // Open loops live in the Inbox (they come from your messages and calls).
            "loops" -> { closeThread(); _place.value = Place.INBOX; selectNotifLoops(true) }
            "now" -> { closeThread(); _place.value = Place.NOW }
            "watching", "watches" -> { closeThread(); _place.value = Place.WATCHING }
            "review" -> openFullPage(FullPage.REVIEW)
            "briefing", "morning" -> openFullPage(FullPage.MORNING)
            "evening" -> openFullPage(FullPage.MORNING, "evening")
            else -> {
                val item = when (route) {
                    "calls" -> MoreItem.CALLS
                    "people" -> MoreItem.PEOPLE
                    "actions" -> MoreItem.ACTIONS
                    "shopping" -> MoreItem.SHOPPING
                    "money" -> MoreItem.MONEY
                    "projects" -> MoreItem.PROJECTS
                    "browser" -> MoreItem.BROWSER.also { _browserFocus.value++ }
                    "memory" -> MoreItem.MEMORY
                    "about" -> MoreItem.ABOUT
                    "settings" -> MoreItem.SETTINGS
                    "signals" -> MoreItem.SIGNALS
                    "setup" -> MoreItem.SETUP
                    else -> return
                }
                closeThread()
                _place.value = Place.MORE
                _more.value = item
            }
        }
    }
}
