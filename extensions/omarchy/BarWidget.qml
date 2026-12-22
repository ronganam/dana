import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "lib/Dana.js" as Dana

// Dana in the bar: one glyph. A number beside it when the day has cards that need
// a decision; the glyph pulses while Dana works on something you asked here
// and turns the bar's alert colour when she is waiting for your OK. While a
// live activity runs (server/docs/live.md), the soonest one takes the glyph's
// place with its own icon and its countdown ("7:42"), ticking every second.
//
// Click: the Now panel (live activities with Earlier / Next / their actions /
// Stop, then the cards, each with its actions). Right click: the quick-ask
// overlay (also Super+D). Middle click: refresh.
//
// The service is a singleton shared with the overlay; the shell hands plugin
// settings to this widget, so the widget pushes them across.
Panel {
  id: root
  moduleName: "dana"
  manageIpc: false

  // `omarchy-shell dana-panel toggle` opens this panel from a key or a
  // script; the plugin id itself routes to the quick-ask overlay.
  ShellIpc {
    target: "dana-panel"
    function open(): void { root.open() }
    function close(): void { root.close() }
    function toggle(): void { root.toggle() }
    function refresh(): void { if (root.svc) root.svc.refreshNow() }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  property var svc: null
  function lookupService() {
    if (root.svc || !root.bar || !root.bar.shell || typeof root.bar.shell.serviceFor !== "function") return
    root.svc = root.bar.shell.serviceFor("dana")
  }
  Timer {
    interval: 1000
    repeat: true
    running: !root.svc
    triggeredOnStart: true
    onTriggered: root.lookupService()
  }

  function pushSettings() { if (root.svc) root.svc.applySettings(root.settings) }
  onSettingsChanged: pushSettings()
  onSvcChanged: pushSettings()

  readonly property bool ready: !!svc && svc.ready
  readonly property bool convoRow: !!svc && (svc.working || svc.pending !== null)
  // The approval the conversation row already shows isn't listed twice.
  readonly property var waiting: !svc || !svc.now ? [] : svc.now.items.filter(function(item) {
    return !(root.convoRow && svc.pending && Dana.approvalSession(item) === svc.sessionId)
  })
  // The cards that can wait are one line until asked for (m, or a click).
  property bool showRest: false
  readonly property var rest: !svc || !svc.now ? [] : svc.now.rest
  readonly property var ahead: !svc || !svc.now ? [] : svc.now.ahead
  readonly property var items: showRest ? waiting.concat(rest) : waiting
  readonly property int rowCount: (convoRow ? 1 : 0) + items.length
  property int cursor: 0
  readonly property int itemIndex: cursor - (convoRow ? 1 : 0)
  readonly property var selected: itemIndex >= 0 && itemIndex < items.length ? items[itemIndex] : null

  onRowCountChanged: cursor = Math.max(0, Math.min(cursor, rowCount - 1))
  onOpenedChanged: if (opened) { cursor = 0; showRest = false; if (svc) svc.refreshNow() }

  // ---------- live activities ----------
  property double clock: Date.now()
  Timer {
    interval: 1000
    repeat: true
    running: !!root.svc && root.svc.liveRunning
    triggeredOnStart: true
    onTriggered: root.clock = Date.now()
  }
  readonly property var liveList: root.ready ? root.svc.activities : []
  readonly property var liveTop: root.ready ? Dana.soonestLive(root.svc.activities, root.svc.livePicks, root.clock) : null
  readonly property var liveTopView: liveTop ? Dana.liveView(liveTop, root.svc.livePicks[liveTop.id]) : null
  readonly property string liveText: liveTop ? Dana.liveBarText(liveTop, root.svc.livePicks[liveTop.id], root.clock) : ""
  readonly property string countText: root.ready && root.waiting.length > 0 ? Commons.I18n.formatNumber(root.waiting.length, 0) : ""

  function toneColor(tone) {
    if (tone === "bad") return Commons.Color.urgent
    if (tone === "muted") return root.fg
    return root.accent
  }

  readonly property color fg: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property int smallRadius: Math.min(4, Style.cornerRadius)
  readonly property bool vertical: !!bar && bar.vertical === true

  // ---------- actions ----------
  function ask(payload) {
    root.close()
    if (root.bar && root.bar.shell && typeof root.bar.shell.summon === "function")
      root.bar.shell.summon("dana", JSON.stringify(payload || {}))
  }

  function activate(item, action) {
    if (!item || !action) return
    if (!action.client) { root.svc.act(item, action); return }
    // Client actions: an approval opens its conversation here; anything else
    // (a phone notification to reply to, a card's details) opens on the web.
    var session = Dana.approvalSession(item)
    if (session) root.ask({ session: session })
    else { root.close(); Qt.openUrlExternally(root.svc.url + "/") }
  }

  function activateCursor() {
    if (root.convoRow && root.cursor === 0) { root.ask({}); return }
    if (root.selected) activate(root.selected, root.selected.primary)
  }

  function secondary(verb) {
    var a = Dana.secondaryOf(root.selected, verb)
    if (a) root.svc.act(root.selected, a)
  }

  function lede() {
    if (root.svc && root.svc.now && root.svc.now.lede) return root.svc.now.lede
    return new Date().toLocaleDateString(Qt.locale(Commons.I18n.formatLocale), "dddd d MMMM")
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.liveTopView ? Dana.liveGlyph(root.liveTopView.icon) : String.fromCodePoint(0xF0AE2)
    active: !!root.svc && root.svc.pending !== null
    opacity: !root.ready ? 0.45 : 1
    // "7:42" for the live activity, the Now count after it ("7:42 · 2").
    labelText: vertical ? "" : [root.liveText, root.countText].filter(function(s) { return s !== "" }).join(" · ")
    slotSize: Style.bar.iconSlot * (labelText === "" ? 1 : labelText.length <= 2 ? 1.7 : 1 + labelText.length * 0.3)
    tooltipText: root.liveTopView ? root.liveTopView.title : ""
    onPressed: function(b) {
      if (b === Qt.RightButton) root.ask({})
      else if (b === Qt.MiddleButton) { if (root.svc) root.svc.refreshNow() }
      else root.toggle()
    }

    // A vertical bar has no room for the count: a dot says the same.
    Rectangle {
      visible: root.vertical && root.ready && root.items.length > 0
      width: Style.space(6)
      height: width
      radius: width / 2
      color: root.accent
      x: parent.width / 2 + Style.space(5)
      y: parent.height / 2 - Style.space(10)
    }

    SequentialAnimation on opacity {
      running: !!root.svc && root.svc.working && Style.duration(900) > 0
      loops: Animation.Infinite
      alwaysRunToEnd: true
      NumberAnimation { to: 0.4; duration: Style.duration(900); easing.type: Easing.InOutSine }
      NumberAnimation { to: 1; duration: Style.duration(900); easing.type: Easing.InOutSine }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent
    readonly property real horizontalInset: padding * 2 + Border.left(borderSpec) + Border.right(borderSpec)
    contentWidth: panel.fittedContentWidth(horizontalInset + Style.space(420))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keys
      anchors.fill: parent
      implicitHeight: column.implicitHeight
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onMoveRequested: function(dx, dy) {
        if (dy !== 0 && root.rowCount > 0) root.cursor = Math.max(0, Math.min(root.rowCount - 1, root.cursor + dy))
      }
      onActivateRequested: root.activateCursor()
      onDeleteRequested: root.secondary("dismiss")
      onTextKey: function(t) {
        if (t === "n" && root.liveTop) root.svc.liveSelect(root.liveTop, 1)
        else if (t === "p" && root.liveTop) root.svc.liveSelect(root.liveTop, -1)
        else if (t === "s") root.secondary("snooze")
        else if (t === "a") root.ask({})
        else if (t === "u") root.svc.undo()
        else if (t === "m") { if (root.rest.length) root.showRest = !root.showRest }
        else if (t === "r") root.svc.refreshNow()
        else if (t === "o") { root.close(); Qt.openUrlExternally(root.svc.url + "/") }
      }

      Column {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Style.space(12)

        // ---------- header ----------
        Column {
          width: parent.width
          spacing: Style.space(2)
          PlainText {
            text: "Dana"
            font.pixelSize: Style.font.title
            font.bold: true
          }
          PlainText {
            width: parent.width
            text: root.ready ? root.lede() : ""
            visible: text !== ""
            wrapMode: Text.Wrap
            opacity: 0.7
          }
        }

        // ---------- setup ----------
        PlainText {
          visible: !!root.svc && !root.ready
          width: parent.width
          wrapMode: Text.Wrap
          opacity: 0.8
          text: !root.svc ? "" : root.svc.setupProblem === "url" ? strings.t("setup.badUrl").arg(root.svc.envPath)
            : root.svc.setupProblem === "token" ? strings.t("setup.badToken").arg(root.svc.envPath)
            : strings.t("setup.body").arg(root.svc.envPath)
        }

        // ---------- live activities: what is running now ----------
        PlainText {
          visible: root.liveList.length > 0
          text: strings.t("panel.live").toUpperCase()
          font.pixelSize: Style.font.caption
          font.bold: true
          font.letterSpacing: 1.2
          opacity: 0.6
        }

        Column {
          width: parent.width
          spacing: Style.space(4)
          visible: root.liveList.length > 0

          Repeater {
            model: root.liveList
            delegate: Rectangle {
              id: liveRow
              required property var modelData
              readonly property var view: Dana.liveView(modelData, root.svc ? root.svc.livePicks[modelData.id] : "")
              readonly property var timer: Dana.liveTimer(view, root.clock)
              readonly property bool busy: !!root.svc && !!root.svc.liveBusy[modelData.id]
              readonly property bool isTop: !!root.liveTop && root.liveTop.id === modelData.id   // n / p act on it
              readonly property bool canOpen: Dana.liveOpenUrl(root.svc ? root.svc.url : "", view.open) !== ""
              width: column.width
              height: liveColumn.implicitHeight + Style.space(16)
              radius: root.smallRadius
              color: liveMouse.containsMouse && canOpen ? Style.hoverFill : "transparent"
              border.width: Style.hoverBorderWidth
              border.color: Style.hoverBorderColor
              opacity: view.ended ? 0.6 : 1

              // A click on the card opens what it is about (its screen on the web, or its link).
              MouseArea {
                id: liveMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: liveRow.canOpen ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: if (liveRow.canOpen) { root.close(); root.svc.liveOpen(liveRow.modelData) }
              }

              Column {
                id: liveColumn
                x: Style.space(10)
                y: Style.space(8)
                width: parent.width - Style.space(20)
                spacing: Style.space(4)

                Item {
                  width: parent.width
                  height: Math.max(liveTitle.implicitHeight, liveTimerCol.implicitHeight, liveGlyphText.implicitHeight)

                  PlainText {
                    id: liveGlyphText
                    anchors.left: parent.left
                    anchors.top: parent.top
                    text: Dana.liveGlyph(liveRow.view.icon)
                    color: root.toneColor(liveRow.view.tone)
                    font.pixelSize: Style.font.title
                  }
                  PlainText {
                    id: liveTitle
                    anchors.left: liveGlyphText.right
                    anchors.leftMargin: Style.space(8)
                    anchors.right: liveTimerCol.left
                    anchors.rightMargin: Style.space(8)
                    text: liveRow.view.title + (liveRow.view.chip ? "  " + liveRow.view.chip : "")
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    font.bold: true
                  }
                  Column {
                    id: liveTimerCol
                    anchors.right: parent.right
                    anchors.top: parent.top
                    PlainText {
                      anchors.right: parent.right
                      text: liveRow.view.ended ? strings.t("live.done").toUpperCase() : liveRow.timer ? liveRow.timer.label.toUpperCase() : ""
                      visible: text !== ""
                      font.pixelSize: Style.font.caption
                      font.letterSpacing: 1.2
                      opacity: 0.6
                    }
                    PlainText {
                      anchors.right: parent.right
                      visible: !!liveRow.timer
                      text: liveRow.timer ? liveRow.timer.value : ""
                      color: liveRow.timer && liveRow.timer.past ? root.toneColor(liveRow.view.tone) : root.fg
                      font.pixelSize: Style.font.title
                      font.bold: true
                    }
                  }
                }
                PlainText {
                  width: parent.width
                  visible: text !== ""
                  text: liveRow.view.text
                  elide: Text.ElideRight
                  font.pixelSize: Style.font.bodySmall
                  opacity: 0.8
                }
                PlainText {
                  width: parent.width
                  visible: text !== ""
                  text: liveRow.view.context
                  elide: Text.ElideRight
                  font.pixelSize: Style.font.bodySmall
                  opacity: 0.6
                }

                // Earlier / Next switch the shown choice; a server action goes to the add-on; Stop ends it.
                Flow {
                  width: parent.width
                  spacing: Style.space(6)
                  topPadding: Style.space(4)
                  visible: liveRow.view.ended || liveRow.modelData.actions.length > 0

                  Repeater {
                    model: liveRow.view.ended ? [] : liveRow.modelData.actions
                    delegate: Button {
                      required property var modelData
                      readonly property int dir: modelData.kind === "next" ? 1 : modelData.kind === "prev" ? -1 : 0
                      bordered: true
                      selected: modelData.kind === "server"
                      enabled: !liveRow.busy && (dir === 0 || Dana.liveStep(liveRow.modelData, liveRow.view.key, dir) !== "")
                      opacity: enabled ? 1 : 0.4
                      text: modelData.label + (liveRow.isTop && dir > 0 ? "  n" : liveRow.isTop && dir < 0 ? "  p" : "")
                      onClicked: {
                        if (dir !== 0) root.svc.liveSelect(liveRow.modelData, dir)
                        else if (modelData.kind === "stop") root.svc.liveStop(liveRow.modelData)
                        else root.svc.liveAct(liveRow.modelData, modelData.id)
                      }
                    }
                  }
                  Button {
                    visible: liveRow.view.ended
                    bordered: true
                    enabled: !liveRow.busy
                    text: strings.t("live.dismiss")
                    onClicked: root.svc.liveStop(liveRow.modelData)
                  }
                }
              }
            }
          }
        }

        // ---------- the conversation, when it needs a look ----------
        Row {
          id: convo
          visible: root.convoRow
          width: parent.width
          Button {
            width: parent.width
            leftAlign: true
            bordered: true
            hasCursor: root.cursor === 0
            selected: !!root.svc && root.svc.pending !== null
            iconText: String.fromCodePoint(0xF0AE2)
            text: !root.svc ? "" : root.svc.pending
              ? strings.t("panel.waiting").arg(root.svc.pending.title || strings.t("panel.waitingFallback"))
              : strings.t("panel.working").arg(Dana.oneLine(root.svc.lastPrompt, 60) || "…")
            onClicked: root.ask({})
          }
        }

        // ---------- Now ----------
        PlainText {
          visible: root.ready && root.waiting.length > 0
          text: strings.tn("panel.needsYou", root.waiting.length).arg(Commons.I18n.formatNumber(root.waiting.length, 0)).toUpperCase()
          font.pixelSize: Style.font.caption
          font.bold: true
          font.letterSpacing: 1.2
          opacity: 0.6
        }

        Column {
          width: parent.width
          spacing: Style.space(4)
          visible: root.ready

          Repeater {
            model: root.items
            delegate: Rectangle {
              id: row
              required property var modelData
              required property int index
              readonly property bool current: root.itemIndex === index
              width: column.width
              height: rowColumn.implicitHeight + Style.space(16)
              radius: root.smallRadius
              // Hover only tints the card: moving the pointer never changes a
              // card's height, so nothing shifts under it. The keyboard cursor
              // or a click picks the card whose actions show.
              color: current || rowMouse.containsMouse ? Style.hoverFill : "transparent"
              border.width: current ? Style.hoverBorderWidth : 0
              border.color: Style.hoverBorderColor

              MouseArea {
                id: rowMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: row.current ? Qt.ArrowCursor : Qt.PointingHandCursor
                onClicked: root.cursor = row.index + (root.convoRow ? 1 : 0)
              }

              Column {
                id: rowColumn
                x: Style.space(10)
                y: Style.space(8)
                width: parent.width - Style.space(20)
                spacing: Style.space(4)

                PlainText {
                  width: parent.width
                  text: row.modelData.title
                  wrapMode: Text.Wrap
                  maximumLineCount: 2
                  elide: Text.ElideRight
                  font.bold: true
                }
                PlainText {
                  width: parent.width
                  visible: text !== ""
                  text: [row.modelData.source, row.modelData.why].filter(function(s) { return s !== "" }).join(" · ")
                  elide: Text.ElideRight
                  font.pixelSize: Style.font.bodySmall
                  opacity: 0.65
                }

                // Actions show on the current card only, so the list stays calm.
                Flow {
                  visible: row.current
                  width: parent.width
                  spacing: Style.space(6)
                  topPadding: Style.space(4)

                  Button {
                    visible: !!row.modelData.primary
                    bordered: true
                    selected: true
                    text: row.modelData.primary ? row.modelData.primary.label + "  ↵" : ""
                    onClicked: root.activate(row.modelData, row.modelData.primary)
                  }
                  Repeater {
                    model: row.modelData.secondary.filter(function(a) { return !a.client })
                    delegate: Button {
                      bordered: true
                      text: modelData.label + (modelData.action === "dismiss" ? "  x" : modelData.action === "snooze" && Dana.secondaryOf(row.modelData, "snooze") === modelData ? "  s" : "")
                      onClicked: root.svc.act(row.modelData, modelData)
                    }
                  }
                }
              }
            }
          }
        }

        PlainText {
          visible: root.ready && root.waiting.length === 0 && !root.showRest
          width: parent.width
          wrapMode: Text.Wrap
          opacity: 0.6
          text: !root.svc ? "" : root.svc.nowErrorKind ? strings.t("error." + root.svc.nowErrorKind)
            : root.svc.now ? strings.t("panel.empty") : strings.t("panel.loading")
        }

        Button {
          visible: root.ready && root.rest.length > 0
          text: (root.showRest ? strings.t("panel.hideRest")
            : strings.tn("panel.canWait", root.rest.length).arg(Commons.I18n.formatNumber(root.rest.length, 0))) + "  m"
          onClicked: root.showRest = !root.showRest
        }

        // ---------- ahead today ----------
        PanelSeparator { width: parent.width; visible: root.ready && root.ahead.length > 0 }

        Repeater {
          model: root.ready ? root.ahead : []
          delegate: Column {
            required property var modelData
            width: column.width
            PlainText {
              width: parent.width
              text: modelData.when || strings.t("panel.anytime")
              elide: Text.ElideRight
              font.pixelSize: Style.font.bodySmall
              opacity: 0.65
            }
            PlainText {
              width: parent.width
              text: modelData.title + (modelData.more > 0 ? "  +" + Commons.I18n.formatNumber(modelData.more, 0) : "")
              elide: Text.ElideRight
            }
          }
        }

        // ---------- what just happened ----------
        Item {
          visible: !!root.svc && root.svc.toastText !== ""
          width: parent.width
          height: Math.max(toastLabel.implicitHeight, undoButton.implicitHeight)

          PlainText {
            id: toastLabel
            anchors.left: parent.left
            anchors.right: undoButton.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            color: root.svc && root.svc.toastError ? Commons.Color.urgent : root.fg
            text: root.svc ? root.svc.toastText : ""
          }
          Button {
            id: undoButton
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: !!root.svc && root.svc.toastUndo !== ""
            bordered: true
            text: strings.t("panel.undo") + "  u"
            onClicked: root.svc.undo()
          }
        }

        PanelSeparator { width: parent.width; visible: root.ready }

        // ---------- footer ----------
        Item {
          visible: root.ready
          width: parent.width
          height: askButton.implicitHeight

          Button {
            id: askButton
            anchors.left: parent.left
            bordered: true
            iconText: String.fromCodePoint(0xF0AE2)
            text: strings.t("panel.ask") + "  a"
            onClicked: root.ask({})
          }
          PlainText {
            anchors.right: parent.right
            anchors.left: askButton.right
            anchors.leftMargin: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideLeft
            font.pixelSize: Style.font.bodySmall
            opacity: 0.6
            visible: !!root.svc && !!root.svc.now && root.svc.now.notifications.total > 0
            text: !root.svc || !root.svc.now ? ""
              : strings.tn("panel.notifications", root.svc.now.notifications.total).arg(Commons.I18n.formatNumber(root.svc.now.notifications.total, 0))
          }
        }
      }
    }
  }

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }
}
