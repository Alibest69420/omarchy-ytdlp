import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One row in the popup queue.
Item {
  id: root

  property var job: ({})
  property var panel: null
  property bool conflictsExpanded: true

  readonly property color fg: panel ? panel.foreground : Commons.Color.foreground
  readonly property color dim: panel ? panel.dim : Qt.darker(Commons.Color.foreground, 1.5)
  readonly property color accent: panel ? panel.accent : Commons.Color.accent
  readonly property color urgent: panel ? panel.urgent : Commons.Color.urgent
  readonly property string fontFamily: panel ? panel.fontFamily : Style.font.family
  readonly property bool active: job.status === "downloading" || job.status === "starting" || job.status === "processing"
  readonly property bool showBar: active || job.status === "done"
  readonly property real ratio: Math.max(0, Math.min(1, (Number(job.progress) || 0) / 100))

  // The conflicting destination files, listed by file name under the row
  // while the job waits for the user's decision.
  readonly property var conflictFiles: {
    var list = (job && job.conflicts) || []
    var names = []
    for (var i = 0; i < list.length; i++) names.push(String(list[i]).split("/").pop())
    return names
  }
  readonly property bool showConflictList: job.status === "confirming"
    && conflictsExpanded && conflictFiles.length > 0

  implicitHeight: Style.space(58) + (showConflictList ? conflictList.implicitHeight + Style.space(2) : 0)

  RowLayout {
    id: mainRow
    anchors {
      top: parent.top
      left: parent.left
      right: parent.right
      leftMargin: Style.space(4)
      rightMargin: Style.space(4)
    }
    height: Style.space(58)
    spacing: Style.space(8)

    Text {
      text: panel ? panel.statusIcon(job) : "󰇚"
      color: job.status === "error" ? root.urgent : job.status === "done" ? root.accent : root.fg
      font.family: root.fontFamily
      font.pixelSize: Style.font.icon
      Layout.alignment: Qt.AlignVCenter
    }

    ColumnLayout {
      Layout.fillWidth: true
      spacing: Style.space(2)

      Text {
        Layout.fillWidth: true
        text: root.job.title || root.job.url || ""
        color: root.fg
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        font.bold: root.active
        elide: Text.ElideRight
        textFormat: Text.PlainText
      }

      Text {
        Layout.fillWidth: true
        text: panel ? panel.jobStatusLine(root.job) : ""
        color: panel ? panel.statusColor(root.job) : root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
        textFormat: Text.PlainText
      }

      Item {
        Layout.fillWidth: true
        Layout.preferredHeight: Style.space(3)
        visible: root.showBar

        Rectangle {
          anchors.fill: parent
          radius: height / 2
          color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.14)
        }

        Rectangle {
          width: parent.width * root.ratio
          height: parent.height
          radius: height / 2
          color: root.accent
        }
      }
    }

    Row {
      spacing: Style.space(1)
      Layout.alignment: Qt.AlignVCenter

      PanelActionButton {
        visible: root.job.status === "confirming" && root.conflictFiles.length > 0
        iconText: root.conflictsExpanded ? "\uF0D7" : "\uF0DA"
        tooltipText: root.conflictsExpanded ? "Hide conflicting files" : "Show conflicting files"
        focusable: true
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: root.conflictsExpanded = !root.conflictsExpanded
      }

      PanelActionButton {
        visible: root.job.status === "confirming"
        iconText: "󰄬"
        tooltipText: "Continue (replace the existing files)"
        focusable: true
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: if (root.panel) root.panel.engine.resolveConflict(root.job.id, true)
      }

      PanelActionButton {
        visible: root.job.status === "confirming"
        iconText: "󰅖"
        tooltipText: "Stop (keep the existing files)"
        focusable: true
        hoverColor: root.urgent
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: if (root.panel) root.panel.engine.resolveConflict(root.job.id, false)
      }

      PanelActionButton {
        visible: root.job.status === "done"
        iconText: "󰉋"
        tooltipText: "Open folder"
        focusable: true
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: if (root.panel) root.panel.openDir(root.job.dir)
      }

      PanelActionButton {
        visible: root.job.status === "error" || root.job.status === "cancelled"
        iconText: "󰑐"
        tooltipText: "Retry"
        focusable: true
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: if (root.panel) root.panel.engine.retry(root.job.id)
      }

      PanelActionButton {
        visible: root.job.status === "queued" || root.job.status === "downloading"
          || root.job.status === "starting" || root.job.status === "processing"
          || root.job.status === "cancelling"
        iconText: "󰅖"
        tooltipText: "Cancel"
        focusable: true
        hoverColor: root.urgent
        foreground: root.fg
        fontFamily: root.fontFamily
        onClicked: if (root.panel) root.panel.engine.cancel(root.job.id)
      }
    }
  }

  // Dropdown list of the conflicting files: expanded by default while the
  // job waits, collapsible with the caret button in the row above.
  Column {
    id: conflictList
    visible: root.showConflictList
    anchors {
      top: mainRow.bottom
      topMargin: Style.space(2)
      left: parent.left
      leftMargin: Style.space(36)
      right: parent.right
      rightMargin: Style.space(4)
    }
    spacing: Style.space(2)

    Repeater {
      model: root.showConflictList ? root.conflictFiles : []
      delegate: Text {
        width: conflictList.width
        text: String(modelData)
        color: root.urgent
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
        textFormat: Text.PlainText
      }
    }
  }
}
