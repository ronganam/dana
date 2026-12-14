package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.answerui.ActionsBlock
import io.github.ronganam.dana.data.answerui.AnswerButton
import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.data.answerui.AnswerTap
import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.FactsBlock
import io.github.ronganam.dana.data.answerui.LineChartBlock
import io.github.ronganam.dana.data.answerui.ListBlock
import io.github.ronganam.dana.data.answerui.TableBlock
import io.github.ronganam.dana.data.chat.ChatHistoryCodec
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.MessageOrigin
import io.github.ronganam.dana.data.network.Surface
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The server's resolved answer UI (`server/tests/fixtures/answer_ui_web.json`,
 * server `docs/answer-ui.md`): every block reads, on the `final` event and a
 * stored message alike, survives the app's cache, and an `ask` tap's body is
 * exactly what the server expects.
 */
class AnswerUiContractTest {
    private val root: JsonObject = ApiJson.parseToJsonElement(
        javaClass.classLoader!!.getResource("answer_ui_web.json")!!.readText()
    ).jsonObject

    private val ui: AnswerSurface = AnswerSurface.from(root["ui"])!!

    @Test
    fun everyBlockOfTheFixtureReads() {
        assertEquals("ui_0123456789ab", ui.id)
        assertFalse(ui.tainted)
        assertEquals(listOf("b1", "b2", "b3", "b4", "b5", "b6"), ui.blocks.map { it.id })

        val bars = ui.blocks[0] as BarChartBlock
        assertEquals("Groceries by month", bars.title)
        assertEquals("currency", bars.unit)
        assertEquals(listOf("Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), bars.points.map { it.label })
        assertEquals(2960.0, bars.points.last().value, 0.0)
        assertEquals("₪2,960", bars.points.last().display)
        assertEquals(listOf(5), bars.points.indices.filter { bars.points[it].highlight })
        assertEquals("Typical month", bars.reference?.label)
        assertEquals(2480.0, bars.reference!!.value, 0.0)
        assertEquals(3000.0, bars.max, 0.0)
        assertEquals(listOf("₪0", "₪1,500", "₪3,000"), bars.ticks.map { it.display })
        assertTrue(bars.summary.startsWith("Groceries by month: Jul ₪2,310"))

        val line = ui.blocks[1] as LineChartBlock
        assertEquals(7, line.points.size)
        assertTrue(line.points.none { it.highlight })
        assertEquals("Goal", line.reference?.label)
        assertEquals(15000.0, line.max, 0.0)

        val list = ui.blocks[2] as ListBlock
        assertEquals(listOf("Dentist", "ארוחת ערב אצל ההורים", "Pay the electricity bill"), list.items.map { it.title })
        assertEquals("16:30 · Clinic on Herzl St", list.items[0].supporting)
        assertEquals("₪412.30", list.items[2].value)
        assertEquals(listOf("", "", "/tasks"), list.items.map { it.open })

        val table = ui.blocks[3] as TableBlock
        assertEquals(listOf("Provider", "Speed", "Price"), table.columns.map { it.label })
        assertEquals(listOf(false, false, true), table.columns.map { it.atEnd })
        assertEquals(listOf("Cellcom", "600 Mb/s", "₪89/mo"), table.rows[1])

        val facts = ui.blocks[4] as FactsBlock
        assertEquals("Maya", facts.title)
        assertEquals(listOf("Relation" to "Sister", "Birthday" to "3 March", "Last call" to "Yesterday, 12 min"), facts.facts.map { it.label to it.value })

        val actions = ui.blocks[5] as ActionsBlock
        assertEquals("", actions.title)
        assertEquals(
            listOf(
                AnswerButton("a1", "Show last year too", AnswerButton.ASK, "", AnswerButton.TONAL),
                AnswerButton("a2", "Open Money", AnswerButton.OPEN, "/money", AnswerButton.TEXT)
            ),
            actions.buttons
        )
    }

    @Test
    fun theFinalEventCarriesTheSameSurface() {
        val event = ChatApi.parseEvent(root["final_event"].toString())!!
        assertEquals("final", event.type)
        assertEquals("Groceries came to ₪2,960 in December, ₪480 above your typical month.", event.content)
        assertEquals(ui, event.ui)
    }

    @Test
    fun aStoredMessageCarriesItAndTheCacheKeepsIt() {
        val stored = ChatHistoryCodec.decode(JsonArray(listOf(root["state_message"]!!))).single()
        assertEquals("msg_assistant_7", stored.id)
        assertFalse(stored.isUser)
        assertEquals(ui, stored.ui)

        val cached = ChatHistoryCodec.decode(ChatHistoryCodec.encode(listOf(stored))).single()
        assertEquals(stored, cached)
    }

    @Test
    fun aTaintedSurfaceReads() {
        val tainted = AnswerSurface.from(root["tainted_ui"])!!
        assertTrue(tainted.tainted)
        val button = (tainted.blocks.single() as ActionsBlock).buttons.single()
        assertEquals(AnswerButton.FILLED, button.style)
        assertEquals("Reply to Noam", button.label)
    }

    @Test
    fun anAskTapSendsItsLabelWithTheTapAndNoInput() {
        val button = (ui.blocks[5] as ActionsBlock).buttons.first { it.kind == AnswerButton.ASK }
        val body = ChatApi.messageBody(
            button.label, "main", model = null, device = "phone",
            origin = MessageOrigin(MessageOrigin.TYPED, Surface.APP), tap = AnswerTap(ui.id, button.id)
        )
        assertEquals(root["tap_request"], body)
    }

    @Test
    fun aTypedMessageStillSaysHowItWasSaid() {
        val body = ChatApi.messageBody("Hi", "main", model = null, device = "phone", origin = MessageOrigin(MessageOrigin.TYPED, Surface.APP))
        assertEquals(JsonPrimitive("typed"), body["input"])
        assertNull(body["tap"])
    }

    // --- Older and newer servers never break the reply ---

    private fun surface(json: String) = AnswerSurface.from(ApiJson.parseToJsonElement(json))

    @Test
    fun unknownAndBrokenBlocksAreLeftOut() {
        val s = surface(
            """{"v": 1, "id": "ui_1", "blocks": [
                {"type": "map", "id": "b1", "pins": []},
                {"id": "b2", "title": "no type"},
                {"type": "bar_chart", "id": "b3", "points": "not a list"},
                {"type": "facts", "id": "b4", "facts": [{"label": "Age", "value": "40"}, {"label": "Empty", "value": ""}], "extra": true}
            ]}"""
        )!!
        assertEquals(listOf("b4"), s.blocks.map { it.id })
        assertEquals(listOf("Age"), (s.blocks.single() as FactsBlock).facts.map { it.label })
    }

    @Test
    fun aNewerVersionOrNothingDrawableIsNoUi() {
        assertNull(surface("""{"v": 2, "id": "ui_1", "blocks": [{"type": "facts", "id": "b1", "facts": [{"label": "a", "value": "b"}]}]}"""))
        assertNull(surface("""{"v": 1, "id": "ui_1", "blocks": [{"type": "list", "id": "b1", "items": []}]}"""))
        assertNull(surface("""{"v": 1, "blocks": [{"type": "facts", "id": "b1", "facts": [{"label": "a", "value": "b"}]}]}"""))
        assertNull(AnswerSurface.from(JsonPrimitive("ui")))
        assertNull(AnswerSurface.from(null))
    }

    @Test
    fun aMalformedUiNeverDropsTheReply() {
        val event = ChatApi.parseEvent("""{"type": "final", "content": "Here it is.", "ui": {"v": 1, "id": 5, "blocks": {"x": 1}}}""")!!
        assertEquals("Here it is.", event.content)
        assertNull(event.ui)
        val stored = ChatHistoryCodec.decode("""[{"id": "m1", "sender": "Assistant", "message": "Hi", "isUser": false, "ui": "nope"}]""").single()
        assertEquals("Hi", stored.message)
        assertNull(stored.ui)
    }

    @Test
    fun buttonsAreCleanedUp() {
        val s = surface(
            """{"v": 1, "id": "ui_1", "blocks": [{"type": "actions", "id": "b1", "buttons": [
                {"id": "a1", "label": "One", "kind": "ask", "style": "filled"},
                {"id": "a2", "label": "Two", "kind": "ask", "style": "filled"},
                {"id": "a3", "label": "Web", "kind": "open", "open": "https://example.com"},
                {"id": "a4", "label": "", "kind": "ask"},
                {"id": "a5", "label": "Money", "kind": "open", "open": "/money"},
                {"id": "a6", "label": "Four", "kind": "ask"}
            ]}]}"""
        )!!
        val buttons = (s.blocks.single() as ActionsBlock).buttons
        assertEquals("usable ones, at most three", listOf("a1", "a2", "a5"), buttons.map { it.id })
        assertEquals("one filled", listOf(AnswerButton.FILLED, AnswerButton.TONAL, AnswerButton.TONAL), buttons.map { it.style })
    }

    @Test
    fun aShortTableRowIsPaddedToTheColumns() {
        val s = surface("""{"v": 1, "id": "ui_1", "blocks": [{"type": "table", "id": "b1", "columns": [{"label": "A"}, {"label": "B", "align": "end"}], "rows": [["x"], ["y", "1", "extra"]]}]}""")!!
        assertEquals(listOf(listOf("x", ""), listOf("y", "1")), (s.blocks.single() as TableBlock).rows)
    }
}
