package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.Briefing
import io.github.ronganam.dana.data.models.MorningBriefing
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** Today's briefing: its headline for the Library's row, and the Morning page's full read (`GET /api/briefing/today`). */
class BriefingController(private val ctx: ControllerContext) {

    private val _briefing = MutableStateFlow<Briefing?>(null)
    val briefing: StateFlow<Briefing?> = _briefing.asStateFlow()

    fun fetchBriefing() {
        ctx.scope.launch { ctx.load("Briefing") { ctx.api.people.briefingToday() }?.let { _briefing.value = it } }
    }

    private val _day = MutableStateFlow<MorningBriefing?>(null)
    /** The briefing the Morning page shows. */
    val day: StateFlow<MorningBriefing?> = _day.asStateFlow()

    private val _loaded = MutableStateFlow(false)
    val loaded: StateFlow<Boolean> = _loaded.asStateFlow()

    private val _failed = MutableStateFlow(false)
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val _making = MutableStateFlow(false)
    /** "Make today's briefing" is running (the server builds it: a few seconds). */
    val making: StateFlow<Boolean> = _making.asStateFlow()

    /** The stored briefing at once, then its day as it is now; [generate] makes it when there is none yet. */
    fun load(generate: Boolean = false) {
        ctx.scope.launch {
            if (generate) _making.value = true
            try {
                val got = ctx.api.people.briefingDay(generate)
                _failed.value = false
                _day.value = got
                _loaded.value = true
                if (got == null && generate) ctx.messages.post("Dana couldn't make today's briefing. Try again in a minute.")
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                _failed.value = true
                if (generate) ctx.messages.post("Couldn't reach Dana. Check the connection, then try again.")
            } finally {
                _making.value = false
            }
            val shown = _day.value ?: return@launch
            ctx.load("BriefingLive") { ctx.api.people.briefingDay(live = true) }?.takeIf { it.date == shown.date }?.let { _day.value = it }
        }
    }
}
