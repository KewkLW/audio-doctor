import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

PopupCard {
  id: popup

  required property var strings
  property string sessionState: "off"
  property string sessionPreset: ""
  property bool sessionAvailable: false
  property bool actionBusy: false
  property string lastError: ""

  property var quantum: null
  property var sampleRate: null
  property var latencyMs: null
  property var dspLoad: null
  property var xruns: null

  property var pausedItems: []
  property var whitelistedItems: []

  signal refreshRequested()
  signal toggleSessionRequested()
  signal unpauseRequested(string itemId)
  signal whitelistAddRequested(string itemId)
  signal whitelistRemoveRequested(string itemId)

  readonly property bool sessionActive: sessionState === "on"
  readonly property color mutedColor: Qt.darker(Commons.Color.popups.text, 1.45)

  function formatQuantum() {
    if (popup.quantum === null || popup.quantum === undefined) return popup.strings.t("value.none")
    return popup.strings.t("metric.quantumValue").arg(Commons.I18n.formatNumber(popup.quantum, 0))
  }

  function formatRate() {
    if (popup.sampleRate === null || popup.sampleRate === undefined) return popup.strings.t("value.none")
    var khz = Number(popup.sampleRate) / 1000.0
    var decimals = Math.abs(khz - Math.round(khz)) < 0.01 ? 0 : 1
    return popup.strings.t("metric.rateKhz").arg(Commons.I18n.formatNumber(khz, decimals))
  }

  function formatLatency() {
    if (popup.latencyMs === null || popup.latencyMs === undefined) return popup.strings.t("value.none")
    return popup.strings.t("metric.latencyMs").arg(Commons.I18n.formatNumber(Number(popup.latencyMs), 2))
  }

  function formatDspLoad() {
    if (popup.dspLoad === null || popup.dspLoad === undefined) return popup.strings.t("value.none")
    var pct = Number(popup.dspLoad) * 100.0
    return popup.strings.t("metric.dspLoadPct").arg(Commons.I18n.formatNumber(pct, 1))
  }

  function formatXruns() {
    if (popup.xruns === null || popup.xruns === undefined) return popup.strings.t("value.none")
    return Commons.I18n.formatNumber(popup.xruns, 0)
  }

  function sessionStateLabel() {
    if (!popup.sessionAvailable) return popup.strings.t("session.state.unavailable")
    if (popup.sessionState === "on") {
      if (popup.sessionPreset !== "") {
        return popup.strings.t("session.state.onPreset").arg(popup.sessionPreset)
      }
      return popup.strings.t("session.state.on")
    }
    if (popup.sessionState === "stale") return popup.strings.t("session.state.stale")
    return popup.strings.t("session.state.off")
  }

  contentWidth: popup.fittedContentWidth(Style.space(380))
  contentHeight: popup.fittedContentHeight(contentColumn.implicitHeight)

  ColumnLayout {
    id: contentColumn
    width: parent.width
    spacing: Style.space(8)

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)

      PlainText {
        Layout.fillWidth: true
        text: popup.strings.t("title")
        font.pixelSize: Style.font.subtitle
        font.bold: true
        elide: Text.ElideRight
      }

      Button {
        iconText: "󰑐"
        tooltipText: popup.strings.t("action.refresh")
        foreground: Commons.Color.popups.text
        horizontalPadding: Style.space(6)
        verticalPadding: Style.space(4)
        onClicked: popup.refreshRequested()
      }
    }

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(10)

      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(2)

        PlainText {
          Layout.fillWidth: true
          text: popup.strings.t("session.title")
          font.bold: true
          elide: Text.ElideRight
        }

        PlainText {
          Layout.fillWidth: true
          text: popup.sessionStateLabel()
          font.pixelSize: Style.font.caption
          color: popup.sessionState === "stale"
            ? Commons.Color.warning
            : (popup.sessionActive ? Commons.Color.accent : popup.mutedColor)
          elide: Text.ElideRight
        }
      }

      ToggleSwitch {
        checked: popup.sessionActive
        busy: popup.actionBusy
        foreground: Commons.Color.popups.text
        accent: Commons.Color.accent
        onToggled: popup.toggleSessionRequested()
      }
    }

    PanelSeparator {
      Layout.fillWidth: true
      foreground: Commons.Color.popups.text
    }

    PanelSectionHeader {
      Layout.fillWidth: true
      text: popup.strings.t("section.graph")
      foreground: Commons.Color.popups.text
    }

    GridLayout {
      Layout.fillWidth: true
      columns: 2
      columnSpacing: Style.space(12)
      rowSpacing: Style.space(4)

      PlainText {
        text: popup.strings.t("metric.quantum")
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
      PlainText {
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignRight
        text: popup.formatQuantum()
        font.pixelSize: Style.font.caption
      }

      PlainText {
        text: popup.strings.t("metric.rate")
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
      PlainText {
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignRight
        text: popup.formatRate()
        font.pixelSize: Style.font.caption
      }

      PlainText {
        text: popup.strings.t("metric.latency")
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
      PlainText {
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignRight
        text: popup.formatLatency()
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      PlainText {
        text: popup.strings.t("metric.dspLoad")
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
      PlainText {
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignRight
        text: popup.formatDspLoad()
        font.pixelSize: Style.font.caption
        color: (popup.dspLoad !== null && popup.dspLoad !== undefined && Number(popup.dspLoad) > 0.8)
          ? Commons.Color.warning
          : Commons.Color.popups.text
      }

      PlainText {
        text: popup.strings.t("metric.xruns")
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
      PlainText {
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignRight
        text: popup.formatXruns()
        font.pixelSize: Style.font.caption
        font.bold: popup.xruns !== null && popup.xruns !== undefined && Number(popup.xruns) > 0
        color: (popup.xruns !== null && popup.xruns !== undefined && Number(popup.xruns) > 0)
          ? Commons.Color.urgent
          : Commons.Color.popups.text
      }
    }

    PanelSeparator {
      Layout.fillWidth: true
      foreground: Commons.Color.popups.text
    }

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)

      PanelSectionHeader {
        Layout.fillWidth: true
        text: popup.strings.t("section.paused")
        foreground: Commons.Color.popups.text
      }

      PlainText {
        visible: popup.pausedItems.length > 0
        text: popup.strings.tn("paused.count", popup.pausedItems.length).arg(Commons.I18n.formatNumber(popup.pausedItems.length, 0))
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
    }

    PlainText {
      Layout.fillWidth: true
      visible: popup.pausedItems.length === 0
      text: popup.strings.t("paused.empty")
      color: popup.mutedColor
      font.pixelSize: Style.font.caption
    }

    Flickable {
      id: pausedListFlick
      Layout.fillWidth: true
      visible: popup.pausedItems.length > 0
      Layout.preferredHeight: Math.min(pausedListCol.implicitHeight, Style.space(180))
      contentWidth: width
      contentHeight: pausedListCol.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds

      ColumnLayout {
        id: pausedListCol
        width: pausedListFlick.width
        spacing: Style.space(6)

        Repeater {
          model: popup.pausedItems

          ColumnLayout {
            id: pausedRow
            required property var modelData
            Layout.fillWidth: true
            spacing: Style.space(4)

            ColumnLayout {
              Layout.fillWidth: true
              spacing: Style.space(1)

              PlainText {
                Layout.fillWidth: true
                text: pausedRow.modelData.label || ""
                font.pixelSize: Style.font.caption
                font.bold: true
                elide: Text.ElideRight
              }

              PlainText {
                Layout.fillWidth: true
                visible: (pausedRow.modelData.detail || "") !== ""
                text: pausedRow.modelData.detail || ""
                color: popup.mutedColor
                font.pixelSize: Style.font.caption
                elide: Text.ElideRight
              }
            }

            RowLayout {
              Layout.fillWidth: true
              spacing: Style.space(6)

              Button {
                bordered: true
                text: popup.strings.t("action.unpause")
                foreground: Commons.Color.popups.text
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: if (!popup.actionBusy) popup.unpauseRequested(pausedRow.modelData.id)
              }

              Button {
                bordered: true
                text: popup.strings.t("action.whitelistAdd")
                foreground: Commons.Color.popups.text
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: if (!popup.actionBusy) popup.whitelistAddRequested(pausedRow.modelData.id)
              }

              Item { Layout.fillWidth: true }
            }
          }
        }
      }
    }

    PanelSeparator {
      Layout.fillWidth: true
      foreground: Commons.Color.popups.text
    }

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)

      PanelSectionHeader {
        Layout.fillWidth: true
        text: popup.strings.t("section.whitelisted")
        foreground: Commons.Color.popups.text
      }

      PlainText {
        visible: popup.whitelistedItems.length > 0
        text: popup.strings.tn("whitelisted.count", popup.whitelistedItems.length).arg(Commons.I18n.formatNumber(popup.whitelistedItems.length, 0))
        color: popup.mutedColor
        font.pixelSize: Style.font.caption
      }
    }

    PlainText {
      Layout.fillWidth: true
      visible: popup.whitelistedItems.length === 0
      text: popup.strings.t("whitelisted.empty")
      color: popup.mutedColor
      font.pixelSize: Style.font.caption
    }

    Flickable {
      id: whitelistFlick
      Layout.fillWidth: true
      visible: popup.whitelistedItems.length > 0
      Layout.preferredHeight: Math.min(whitelistCol.implicitHeight, Style.space(140))
      contentWidth: width
      contentHeight: whitelistCol.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds

      ColumnLayout {
        id: whitelistCol
        width: whitelistFlick.width
        spacing: Style.space(4)

        Repeater {
          model: popup.whitelistedItems

          RowLayout {
            id: whitelistRow
            required property var modelData
            Layout.fillWidth: true
            spacing: Style.space(8)

            PlainText {
              Layout.fillWidth: true
              text: whitelistRow.modelData.label || ""
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
            }

            Button {
              bordered: true
              text: popup.strings.t("action.whitelistRemove")
              foreground: Commons.Color.popups.text
              fontSize: Style.font.caption
              horizontalPadding: Style.space(8)
              verticalPadding: Style.space(3)
              onClicked: if (!popup.actionBusy) popup.whitelistRemoveRequested(whitelistRow.modelData.id)
            }
          }
        }
      }
    }

    PlainText {
      Layout.fillWidth: true
      visible: popup.lastError !== ""
      text: popup.lastError
      color: Commons.Color.urgent
      font.pixelSize: Style.font.caption
      wrapMode: Text.Wrap
    }
  }
}
