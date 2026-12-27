package io.github.ronganam.dana.widgets

import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.ChartPoint
import io.github.ronganam.dana.data.answerui.ChartReference
import io.github.ronganam.dana.data.network.NowApi
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId

/** A made-up afternoon, for the widget picker. */
internal object WidgetSample {
    fun state(): WidgetState {
        val day = LocalDate.now()
        val now = day.atTime(14, 20)
        fun t(hm: String) = "\"${LocalDateTime.parse("${day}T$hm").atZone(ZoneId.systemDefault()).toOffsetDateTime()}\""
        val payload = NowApi.parse("""{"now": ${t("14:20")}, "items": [{"id": "loops:open", "kind": "loops", "title": "Open loops", "blocks": [{"type": "checks", "key": "ids", "options": [
          {"label": "Answer Maya", "value": "3", "draft": {"type": "draft", "loop_id": "3", "to": "Maya", "app": "WhatsApp", "made_at": "x", "options": [{"label": "Reply", "text": "Yes! I'll bring dessert 🍰"}]}}]}]}],
          "line": {"day": "$day", "queue": {"first": [], "rest": []}, "ahead": [], "happening": [], "anytime": [],
          "needs": {"count": 2, "items": [{"key": "loop:3", "who": "Maya", "title": "Answer Maya", "text": "Are you coming on Friday?", "card": "loops:open", "acts": [{"id": "loop:3", "action": "done", "label": "Done"}]},
            {"key": "task:1", "title": "Water the plants", "text": "", "card": "task:1", "acts": [{"id": "task:1", "action": "done", "label": "Done"}]}]},
          "moment": {"tone": "day", "scene": "home", "title": "Free until 17:00", "text": "Then coffee with Gal", "until": ${t("17:00")}},
          "track": {"today": true, "from": ${t("14:20")}, "to": ${t("23:00")}, "blocks": [
            {"key": "a", "title": "Coffee with Gal", "kind": "event", "start": ${t("17:00")}, "end": ${t("18:00")}, "note": "Harbour Café"},
            {"key": "b", "title": "Call the bank", "kind": "reminder", "start": ${t("18:30")}},
            {"key": "c", "title": "Dinner", "kind": "event", "start": ${t("20:00")}, "end": ${t("21:30")}}],
            "free": [{"from": ${t("14:20")}, "to": ${t("17:00")}, "words": "2½ hours free", "fits": [{"title": "Order the new lamp", "kind": "reminder", "ref": {"type": "task", "id": "x"}}]}]}},
          "glances": [{"source": "Trains", "title": "14:52", "text": "home", "note": "platform 2", "at": ${t("14:52")}}, {"source": "Trains", "title": "15:22", "text": "home", "note": "platform 2", "at": ${t("15:22")}}]}""")
        return WidgetState(payload, now, now)
    }

    /** From the real minute to the made-up one ([LocalShift]). */
    fun shift(now: LocalDateTime): Long = now.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli() - System.currentTimeMillis()

    val kept = Kept("k", "What did I spend on food each month?", "Food each month", Kept.READY, blocks = listOf(
        BarChartBlock("b1", points = listOf("Jul" to 2100.0, "Aug" to 2480.0, "Sep" to 1950.0, "Oct" to 2320.0, "Nov" to 2210.0, "Dec" to 1640.0)
            .mapIndexed { i, (l, v) -> ChartPoint(l, v, "€${v.toInt()}", i == 5) }, reference = ChartReference(2200.0, "€2,200", "typical"))))
}
