<div align="center">

# Oh-My-Launch

**Customize the native Omarchy launcher without replacing it.**

A keyboard-accessible Omarchy shell plugin for managing `.desktop` entries,
custom launchers, icons, visibility overrides, and Hyprland shortcuts—with
conflict detection, journaled atomic writes, and reversible restores.

</div>

---

## Overview

Omarchy's built-in launcher remains the place you launch apps. **Oh-My-Launch**
(`frostmute.oh-my-launch`) adds a bar widget and management panel for everything
behind it:

- **Inspect & customize installed apps** via user-level XDG `.desktop`
  overrides (`$XDG_DATA_HOME/applications`) without touching `/usr/share/omarchy`
  or packaged system entries.
- **Create 7 launcher types**—`application`, `command`, `tui`, `script`, `web`,
  `file`, and `folder`—with proper Desktop Entry `Exec` quoting, `%` escaping,
  working directories, and terminal flags.
- **Browse & preview icons** from local image files or installed XDG icon
  themes (no network calls), and reset modified icons back to their original
  value.
- **Separate Hide, Unhide, Restore, Remove, and Uninstall** so each action has
  explicit scope, clear target previews, and distinct confirmations.
- **Manage global Hyprland shortcuts** with conflict detection, explicit
  replacement approval, handle-tracked runtime activation (`hyprctl eval`), and
  an owned Lua fragment (`~/.config/hypr/oh-my-launch.lua`).

---

## Safety & Architecture Guarantees

| Boundary | Behavior |
| --- | --- |
| **System files** | Never edits `/usr/share/applications` or `/usr/share/omarchy`. Customizes system entries via user-level overrides with the same effective desktop ID (including nested paths such as `tools-thing.desktop`). |
| **Preservation** | Keeps localized keys (`Name[fr]`), `[Desktop Action ...]` sections, `StartupWMClass`, and unrelated keys intact across edits. |
| **Atomic, journaled state** | Uses `O_NOFOLLOW` directory walks, `link(2)`/`os.replace`, `flock`, and a before/after journal under `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch`. Interrupted writes reconcile cleanly; external edits or regenerated browser entries are surfaced as conflicts rather than overwritten. |
| **Hide vs. Remove vs. Uninstall** | `Hide`/`Unhide` toggles `Hidden=true` while preserving `NoDisplay`, `OnlyShowIn`, `NotShowIn`, and Omarchy `launcher.hides`. `Remove` is restricted to `plugin-created` entries and never deletes shared icons or scripts. `Uninstall` runs a read-only `pacman -Qqo`/`-Rp` preview and launches an interactive `pacman -R` terminal (`sudo`, never `--noconfirm`) only after explicit confirmation. |
| **Hyprland shortcuts** | Activates and removes owned shortcuts at runtime via `_G.__oml_binds` handles (`hyprctl eval`) without running `hyprctl reload`, preserving unrelated dynamic bindings. Never rewrites `~/.config/hypr/hyprland.lua`. |
| **UI & execution safety** | Never executes an entry to inspect it. Every dynamic `Text` sink uses `textFormat: Text.PlainText`, and `ConfirmDialog` previews exact targets and displaced actions. |

---

## Requirements

- **Omarchy Linux** (shell with `qs.Commons` / `qs.Ui`, `omarchy` CLI, `omarchy-launch-tui`)
- **Hyprland** (tested on Hyprland `0.57.2` with Lua configuration for shortcuts)
- **Python 3** (standard library only for backend & tests)
- **GLib (`gio`)** and **`desktop-file-validate`** (`desktop-file-utils`) for test verification

---

## Installation & Usage

### 1. Validate and run isolated checks

```bash
omarchy plugin validate .
./tests/check
```

### 2. Install and enable the plugin

Install into your Omarchy plugins directory (or link a local checkout under `~/.config/omarchy/plugins/frostmute.oh-my-launch`), then enable it:

```bash
omarchy plugin enable frostmute.oh-my-launch
```

Click the bar widget (`󰀻`) or toggle it via IPC:

```bash
omarchy-shell frostmute.oh-my-launch toggle
```

### 3. Persist shortcuts across Hyprland restarts (optional)

Oh-My-Launch activates shortcuts immediately in the running Hyprland session and writes them to `~/.config/hypr/oh-my-launch.lua`. Because the plugin never edits `~/.config/hypr/hyprland.lua` automatically, add one line to `~/.config/hypr/hyprland.lua` after your other bindings if you want them loaded on startup/reload:

```lua
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/oh-my-launch.lua")
```

The **Shortcuts** tab in the panel reports whether your fragment is currently sourced.

---

## Panel Guide

- **Entries**: Search by name, desktop ID, or provenance (`system`, `user`, `browser-managed`, `plugin-created`). Badges indicate `hidden`, `managed`, `conflict`, `ambiguous`, or `error`.
- **New launcher**: Choose a type (`application`, `command`, `tui`, `script`, `web`, `file`, `folder`). Form fields adapt to the selected type.
- **Entry details**: Edit `Name`, `Comment`, `Exec`, `Icon` (local file picker, searchable installed theme icons, and `Reset`), working directory (`Path`), and `Terminal`. Access `Hide`/`Unhide`, `Restore`, `Remove`, `Shortcut`, and two-step `Inspect package removal` → `Continue to terminal`.
- **Shortcuts**: Pick any launcher entry, type or capture a key chord (`Capture key`), preview conflicts (showing displaced descriptions and opaque Lua indicators), explicitly confirm replacements, remove owned handles, and search live Hyprland bindings.
- **Keyboard**: `Escape` closes the theme icon picker, exits chord capture, returns from subviews to the entry list, or closes the panel; `ConfirmDialog` handles `Left`/`Right`/`Tab`/`Enter`/`Escape`.

---

## Recovery & Known Limitations

- **State & conflict recovery**: Original file bytes, target paths, and SHA-256 hashes are stored in `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch` (and `${XDG_CONFIG_HOME:-~/.config}/hypr/oh-my-launch.lua.json` for shortcuts). If a managed file is edited externally or regenerated by Chrome, Oh-My-Launch refuses destructive mutation and reports a conflict for manual review.
- **Restore scope**: `Restore` reverts all recorded plugin changes to an entry back to its stored `original` state (or removes a user override of a system entry).
- **Non-default `XDG_DATA_HOME`**: Omarchy's own supplementary scanner (`desktop-entries.sh`) checks `$HOME/.local/share/applications` directly rather than `$XDG_DATA_HOME/applications`. Standard XDG discovery and Oh-My-Launch follow `$XDG_DATA_HOME`, so non-default `XDG_DATA_HOME` setups may see differences in Omarchy's hidden-entry scan.
- **Opaque Lua bindings**: Hyprland 0.57 `hyprctl -j binds` reports Lua dispatchers as `HL.Dispatcher(...)` with a numeric `arg`. Oh-My-Launch surfaces the binding's `description` and marks the underlying action as opaque rather than guessing.

---

## Testing & Documentation

- Run `./tests/check` for all automated checks (25 launcher tests, 9 shortcut tests, `omarchy plugin validate .`, and QML `PlainText` verification).
- See [docs/TESTING.md](docs/TESTING.md) for test selectors, verified checks, and the live desktop acceptance checklist.
- See [docs/HYPRLAND-EXPERIMENTS.md](docs/HYPRLAND-EXPERIMENTS.md) for Hyprland 0.57 Lua binding & reload observations.
- See [docs/decisions/001-launcher-customizer.md](docs/decisions/001-launcher-customizer.md) and [DEVELOPMENT-PLAN.md](DEVELOPMENT-PLAN.md) for the approved architecture and plan.
