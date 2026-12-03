import QtQuick
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root
  moduleName: "frostmute.oh-my-launch"
  manageIpc: false
  property var anchorItem: null
  property var hostWidget: null
  property var entries: []
  property var selected: null
  property string statusText: ""
  property string mode: "list"
  property string entriesView: "list"
  property string pendingAction: ""
  property string requestAction: ""
  property string requestBody: "{}"
  property bool preserveStatusOnRefresh: false
  property var uninstallPreview: null

  // Shortcut state
  property string shortcutRequestAction: ""
  property string shortcutRequestBody: "{}"
  property bool preserveShortcutStatusOnRefresh: false
  property var liveBindings: []
  property var ownedShortcuts: ({})
  property string fragmentPath: ""
  property bool fragmentSourced: false
  property bool legacyReplacement: false
  property var pendingConflicts: []
  property string pendingConflictChord: ""
  property bool capturingChord: false
  property string pendingShortcutChord: ""

  readonly property var filtered: entries.filter(function(e) {
    var q = search.text.toLowerCase()
    return String(e.name || "").toLowerCase().indexOf(q) >= 0 ||
      String(e.id || "").toLowerCase().indexOf(q) >= 0 ||
      String(e.provenance || "").toLowerCase().indexOf(q) >= 0
  })

  readonly property var entryOptions: [{ value: "@oh-my-launch", label: "Open Oh My Launch" }].concat(entries.filter(function(e) {
    return !e.error
  }).map(function(e) {
    return { value: e.id, label: String(e.name || e.id) + " (" + e.id + ")" }
  }))

  readonly property var ownedShortcutList: {
    var list = []
    var keys = Object.keys(ownedShortcuts || {}).sort()
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i]
      var item = ownedShortcuts[k]
      list.push({ chord: k, name: item.name, desktop_id: item.desktop_id, suspended: !!item.suspended })
    }
    return list
  }

  readonly property var filteredLiveBindings: (liveBindings || []).filter(function(b) {
    var q = shortcutSearch.text.toLowerCase()
    if (!q) return true
    return String(b.chord || "").toLowerCase().indexOf(q) >= 0 ||
      String(b.description || "").toLowerCase().indexOf(q) >= 0 ||
      String(b.dispatcher || "").toLowerCase().indexOf(q) >= 0 ||
      String(b.arg || "").toLowerCase().indexOf(q) >= 0
  })

  function resetTransientState() {
    confirm.opened = false
    pendingAction = ""
    capturingChord = false
    pendingShortcutChord = ""
    iconField.closeThemePicker()
  }

  onOpenedChanged: {
    if (!opened) resetTransientState()
  }

  function open() {
    resetTransientState()
    uninstallPreview = null
    selected = null
    mode = "list"
    controller.show()
    refresh()
  }

  function refresh(preserveStatus) {
    preserveStatusOnRefresh = !!preserveStatus
    invoke("list", {})
  }

  function refreshShortcuts(preserveStatus) {
    preserveShortcutStatusOnRefresh = !!preserveStatus
    invokeShortcut("list", {})
  }

  function invoke(action, body) {
    if (backend.running) { statusText = "Please wait for the current operation."; return }
    requestAction = action
    requestBody = JSON.stringify(body)
    if (!(action === "list" && preserveStatusOnRefresh)) {
      statusText = "Working…"
    }
    backend.command = ["python3", decodeURIComponent(String(Qt.resolvedUrl("backend/launcher.py")).replace(/^file:\/\//, "")), action]
    backend.stdinEnabled = true
    backend.running = true
  }

  function invokeShortcut(action, body) {
    if (shortcutBackend.running) { statusText = "Please wait for the shortcut operation."; return }
    shortcutRequestAction = action
    shortcutRequestBody = JSON.stringify(Object.assign({ action: action }, body || {}))
    if (!(action === "list" && preserveShortcutStatusOnRefresh)) {
      statusText = "Working…"
    }
    shortcutBackend.command = ["python3", decodeURIComponent(String(Qt.resolvedUrl("backend/shortcuts.py")).replace(/^file:\/\//, ""))]
    shortcutBackend.stdinEnabled = true
    shortcutBackend.running = true
  }

  function choose(entry) {
    selected = entry
    uninstallPreview = null
    iconField.closeThemePicker()
    nameField.text = entry.name || ""
    commentField.text = entry.comment || ""
    iconField.originalIcon = typeof entry.originalIcon === "string" ? entry.originalIcon : (entry.icon || "")
    iconField.text = entry.icon || ""
    execField.text = entry.exec || ""
    pathField.text = entry.workingDirectory || ""
    terminal.value = entry.terminal ? "yes" : "no"
    mode = "detail"
  }

  function entryMeta(entry) {
    if (!entry) return ""
    var parts = [String(entry.provenance || entry.source || "")]
    if ((entry.visibilityReasons || []).length) parts.push("hidden")
    if (entry.managed && !entry.owned) parts.push("conflict")
    else if (entry.owned) parts.push("managed")
    if (entry.ambiguous) parts.push("ambiguous")
    if (entry.error) parts.push("error")
    return parts.filter(function(part) { return part !== "" }).join("  ·  ")
  }

  function entrySummary(entry) {
    if (!entry) return ""
    var meta = entryMeta(entry)
    var title = String(entry.name || entry.id || "")
    return meta ? (title + "  ·  " + meta) : title
  }

  function openCreate() {
    selected = null
    uninstallPreview = null
    iconField.closeThemePicker()
    idField.text = ""
    nameField.text = ""
    commentField.text = ""
    iconField.originalIcon = ""
    iconField.text = ""
    pathField.text = ""
    targetField.text = ""
    argsField.text = ""
    kind.value = "application"
    terminal.value = "no"
    mode = "create"
  }

  function openShortcuts(entry) {
    capturingChord = false
    pendingConflicts = []
    pendingConflictChord = ""
    if (entry) {
      shortcutEntryPicker.value = entry.id
      shortcutDesktopField.text = entry.id
      shortcutNameField.text = entry.name || entry.id
    } else {
      shortcutEntryPicker.value = "@oh-my-launch"
      shortcutDesktopField.text = "@oh-my-launch"
      shortcutNameField.text = "Open Oh My Launch"
    }
    mode = "shortcuts"
    refreshShortcuts()
  }

  function createEntry() {
    var rawArgs = argsField.text === "" ? [] : argsField.text.split("\n").filter(function(line) { return line !== "" })
    invoke("create", {
      id: idField.text,
      name: nameField.text,
      comment: commentField.text,
      kind: kind.value,
      argv: rawArgs,
      target: targetField.text,
      icon: iconField.text,
      workingDirectory: pathField.text,
      terminal: kind.value === "tui" || terminal.value === "yes"
    })
  }

  function editEntry() {
    if (!selected) return
    var fields = {}
    if (nameField.text !== (selected.name || "")) fields.Name = nameField.text
    if (commentField.text !== (selected.comment || "")) fields.Comment = commentField.text
    if (iconField.text !== (selected.icon || "")) fields.Icon = iconField.text
    if (execField.text !== (selected.exec || "")) fields.Exec = execField.text
    if (pathField.text !== (selected.workingDirectory || "")) fields.Path = pathField.text
    if ((terminal.value === "yes") !== !!selected.terminal) fields.Terminal = terminal.value === "yes"
    if (Object.keys(fields).length === 0) { statusText = "No changes to save."; return }
    invoke("edit", { id: selected.id, token: selected.token, fields: fields })
  }

  function formatCapturedChord(event) {
    if (event.key === Qt.Key_Control || event.key === Qt.Key_Shift ||
        event.key === Qt.Key_Alt || event.key === Qt.Key_AltGr ||
        event.key === Qt.Key_Meta || event.key === Qt.Key_Super_L || event.key === Qt.Key_Super_R) {
      return ""
    }
    var mods = []
    if (event.modifiers & Qt.ShiftModifier) mods.push("SHIFT")
    if (event.modifiers & Qt.ControlModifier) mods.push("CTRL")
    if (event.modifiers & Qt.AltModifier) mods.push("ALT")
    if (event.modifiers & Qt.MetaModifier) mods.push("SUPER")

    var keyName = ""
    if (event.key >= Qt.Key_A && event.key <= Qt.Key_Z) {
      keyName = String.fromCharCode(event.key)
    } else if (event.key >= Qt.Key_0 && event.key <= Qt.Key_9) {
      keyName = String.fromCharCode(event.key)
    } else if (event.key >= Qt.Key_F1 && event.key <= Qt.Key_F12) {
      keyName = "F" + String(event.key - Qt.Key_F1 + 1)
    } else {
      var special = {}
      special[Qt.Key_Return] = "RETURN"
      special[Qt.Key_Enter] = "RETURN"
      special[Qt.Key_Space] = "SPACE"
      special[Qt.Key_Tab] = "TAB"
      special[Qt.Key_Backspace] = "BACKSPACE"
      special[Qt.Key_Delete] = "DELETE"
      special[Qt.Key_Insert] = "INSERT"
      special[Qt.Key_Print] = "PRINT"
      special[Qt.Key_Left] = "LEFT"
      special[Qt.Key_Right] = "RIGHT"
      special[Qt.Key_Up] = "UP"
      special[Qt.Key_Down] = "DOWN"
      special[Qt.Key_Home] = "HOME"
      special[Qt.Key_End] = "END"
      special[Qt.Key_PageUp] = "PAGE_UP"
      special[Qt.Key_PageDown] = "PAGE_DOWN"
      special[Qt.Key_Slash] = "SLASH"
      special[Qt.Key_Period] = "PERIOD"
      special[Qt.Key_Comma] = "COMMA"
      special[Qt.Key_Minus] = "MINUS"
      special[Qt.Key_Equal] = "EQUAL"
      special[Qt.Key_Semicolon] = "SEMICOLON"
      special[Qt.Key_Apostrophe] = "APOSTROPHE"
      special[Qt.Key_BracketLeft] = "BRACKETLEFT"
      special[Qt.Key_BracketRight] = "BRACKETRIGHT"
      special[Qt.Key_Backslash] = "BACKSLASH"
      special[Qt.Key_QuoteLeft] = "GRAVE"
      keyName = special[event.key] || ""
    }
    if (!keyName) return ""
    mods.push(keyName)
    return mods.join(" + ")
  }

  Process {
    id: backend
    onStarted: { write(root.requestBody); stdinEnabled = false }
    stdout: StdioCollector { id: output; waitForEnd: true }
    stderr: StdioCollector { id: errors; waitForEnd: true }
    onExited: function(code) {
      try {
        var result = JSON.parse(output.text)
        if (code !== 0 || result.error) {
          root.preserveStatusOnRefresh = false
          root.statusText = String(result.error || errors.text || "Operation failed")
          return
        }
        if (root.requestAction === "list") {
          root.entries = result.entries || []
          if (!root.preserveStatusOnRefresh) {
            root.statusText = root.entries.length + " entries"
          }
          root.preserveStatusOnRefresh = false
        } else if (root.requestAction === "uninstall-preview") {
          root.uninstallPreview = result
          root.statusText = "Package: " + result.package + " · removal preview: " + result.removePackages.join(", ") + ". No software was removed."
        } else if (root.requestAction === "uninstall") {
          root.uninstallPreview = null
          root.statusText = "Terminal started. Review and confirm or cancel the actual pacman transaction there."
        } else {
          root.statusText = "Saved. Changes appear automatically when the shell rescans desktop entries."
          root.mode = "list"
          root.selected = null
          Qt.callLater(function() { root.refresh(true) })
        }
      } catch (e) {
        root.preserveStatusOnRefresh = false
        root.statusText = "Backend error: " + String(errors.text || e)
      }
    }
  }

  Process {
    id: shortcutBackend
    onStarted: { write(root.shortcutRequestBody); stdinEnabled = false }
    stdout: StdioCollector { id: shortcutOutput; waitForEnd: true }
    stderr: StdioCollector { id: shortcutErrors; waitForEnd: true }
    onExited: function(code) {
      try {
        var result = JSON.parse(shortcutOutput.text)
        if (result.fragmentPath !== undefined) root.fragmentPath = String(result.fragmentPath || "")
        if (result.sourced !== undefined) root.fragmentSourced = !!result.sourced
        if (code !== 0 || result.status === "error") {
          root.preserveShortcutStatusOnRefresh = false
          root.statusText = String(result.message || shortcutErrors.text || "Shortcut operation failed")
          return
        }
        if (root.shortcutRequestAction === "list") {
          root.liveBindings = result.bindings || []
          root.ownedShortcuts = result.owned || ({})
          root.legacyReplacement = !!result.legacyReplacement
          if (!root.preserveShortcutStatusOnRefresh) {
            root.statusText = root.liveBindings.length + " live bindings · " + Object.keys(root.ownedShortcuts).length + " owned"
          }
          root.preserveShortcutStatusOnRefresh = false
        } else if (root.shortcutRequestAction === "preview") {
          root.pendingConflicts = result.conflicts || []
          root.pendingConflictChord = result.chord || ""
          root.statusText = root.pendingConflicts.length
            ? "Conflict detected on " + root.pendingConflictChord + " (" + root.pendingConflicts.length + " binding)"
            : "No conflicts on " + (result.chord || shortcutChordField.text)
        } else if (root.shortcutRequestAction === "set") {
          if (result.status === "conflict") {
            root.pendingConflicts = result.conflicts || []
            root.pendingConflictChord = result.chord || ""
            root.statusText = "Conflict detected on " + root.pendingConflictChord + ". Choose an unused chord."
          } else {
            root.pendingConflicts = []
            root.pendingConflictChord = ""
            root.statusText = "Shortcut " + result.chord + " is active." + (root.fragmentSourced ? "" : " Source fragment in hyprland.lua to persist across reloads.")
            Qt.callLater(function() { root.refreshShortcuts(true) })
          }
        } else if (root.shortcutRequestAction === "remove") {
          root.pendingConflicts = []
          root.pendingConflictChord = ""
          root.statusText = "Shortcut " + result.chord + " removed."
          Qt.callLater(function() { root.refreshShortcuts(true) })
        } else if (root.shortcutRequestAction === "migrate") {
          root.legacyReplacement = false
          root.statusText = "Legacy shortcut replacements suspended."
          Qt.callLater(function() { root.refreshShortcuts(true) })
        }
      } catch (e) {
        root.preserveShortcutStatusOnRefresh = false
        root.statusText = "Shortcut backend error: " + String(shortcutErrors.text || e)
      }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.hostWidget || root
    bar: root.bar
    open: root.opened
    yielding: iconField.dialogOpen
    focusTarget: root.mode === "list"
      ? search
      : root.mode === "shortcuts"
        ? (shortcutDesktopField.visible ? shortcutDesktopField : shortcutNameField)
        : nameField
    contentWidth: fittedContentWidth(Style.space(680))
    contentHeight: fittedContentHeight(Style.space(650))

    Item {
      anchors.fill: parent
      Keys.priority: Keys.BeforeItem
      Keys.onPressed: function(event) {
        if (confirm.opened) {
          confirm.handleKey(event)
          event.accepted = true
          return
        }
        if (root.capturingChord) {
          if (event.key === Qt.Key_Escape) {
            root.capturingChord = false
            event.accepted = true
            return
          }
          var captured = root.formatCapturedChord(event)
          if (captured !== "") {
            shortcutChordField.text = captured
            root.capturingChord = false
            root.pendingConflicts = []
            root.pendingConflictChord = ""
          }
          event.accepted = true
          return
        }
        if (event.key === Qt.Key_Escape) {
          if (iconField.themePickerOpen) {
            iconField.closeThemePicker()
          } else if (root.mode !== "list") {
            root.mode = "list"
            root.selected = null
          } else {
            root.close()
          }
          event.accepted = true
        }
      }

      Column {
        anchors.fill: parent
        spacing: Style.space(8)

        Column {
          width: parent.width
          spacing: Style.space(3)
          Text {
            textFormat: Text.PlainText
            text: "Oh My Launch"
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.title
            font.bold: true
          }
          Text {
            width: parent.width
            textFormat: Text.PlainText
            text: root.statusText
            color: Commons.Color.popups.text
            opacity: 0.7
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
          }
        }

        Row {
          spacing: Style.space(6)
          Button { text: "Entries"; bordered: true; active: root.mode === "list"; focusable: true; onClicked: { root.mode = "list"; root.selected = null; root.refresh() } }
          Button { text: "New launcher"; bordered: true; active: root.mode === "create"; focusable: true; onClicked: root.openCreate() }
          Button { text: "Shortcuts"; bordered: true; active: root.mode === "shortcuts"; focusable: true; onClicked: root.openShortcuts(null) }
          Button { text: "Close"; focusable: true; onClicked: root.close() }
        }

        PanelSeparator { width: parent.width }

        Row {
          width: parent.width
          visible: root.mode === "list"
          spacing: Style.space(6)
          TextField {
            id: search
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, parent.width - viewModeToggle.implicitWidth - parent.spacing)
            placeholderText: "Search entries by name, desktop ID, or provenance"
          }
          ButtonGroup {
            id: viewModeToggle
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(4)
            value: root.entriesView
            options: [
              { value: "list", label: "List", tooltip: "Show entries as a list" },
              { value: "grid", label: "Grid", tooltip: "Show entries as a grid with icons" }
            ]
            onChanged: function(v) { root.entriesView = v }
          }
        }

        ListView {
          id: entriesList
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "list" && root.entriesView === "list"
          clip: true
          model: visible ? root.filtered : []
          delegate: Button {
            required property var modelData
            width: ListView.view.width
            text: root.entrySummary(modelData)
            leftAlign: true
            focusable: true
            onClicked: root.choose(modelData)
          }
        }

        FontMetrics {
          id: gridNameMetrics
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        FontMetrics {
          id: gridMetaMetrics
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        GridView {
          id: entriesGrid
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "list" && root.entriesView === "grid"
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          readonly property int columns: Math.max(1, Math.floor(width / Style.space(165)))
          cellWidth: Math.max(Style.space(120), Math.floor(width / columns))
          cellHeight: Math.max(
            Style.space(110),
            Style.space(3) * 2 + Style.space(8) * 2 + Style.space(40) + Style.space(6) * 2 +
            Math.ceil(gridNameMetrics.height) * 2 + Math.ceil(gridMetaMetrics.height) * 2 + Style.space(4)
          )
          model: visible ? root.filtered : []
          delegate: Item {
            id: gridCell
            required property var modelData
            width: entriesGrid.cellWidth
            height: entriesGrid.cellHeight

            BorderSurface {
              id: card
              anchors.fill: parent
              anchors.margins: Style.space(3)
              radius: Style.cornerRadius
              activeFocusOnTab: true

              readonly property bool isHidden: (gridCell.modelData.visibilityReasons || []).length > 0
              readonly property bool hasIssue: !!gridCell.modelData.error || (!!gridCell.modelData.managed && !gridCell.modelData.owned)
              readonly property bool hot: cardMouse.containsMouse
              readonly property bool focused: activeFocus

              color: cardMouse.pressed
                ? Style.pressedFillFor(Commons.Color.popups.text, Commons.Color.accent)
                : focused
                  ? Style.focusFillFor(Commons.Color.popups.text, Commons.Color.accent)
                  : hot
                    ? Style.hoverFillFor(Commons.Color.popups.text, Commons.Color.accent)
                    : Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent)

              borderSpec: focused
                ? Border.controlSpec("focus", Commons.Color.popups.text, Commons.Color.accent)
                : hot
                  ? Border.controlSpec("hover-cursor", Commons.Color.popups.text, Commons.Color.accent)
                  : Border.controlSpec("normal", Commons.Color.popups.text, Commons.Color.accent)

              Behavior on color { ColorAnimation { duration: Style.duration(120) } }

              scale: cardMouse.pressed ? 0.97 : 1
              Behavior on scale {
                NumberAnimation {
                  duration: Style.duration(160)
                  easing.type: Easing.Bezier
                  easing.bezierCurve: Style.easeOut
                }
              }

              Keys.onReturnPressed: root.choose(gridCell.modelData)
              Keys.onEnterPressed: root.choose(gridCell.modelData)
              Keys.onSpacePressed: root.choose(gridCell.modelData)

              PanelToolTip {
                visible: cardMouse.containsMouse
                text: root.entrySummary(gridCell.modelData)
              }

              Column {
                anchors.fill: parent
                anchors.margins: Style.space(8)
                spacing: Style.space(6)

                Item {
                  anchors.horizontalCenter: parent.horizontalCenter
                  width: Style.space(40)
                  height: Style.space(40)
                  opacity: card.isHidden ? 0.55 : 1.0

                  Image {
                    id: gridIcon
                    anchors.fill: parent
                    sourceSize.width: Math.max(64, width * 2)
                    sourceSize.height: Math.max(64, height * 2)
                    asynchronous: true
                    smooth: true
                    mipmap: true
                    fillMode: Image.PreserveAspectFit
                    source: iconField.previewSource(gridCell.modelData.icon)
                    visible: status === Image.Ready
                  }

                  Text {
                    textFormat: Text.PlainText
                    anchors.centerIn: parent
                    visible: gridIcon.status !== Image.Ready
                    text: "󰀻"
                    color: Commons.Color.popups.text
                    opacity: 0.45
                    font.family: Style.font.family
                    font.pixelSize: Style.space(26)
                  }
                }

                Text {
                  textFormat: Text.PlainText
                  width: parent.width
                  text: String(gridCell.modelData.name || gridCell.modelData.id)
                  color: Commons.Color.popups.text
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.bold: true
                  horizontalAlignment: Text.AlignHCenter
                  wrapMode: Text.Wrap
                  maximumLineCount: 2
                  elide: Text.ElideRight
                }

                Text {
                  textFormat: Text.PlainText
                  width: parent.width
                  text: root.entryMeta(gridCell.modelData)
                  color: card.hasIssue ? Commons.Color.urgent : Commons.Color.popups.text
                  opacity: card.hasIssue ? 0.95 : 0.7
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                  horizontalAlignment: Text.AlignHCenter
                  wrapMode: Text.Wrap
                  maximumLineCount: 2
                  elide: Text.ElideRight
                }
              }

              MouseArea {
                id: cardMouse
                anchors.fill: parent
                scale: 1 / card.scale
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                  card.forceActiveFocus()
                  root.choose(gridCell.modelData)
                }
              }
            }
          }
        }

        Flickable {
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "create" || root.mode === "detail"
          contentWidth: width
          contentHeight: form.implicitHeight
          clip: true
          Column {
            id: form
            width: parent.width
            spacing: Style.space(6)

            Text {
              width: parent.width
              textFormat: Text.PlainText
              wrapMode: Text.Wrap
              visible: root.selected !== null
              text: root.selected ? root.selected.id +
                "\nSource: " + root.selected.path +
                "\nOverride: " + (root.selected.overridePath || "unavailable") +
                "\nProvenance: " + (root.selected.provenance || "unknown") +
                (root.selected.managed ? (root.selected.owned ? " · managed" : " · externally changed") : "") +
                (root.selected.error ? "\nError: " + root.selected.error : "") +
                (root.selected.ambiguous ? "\nConflicting desktop IDs at the same priority; editing is disabled." : "") +
                "\nVisibility: " + ((root.selected.visibilityReasons || []).join(", ") || "visible") +
                (root.selected.visibilityReasons && root.selected.visibilityReasons.indexOf("Omarchy launcher hide list") >= 0 ? "\nOmarchy hides this ID." + (root.selected.visibilityReasons.length === 1 ? " Create a visible copy to add it to the menu." : " Other visibility restrictions also apply.") : "") +
                (root.selected.lower && root.selected.lower.length ? "\nLower-priority entries: " + root.selected.lower.join(", ") : "") : ""
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }

            TextField { id: idField; width: parent.width; visible: root.mode === "create"; placeholderText: "Desktop ID (example.desktop)" }
            Dropdown {
              id: kind
              width: parent.width
              visible: root.mode === "create"
              label: "Launcher type"
              value: "application"
              options: ["application", "command", "tui", "script", "web", "file", "folder"]
              onChanged: function(v) {
                var wasTui = value === "tui"
                value = v
                if (v === "tui") terminal.value = "yes"
                else if (wasTui) terminal.value = "no"
              }
            }
            TextField { id: nameField; width: parent.width; enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous); placeholderText: "Display name" }
            TextField { id: commentField; width: parent.width; enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous); placeholderText: "Comment / description (optional)" }
            TextField {
              id: targetField
              width: parent.width
              visible: root.mode === "create" && (kind.value === "web" || kind.value === "script" || kind.value === "file" || kind.value === "folder")
              placeholderText: kind.value === "web" ? "URL (https://example.com)" :
                kind.value === "script" ? "Script path (/path/to/script.sh)" :
                kind.value === "file" ? "File path (/path/to/file)" : "Folder path (/path/to/folder)"
            }
            Controls.TextArea {
              id: argsField
              width: parent.width
              height: Style.space(78)
              visible: root.mode === "create" && (kind.value === "application" || kind.value === "command" || kind.value === "tui" || kind.value === "script")
              placeholderText: kind.value === "script"
                ? "Optional script arguments: one per line"
                : "Executable and arguments: one per line"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              wrapMode: TextEdit.NoWrap
            }
            TextField { id: execField; width: parent.width; visible: root.mode === "detail"; enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous); placeholderText: "Desktop Exec" }
            IconPicker { id: iconField; width: parent.width; enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous) }
            TextField {
              id: pathField
              width: parent.width
              visible: root.mode === "detail" || kind.value === "application" || kind.value === "command" || kind.value === "tui" || kind.value === "script"
              enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous)
              placeholderText: "Working directory (optional)"
            }
            Dropdown {
              id: terminal
              width: parent.width
              visible: root.mode === "detail" || kind.value === "application" || kind.value === "command" || kind.value === "script"
              enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous)
              value: "no"
              options: [{value:"no", label:"No terminal"}, {value:"yes", label:"Run in terminal"}]
              onChanged: function(v) { value = v }
            }

            Row {
              spacing: Style.space(6)
              Button { text: root.mode === "create" ? "Create" : "Save"; enabled: !root.selected || (!root.selected.error && !root.selected.ambiguous); focusable: true; onClicked: root.mode === "create" ? root.createEntry() : root.editEntry() }
              Button { text: "Hide"; visible: root.mode === "detail" && root.selected && !root.selected.hidden; enabled: root.selected && !root.selected.error && !root.selected.ambiguous; focusable: true; onClicked: { root.pendingAction = "hide"; confirm.opened = true } }
              Button { text: "Unhide"; visible: root.mode === "detail" && root.selected && root.selected.hidden; enabled: root.selected && !root.selected.error && !root.selected.ambiguous; focusable: true; onClicked: { root.pendingAction = "unhide"; confirm.opened = true } }
              Button { text: "Restore"; visible: root.mode === "detail"; enabled: root.selected && !root.selected.ambiguous && root.selected.managed && root.selected.owned; focusable: true; onClicked: { root.pendingAction = "restore"; confirm.opened = true } }
              Button { text: "Remove"; visible: root.mode === "detail"; enabled: root.selected && !root.selected.ambiguous && root.selected.owned && root.selected.provenance === "plugin-created"; focusable: true; onClicked: { root.pendingAction = "remove"; confirm.opened = true } }
              Button { text: "Shortcut"; visible: root.mode === "detail"; enabled: root.selected && !root.selected.error; focusable: true; onClicked: root.openShortcuts(root.selected) }
            }

            Button {
              text: "Create visible copy"
              visible: root.mode === "detail" && root.selected && (root.selected.visibilityReasons || []).length === 1 && root.selected.visibilityReasons[0] === "Omarchy launcher hide list"
              enabled: root.selected && !root.selected.error && !root.selected.ambiguous
              focusable: true
              onClicked: { root.pendingAction = "copy-visible"; confirm.opened = true }
            }

            Row {
              spacing: Style.space(6)
              visible: root.mode === "detail" && root.selected && root.selected.source === "system"
              Button { text: "Inspect package removal"; enabled: root.selected && !root.selected.error && !root.selected.ambiguous; focusable: true; onClicked: root.invoke("uninstall-preview", {id: root.selected.id, token: root.selected.token}) }
              Button { text: "Continue to terminal"; visible: root.uninstallPreview !== null; focusable: true; onClicked: { root.pendingAction = "uninstall"; confirm.opened = true } }
            }

            Text {
              width: parent.width
              visible: root.mode === "detail" && root.uninstallPreview !== null
              textFormat: Text.PlainText
              wrapMode: Text.Wrap
              text: root.uninstallPreview
                ? "Verified package owner: " + root.uninstallPreview.package + "\nPacman removal preview: " + root.uninstallPreview.removePackages.join(", ")
                : ""
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }
          }
        }

        Flickable {
          id: shortcutViewport
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "shortcuts"
          contentWidth: width
          contentHeight: shortcutForm.implicitHeight
          clip: true
          Column {
            id: shortcutForm
            width: parent.width
            spacing: Style.space(6)

            Text {
              width: parent.width
              textFormat: Text.PlainText
              wrapMode: Text.Wrap
              text: root.fragmentPath
                ? (root.fragmentSourced
                  ? "Owned fragment: " + root.fragmentPath + " (sourced in hyprland.lua)"
                  : "Runtime-active only. To persist across Hyprland reloads, add to ~/.config/hypr/hyprland.lua:\npcall(dofile, \"" + root.fragmentPath + "\")")
                : "Loading Hyprland bindings…"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }

            Button {
              text: "Suspend legacy shortcut replacements"
              visible: root.legacyReplacement
              focusable: true
              onClicked: root.invokeShortcut("migrate", {})
            }

            Dropdown {
              id: shortcutEntryPicker
              width: parent.width
              label: "Launcher entry"
              value: ""
              options: root.entryOptions
              onChanged: function(v) {
                value = v
                shortcutDesktopField.text = v
                if (v === "@oh-my-launch") {
                  shortcutNameField.text = "Open Oh My Launch"
                  return
                }
                for (var i = 0; i < root.entries.length; i++) {
                  if (root.entries[i].id === v) {
                    shortcutNameField.text = root.entries[i].name || v
                    break
                  }
                }
              }
            }

            TextField { id: shortcutDesktopField; width: parent.width; visible: shortcutEntryPicker.value !== "@oh-my-launch"; placeholderText: "Desktop ID (example.desktop)" }
            TextField { id: shortcutNameField; width: parent.width; placeholderText: "Shortcut description" }

            Row {
              width: parent.width
              spacing: Style.space(6)
              TextField {
                id: shortcutChordField
                width: Math.max(0, parent.width - captureBtn.implicitWidth - parent.spacing)
                placeholderText: "Key chord (e.g. SUPER + ALT + L)"
              }
              Button {
                id: captureBtn
                text: root.capturingChord ? "Press keys… (Esc)" : "Capture key"
                active: root.capturingChord
                focusable: true
                onClicked: root.capturingChord = !root.capturingChord
              }
            }

            Row {
              spacing: Style.space(6)
              Button {
                text: "Preview conflicts"
                focusable: true
                onClicked: root.invokeShortcut("preview", { chord: shortcutChordField.text })
              }
              Button {
                text: "Assign shortcut"
                focusable: true
                onClicked: root.invokeShortcut("set", {
                  chord: shortcutChordField.text,
                  name: shortcutNameField.text,
                  desktop_id: shortcutDesktopField.text
                })
              }
            }

            Text {
              width: parent.width
              visible: root.pendingConflicts.length > 0
              textFormat: Text.PlainText
              wrapMode: Text.Wrap
              text: "Existing bindings on " + root.pendingConflictChord + ":\n" +
                root.pendingConflicts.map(function(c) {
                  return "• " + (c.description || "(no description)") + " — " +
                    (c.opaque ? "opaque Lua action (" + c.dispatcher + ")" : (c.dispatcher + " " + c.arg))
                }).join("\n")
              color: Commons.Color.urgent
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }

            Text {
              width: parent.width
              textFormat: Text.PlainText
              text: "Owned shortcuts (" + root.ownedShortcutList.length + ")"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              font.bold: true
            }

            Repeater {
              model: root.ownedShortcutList
              delegate: Row {
                required property var modelData
                width: shortcutForm.width
                spacing: Style.space(6)
                Text {
                  width: Math.max(0, parent.width - removeShortcutBtn.implicitWidth - parent.spacing)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  elide: Text.ElideRight
                  text: modelData.chord + " → " + modelData.name + " (" + modelData.desktop_id + ")" +
                    (modelData.suspended ? " · suspended on reload" : "")
                  color: Commons.Color.popups.text
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                }
                Button {
                  id: removeShortcutBtn
                  text: "Remove"
                  focusable: true
                  onClicked: {
                    root.pendingShortcutChord = modelData.chord
                    root.pendingAction = "shortcut-remove"
                    confirm.opened = true
                  }
                }
              }
            }

            Text {
              width: parent.width
              textFormat: Text.PlainText
              text: "Live Hyprland bindings (" + root.filteredLiveBindings.length + ")"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              font.bold: true
            }

            TextField {
              id: shortcutSearch
              width: parent.width
              placeholderText: "Filter live bindings by chord or description"
            }

            ListView {
              width: parent.width
              height: Math.max(Style.space(180), shortcutViewport.height - y)
              clip: true
              model: root.filteredLiveBindings
              delegate: Text {
                required property var modelData
                width: ListView.view.width
                textFormat: Text.PlainText
                elide: Text.ElideRight
                text: String(modelData.chord || "") + "  —  " +
                  String(modelData.description || "(no description)") + "  [" +
                  (modelData.opaque ? "opaque Lua: " + String(modelData.dispatcher) : (String(modelData.dispatcher || "") + " " + String(modelData.arg || ""))) + "]"
                color: Commons.Color.popups.text
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
              }
            }
          }
        }
      }

      ConfirmDialog {
        id: confirm
        anchors.fill: parent
        z: 10
        message: root.pendingAction === "shortcut-remove"
          ? "Remove owned shortcut " + root.pendingShortcutChord + "?\nOnly Oh-My-Launch's handle and fragment entry will be removed."
          : root.pendingAction === "uninstall" && root.uninstallPreview
          ? "Open a terminal to remove " + root.uninstallPreview.package + "?\nPreviewed packages: " + root.uninstallPreview.removePackages.join(", ") + "\nReview the actual transaction and confirm or cancel in pacman."
          : (root.selected ? root.pendingAction + " launcher " + root.selected.id + "?\n" +
            (root.pendingAction === "copy-visible" ? "New desktop ID: oh-my-launch-" + root.selected.id : "Target: " + root.selected.overridePath) +
            (root.pendingAction === "restore" ? "\nThis reverts all recorded plugin changes to this entry." : "") +
            (root.pendingAction === "copy-visible" ? "\nThis creates a separate user-owned launcher with a new ID. It will not follow future changes to the original; remove the copy to undo." : "") +
            (root.pendingAction === "remove" ? "\nThis removes only the launcher, not its application." : "") +
            (root.pendingAction === "unhide" ? "\nThis clears Hidden=true on this entry. Other rules (NoDisplay, OnlyShowIn, launcher.hides) are unchanged." : "") +
            (root.selected.lower && root.selected.lower.length && root.pendingAction === "remove" ? "\nA lower-priority launcher may become visible." : "") : "")
        onCanceled: opened = false
        onConfirmed: {
          opened = false
          if (root.pendingAction === "uninstall") {
            root.invoke("uninstall", {
              id: root.selected.id,
              token: root.selected.token,
              package: root.uninstallPreview.package,
              removePackages: root.uninstallPreview.removePackages,
              confirmed: true
            })
          } else if (root.pendingAction === "shortcut-remove") {
            root.invokeShortcut("remove", { chord: root.pendingShortcutChord })
          } else {
            root.invoke(root.pendingAction, { id: root.selected.id, token: root.selected.token })
          }
        }
      }
    }
  }
}
