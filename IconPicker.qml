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
  spacing: Style.space(4)

  function closeThemePicker() {
    themePickerOpen = false
    rescanQueued = false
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
          root.themeStatus = root.themeIcons.length + " theme icons"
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
      placeholderText: "Icon name or absolute local path"
    }
    Button {
      id: browse
      text: "Image…"
      focusable: true
      onClicked: picker.open()
    }
    Button {
      id: themeBtn
      text: root.themePickerOpen ? "Hide icons" : "Theme…"
      focusable: true
      onClicked: {
        root.themePickerOpen = !root.themePickerOpen
        if (root.themePickerOpen) root.loadThemeIcons()
      }
    }
    Button {
      id: resetBtn
      text: "Reset"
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
        placeholderText: "Filter installed theme icons"
        onAccepted: root.loadThemeIcons()
      }
      Button {
        id: scanBtn
        text: "Search"
        focusable: true
        onClicked: root.loadThemeIcons()
      }
    }

    Text {
      width: parent.width
      textFormat: Text.PlainText
      text: root.themeStatus
      color: Commons.Color.popups.text
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }

    ListView {
      width: parent.width
      height: Style.space(130)
      clip: true
      model: root.themeIcons
      delegate: Button {
        required property var modelData
        width: ListView.view.width
        text: String(modelData.name)
        leftAlign: true
        focusable: true
        Image {
          width: Style.space(18)
          height: Style.space(18)
          anchors.right: parent.right
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          asynchronous: true
          fillMode: Image.PreserveAspectFit
          source: modelData.path ? ("file://" + encodeURIComponent(String(modelData.path)).replace(/%2F/g, "/")) : ""
        }
        onClicked: {
          field.text = String(modelData.name)
          root.themePickerOpen = false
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
