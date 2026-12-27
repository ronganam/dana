package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.browser.AskMode
import io.github.ronganam.dana.data.browser.BrowserControl
import io.github.ronganam.dana.data.browser.BrowserInput
import io.github.ronganam.dana.data.browser.BrowserLiveView
import io.github.ronganam.dana.data.browser.BrowserOverview
import io.github.ronganam.dana.data.browser.BrowserSession
import io.github.ronganam.dana.data.browser.BrowserSettings
import io.github.ronganam.dana.data.browser.BrowserTask
import io.github.ronganam.dana.data.browser.BrowserViewMessage
import io.github.ronganam.dana.data.network.ApiException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlin.math.roundToInt

/** The Browser screen's side: the sessions and tasks, or Profiles and defaults. */
enum class BrowserSide { SESSIONS, PROFILES }

/**
 * The Browser screen (Library → Browser; android/docs/browser.md, server
 * docs/browser.md): the user's sessions, tasks, profiles and defaults
 * (`/api/browser`), the open session's live view ([BrowserLiveView]) and the
 * input sent to it while the user has control. Mutations go through
 * [ControllerContext.action]; the live view's `session` / `task` / `page`
 * messages keep [overview] current while one is open.
 */
class BrowserController(private val ctx: ControllerContext) {

    private val _overview = MutableStateFlow<BrowserOverview?>(null)
    val overview: StateFlow<BrowserOverview?> = _overview.asStateFlow()

    private val _error = MutableStateFlow<String?>(null)
    /** Why the first load failed (null: loaded, or loading). */
    val error: StateFlow<String?> = _error.asStateFlow()

    private val _side = MutableStateFlow(BrowserSide.SESSIONS)
    val side: StateFlow<BrowserSide> = _side.asStateFlow()

    private val _openId = MutableStateFlow<String?>(null)
    /** The session in the stage (null: none). */
    val openId: StateFlow<String?> = _openId.asStateFlow()

    private val _view = MutableStateFlow<BrowserLiveView?>(null)
    /** The open session's live view. */
    val view: StateFlow<BrowserLiveView?> = _view.asStateFlow()

    private val _viewport = MutableStateFlow<Pair<Int, Int>?>(null)
    /** The open page's size in CSS pixels, as the live view last said. */
    val viewport: StateFlow<Pair<Int, Int>?> = _viewport.asStateFlow()

    private val _closed = MutableStateFlow<String?>(null)
    /** Why the open session's view ended (it was closed). */
    val closed: StateFlow<String?> = _closed.asStateFlow()

    private val _offerTakeOver = MutableStateFlow(0)
    /** Counts taps on the page while Dana drives: the screen offers "Take over". */
    val offerTakeOver: StateFlow<Int> = _offerTakeOver.asStateFlow()

    private val _newSession = MutableStateFlow(false)
    /** The "New session" chooser is open. */
    val newSession: StateFlow<Boolean> = _newSession.asStateFlow()

    // ---------- loading ----------

    /** Keep the lists current while the screen is shown (cancel the coroutine to stop). */
    suspend fun live() {
        while (true) {
            refresh()
            val busy = _overview.value?.tasks?.any { it.status.open } == true
            delay(if (busy && _view.value == null) 5_000 else 20_000)
        }
    }

    suspend fun refresh() {
        try {
            _overview.value = ctx.api.browser.overview()
            _error.value = null
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_overview.value == null) _error.value = when {
                e is ApiException && e.code == 403 -> "The browser add-on isn't connected."
                else -> "Couldn't load the browser: ${ctx.texts.reason(e)}"
            }
        }
    }

    fun retry() {
        _error.value = null
        ctx.scope.launch { refresh() }
    }

    /**
     * Opened from the live activity, a push or the chat's "Watch": show the
     * session whose task waits on the user or runs (none: the list).
     */
    fun focusActive() {
        ctx.scope.launch {
            refresh()
            _overview.value?.active()?.let { open(it.id) }
        }
    }

    private var focusHandled = 0

    /** The shell's [ShellController.browserFocus] count: a new one shows the session that needs the user. */
    fun focusRequest(count: Int) {
        if (count == focusHandled) return
        focusHandled = count
        focusActive()
    }

    // ---------- the side ----------

    fun showSide(side: BrowserSide) {
        _side.value = side
    }

    fun showNewSession(show: Boolean) {
        _newSession.value = show
    }

    // ---------- the open session ----------

    fun open(sessionId: String) {
        if (_openId.value == sessionId && _view.value != null) return
        stopView()
        _openId.value = sessionId
        _closed.value = null
        val s = _overview.value?.session(sessionId)
        _viewport.value = s?.let { it.width to it.height }?.takeIf { it.first > 0 && it.second > 0 }
        val view = BrowserLiveView(sessionId, ctx.scope, request = { ctx.api.browser.viewRequest(sessionId) }, onMessage = ::onViewMessage)
        _view.value = view
        view.start()
    }

    /** Back to the list (the session stays open on the server). */
    fun closeView() {
        stopView()
        _openId.value = null
        _closed.value = null
    }

    /** The screen went away: stop the live view, keep which session was open. */
    fun pause() {
        stopView()
    }

    /** The screen came back: the open session's view again. */
    fun resume() {
        val id = _openId.value ?: return
        if (_view.value == null && _closed.value == null) open(id)
    }

    private fun stopView() {
        _view.value?.stop()
        _view.value = null
    }

    private fun onViewMessage(m: BrowserViewMessage) {
        val o = _overview.value
        when (m) {
            is BrowserViewMessage.Viewport -> _viewport.value = m.width to m.height
            is BrowserViewMessage.Page -> {
                val s = o?.session(_openId.value) ?: return
                _overview.value = o.with(s.copy(page = m.page))
            }
            is BrowserViewMessage.Session -> {
                if (o != null) _overview.value = o.with(m.session)
                if (m.session.id == _openId.value && _viewport.value == null && m.session.width > 0) _viewport.value = m.session.width to m.session.height
            }
            is BrowserViewMessage.Task -> if (o != null) _overview.value = o.with(m.task)
            is BrowserViewMessage.Closed -> {
                _closed.value = m.reason.ifBlank { "The session closed." }
                val id = _openId.value
                if (o != null && id != null) _overview.value = o.without(id)
            }
        }
    }

    /** The open session, as last known. */
    fun openSession(): BrowserSession? = _overview.value?.session(_openId.value)

    // ---------- sessions ----------

    /** A session of profile [profileId] for the user to drive, or a sandbox when null; opened at once. */
    fun newSession(profileId: String?) {
        _newSession.value = false
        ctx.action(if (profileId == null) "Couldn't open a sandbox" else "Couldn't open the profile") {
            val s = ctx.api.browser.openSession(profileId)
            _overview.value = _overview.value?.with(s)
            open(s.id)
            true
        }
    }

    fun closeSession(id: String) {
        ctx.action("Couldn't close the session") {
            ctx.api.browser.closeSession(id)
            if (_openId.value == id) closeView()
            _overview.value = _overview.value?.without(id)
            refresh()
            true
        }
    }

    fun takeOver() = setControl(BrowserControl.USER)

    fun handBack() = setControl(BrowserControl.AGENT)

    private fun setControl(control: BrowserControl) {
        val id = _openId.value ?: return
        ctx.action(if (control == BrowserControl.USER) "Couldn't take over" else "Couldn't hand it back") {
            val s = ctx.api.browser.setControl(id, control)
            _overview.value = _overview.value?.with(s)
            true
        }
    }

    // ---------- tasks ----------

    /** "Ask Dana to…": a task in the open session (else the default session). */
    fun startTask(text: String) {
        val t = text.trim()
        if (t.isEmpty()) return
        val sessionId = _openId.value
        ctx.action("Couldn't start that") {
            val task = ctx.api.browser.startTask(t, sessionId = sessionId)
            _overview.value = _overview.value?.with(task)
            if (sessionId == null && task.sessionId.isNotBlank()) {
                refresh()
                open(task.sessionId)
            }
            true
        }
    }

    fun answer(task: BrowserTask, approve: Boolean) {
        val approval = task.pending as? io.github.ronganam.dana.data.browser.BrowserPending.Approval ?: return
        ctx.action(if (approve) "Couldn't allow it" else "Couldn't deny it") {
            try {
                updated(ctx.api.browser.answer(task.id, approval.id, approve))
            } catch (e: ApiException) {
                // Answered somewhere else (the live activity, the chat): read where it stands.
                if (e.message != "not_waiting") throw e
                refresh()
            }
            true
        }
    }

    fun resumeTask(task: BrowserTask) {
        ctx.action("Couldn't continue") { updated(ctx.api.browser.resume(task.id)); true }
    }

    fun setAsk(task: BrowserTask, ask: AskMode) {
        if (task.ask == ask) return
        _overview.value = _overview.value?.with(task.copy(ask = ask))
        ctx.action("Couldn't change when Dana asks") { updated(ctx.api.browser.setAsk(task.id, ask)); true }
    }

    fun stopTask(task: BrowserTask) {
        ctx.action("Couldn't stop it") { updated(ctx.api.browser.stop(task.id)); true }
    }

    private fun updated(task: BrowserTask) {
        _overview.value = _overview.value?.with(task)
    }

    // ---------- profiles and defaults ----------

    fun setDefaultAsk(ask: AskMode) = saveSettings { it.copy(ask = ask) }

    fun setLan(on: Boolean) = saveSettings { it.copy(lan = on) }

    fun setDefaultSession(value: String) = saveSettings { it.copy(defaultSession = value) }

    private fun saveSettings(change: (BrowserSettings) -> BrowserSettings) {
        val o = _overview.value ?: return
        val next = change(o.settings)
        if (next == o.settings) return
        _overview.value = o.copy(settings = next)
        ctx.action("Couldn't save the browser's defaults") {
            val saved = ctx.api.browser.saveSettings(
                ask = next.ask.takeIf { it != o.settings.ask },
                lan = next.lan.takeIf { it != o.settings.lan },
                defaultSession = next.defaultSession.takeIf { it != o.settings.defaultSession }
            )
            _overview.value = _overview.value?.copy(settings = saved)
            true
        }
    }

    fun addProfile(name: String) {
        val n = name.trim()
        if (n.isEmpty()) return
        ctx.action("Couldn't add the profile") {
            try {
                val p = ctx.api.browser.addProfile(n)
                _overview.value = _overview.value?.let { it.copy(profiles = it.profiles + p) }
            } catch (e: ApiException) {
                if (e.message == "exists") ctx.messages.post("There is already a profile called $n") else throw e
            }
            true
        }
    }

    fun renameProfile(id: String, name: String) {
        val n = name.trim()
        if (n.isEmpty()) return
        ctx.action("Couldn't rename the profile") {
            val p = ctx.api.browser.renameProfile(id, n)
            _overview.value = _overview.value?.let { o -> o.copy(profiles = o.profiles.map { if (it.id == id) p else it }) }
            true
        }
    }

    fun deleteProfile(id: String) {
        ctx.action("Couldn't delete the profile") {
            ctx.api.browser.deleteProfile(id)
            refresh()
            true
        }
    }

    // ---------- input to the open session ----------

    private fun userDrives(): Boolean = openSession()?.control == BrowserControl.USER

    /** A tap on the page while Dana drives: the screen offers Take over. */
    fun askToTakeOver() {
        _offerTakeOver.value++
    }

    /** Send [messages] while the user has control; otherwise offer Take over. */
    private fun input(messages: List<JsonObject>) {
        if (!userDrives()) {
            _offerTakeOver.value++
            return
        }
        val view = _view.value ?: return
        messages.forEach { view.send(it) }
    }

    fun click(x: Float, y: Float) = input(BrowserInput.click(x.roundToInt(), y.roundToInt()))

    fun rightClick(x: Float, y: Float) = input(BrowserInput.click(x.roundToInt(), y.roundToInt(), "right"))

    /** One step of a drag with the left button held: [action] "down", "move" or "up". */
    fun drag(action: String, x: Float, y: Float) {
        if (!userDrives()) return
        _view.value?.send(BrowserInput.mouse(action, x.roundToInt(), y.roundToInt(), clicks = if (action == "move") 0 else 1))
    }

    /** Scroll; never offers Take over (a drag while Dana drives pans the view instead). */
    fun wheel(x: Float, y: Float, dx: Float, dy: Float) {
        if (!userDrives()) return
        val ix = dx.roundToInt()
        val iy = dy.roundToInt()
        if (ix != 0 || iy != 0) _view.value?.send(BrowserInput.wheel(x.roundToInt(), y.roundToInt(), ix, iy))
    }

    fun typeText(text: String) {
        if (text.isNotEmpty()) input(listOf(BrowserInput.text(text)))
    }

    fun pressKey(key: BrowserInput.Key, modifiers: Int = 0) = input(BrowserInput.press(key, modifiers))

    fun navigate(typed: String) {
        val url = BrowserInput.address(typed)
        if (url.isNotEmpty()) input(listOf(BrowserInput.navigate(url)))
    }

    fun back() = input(listOf(BrowserInput.back()))
    fun forward() = input(listOf(BrowserInput.forward()))
    fun reload() = input(listOf(BrowserInput.reload()))
    fun switchTab(id: String) = input(listOf(BrowserInput.tab(id)))

    /** "Fit to screen": the page takes the view's size ([width] × [height] CSS pixels). */
    fun resize(width: Int, height: Int) = input(listOf(BrowserInput.resize(width, height)))

    companion object {
        const val ADDON = "browser"
    }
}
