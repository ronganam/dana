package io.github.ronganam.dana.car

import android.Manifest
import androidx.annotation.DrawableRes
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.R
import kotlinx.coroutines.launch

/**
 * The talk ([CarTalk]) on the car's screen: what is going on in the first row, what can be done about it
 * in the rows under it. One page with one title through a whole talk, however long it gets (docs/car.md,
 * "Steps"). Back ends the talk.
 */
class CarTalkScreen(carContext: CarContext, private val talk: CarTalk) : Screen(carContext) {
    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) { talk.visible = true }
            override fun onStop(owner: LifecycleOwner) { talk.visible = false }
            override fun onDestroy(owner: LifecycleOwner) = talk.leave()
        })
        lifecycleScope.launch { talk.state.collect { invalidate() } }
    }

    override fun onGetTemplate(): Template {
        val s = talk.state.value
        // Someone's page has its own row for it ("Say something else").
        val canTalk = s !is TalkState.Listening && s !is TalkState.NotPaired && s !is TalkState.NeedsPermission && s !is TalkState.Sending && s !is TalkState.Person &&
            (s as? TalkState.Approval)?.held == null // a connected app's request is refused by its button only
        return CarUi.page(carContext.getString(R.string.car_app_name), CarUi.rows(rows(s)), if (canTalk) CarUi.mic(carContext) { talk.listen() } else null)
    }

    private fun rows(s: TalkState): List<Row> = when (s) {
        is TalkState.Listening -> listOf(
            row(text(R.string.car_listening), short(s.partial), R.drawable.ic_car_mic),
            row(text(R.string.car_done_speaking), icon = R.drawable.ic_car_check) { talk.doneListening() },
        )
        is TalkState.Thinking -> listOf(row(text(R.string.car_thinking), short(s.heard), R.drawable.ic_car_message))
        is TalkState.Answer -> listOf(row(short(s.text, ANSWER_MAX))) +
            s.undos.takeLast(2).map { u -> row(text(R.string.car_undo), short(u.label), R.drawable.ic_car_close) { talk.undo(u) } }
        is TalkState.Approval -> listOfNotNull(
            row(short(s.words.title), if (s.words.message == s.words.title) "" else short(s.words.message, ANSWER_MAX)),
            if (s.words.checkable && s.held == null) row(s.words.yes, icon = R.drawable.ic_car_check) { talk.answer(true) } else null,
            row(s.words.no, icon = R.drawable.ic_car_close) { talk.answer(false) },
        )
        is TalkState.Pick -> listOf(row(short(s.request.prompt, ANSWER_MAX))) + s.request.options.mapIndexed { i, o -> row(short(o.label)) { talk.pick(i) } }
        is TalkState.Person -> person(s)
        is TalkState.Sending -> listOf(
            row(carContext.getString(R.string.car_sending_to, talk.to(s.loop)), short(s.text, ANSWER_MAX), R.drawable.ic_car_message),
            row(text(R.string.car_cancel), icon = R.drawable.ic_car_close) { talk.cancelSending() },
        )
        is TalkState.Note -> listOfNotNull(
            row(s.text),
            s.retry?.let { r -> row(text(if (r is Retry.Anyway) R.string.car_run_anyway else R.string.car_try_again), icon = R.drawable.ic_car_mic.takeIf { r is Retry.Listen || r is Retry.Resend }) { talk.retry(r) } },
        )
        TalkState.NeedsPermission -> listOf(
            row(text(R.string.car_mic_permission)),
            row(text(R.string.car_allow), icon = R.drawable.ic_car_mic) {
                carContext.requestPermissions(listOf(Manifest.permission.RECORD_AUDIO)) { granted, _ -> if (granted.isNotEmpty()) talk.listen() }
            },
        )
        TalkState.NotPaired -> listOf(row(text(R.string.car_not_paired)))
    }

    private fun person(s: TalkState.Person): List<Row> {
        val l = s.loop
        val several = s.words.options.size > 1
        return listOf(row(l.who, short(l.detail.ifBlank { l.title }, ANSWER_MAX))) +
            s.words.options.mapIndexed { i, o ->
                row(if (several) carContext.getString(R.string.car_send_nth, i + 1) else text(R.string.car_send), short(o.text), R.drawable.ic_car_check) { talk.send(i) }
            } + run {
                val called = l.source == "missed_call"
                val say = row(text(if (called) R.string.car_message_them else if (s.words.options.isEmpty()) R.string.car_answer_them else R.string.car_say_else), icon = R.drawable.ic_car_mic) { talk.listen(l) }
                val call = l.phone?.let { row(text(R.string.car_call), icon = R.drawable.ic_car_phone) { talk.call() } }
                if (called) listOfNotNull(call, say) else listOfNotNull(say, call)
            } + listOf(
                row(text(R.string.car_no_answer_needed), icon = R.drawable.ic_car_close) { talk.handled() },
            )
    }

    private fun text(res: Int) = carContext.getString(res)
    private fun row(title: String, detail: String = "", @DrawableRes icon: Int? = null, onClick: (() -> Unit)? = null) = CarUi.row(carContext, title, detail, icon, onClick)

    private companion object {
        /** What a row holds of something that is being said anyway. */
        const val ANSWER_MAX = 200
    }
}
