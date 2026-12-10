import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Themed single-select dropdown with titled sections.
//
// Local to this plugin (the shared qs.Ui Dropdown has no header rows), so the
// grouping ships with the plugin rather than depending on a shell change.
//
// `options` accepts plain { value, label } rows plus { header: true, label }
// section rows. Header rows render dimmed and non-selectable; keyboard/mouse
// selection walks straight past them. Everything else matches qs.Ui.Dropdown,
// which this file is derived from.
Item {
  id: root

  property string label: ""
  property string value: ""
  property var options: []

  property color foreground: Commons.Color.popups.text
  property color background: Commons.Color.popups.background
  property color popupBorder: Commons.Color.popups.border
  property color accent: Commons.Color.accent
  readonly property var popupBorderSpec: Border.localOrSurfaceSpec("popups", "border", popupBorder, Commons.Color.popups.border, Style.normalBorderWidth)
  property string fontFamily: Style.font.family
  property int rowHeight: Style.spacing.controlHeight
  property int popupRowHeight: Style.spacing.popupRowHeight
  property bool showLabel: true

  property bool hasCursor: false

  readonly property bool popupOpen: popup.opened
  function open() { popup.open() }
  function close() { popup.close() }
  function toggle() { popup.opened ? popup.close() : popup.open() }

  signal changed(string value)
  signal hovered(bool isHovered)

  function isHeader(o) {
    return o && typeof o === "object" && o.header === true
  }
  function optionValue(o) {
    if (isHeader(o)) return ""
    return (o && typeof o === "object") ? String(o.value) : String(o)
  }
  function optionLabel(o) {
    return (o && typeof o === "object") ? String(o.label) : String(o)
  }
  function currentLabel() {
    for (var i = 0; i < options.length; i++) {
      if (!isHeader(options[i]) && optionValue(options[i]) === value) return optionLabel(options[i])
    }
    return value
  }

  implicitWidth: Style.spacing.dropdownWidth
  implicitHeight: showLabel && label !== "" ? rowHeight + Style.spacing.huge : rowHeight

  PointerMoveGate {
    id: pointerGate
    referenceItem: optionList
  }

  Column {
    anchors.fill: parent
    spacing: Style.spacing.labelGap

    Text {
      textFormat: Text.PlainText
      visible: root.showLabel && root.label !== ""
      text: root.label
      color: Qt.darker(root.foreground, 1.4)
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
      font.bold: true
    }

    BorderSurface {
      id: trigger
      width: parent.width
      height: root.rowHeight
      radius: Style.cornerRadius

      readonly property bool _focused: trigger.activeFocus
      readonly property bool _hot: triggerHover.hovered || root.hasCursor
      readonly property var _borderSpec: Border.controlSpec(trigger._focused ? "focus" : (trigger._hot ? "hover-cursor" : "normal"), root.foreground, root.accent)

      color: Style.controlFill(trigger._focused, trigger._hot, root.foreground, root.accent)
      borderSpec: _borderSpec

      activeFocusOnTab: true

      HoverHandler {
        id: triggerHover
        onHoveredChanged: root.hovered(hovered)
      }

      Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter
            || event.key === Qt.Key_Space || event.key === Qt.Key_Down || event.text === "j") {
          popup.opened ? popup.close() : popup.open()
          event.accepted = true
        } else if (event.key === Qt.Key_Escape && popup.opened) {
          popup.close(); event.accepted = true
        }
      }

      Text {
        textFormat: Text.PlainText
        anchors.left: parent.left
        anchors.right: chevron.left
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: trigger.borderLeft + Style.spacing.controlPaddingX
        anchors.rightMargin: trigger.borderRight + Style.spacing.md
        text: root.currentLabel()
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        elide: Text.ElideRight
      }

      Text {
        id: chevron
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.rightMargin: trigger.borderRight + Style.spacing.controlGap
        text: "󰅀"
        color: Qt.darker(root.foreground, 1.2)
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }

      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
          trigger.forceActiveFocus()
          popup.opened ? popup.close() : popup.open()
        }
      }

      Popup {
        id: popup
        x: 0
        y: trigger.height + Style.spacing.xxs
        closePolicy: Popup.CloseOnPressOutsideParent | Popup.CloseOnEscape
        width: trigger.width
        implicitHeight: Math.min(root.options.length * root.popupRowHeight + Math.max(0, root.options.length - 1) * Style.spacing.labelGap,
                                 root.popupRowHeight * 8 + 7 * Style.spacing.labelGap)
                        + topPadding + bottomPadding
        padding: Style.spacing.hairline
        leftPadding: Border.left(root.popupBorderSpec) + Style.spacing.hairline
        rightPadding: Border.right(root.popupBorderSpec) + Style.spacing.hairline
        topPadding: Border.top(root.popupBorderSpec) + Style.spacing.hairline
        bottomPadding: Border.bottom(root.popupBorderSpec) + Style.spacing.hairline
        focus: true

        background: BorderSurface {
          color: root.background
          borderSpec: root.popupBorderSpec
          radius: Style.cornerRadius
        }

        onOpened: {
          pointerGate.reset()
          optionList.currentIndex = optionList.indexOfValue(root.value)
          if (optionList.currentIndex < 0) optionList.currentIndex = 0
          if (root.isHeader(root.options[optionList.currentIndex]))
            optionList.currentIndex = optionList.nextSelectable(-1)
          optionList.forceActiveFocus()
        }

        contentItem: ListView {
          id: optionList
          spacing: Style.spacing.labelGap

          Keys.priority: Keys.BeforeItem
          Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Escape) { popup.close(); event.accepted = true }
            else if (event.key === Qt.Key_Down || event.text === "j") {
              pointerGate.reset()
              optionList.currentIndex = optionList.nextSelectable(optionList.currentIndex)
              event.accepted = true
            } else if (event.key === Qt.Key_Up || event.text === "k") {
              pointerGate.reset()
              optionList.currentIndex = optionList.prevSelectable(optionList.currentIndex)
              event.accepted = true
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
              if (root.isHeader(root.options[optionList.currentIndex]))
                optionList.currentIndex = optionList.nextSelectable(optionList.currentIndex)
              optionList.selectCurrent(); event.accepted = true
            }
          }
          implicitHeight: contentHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          model: root.options
          currentIndex: -1

          WheelScroll {
            flickable: optionList
            stepHeight: root.popupRowHeight
            gate: pointerGate
          }

          function indexOfValue(v) {
            for (var i = 0; i < root.options.length; i++)
              if (!root.isHeader(root.options[i]) && root.optionValue(root.options[i]) === v) return i
            return -1
          }

          function nextSelectable(from) {
            for (var i = from + 1; i < root.options.length; i++)
              if (!root.isHeader(root.options[i])) return i
            return from < 0 ? -1 : from
          }

          function prevSelectable(from) {
            for (var i = from - 1; i >= 0; i--)
              if (!root.isHeader(root.options[i])) return i
            return from
          }

          function selectCurrent() {
            if (currentIndex < 0 || currentIndex >= root.options.length) return
            if (root.isHeader(root.options[currentIndex])) {
              currentIndex = nextSelectable(currentIndex)
              if (currentIndex < 0 || currentIndex >= root.options.length) return
            }
            var v = root.optionValue(root.options[currentIndex])
            root.value = v
            root.changed(v)
            popup.close()
          }

          delegate: Item {
            id: optionRow
            required property var modelData
            required property int index
            width: optionList.width
            height: root.popupRowHeight

            readonly property bool header: root.isHeader(modelData)

            Rectangle {
              anchors.fill: parent
              color: header
                ? "transparent"
                : (index === optionList.currentIndex
                  ? Style.hoverFillFor(root.foreground, root.accent)
                  : "transparent")
            }

            Text {
              textFormat: Text.PlainText
              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.spacing.controlPaddingX
              anchors.rightMargin: Style.spacing.controlPaddingX
              text: root.optionLabel(modelData)
              color: header
                ? Qt.darker(root.foreground, 1.5)
                : (index === optionList.currentIndex ? Style.hoverStateColor(root.foreground, root.accent) : root.foreground)
              font.family: root.fontFamily
              font.pixelSize: header ? Style.font.caption : Style.font.body
              font.bold: header
              elide: Text.ElideRight
            }

            MouseArea {
              anchors.fill: parent
              enabled: !optionRow.header
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onPositionChanged: function(mouse) {
                if (pointerGate.moved(optionRow, mouse))
                  optionList.currentIndex = optionRow.index
              }
              onClicked: {
                optionList.currentIndex = optionRow.index
                optionList.selectCurrent()
              }
            }
          }
        }
      }
    }
  }
}
