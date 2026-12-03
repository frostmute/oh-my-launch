<div align="center">

# Oh-My-Launch

**A customization tool for the native Omarchy App Launcher — not a replacement launcher.**

Oh-My-Launch does not launch applications or replace Omarchy's built-in launcher.
Instead, it provides a keyboard-first bar widget and management panel for
customizing, organizing, and binding shortcuts to the `.desktop` entries behind
the **native Omarchy App Launcher**—with conflict detection, journaled atomic
writes, and reversible restores.

![Oh My Launch panel and bar widget on the Omarchy desktop](preview.png)

</div>

---

## Overview

Omarchy's built-in App Launcher remains where you launch apps. **Oh-My-Launch**
(`frostmute.oh-my-launch`) gives you direct control over everything feeding into it:

- **Browse & filter all desktop entries** in **List** or **Grid** view (persisted
  across shell restarts) with resolved app icons, status pills (`system`, `user`,
  `browser-managed`, `plugin-created`, `hidden`, `managed`, `conflict`,
  `ambiguous`, `error`), instant search, and filter chips (`All`, `User`,
  `Managed`, `Hidden`, `Issues`).
- **Customize installed apps safely** via user-level XDG `.desktop` overrides
  (`$XDG_DATA_HOME/applications`) without touching `/usr/share/omarchy` or
  packaged system entries.
- **Create 7 custom entry types**—`application`, `command`, `tui`, `script`, `web`,
  `file`, and `folder`—with proper Desktop Entry `Exec` quoting, `%` escaping,
  working directories, and terminal flags.
- **Pick & preview icons locally** from local image files or a 5-column visual
  XDG theme icon grid with live search (no network calls), and reset modified
  icons back to their original value.
- **Separate Hide, Unhide, Create visible copy, Restore, Remove, and Uninstall**
  so each action has explicit scope, clear target previews, and distinct
  confirmations.
- **Manage global Hyprland shortcuts** with live conflict previews, interactive
  key-chord capture, handle-tracked runtime activation (`hyprctl eval`), and an
  owned Lua fragment (`~/.config/hypr/oh-my-launch.lua`).

---

## Safety & Architecture Guarantees

| Boundary | Behavior |
| --- | --- |
| **Not a launcher replacement** | Edits standard user-level `.desktop` entries consumed by the native Omarchy App Launcher without patching or replacing Omarchy's menu. |
| **System files** | Never edits `/usr/share/applications` or `/usr/share/omarchy`. Customizes system entries via user-level overrides with the same effective desktop ID (including nested paths such as `tools-thing.desktop`). |
| **Preservation** | Keeps localized keys (`Name[fr]`), `[Desktop Action ...]` sections, `StartupWMClass`, and unrelated keys intact across edits. |
| **Atomic, journaled state** | Uses directory descriptors, no-clobber creation, Linux `renameat2`, and a before/after journal (plus view preferences in `prefs.json`) under `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch`. Replacements preserve existing permissions and extended attributes. Symlinked entries are visible for inspection and read-only. |
| **Hide vs. Remove vs. Uninstall** | `Hide`/`Unhide` toggles `Hidden=true` while preserving `NoDisplay`, `OnlyShowIn`, `NotShowIn`, and Omarchy `launcher.hides`. `Remove` is restricted to `plugin-created` entries and never deletes shared icons or scripts. `Uninstall` runs a read-only `pacman -Qqo`/`-Rp` preview and launches an interactive `pacman -R` terminal (`sudo`, never `--noconfirm`) only after explicit confirmation. |
| **Hyprland shortcuts** | Activates and removes owned shortcuts at runtime via `_G.__oml_binds` handles (`hyprctl eval`) without running `hyprctl reload`, preserving unrelated dynamic bindings. Never rewrites `~/.config/hypr/hyprland.lua`. |
| **UI & execution safety** | Entry inspection reads metadata without executing entries. Dynamic `Text` sinks use `textFormat: Text.PlainText`, single-line surfaces strip control/bidi characters, and confirmation dialogs show exact targets before mutation. |

---

## Requirements

- **Omarchy Linux** (shell with `qs.Commons` / `qs.Ui`, `omarchy` CLI, `omarchy-launch-tui`)
- **Hyprland** (tested on Hyprland `0.57.2` with Lua configuration for shortcuts)
- **Python 3** (standard library only for backend & tests)
- **GLib (`gio`)** and **`desktop-file-validate`** (`desktop-file-utils`) for test verification

---

## Installation & Usage

### 1. Install and enable the plugin

Install from the **Omarchy Community Plugin Marketplace** or via CLI:

```bash
omarchy plugin add https://github.com/frostmute/oh-my-launch.git --enable
```

Or validate a local checkout and enable it under `~/.config/omarchy/plugins/frostmute.oh-my-launch`:

```bash
omarchy plugin validate .
./tests/check
omarchy plugin enable frostmute.oh-my-launch
```

Click the bar widget (`󰀻`) or toggle the panel via IPC:

```bash
omarchy-shell frostmute.oh-my-launch toggle
```

### 2. Persist shortcuts across Hyprland restarts (optional)

Oh-My-Launch activates shortcuts immediately in the running Hyprland session and writes them to `~/.config/hypr/oh-my-launch.lua`. Because the plugin never edits `~/.config/hypr/hyprland.lua` automatically, add one line to `~/.config/hypr/hyprland.lua` after your other bindings if you want them loaded on startup or reload:

```lua
pcall(dofile, os.getenv("HOME") .. "/.config/hypr/oh-my-launch.lua")
```

The **Shortcuts** tab reports whether your fragment is currently sourced.

If you previously used **Replace conflicting binding**, click **Suspend legacy
shortcut replacements** in **Shortcuts** before reloading Hyprland. This rewrites
the managed fragment and suspends those entries on future reloads. Remove the
old shortcut from the panel or assign the entry a free chord. A prior version
may already have removed a runtime binding, which must be restored at its source.

---

## Panel Guide

- **Entries**: Search by name, desktop ID, or provenance (`system`, `user`, `browser-managed`, `plugin-created`), narrow results with the `All` / `User` / `Managed` / `Hidden` / `Issues` filter chips, and switch between **List** and **Grid** views (saved automatically to `${XDG_STATE_HOME:-~/.local/state}/oh-my-launch/prefs.json`). Status pills show provenance alongside `hidden`, `managed`, `conflict`, `ambiguous`, and `error`.
- **New launcher**: Choose an entry type (`application`, `command`, `tui`, `script`, `web`, `file`, `folder`). Form fields adapt to the selected type.
- **Entry details**: Edit `Name`, `Comment`, `Exec`, `Icon` (local image picker, searchable 5-column visual theme icon grid, and `Reset`), working directory (`Path`), and `Terminal`. Access `Hide`/`Unhide`, `Restore`, `Remove`, `Shortcut`, and two-step `Inspect package removal` → `Continue to terminal`.
- **Omarchy hide list**: For entries hidden only by Omarchy's packaged list, choose **Create visible copy**. The new user-owned entry uses a distinct `oh-my-launch-*` desktop ID, can be removed from the panel, and does not automatically follow changes to the original. Other visibility restrictions are not bypassed.
- **Shortcuts**: Pick an entry (or **Open Oh My Launch**), type or capture a chord, preview live conflicts, and assign a free chord. The panel lists owned shortcuts and live Hyprland bindings so you can update or remove plugin-owned shortcuts cleanly.
  - To bind a global hotkey to this panel itself, choose **Open Oh My Launch** in the **Shortcuts** tab, capture or type a chord (for example `SUPER + ALT + L` if free), and select **Assign shortcut**.

### Keyboard Navigation

| Context | Keys | Action |
| --- | --- | --- |
| **Entries** | `/` | Focus the search field |
| **Entries** | `↑` / `↓` / `←` / `→` | Move selection across List rows or Grid cards (arrows work straight from search) |
| **Entries** | `Enter` | Open the highlighted entry's details |
| **Theme Icon Grid** | `↑` / `↓` / `←` / `→`, `Enter` / `Space` | Browse and select an installed theme icon |
| **Global** | `Esc` | Close theme icon grid → exit chord capture → return from subviews → clear search/filters → close panel |
| **Confirm Dialog** | `←` / `→` / `Tab`, `Enter`, `Esc` | Switch choice, confirm, or cancel |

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

- Run `./tests/check` for the launcher and shortcut regression suites, Omarchy
  manifest validation, and QML `Text.PlainText` checks.
- See [docs/TESTING.md](docs/TESTING.md) for test selectors, verified checks, and the live desktop acceptance checklist.
- See [docs/HYPRLAND-EXPERIMENTS.md](docs/HYPRLAND-EXPERIMENTS.md) for Hyprland 0.57 Lua binding & reload observations.
- See [docs/decisions/001-launcher-customizer.md](docs/decisions/001-launcher-customizer.md), [docs/decisions/002-ui-polish.md](docs/decisions/002-ui-polish.md), and [DEVELOPMENT-PLAN.md](DEVELOPMENT-PLAN.md) for the approved architecture and design decisions.
