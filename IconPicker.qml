import QtQuick
import QtQuick.Dialogs
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A desktop-entry icon name or an absolute local image path. No URLs or
// network requests are performed; picking a file does not copy or delete it.
Column {
  id: root
  property alias text: field.text
  property string originalIcon: ""
  readonly property bool dialogOpen: picker.visible
  property bool themePickerOpen: false
  property bool rescanQueued: false
  property var themeIcons: []
  property string themeStatus: ""
  property int themeCursorIndex: -1
  spacing: Style.space(4)

  function closeThemePicker(restoreFocus) {
    themePickerOpen = false
    rescanQueued = false
    if (restoreFocus && root.visible) {
      Qt.callLater(function() { if (root.visible) field.forceActiveFocus() })
    }
  }

  function selectThemeIcon(name) {
    field.text = String(name || "")
    closeThemePicker(true)
  }

  function moveThemeCursor(delta) {
    var count = root.themeIcons ? root.themeIcons.length : 0
    if (count === 0) {
      root.themeCursorIndex = -1
      return
    }
    var cur = root.themeCursorIndex
    if (cur < 0 || cur >= count) cur = 0
    else cur = Math.max(0, Math.min(count - 1, cur + delta))
    root.themeCursorIndex = cur
    themePointerGate.reset()
    themeIconGrid.positionViewAtIndex(cur, GridView.Contain)
  }

  function previewSource(value) {
    var s = String(value || "")
    if (s.startsWith("/") && !s.startsWith("//"))
      return "file://" + encodeURIComponent(s).replace(/%2F/g, "/")
    if (/^[A-Za-z0-9_.-]+$/.test(s) && s.indexOf("..") < 0)
      return Quickshell.iconPath(s, true)
    return ""
  }

  function loadThemeIcons() {
    if (iconProcess.running) {
      rescanQueued = true
      return
    }
    rescanQueued = false
    themeStatus = "Searching installed icons…"
    iconProcess.command = [
      "python3",
      decodeURIComponent(String(Qt.resolvedUrl("backend/launcher.py")).replace(/^file:\/\//, "")),
      "icons"
    ]
    iconProcess.stdinEnabled = true
    iconProcess.running = true
  }

  Process {
    id: iconProcess
    onStarted: {
      write(JSON.stringify({ query: themeFilter.text, limit: 60 }))
      stdinEnabled = false
    }
    stdout: StdioCollector { id: iconOutput; waitForEnd: true }
    stderr: StdioCollector { id: iconErrors; waitForEnd: true }
    onExited: function(code) {
      try {
        var result = JSON.parse(iconOutput.text)
        if (code !== 0 || result.error) {
          root.themeStatus = String(result.error || iconErrors.text || "Icon scan failed")
        } else {
          root.themeIcons = result.icons || []
          root.themeCursorIndex = root.themeIcons.length > 0 ? 0 : -1
          root.themeStatus = root.themeIcons.length + " theme icons"
          themePointerGate.reset()
        }
      } catch (e) {
        root.themeStatus = "Icon scan error: " + String(iconErrors.text || e)
      }
      if (root.rescanQueued) {
        root.rescanQueued = false
        Qt.callLater(root.loadThemeIcons)
      }
    }
  }

  Row {
    width: parent.width
    spacing: Style.space(6)
    TextField {
      id: field
      width: Math.max(0, parent.width - browse.implicitWidth - themeBtn.implicitWidth - resetBtn.implicitWidth - parent.spacing * 3)
      foreground: Commons.Color.popups.text
      placeholderText: "Icon name or absolute local path"
    }
    Button {
      id: browse
      text: "Image…"
      foreground: Commons.Color.popups.text
      focusable: true
      onClicked: picker.open()
    }
    Button {
      id: themeBtn
      text: root.themePickerOpen ? "Hide icons" : "Theme…"
      foreground: Commons.Color.popups.text
      focusable: true
      onClicked: {
        if (root.themePickerOpen) {
          root.closeThemePicker(false)
        } else {
          root.themePickerOpen = true
          root.loadThemeIcons()
        }
      }
    }
    Button {
      id: resetBtn
      text: "Reset"
      foreground: Commons.Color.popups.text
      enabled: field.text !== root.originalIcon
      focusable: true
      onClicked: field.text = root.originalIcon
    }
  }

  Row {
    spacing: Style.space(8)
    Image {
      id: preview
      width: Style.space(36)
      height: Style.space(36)
      sourceSize.width: 72
      sourceSize.height: 72
      asynchronous: true
      fillMode: Image.PreserveAspectFit
      source: root.previewSource(field.text)
    }
    Text {
      textFormat: Text.PlainText
      anchors.verticalCenter: parent.verticalCenter
      text: field.text === "" ? "No icon selected" :
        (preview.status === Image.Ready ? "Icon preview" :
         preview.status === Image.Loading ? "Loading preview…" : "Preview unavailable")
      color: Commons.Color.popups.text
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
  }

  Column {
    width: parent.width
    visible: root.themePickerOpen
    spacing: Style.space(4)

    Row {
      width: parent.width
      spacing: Style.space(6)
      TextField {
        id: themeFilter
        width: Math.max(0, parent.width - scanBtn.implicitWidth - parent.spacing)
        foreground: Commons.Color.popups.text
        placeholderText: "Filter installed theme icons"
        onAccepted: root.loadThemeIcons()
      }
      Button {
        id: scanBtn
        text: "Search"
        foreground: Commons.Color.popups.text
        focusable: true
        onClicked: root.loadThemeIcons()
      }
    }

    Text {
      textFormat: Text.PlainText
      width: parent.width
      text: root.themeStatus
      color: Commons.Color.popups.text
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }

    PointerMoveGate {
      id: themePointerGate
      referenceItem: themeIconGrid
    }

    GridView {
      id: themeIconGrid
      width: parent.width
      readonly property int columns: Math.max(1, Math.floor(width / Style.space(116)))
      cellWidth: Math.max(Style.space(64), Math.floor(width / columns))
      cellHeight: Style.space(68)
      height: cellHeight * 3
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      activeFocusOnTab: root.themePickerOpen && root.themeIcons.length > 0
      model: root.themePickerOpen ? root.themeIcons : []

      Keys.priority: Keys.BeforeItem
      Keys.onPressed: function(event) {
        var dir = Util.readingKey(event, false)
        if (dir === Qt.Key_Left) {
          root.moveThemeCursor(-1)
          event.accepted = true
        } else if (dir === Qt.Key_Right) {
          root.moveThemeCursor(1)
          event.accepted = true
        } else if (event.key === Qt.Key_Up) {
          root.moveThemeCursor(-themeIconGrid.columns)
          event.accepted = true
        } else if (event.key === Qt.Key_Down) {
          root.moveThemeCursor(themeIconGrid.columns)
          event.accepted = true
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
          if (root.themeCursorIndex >= 0 && root.themeCursorIndex < root.themeIcons.length) {
            root.selectThemeIcon(root.themeIcons[root.themeCursorIndex].name)
          }
          event.accepted = true
        }
      }

      delegate: Item {
        id: themeCell
        required property int index
        required property var modelData
        width: themeIconGrid.cellWidth
        height: themeIconGrid.cellHeight

        CursorSurface {
          id: themeCard
          anchors.fill: parent
          anchors.margins: Style.space(2)
          clip: true
          bordered: true
          foreground: Commons.Color.popups.text
          hasCursor: themeCell.index === root.themeCursorIndex
          current: themeIconGrid.activeFocus && themeCell.index === root.themeCursorIndex
          scale: themeCellMouse.pressed ? 0.97 : 1

          Behavior on scale {
            NumberAnimation {
              duration: Style.duration(160)
              easing.type: Easing.Bezier
              easing.bezierCurve: Style.easeOut
            }
          }

          PanelToolTip {
            visible: root.themePickerOpen && themeCellMouse.containsMouse
            text: String(themeCell.modelData.name || "").replace(/[\r\n\t\u202A-\u202E\u2066-\u2069]/g, " ")
          }

          Column {
            anchors.fill: parent
            anchors.margins: Style.space(6)
            spacing: Style.space(4)

            Item {
              anchors.horizontalCenter: parent.horizontalCenter
              width: Style.space(28)
              height: Style.space(28)

              Image {
                id: themeThumb
                anchors.fill: parent
                sourceSize.width: 56
                sourceSize.height: 56
                asynchronous: true
                smooth: true
                mipmap: true
                fillMode: Image.PreserveAspectFit
                source: themeCell.modelData.path ? ("file://" + encodeURIComponent(String(themeCell.modelData.path)).replace(/%2F/g, "/")) : ""
                visible: status === Image.Ready
              }

              Text {
                textFormat: Text.PlainText
                anchors.centerIn: parent
                visible: themeThumb.status !== Image.Ready
                text: "󰀻"
                color: Commons.Color.popups.text
                opacity: 0.45
                font.family: Style.font.family
                font.pixelSize: Style.space(18)
              }
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              text: String(themeCell.modelData.name || "").replace(/[\r\n\t\u202A-\u202E\u2066-\u2069]/g, " ")
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              horizontalAlignment: Text.AlignHCenter
              elide: Text.ElideRight
            }
          }

          MouseArea {
            id: themeCellMouse
            anchors.fill: parent
            scale: 1 / themeCard.scale
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onPositionChanged: function(mouse) {
              if (themePointerGate.moved(themeCell, mouse)) {
                root.themeCursorIndex = themeCell.index
              }
            }
            onClicked: {
              root.themeCursorIndex = themeCell.index
              root.selectThemeIcon(themeCell.modelData.name)
            }
          }
        }
      }
    }
  }

  FileDialog {
    id: picker
    title: "Choose a local icon"
    nameFilters: ["Images (*.png *.svg *.jpg *.jpeg *.webp *.xpm)", "All files (*)"]
    onAccepted: {
      const url = String(selectedFile)
      if (url.startsWith("file:///")) {
        try { field.text = decodeURIComponent(url.substring(7)) } catch (e) { }
      }
    }
  }
}
