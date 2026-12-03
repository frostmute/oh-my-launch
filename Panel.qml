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
  property string entryFilter: "all"
  property int cursorIndex: -1
  property string cursorEntryId: ""
  property bool prefsDirty: false
  property bool prefsWriteQueued: false
  property string pendingEntriesView: ""
  property string prefsWriteBody: "{}"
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

  readonly property var filterOptions: [
    { value: "all", label: "All" },
    { value: "user", label: "User" },
    { value: "managed", label: "Managed" },
    { value: "hidden", label: "Hidden" },
    { value: "issues", label: "Issues" }
  ]

  component EntryIcon: Item {
    id: iconSlot
    property real size: Style.space(22)
    property string iconName: ""
    property bool isHidden: false
    property real fallbackPixelSize: Math.round(size * 0.65)
    width: size
    height: size
    opacity: isHidden ? 0.55 : 1.0

    Image {
      id: slotImage
      anchors.fill: parent
      sourceSize.width: Math.max(48, Math.round(iconSlot.size * 2))
      sourceSize.height: Math.max(48, Math.round(iconSlot.size * 2))
      asynchronous: true
      smooth: true
      mipmap: true
      fillMode: Image.PreserveAspectFit
      source: iconField.previewSource(iconSlot.iconName)
      visible: status === Image.Ready
    }

    Text {
      textFormat: Text.PlainText
      anchors.centerIn: parent
      visible: slotImage.status !== Image.Ready
      text: "󰀻"
      color: Commons.Color.popups.text
      opacity: 0.45
      font.family: Style.font.family
      font.pixelSize: iconSlot.fallbackPixelSize
    }
  }

  component StatusPill: BorderSurface {
    id: pill
    required property string label
    property string role: "muted"
    readonly property color roleColor: role === "urgent"
      ? Commons.Color.urgent
      : role === "warning"
        ? Commons.Color.warning
        : role === "accent"
          ? Commons.Color.accent
          : Commons.Color.popups.text
    implicitWidth: pillLabel.implicitWidth + Style.space(10)
    implicitHeight: pillLabel.implicitHeight + Style.space(4)
    radius: Style.cornerRadius
    color: Util.alpha(roleColor, role === "muted" ? 0.08 : 0.14)
    borderSpec: Border.flat(Util.alpha(roleColor, role === "muted" ? 0.25 : 0.45), Style.normalBorderWidth)

    Text {
      textFormat: Text.PlainText
      id: pillLabel
      anchors.centerIn: parent
      text: pill.label
      color: pill.role === "muted" ? Util.alpha(Commons.Color.popups.text, 0.78) : pill.roleColor
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      font.bold: pill.role === "urgent" || pill.role === "accent"
    }
  }

  readonly property var filtered: entries.filter(function(e) {
    if (!matchesEntryFilter(e)) return false
    var q = search.text.toLowerCase()
    if (!q) return true
    return String(e.name || "").toLowerCase().indexOf(q) >= 0 ||
      String(e.id || "").toLowerCase().indexOf(q) >= 0 ||
      String(e.provenance || "").toLowerCase().indexOf(q) >= 0
  })

  onFilteredChanged: syncCursor()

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
    iconField.closeThemePicker(false)
  }

  onOpenedChanged: {
    if (!opened) resetTransientState()
  }

  function focusListSearch() {
    Qt.callLater(function() {
      if (root.opened && root.mode === "list") search.forceActiveFocus()
    })
  }

  function open() {
    resetTransientState()
    uninstallPreview = null
    selected = null
    mode = "list"
    controller.show()
    refresh()
    focusListSearch()
  }

  function refresh(preserveStatus) {
    preserveStatusOnRefresh = !!preserveStatus
    invoke("list", {})
  }

  function refreshShortcuts(preserveStatus) {
    preserveShortcutStatusOnRefresh = !!preserveStatus
    invokeShortcut("list", {})
  }

  function setEntriesView(view) {
    if (view !== "list" && view !== "grid") return
    if (entriesView === view && !prefsDirty) return
    entriesView = view
    prefsDirty = true
    pendingEntriesView = view
    entryPointerGate.reset()
    flushPrefs()
  }

  function flushPrefs() {
    if (prefsBackend.running) {
      prefsWriteQueued = true
      return
    }
    if (!pendingEntriesView) return
    prefsWriteQueued = false
    prefsWriteBody = JSON.stringify({ entriesView: pendingEntriesView })
    prefsBackend.command = ["python3", decodeURIComponent(String(Qt.resolvedUrl("backend/launcher.py")).replace(/^file:\/\//, "")), "prefs"]
    prefsBackend.stdinEnabled = true
    prefsBackend.running = true
  }

  function matchesEntryFilter(entry) {
    if (!entry) return false
    if (entryFilter === "user") {
      return entry.provenance === "user" || entry.provenance === "plugin-created" || entry.provenance === "browser-managed"
    }
    if (entryFilter === "managed") return !!entry.owned
    if (entryFilter === "hidden") return (entry.visibilityReasons || []).length > 0
    if (entryFilter === "issues") return !!entry.error || !!entry.ambiguous || (!!entry.managed && !entry.owned)
    return true
  }

  function clearEntriesFilters() {
    search.text = ""
    entryFilter = "all"
    focusListSearch()
  }

  function syncCursor() {
    var list = filtered || []
    if (list.length === 0) {
      cursorIndex = -1
      cursorEntryId = ""
      return
    }
    if (cursorEntryId !== "") {
      for (var i = 0; i < list.length; i++) {
        if (list[i].id === cursorEntryId) {
          cursorIndex = i
          return
        }
      }
    }
    var idx = cursorIndex
    if (idx < 0 || idx >= list.length) idx = 0
    cursorIndex = idx
    cursorEntryId = String(list[idx].id || "")
  }

  function moveCursor(delta) {
    var list = filtered || []
    if (list.length === 0) {
      cursorIndex = -1
      cursorEntryId = ""
      return
    }
    var next = cursorIndex < 0 ? 0 : Math.max(0, Math.min(list.length - 1, cursorIndex + delta))
    cursorIndex = next
    cursorEntryId = String(list[next].id || "")
    entryPointerGate.reset()
    if (entriesView === "grid") entriesGrid.positionViewAtIndex(next, GridView.Contain)
    else entriesList.positionViewAtIndex(next, ListView.Contain)
  }

  function activateCursor() {
    var list = filtered || []
    if (cursorIndex < 0 || cursorIndex >= list.length) return
    choose(list[cursorIndex])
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
    if (!entry) return
    selected = entry
    uninstallPreview = null
    iconField.closeThemePicker(false)
    nameField.text = entry.name || ""
    commentField.text = entry.comment || ""
    iconField.originalIcon = typeof entry.originalIcon === "string" ? entry.originalIcon : (entry.icon || "")
    iconField.text = entry.icon || ""
    execField.text = entry.exec || ""
    pathField.text = entry.workingDirectory || ""
    terminal.value = entry.terminal ? "yes" : "no"
    mode = "detail"
    Qt.callLater(function() { if (root.opened && root.mode === "detail") nameField.forceActiveFocus() })
  }

  function sanitizeSingleLine(value, maxLen) {
    var s = String(value || "").replace(/[\r\n\t\u202A-\u202E\u2066-\u2069]+/g, " ").trim()
    if (maxLen && s.length > maxLen) return s.slice(0, maxLen - 1) + "…"
    return s
  }

  function statusBadges(entry) {
    if (!entry) return []
    var badges = []
    var prov = sanitizeSingleLine(entry.provenance || entry.source || "", 24)
    if (prov) badges.push({ label: prov, role: "muted" })
    if ((entry.visibilityReasons || []).length) badges.push({ label: "hidden", role: "warning" })
    if (entry.managed && !entry.owned) badges.push({ label: "conflict", role: "urgent" })
    else if (entry.owned) badges.push({ label: "managed", role: "accent" })
    if (entry.ambiguous) badges.push({ label: "ambiguous", role: "warning" })
    if (entry.error) badges.push({ label: "error", role: "urgent" })
    return badges
  }

  function entryMeta(entry) {
    return statusBadges(entry).map(function(b) { return b.label }).join("  ·  ")
  }

  function entrySummary(entry) {
    if (!entry) return ""
    var meta = entryMeta(entry)
    var title = sanitizeSingleLine(entry.name || entry.id || "", 120)
    return meta ? (title + "  ·  " + meta) : title
  }

  function openCreate() {
    selected = null
    uninstallPreview = null
    iconField.closeThemePicker(false)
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
    Qt.callLater(function() { if (root.opened && root.mode === "create") idField.forceActiveFocus() })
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
          if (!root.prefsDirty && result.prefs && (result.prefs.entriesView === "list" || result.prefs.entriesView === "grid")) {
            root.entriesView = result.prefs.entriesView
          }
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
          root.focusListSearch()
          Qt.callLater(function() { root.refresh(true) })
        }
      } catch (e) {
        root.preserveStatusOnRefresh = false
        root.statusText = "Backend error: " + String(errors.text || e)
      }
    }
  }

  Process {
    id: prefsBackend
    onStarted: { write(root.prefsWriteBody); stdinEnabled = false }
    stdout: StdioCollector { waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function(code) {
      if (root.prefsWriteQueued) {
        root.prefsWriteQueued = false
        Qt.callLater(root.flushPrefs)
      } else if (code === 0) {
        root.prefsDirty = false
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
        if (kind.popupOpen || terminal.popupOpen || shortcutEntryPicker.popupOpen) {
          return
        }
        if (event.key === Qt.Key_Escape) {
          if (iconField.themePickerOpen) {
            iconField.closeThemePicker(true)
          } else if (root.mode !== "list") {
            root.mode = "list"
            root.selected = null
            root.focusListSearch()
          } else if (search.text !== "" || root.entryFilter !== "all") {
            root.clearEntriesFilters()
          } else {
            root.close()
          }
          event.accepted = true
          return
        }
        if (root.mode === "list") {
          if (event.text === "/" && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) && !search.activeFocus) {
            search.forceActiveFocus()
            event.accepted = true
            return
          }
          if (!viewModeToggle.activeFocus) {
            if (event.key === Qt.Key_Up) {
              root.moveCursor(root.entriesView === "grid" ? -entriesGrid.columns : -1)
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Down) {
              root.moveCursor(root.entriesView === "grid" ? entriesGrid.columns : 1)
              event.accepted = true
              return
            }
            if (root.entriesView === "grid" && (!search.activeFocus || search.text === "")) {
              var dir = Util.readingKey(event, false)
              if (dir === Qt.Key_Left) {
                root.moveCursor(-1)
                event.accepted = true
                return
              }
              if (dir === Qt.Key_Right) {
                root.moveCursor(1)
                event.accepted = true
                return
              }
            }
            if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && search.activeFocus) {
              root.activateCursor()
              event.accepted = true
              return
            }
          }
        }
      }

      Column {
        anchors.fill: parent
        spacing: Style.space(8)

        PanelHero {
          width: parent.width
          foreground: Commons.Color.popups.text
          title: "Oh My Launch"
          meta: root.mode === "list"
            ? "Desktop entries"
            : root.mode === "create"
              ? "New launcher"
              : root.mode === "detail"
                ? "Entry details"
                : "Hyprland shortcuts"
          detail: root.mode === "list"
            ? ((root.filtered.length !== root.entries.length)
              ? (root.filtered.length + " / " + root.entries.length)
              : String(root.entries.length))
            : ""
          iconComponent: Item {
            width: Style.space(30)
            height: Style.space(30)
            Text {
              textFormat: Text.PlainText
              anchors.centerIn: parent
              text: "󰀻"
              color: Commons.Color.popups.text
              font.family: Style.font.family
              font.pixelSize: Style.font.display
            }
          }
          trailingControl: HeroButton {
            glyph: "✕"
            tooltip: "Close"
            onClicked: root.close()
          }
        }

        Text {
          width: parent.width
          textFormat: Text.PlainText
          visible: root.statusText !== ""
          text: root.statusText
          color: Commons.Color.popups.text
          opacity: 0.72
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          wrapMode: Text.Wrap
          maximumLineCount: 3
          elide: Text.ElideRight
        }

        Row {
          spacing: Style.space(6)
          Button { text: "Entries"; bordered: true; active: root.mode === "list"; foreground: Commons.Color.popups.text; focusable: true; onClicked: { root.mode = "list"; root.selected = null; root.focusListSearch(); root.refresh() } }
          Button { text: "New launcher"; bordered: true; active: root.mode === "create"; foreground: Commons.Color.popups.text; focusable: true; onClicked: root.openCreate() }
          Button { text: "Shortcuts"; bordered: true; active: root.mode === "shortcuts"; foreground: Commons.Color.popups.text; focusable: true; onClicked: root.openShortcuts(null) }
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
            foreground: Commons.Color.popups.text
            placeholderText: "Search entries by name, ID, or provenance (/ to focus)"
          }
          ButtonGroup {
            id: viewModeToggle
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(4)
            foreground: Commons.Color.popups.text
            background: Commons.Color.popups.background
            value: root.entriesView
            options: [
              { value: "list", label: "List", tooltip: "Show entries as a list" },
              { value: "grid", label: "Grid", tooltip: "Show entries as a grid with icons" }
            ]
            onChanged: function(v) {
              root.setEntriesView(v)
              root.focusListSearch()
            }
          }
        }

        Flow {
          id: filterFlow
          width: parent.width
          visible: root.mode === "list"
          spacing: Style.space(6)
          Repeater {
            model: root.filterOptions
            delegate: Button {
              required property var modelData
              text: modelData.label
              bordered: true
              selected: root.entryFilter === modelData.value
              foreground: Commons.Color.popups.text
              fontSize: Style.font.caption
              horizontalPadding: Style.space(8)
              verticalPadding: Style.space(4)
              focusable: true
              onClicked: {
                root.entryFilter = modelData.value
                root.focusListSearch()
              }
            }
          }
        }

        PointerMoveGate {
          id: entryPointerGate
          referenceItem: root.entriesView === "grid" ? entriesGrid : entriesList
        }

        ListView {
          id: entriesList
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "list" && root.entriesView === "list" && root.filtered.length > 0
          clip: true
          spacing: Style.space(4)
          boundsBehavior: Flickable.StopAtBounds
          model: visible ? root.filtered : []
          delegate: Item {
            id: listCell
            required property int index
            required property var modelData
            width: entriesList.width
            height: Style.space(46)

            CursorSurface {
              id: listRow
              anchors.fill: parent
              clip: true
              bordered: true
              foreground: Commons.Color.popups.text
              hasCursor: listCell.index === root.cursorIndex
              scale: listMouse.pressed ? 0.99 : 1

              Behavior on scale {
                NumberAnimation {
                  duration: Style.duration(160)
                  easing.type: Easing.Bezier
                  easing.bezierCurve: Style.easeOut
                }
              }

              PanelToolTip {
                visible: root.mode === "list" && root.entriesView === "list" && listMouse.containsMouse
                text: root.sanitizeSingleLine(root.entrySummary(listCell.modelData), 200)
              }

              Row {
                anchors.fill: parent
                anchors.leftMargin: Style.space(10)
                anchors.rightMargin: Style.space(10)
                spacing: Style.space(10)

                EntryIcon {
                  id: listIcon
                  anchors.verticalCenter: parent.verticalCenter
                  size: Style.space(22)
                  iconName: String(listCell.modelData.icon || "")
                  isHidden: (listCell.modelData.visibilityReasons || []).length > 0
                }

                Column {
                  anchors.verticalCenter: parent.verticalCenter
                  width: Math.max(0, parent.width - listIcon.width - listPills.width - parent.spacing * 2)
                  spacing: Style.space(1)

                  Text {
                    textFormat: Text.PlainText
                    width: parent.width
                    text: root.sanitizeSingleLine(listCell.modelData.name || listCell.modelData.id, 120)
                    color: Commons.Color.popups.text
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    font.bold: true
                    elide: Text.ElideRight
                  }

                  Text {
                    textFormat: Text.PlainText
                    width: parent.width
                    text: root.sanitizeSingleLine(listCell.modelData.id, 120)
                    color: Commons.Color.popups.text
                    opacity: 0.6
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                    elide: Text.ElideRight
                  }
                }

                Row {
                  id: listPills
                  anchors.verticalCenter: parent.verticalCenter
                  spacing: Style.space(4)
                  Repeater {
                    model: root.statusBadges(listCell.modelData)
                    delegate: StatusPill {
                      required property var modelData
                      label: modelData.label
                      role: modelData.role
                    }
                  }
                }
              }

              MouseArea {
                id: listMouse
                anchors.fill: parent
                scale: 1 / listRow.scale
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onPositionChanged: function(mouse) {
                  if (entryPointerGate.moved(listCell, mouse)) {
                    root.cursorIndex = listCell.index
                    root.cursorEntryId = String(listCell.modelData.id || "")
                  }
                }
                onClicked: {
                  root.cursorIndex = listCell.index
                  root.cursorEntryId = String(listCell.modelData.id || "")
                  root.choose(listCell.modelData)
                }
              }
            }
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
          visible: root.mode === "list" && root.entriesView === "grid" && root.filtered.length > 0
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          readonly property int columns: Math.max(1, Math.floor(width / Style.space(175)))
          cellWidth: Math.max(Style.space(120), Math.floor(width / columns))
          cellHeight: Math.max(
            Style.space(130),
            Style.space(3) * 2 + Style.space(8) * 2 + Style.space(40) + Style.space(6) * 2 +
            Math.ceil(gridNameMetrics.height) * 2 + (Math.ceil(gridMetaMetrics.height) + Style.space(4)) * 2 + Style.space(8)
          )
          model: visible ? root.filtered : []
          delegate: Item {
            id: gridCell
            required property int index
            required property var modelData
            width: entriesGrid.cellWidth
            height: entriesGrid.cellHeight

            CursorSurface {
              id: card
              anchors.fill: parent
              anchors.margins: Style.space(3)
              clip: true
              bordered: true
              foreground: Commons.Color.popups.text
              hasCursor: gridCell.index === root.cursorIndex
              scale: cardMouse.pressed ? 0.97 : 1

              Behavior on scale {
                NumberAnimation {
                  duration: Style.duration(160)
                  easing.type: Easing.Bezier
                  easing.bezierCurve: Style.easeOut
                }
              }

              PanelToolTip {
                visible: root.mode === "list" && root.entriesView === "grid" && cardMouse.containsMouse
                text: root.sanitizeSingleLine(root.entrySummary(gridCell.modelData), 200)
              }

              Column {
                anchors.fill: parent
                anchors.margins: Style.space(8)
                spacing: Style.space(6)

                EntryIcon {
                  anchors.horizontalCenter: parent.horizontalCenter
                  size: Style.space(40)
                  iconName: String(gridCell.modelData.icon || "")
                  isHidden: (gridCell.modelData.visibilityReasons || []).length > 0
                }

                Text {
                  textFormat: Text.PlainText
                  width: parent.width
                  text: root.sanitizeSingleLine(gridCell.modelData.name || gridCell.modelData.id, 120)
                  color: Commons.Color.popups.text
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.bold: true
                  horizontalAlignment: Text.AlignHCenter
                  wrapMode: Text.Wrap
                  maximumLineCount: 2
                  elide: Text.ElideRight
                }

                Flow {
                  id: cardPills
                  property real naturalWidth: {
                    var total = 0
                    var count = 0
                    for (var i = 0; i < children.length; i++) {
                      if (children[i] && children[i].visible && children[i].implicitWidth > 0) {
                        if (count > 0) total += spacing
                        total += children[i].implicitWidth
                        count++
                      }
                    }
                    return total
                  }
                  anchors.horizontalCenter: parent.horizontalCenter
                  width: Math.min(naturalWidth, parent.width)
                  spacing: Style.space(4)
                  Repeater {
                    model: root.statusBadges(gridCell.modelData)
                    delegate: StatusPill {
                      required property var modelData
                      label: modelData.label
                      role: modelData.role
                    }
                  }
                }
              }

              MouseArea {
                id: cardMouse
                anchors.fill: parent
                scale: 1 / card.scale
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onPositionChanged: function(mouse) {
                  if (entryPointerGate.moved(gridCell, mouse)) {
                    root.cursorIndex = gridCell.index
                    root.cursorEntryId = String(gridCell.modelData.id || "")
                  }
                }
                onClicked: {
                  root.cursorIndex = gridCell.index
                  root.cursorEntryId = String(gridCell.modelData.id || "")
                  root.choose(gridCell.modelData)
                }
              }
            }
          }
        }

        Item {
          width: parent.width
          height: Math.max(0, parent.height - y)
          visible: root.mode === "list" && root.filtered.length === 0

          Column {
            anchors.centerIn: parent
            width: Math.min(parent.width - Style.space(32), Style.space(360))
            spacing: Style.space(8)

            Text {
              textFormat: Text.PlainText
              anchors.horizontalCenter: parent.horizontalCenter
              text: "󰀻"
              color: Commons.Color.popups.text
              opacity: 0.35
              font.family: Style.font.family
              font.pixelSize: Style.font.display
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              text: root.entries.length === 0 ? "No desktop entries found." : "No matching entries."
              color: Commons.Color.popups.text
              opacity: 0.78
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              horizontalAlignment: Text.AlignHCenter
              wrapMode: Text.Wrap
            }

            Button {
              anchors.horizontalCenter: parent.horizontalCenter
              visible: search.text !== "" || root.entryFilter !== "all"
              text: "Clear search & filters"
              bordered: true
              foreground: Commons.Color.popups.text
              focusable: true
              onClicked: root.clearEntriesFilters()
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
