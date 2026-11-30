import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "StudioModel.js" as StudioModel

BarWidget {
  id: root
  moduleName: "omarchy.studio"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property bool popupOpen: false
  property bool actionBusy: false
  property string lastError: ""

  property var graphTelemetry: ({ available: false, quantum: null, rate: null, latencyMs: null, dspLoad: null, governor: "" })
  property var watchTelemetry: ({ available: false, quantum: null, rate: null, latencyMs: null, dspLoad: null, xruns: null, driverName: "" })
  property var sessionData: ({ available: false, sessionState: "off", preset: "", driftCount: 0, pausedItems: [], whitelistedItems: [] })

  readonly property var mergedTelemetry: StudioModel.mergeTelemetry(root.graphTelemetry, root.watchTelemetry)
  readonly property string sessionState: root.sessionData.sessionState || "off"
  readonly property string severity: StudioModel.severityState(
    root.sessionState,
    root.sessionData.driftCount || 0,
    root.mergedTelemetry.dspLoad,
    root.mergedTelemetry.xruns
  )
  readonly property bool isVertical: root.bar ? root.bar.vertical : false

  function close() {
    root.popupOpen = false
  }

  function barLabelText() {
    var glyph = "󰙽"
    if (root.isVertical) return glyph
    if (root.sessionState === "stale") {
      return glyph + " " + strings.t("bar.stale")
    }
    if (root.mergedTelemetry.latencyMs !== null && root.mergedTelemetry.latencyMs !== undefined) {
      var ms = Commons.I18n.formatNumber(Number(root.mergedTelemetry.latencyMs), 1)
      return glyph + " " + strings.t("bar.latencyMs").arg(ms)
    }
    if (root.sessionState === "off") {
      return glyph + " " + strings.t("bar.off")
    }
    return glyph
  }

  function barTooltipText() {
    var stateText = root.sessionData.available
      ? (root.sessionState === "on" ? strings.t("session.state.on")
        : (root.sessionState === "stale" ? strings.t("session.state.stale") : strings.t("session.state.off")))
      : strings.t("session.state.unavailable")
    var latencyText = (root.mergedTelemetry.latencyMs !== null && root.mergedTelemetry.latencyMs !== undefined)
      ? strings.t("bar.latencyMs").arg(Commons.I18n.formatNumber(Number(root.mergedTelemetry.latencyMs), 2))
      : strings.t("value.none")
    var xrunsText = (root.mergedTelemetry.xruns !== null && root.mergedTelemetry.xruns !== undefined)
      ? Commons.I18n.formatNumber(root.mergedTelemetry.xruns, 0)
      : strings.t("value.none")
    var pausedCountText = Commons.I18n.formatNumber(root.sessionData.pausedItems.length, 0)
    var raw = strings.t("tooltip.summary")
      .arg(stateText)
      .arg(latencyText)
      .arg(xrunsText)
      .arg(pausedCountText)
    return StudioModel.sanitizePlainText(raw, 160)
  }

  function refreshGraph() {
    if (!graphProc.running) graphProc.running = true
  }

  function refreshWatch() {
    if (!watchProc.running) watchProc.running = true
  }

  function refreshSession() {
    if (!sessionStatusProc.running) sessionStatusProc.running = true
  }

  function refreshAll() {
    refreshGraph()
    refreshWatch()
    refreshSession()
  }

  function runSessionAction(argv) {
    if (root.actionBusy || actionProc.running) return
    root.lastError = ""
    root.actionBusy = true
    actionProc.command = argv
    actionProc.running = true
  }

  function toggleSession() {
    var cmd = (root.sessionState === "on" || root.sessionState === "stale") ? "off" : "on"
    runSessionAction(["omarchy-studio-session", cmd])
  }

  function unpauseItem(itemId) {
    var safeId = StudioModel.validateActionId(itemId)
    if (safeId === "") {
      root.lastError = strings.t("error.invalidItem")
      return
    }
    runSessionAction(["omarchy-studio-session", "unpause", safeId])
  }

  function whitelistAddItem(itemId) {
    var safeId = StudioModel.validateActionId(itemId)
    if (safeId === "") {
      root.lastError = strings.t("error.invalidItem")
      return
    }
    runSessionAction(["omarchy-studio-session", "whitelist", "add", safeId])
  }

  function whitelistRemoveItem(itemId) {
    var safeId = StudioModel.validateActionId(itemId)
    if (safeId === "") {
      root.lastError = strings.t("error.invalidItem")
      return
    }
    runSessionAction(["omarchy-studio-session", "whitelist", "remove", safeId])
  }

  onPopupOpenChanged: {
    if (popupOpen) root.refreshAll()
  }

  Component.onCompleted: root.refreshAll()

  Component.onDestruction: {
    graphProc.running = false
    watchProc.running = false
    sessionStatusProc.running = false
    actionProc.running = false
  }

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  Timer {
    id: pollTimer
    interval: root.popupOpen ? 5000 : 15000
    repeat: true
    running: root.visible
    onTriggered: root.refreshAll()
  }

  Process {
    id: graphProc
    command: ["omarchy-studio", "status", "--graph", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var parsed = StudioModel.parseJsonSafe(text)
        if (parsed) root.graphTelemetry = StudioModel.extractGraphTelemetry(parsed)
      }
    }
    onExited: function(exitCode) {
      if (exitCode !== 0) {
        root.graphTelemetry = StudioModel.extractGraphTelemetry(null)
      }
    }
  }

  Process {
    id: watchProc
    command: ["pw-err-watch", "--once", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var parsed = StudioModel.parseJsonSafe(text)
        if (parsed) root.watchTelemetry = StudioModel.extractWatchTelemetry(parsed)
      }
    }
    onExited: function(exitCode) {
      if (exitCode !== 0) {
        root.watchTelemetry = StudioModel.extractWatchTelemetry(null)
      }
    }
  }

  Process {
    id: sessionStatusProc
    command: ["omarchy-studio-session", "status", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var parsed = StudioModel.parseJsonSafe(text)
        if (parsed) root.sessionData = StudioModel.extractSessionStatus(parsed)
      }
    }
    onExited: function(exitCode) {
      if (exitCode !== 0) {
        root.sessionData = StudioModel.extractSessionStatus(null)
      }
    }
  }

  Process {
    id: actionProc
    stdout: StdioCollector { waitForEnd: true }
    stderr: StdioCollector {
      id: actionErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      root.actionBusy = false
      if (exitCode !== 0) {
        var detail = StudioModel.sanitizePlainText(actionErr.text, 120)
        root.lastError = detail !== ""
          ? detail
          : strings.t("error.actionFailed").arg(Commons.I18n.formatNumber(exitCode, 0))
      } else {
        root.lastError = ""
      }
      root.refreshAll()
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.barLabelText()
    tooltipText: root.barTooltipText()
    active: root.severity === "urgent"
    foreground: root.severity === "warning"
      ? Commons.Color.warning
      : (root.sessionState === "on" ? Commons.Color.accent : (root.bar ? root.bar.barForeground : Commons.Color.foreground))
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.refreshAll()
      } else {
        root.popupOpen = !root.popupOpen
      }
    }
  }

  StudioPopup {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    strings: strings

    sessionState: root.sessionState
    sessionPreset: root.sessionData.preset || ""
    sessionAvailable: root.sessionData.available
    actionBusy: root.actionBusy
    lastError: root.lastError

    quantum: root.mergedTelemetry.quantum
    sampleRate: root.mergedTelemetry.rate
    latencyMs: root.mergedTelemetry.latencyMs
    dspLoad: root.mergedTelemetry.dspLoad
    xruns: root.mergedTelemetry.xruns

    pausedItems: root.sessionData.pausedItems
    whitelistedItems: root.sessionData.whitelistedItems

    onRefreshRequested: root.refreshAll()
    onToggleSessionRequested: root.toggleSession()
    onUnpauseRequested: function(itemId) { root.unpauseItem(itemId) }
    onWhitelistAddRequested: function(itemId) { root.whitelistAddItem(itemId) }
    onWhitelistRemoveRequested: function(itemId) { root.whitelistRemoveItem(itemId) }
  }
}
