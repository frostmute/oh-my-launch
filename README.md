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
- **Manage global Hyprland shortcuts** with conflict previews, handle-tracked
  runtime activation (`hyprctl eval`), and an owned Lua fragment
  (`~/.config/hypr/oh-my-launch.lua`). Assign a chord that is free or already
  belongs to this plugin.

---

## Safety & Architecture Guarantees

| Boundary | Behavior |
| --- | --- |
| **System files** | Never edits `/usr/share/applications` or `/usr/share/omarchy`. Customizes system entries via user-level overrides with the same effective desktop ID (including nested paths such as `tools-thing.desktop`). |
| **Preservation** | Keeps localized keys (`Name[fr]`), `[Desktop Action ...]` sections, `StartupWMClass`, and unrelated keys intact across edits. |
| **Atomic, journaled state** | Uses directory descriptors, no-clobber creation, Linux `renameat2`, and a before/after journal under `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch`. Replacements preserve existing permissions and extended attributes. Symlinked entries are visible for inspection and read-only. |
| **Hide vs. Remove vs. Uninstall** | `Hide`/`Unhide` toggles `Hidden=true` while preserving `NoDisplay`, `OnlyShowIn`, `NotShowIn`, and Omarchy `launcher.hides`. `Remove` is restricted to `plugin-created` entries and never deletes shared icons or scripts. `Uninstall` runs a read-only `pacman -Qqo`/`-Rp` preview and launches an interactive `pacman -R` terminal (`sudo`, never `--noconfirm`) only after explicit confirmation. |
| **Hyprland shortcuts** | Activates and removes owned shortcuts at runtime via `_G.__oml_binds` handles (`hyprctl eval`) without running `hyprctl reload`, preserving unrelated dynamic bindings. Never rewrites `~/.config/hypr/hyprland.lua`. |
| **UI & execution safety** | Entry inspection reads metadata. Dynamic `Text` sinks use `textFormat: Text.PlainText`, and confirmation dialogs show exact targets before mutation. |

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

If you previously used **Replace conflicting binding**, click **Suspend legacy
shortcut replacements** in **Shortcuts** before reloading Hyprland. This rewrites
the managed fragment and suspends those entries on future reloads. Remove the
old shortcut from the panel or assign the launcher a free chord. A prior version
may already have removed a runtime binding, which must be restored at its source.

---

## Panel Guide

- **Entries**: Search by name, desktop ID, or provenance (`system`, `user`, `browser-managed`, `plugin-created`), filter with the `All` / `User` / `Managed` / `Hidden` / `Issues` chips, and switch between **List** and **Grid** views (with each entry's assigned icon; your view preference is saved under `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch/prefs.json`). Badges indicate `hidden`, `managed`, `conflict`, `ambiguous`, or `error`.
- **New launcher**: Choose a type (`application`, `command`, `tui`, `script`, `web`, `file`, `folder`). Form fields adapt to the selected type.
- **Entry details**: Edit `Name`, `Comment`, `Exec`, `Icon` (local file picker, searchable visual theme icon grid, and `Reset`), working directory (`Path`), and `Terminal`. Access `Hide`/`Unhide`, `Restore`, `Remove`, `Shortcut`, and two-step `Inspect package removal` → `Continue to terminal`.
- **Omarchy hide list**: For entries hidden only by Omarchy's packaged list, choose **Create visible copy**. The new user-owned launcher has a different desktop ID, can be removed from the panel, and does not automatically follow changes to the original. Other visibility restrictions are not bypassed.
- **Shortcuts**: Pick a launcher, type or capture a chord, preview conflicts,
  and assign a free chord. The panel shows existing binding descriptions and
  lets you update or remove plugin-owned shortcuts.

To open this panel with a keyboard shortcut, choose **Open Oh My Launch** in
the Shortcuts tab, then capture or type a chord and select **Assign shortcut**.
For example, try `SUPER + ALT + L` if the conflict preview shows it is free.
Source the managed fragment as described above to keep the shortcut after a
Hyprland restart.
- **Keyboard**: `/` focuses the entry search box; `Up`/`Down`/`Left`/`Right` move the entry cursor across list and grid views and `Enter` opens the selected entry; `Escape` closes the theme icon grid, exits chord capture, returns from subviews to the entry list, clears active search/filters, or closes the panel; `ConfirmDialog` handles `Left`/`Right`/`Tab`/`Enter`/`Escape`.

---

## Recovery & Known Limitations

- **State & conflict recovery**: Original file bytes, target paths, and SHA-256 hashes are stored in `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch` (and `${XDG_CONFIG_HOME:-~/.config}/hypr/oh-my-launch.lua.json` for shortcuts). If a managed file is edited externally or regenerated by Chrome, Oh-My-Launch refuses destructive mutation and reports a conflict for manual review.
- **Concurrent replacement**: Keep any `.oh-my-launch-*` recovery file named
  in a conflict message. If another writer prevented automatic rollback, the
  displaced file is retained beside the launcher. Compare it with the current
  entry and journal before resolving the conflict.
- **Restore scope**: `Restore` reverts all recorded plugin changes to an entry back to its stored `original` state (or removes a user override of a system entry).
- **Non-default `XDG_DATA_HOME`**: Omarchy's own supplementary scanner (`desktop-entries.sh`) checks `$HOME/.local/share/applications` directly rather than `$XDG_DATA_HOME/applications`. Standard XDG discovery and Oh-My-Launch follow `$XDG_DATA_HOME`, so non-default `XDG_DATA_HOME` setups may see differences in Omarchy's hidden-entry scan.
- **Opaque Lua bindings**: Hyprland 0.57 `hyprctl -j binds` reports Lua dispatchers as `HL.Dispatcher(...)` with a numeric `arg`. Oh-My-Launch surfaces the binding's `description` and marks the underlying action as opaque rather than guessing.

---

## Testing & Documentation

- Run `./tests/check` for the launcher and shortcut regression tests, Omarchy
  manifest validation, and QML plain-text checks.
- See [docs/TESTING.md](docs/TESTING.md) for test selectors, verified checks, and the live desktop acceptance checklist.
- See [docs/HYPRLAND-EXPERIMENTS.md](docs/HYPRLAND-EXPERIMENTS.md) for Hyprland 0.57 Lua binding & reload observations.
- See [docs/decisions/001-launcher-customizer.md](docs/decisions/001-launcher-customizer.md) and [DEVELOPMENT-PLAN.md](DEVELOPMENT-PLAN.md) for the approved architecture and plan.
