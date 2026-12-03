# Oh-My-Launch: UI Polish, Keyboard-First Flow, and Browsing Ergonomics

Status: Design approved via brainstorm; blind-reviewed (UI/UX & Architecture/Security lenses) with Tier 1 & Tier 2 safeguards incorporated.

## Goal and Scope

Elevate the visual polish, browsing speed, and native Omarchy keyboard ergonomics of the Oh-My-Launch panel (`Panel.qml`, `IconPicker.qml`) and preference persistence (`backend/launcher.py`) without altering the native Omarchy launcher or the safety guarantees in [001: Native launcher customizer](001-launcher-customizer.md).

## Chosen Approach: In-Place Shell-Native Polish

Keep the single-column `KeyboardPanel` layout (`680×650`, screen-clamped via `fittedContentWidth`/`fittedContentHeight`) and evolve it using Omarchy's `qs.Ui` primitives (`PanelHero`, `ButtonGroup`, `BorderSurface`, `PanelToolTip`, `PointerMoveGate`) plus atomic preference persistence under `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch/prefs.json`.

### 1. Header & Status Banner (`PanelHero` + Wrapped Status Strip)

- Replace the title block and nav `Close` button with `qs.Ui.PanelHero`:
  - `foreground: Commons.Color.popups.text` (matching the popup surface palette).
  - Fixed-size `iconComponent` wrapper (`󰀻`) so layout never shifts horizontally.
  - `title: "Oh My Launch"`.
  - `meta`: concise section subtitle (e.g., `"Desktop entries"`, `"New launcher"`, `"Entry details"`, `"Hyprland shortcuts"`) — never used for `statusText`, because `PanelHero.meta` forces uppercase and single-line `ElideRight`.
  - `detail`: gated on `root.mode === "list"`, displaying `"<filtered> / <total>"` when filtered or `"<total>"` when unfiltered.
  - `trailingControl`: compact `HeroButton` (`"✕"`) or `"Close"` button to dismiss the panel.
- Keep `root.statusText` in a dedicated wrapped `Text` (`textFormat: Text.PlainText`, `wrapMode: Text.Wrap`, `maximumLineCount: 3`) below `PanelHero` so multi-line errors, conflict diagnostics, and `uninstallPreview` outputs remain fully readable.
- Navigation row retains `Entries`, `New launcher`, and `Shortcuts` (`focusable: false` when using keyboard-first flow or clean Tab stops).

### 2. Entries Filtering, Status Pills, and List/Grid Parity

- **Filter Chip Bar**: Below the Search + `List | Grid` row, add a wrapping `Flow` (so narrow or high-`fontScale` panels never clip horizontally) of mutually exclusive filter chips:
  - `All`
  - `User` (`provenance` in `user`, `plugin-created`, `browser-managed`)
  - `Managed` (`owned === true`)
  - `Hidden` (`visibilityReasons.length > 0`)
  - `Issues` (`error || ambiguous || (managed && !owned)`)
- **Unified Status Pill Vocabulary**:
  - Render provenance (`system`, `user`, `browser-managed`, `plugin-created`) and status flags (`hidden`, `managed`, `conflict`, `ambiguous`, `error`) as compact `BorderSurface` pills using `Util.alpha(roleColor, 0.14)` fill and `Util.alpha(roleColor, 0.45)` border (`Commons.Color.accent` for `managed`, `Commons.Color.warning` for `hidden`/`ambiguous`, `Commons.Color.urgent` for `conflict`/`error`, `Commons.Color.popups.text` for provenance).
  - **ListView rows**: Upgrade from plain `Button` text strings to `BorderSurface` rows (`clip: true`) showing a `22×22` entry icon (`󰀻` fallback), bold name + elided desktop ID on the left, and status pills on the right.
  - **GridView cards**: Use the same pill/color vocabulary with `clip: true` and `cellHeight` sized for wrapped pill rows.
- **Empty State**: Mutually exclusive with `entriesList` / `entriesGrid` (`visible: root.mode === "list" && root.filtered.length === 0`) so the list/grid never pushes it off-screen. Includes a `"Clear filters"` button that clears search/filter and restores focus to `search`.

### 3. Keyboard-First Navigation & Focus Hygiene

- **Unified `cursorIndex`**:
  - Maintain a single `cursorIndex` across `entriesList` and `entriesGrid` (`-1` when `filtered.length === 0`, reconciled by `entry.id` or clamped to `0..filtered.length - 1` whenever `filtered` changes).
  - Delegates set `activeFocusOnTab: false` (eliminating 100+ Tab stops) and derive highlight solely from `index === root.cursorIndex`.
  - Mouse hover updates `cursorIndex` only through `qs.Ui.PointerMoveGate` so `positionViewAtIndex(..., Contain)` scrolling never jumps selection back to a stationary pointer.
- **Key Routing Precedence**:
  - Yield first to `confirm.opened`, `capturingChord`, `iconField.themePickerOpen`, and any open `Dropdown` (`popupOpen`).
  - In `mode === "list"`:
    - `/`: match `event.text === "/"` (without Ctrl/Alt/Meta) when `!search.activeFocus` to focus `search`.
    - `Up` / `Down`: step `cursorIndex` (`±1` in List, `±columns` with last-row clamping in Grid) even while `search` has focus, unless a `ButtonGroup` or filter button holds `activeFocus`.
    - `Left` / `Right`: in Grid mode, use `Util.readingKey(event, false)` to step `±1` when `!viewModeToggle.activeFocus` and `(!search.activeFocus || search.text === "")`; when `search` has focus and text, `Left`/`Right` keep normal text caret movement (and `Tab` lets users move into grid/controls if desired).
    - `Return` / `Enter`: activate `filtered[cursorIndex]` via `root.choose(...)` when `cursorIndex` is valid and focus is on `search` or the list/grid.
    - `Esc`: if `search.text !== "" || entryFilter !== "all"`, reset both and refocus `search` (two `Esc` presses to close); otherwise `root.close()`.
- **Explicit Mode Refocus**: Because `KeyboardPanel` only focuses `focusTarget` on open/un-yield, call `Qt.callLater(() => search.forceActiveFocus())` whenever returning to `mode === "list"`, `idField.forceActiveFocus()` on `openCreate()`, and `nameField.forceActiveFocus()` on `choose()`.

### 4. Visual `IconPicker` Grid

- Replace the theme icon `ListView` in `IconPicker.qml` with a 5-column `GridView` (`height` sized to a clean multiple of `cellHeight`, e.g., 3 rows, with `cellWidth >= 1` guard when closed).
- Use `28×28` icon previews with `sourceSize: Qt.size(56, 56)`, `󰀻` fallback, 1-line elided name, and `PanelToolTip` gated on `root.themePickerOpen && cellMouse.containsMouse`.
- Provide single-Tab-stop `GridView` keyboard navigation (`Left`/`Right`/`Up`/`Down`/`Enter`) and restore `field.forceActiveFocus()` when closing or picking an icon.

### 5. Preference Persistence & Safety Boundaries

- **Atomic Preference Store**:
  - Store `{"entriesView": "list" | "grid"}` in `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch/prefs.json`.
  - Return `prefs` inside `backend/launcher.py list` using `open_dir(state_dir, False)` + `maybe_read_at(fd, 'prefs.json')` (never creating the state directory on a read-only `list`, pinning all parent components against symlinks, and falling back to `{"entriesView": "list"}` on missing, non-dict, or corrupt JSON so a bad `prefs.json` never breaks `list`).
  - Save via a dedicated `prefs` action under `fcntl.flock(LOCK_EX)` and `atomic()`, reading current bytes as `expected` and validating `entriesView in ("list", "grid")`.
- **Dedicated `prefsBackend` Process in QML**:
  - Keep preference writes off `backend` (`list`/mutations) so toggling `List | Grid` never collides with entry scans or triggers `"Saved..."` / `refresh()`.
  - Coalesce rapid toggles with a `prefsWriteQueued` flag and track `prefsDirty` so an in-flight `list` response cannot revert a toggle just made by the user.
- **PlainText & Control-Char Hygiene**:
  - Keep `textFormat: Text.PlainText` within the first 300 characters of every `Text {` block (verified by `./tests/check ui`).
  - Strip/normalize literal `\r`, `\n`, `\t`, and Unicode bidi control characters before rendering untrusted `.desktop` fields in single-line `PanelHero`, pills, or `PanelToolTip`, and cap tooltip width.

## Acceptance Criteria

- `./tests/check` passes, including new backend tests for `prefs.json` (read-only `list` without creating state dir, corrupt JSON fallback, symlink rejection, `entriesView` allowlist, and atomic updates) and `./tests/check ui`.
- `omarchy agent look plugin` and offscreen/layer-shell Quickshell checks verify `PanelHero`, filter chips, List/Grid parity, empty state, and `IconPicker` grid with zero QML warnings/errors.
- Keyboard-first flow (`/`, `Up`/`Down`/`Left`/`Right`, `Enter`, two-step `Esc`), `PointerMoveGate` mouse sync, and persisted `entriesView` across shell restarts are verified in the live session.
