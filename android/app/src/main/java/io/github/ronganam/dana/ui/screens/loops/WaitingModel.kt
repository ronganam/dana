package io.github.ronganam.dana.ui.screens.loops

import io.github.ronganam.dana.data.models.Loop
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/** Everything open with one person: who they are and how to reach them once, then each thing. */
data class WaitingPerson(val key: String, val name: String, val loops: List<Loop>) {
    val personId: String? get() = loops.firstNotNullOfOrNull { it.personId }
    val phone: String? get() = loops.firstNotNullOfOrNull { it.phone?.takeIf(String::isNotBlank) }

    /** Their WhatsApp chat; null when what waits is not from there (a call alone) or the number is unknown. */
    val chat: String? get() = loops.firstOrNull { it.app == "WhatsApp" && !it.phone.isNullOrBlank() }?.phone
        ?.filter(Char::isDigit)?.takeIf(String::isNotEmpty)?.let { "https://wa.me/$it" }
}

/** What an open thing is, which decides how it is drawn and its first button. */
enum class WaitingKind { MESSAGE, MISSED_CALL, PROMISE }

/** Pure parts of the Waiting screen and of the Day's page of who waits. */
object WaitingModel {

    fun kind(l: Loop): WaitingKind = when {
        l.source == "missed_call" -> WaitingKind.MISSED_CALL
        l.onMe && l.source != "call" && l.detail.isNotBlank() -> WaitingKind.MESSAGE
        else -> WaitingKind.PROMISE
    }

    /** [loops] by person, in the order they came; the person of [focus] first, and that thing first of theirs. */
    fun people(loops: List<Loop>, focus: String? = null): List<WaitingPerson> {
        val first = loops.sortedByDescending { it.id == focus }
        return first.groupBy { l -> l.personId ?: l.who.trim().lowercase().ifEmpty { l.id } }
            .map { (key, of) -> WaitingPerson(key, of.first().who.ifBlank { of.first().app.ifBlank { of.first().title } }, of) }
    }

    /** "17:40", "yesterday 17:40", "Sun 17:40", "12 Dec". */
    fun at(iso: String?, now: LocalDateTime = LocalDateTime.now()): String {
        val t = io.github.ronganam.dana.ui.components.parseLocalDateTime(iso) ?: return ""
        val clock = t.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH))
        return when (ChronoUnit.DAYS.between(t.toLocalDate(), now.toLocalDate())) {
            0L -> clock
            1L -> "yesterday $clock"
            in 2..6 -> t.format(DateTimeFormatter.ofPattern("EEE ", Locale.ENGLISH)) + clock
            else -> t.format(DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH))
        }
    }

    /** "due today", "due tomorrow", "was due 12 Dec"; null without a deadline. */
    fun due(l: Loop, today: LocalDate = LocalDate.now()): String? {
        val day = l.deadline?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() } ?: return null
        val date = day.format(DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH))
        return when (ChronoUnit.DAYS.between(today, day)) {
            0L -> "due today"
            1L -> "due tomorrow"
            in Long.MIN_VALUE..-1 -> "was due $date"
            else -> "due $date"
        }
    }

    /** Where one thing came from and when: "WhatsApp · yesterday 17:40", "2 missed calls · 09:12", "From your call · Sun 10:00 · due today". */
    fun line(l: Loop, now: LocalDateTime = LocalDateTime.now()): String = listOfNotNull(
        when {
            l.source == "missed_call" -> if (l.count > 1) "${l.count} missed calls" else "Missed call"
            l.source == "call" -> "From your call"
            else -> l.app.ifBlank { null }
        },
        at(l.openedAt, now).ifEmpty { null },
        due(l, now.toLocalDate())
    ).joinToString(" · ")
}
