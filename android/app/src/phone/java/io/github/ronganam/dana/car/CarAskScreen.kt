package io.github.ronganam.dana.car

import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import io.github.ronganam.dana.R
import kotlinx.coroutines.launch

/**
 * Ask Dana by voice in the car: starts listening on open, shows Listening… / Thinking…, reads
 * Dana's short answer aloud via [CarSpeaker], and offers Reply or Approve / Deny when a run waits
 * for confirmation.
 */
class CarAskScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = screenScope()
    private val speaker = CarSpeaker(carContext)
    private val engine = CarAskEngine(carContext, scope, speaker) {
        CarUi.toast(carContext, carContext.getString(R.string.car_phone_mic))
    }

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onCreate(owner: LifecycleOwner) {
                scope.launch {
                    engine.state.collect { invalidate() }
                }
                engine.start()
            }

            override fun onDestroy(owner: LifecycleOwner) {
                engine.stop()
                speaker.shutdown()
            }
        })
    }

    override fun onGetTemplate(): Template = when (val s = engine.state.value) {
        is CarAskState.Listening -> {
            val body = s.partial.ifBlank { carContext.getString(R.string.car_listening) }
            CarUi.applyHeader(
                carContext,
                MessageTemplate.Builder(short(body, 200)),
                carContext.getString(R.string.car_ask),
            )
                .setIcon(CarUi.icon(carContext, R.drawable.ic_live_sparkles))
                .addAction(
                    Action.Builder()
                        .setTitle(carContext.getString(R.string.car_done_speaking))
                        .setOnClickListener { engine.stopListening() }
                        .build()
                )
                .build()
        }

        is CarAskState.Thinking -> {
            val body = s.heard.ifBlank { carContext.getString(R.string.car_thinking) }
            // Car App Library forbids combining setLoading(true) with setIcon(...).
            CarUi.applyHeader(
                carContext,
                MessageTemplate.Builder(short(body, 200)),
                carContext.getString(R.string.car_thinking),
            )
                .setLoading(true)
                .build()
        }

        is CarAskState.Answer -> CarUi.message(
            carContext, R.string.car_app_name, short(s.text, 240),
            listOf(
                Action.Builder()
                    .setTitle(carContext.getString(R.string.car_reply))
                    .setFlags(Action.FLAG_PRIMARY)
                    .setOnClickListener { engine.start() }
                    .build()
            )
        )

        is CarAskState.Approval -> {
            // The question naming the target as the header (whole in the body when the header would cut it),
            // the exact words below, then the server's words: "Send" (only when the words fit) and "Don't send".
            val w = s.words
            val words = when {
                w.checkable -> w.message
                // A connected app asks: approved only on its card in the app (its no stays here).
                w.byApp -> short(w.message, 120) + "\n" + carContext.getString(R.string.car_card_only)
                else -> short(w.message, 120) + "\n" + carContext.getString(R.string.car_approval_too_long)
            }
            val shown = if (w.title.length > HEADER_MAX && words != w.title) w.title + "\n" + words else words
            val b = CarUi.applyHeader(carContext, MessageTemplate.Builder(shown), short(w.title, HEADER_MAX))
            if (w.checkable) {
                b.addAction(
                    Action.Builder()
                        .setTitle(short(w.yes, 24))
                        .setFlags(Action.FLAG_PRIMARY)
                        .setOnClickListener { engine.answerApproval(approve = true, callId = s.callId) }
                        .build()
                )
            }
            b.addAction(
                Action.Builder()
                    .setTitle(short(w.no, 24))
                    .setOnClickListener { engine.answerApproval(approve = false, callId = s.callId) }
                    .build()
            )
            b.build()
        }

        is CarAskState.Ignored -> {
            val body = listOf(carContext.getString(R.string.car_not_meant), s.heard)
                .filter { it.isNotBlank() }
                .joinToString(" ")
            CarUi.message(
                carContext, R.string.car_ask, short(body, 200),
                listOf(
                    Action.Builder()
                        .setTitle(carContext.getString(R.string.car_run_anyway))
                        .setFlags(Action.FLAG_PRIMARY)
                        .setOnClickListener { engine.runAnyway(s.seq) }
                        .build(),
                    Action.Builder()
                        .setTitle(carContext.getString(R.string.car_ask_again))
                        .setOnClickListener { engine.start() }
                        .build(),
                )
            )
        }

        CarAskState.NothingHeard -> retryMessage(carContext.getString(R.string.car_nothing_heard))
        CarAskState.Busy -> retryMessage(carContext.getString(R.string.car_busy))
        is CarAskState.Error -> retryMessage(short(s.message, 200))
        CarAskState.NeedsPermission -> CarUi.message(carContext, R.string.car_ask, carContext.getString(R.string.car_mic_permission))
        CarAskState.NotPaired -> CarUi.notPaired(carContext, R.string.car_ask)
    }

    private companion object {
        /** A template header's room before the host cuts it. */
        const val HEADER_MAX = 40
    }

    private fun retryMessage(body: String): Template = CarUi.message(
        carContext, R.string.car_ask, body,
        listOf(
            Action.Builder()
                .setTitle(carContext.getString(R.string.car_ask_again))
                .setFlags(Action.FLAG_PRIMARY)
                .setOnClickListener { engine.start() }
                .build()
        )
    )
}
