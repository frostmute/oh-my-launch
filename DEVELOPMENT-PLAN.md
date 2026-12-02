# Oh-My-Launch — development plan

**Status:** Implementation and isolated verification complete; ready for live user acceptance testing (see [docs/TESTING.md](docs/TESTING.md)). Aven is not installed on this machine and is not required for this project.

## Goal

Build a working, testable Omarchy shell plugin that provides a GUI for customizing the **existing native app launcher**. It is a separate management panel, not a replacement launcher. Users can manage application entries, names, icons, visibility and keybindings, and create shortcuts for applications, web apps, terminal apps, commands, Bash scripts, and arbitrary files and folders.

The approved architectural decision and detailed safeguards are in [docs/decisions/001-launcher-customizer.md](docs/decisions/001-launcher-customizer.md). A machine-readable dependency plan is in [.agents/results/plan-oh-my-launch.json](.agents/results/plan-oh-my-launch.json). This Markdown is the human-readable implementation handoff; if either plan conflicts with the approved design, resolve the conflict explicitly before implementation.

## Constraints and contracts

- Do not edit `/usr/share/omarchy` or another packaged Omarchy directory. Read the installed plugin, app-management, shell and Hyprland guidance and reuse existing conventions.
- Native launcher data comes from XDG desktop entries. Resolve effective desktop IDs, nested directories and data-directory precedence; preserve all unrelated keys, localized names, desktop actions and field codes. Distinguish system entries, pre-existing user entries, Chrome-managed entries and plugin-owned changes.
- Make user-level overrides with the same effective ID for system entries. Preserve original user overrides and modifications. Restore only the exact changes this plugin owns; detect externally modified or regenerated files before writing or restoring, and show conflicts rather than overwrite.
- Keep **hide**, **remove launcher**, and **uninstall app** separate. Show exact targets and effects before destructive actions. Respect existing `NoDisplay`, `Hidden`, desktop-visibility and Omarchy hide rules; explain when a lower-priority entry will become visible. Never remove shared or unowned icons or scripts.
- Reuse `omarchy tui install` and `omarchy webapp install` only when their actual behavior fits and collisions are checked. Their name-derived removal helpers may run only for launchers this plugin created and recorded by exact path and type, after verifying current identity and that no shared assets will be removed. Otherwise offer a user-level hide/override or a provenance-specific uninstall flow with explicit confirmation. Never infer ownership from display names.
- Parse and serialize Desktop Entry `Exec` syntax correctly. Handle field codes, percent signs, Unicode, quotes, URLs, paths with spaces and newlines safely. Pass argument vectors instead of interpolating shell commands; use shell evaluation only as an explicit user-selected mode. Open arbitrary files using their associated application. Never run an entry to inspect it.
- Keep keyboard shortcuts in a clearly owned Hyprland configuration fragment; do not rewrite unrelated user files. Check effective bindings and source metadata, show conflicts and require explicit approval before replacement. Validate reload and roll back safely. Preserve later user edits and unrelated bindings.
- Protect user-owned paths from symlink races, stale reads and unexpected overwrites. Write atomically in the destination directory and retain a recoverable backup for explicitly approved replacements. Render untrusted entry text as plain text. Avoid implicit network requests.
- Test non-default `XDG_DATA_HOME`: the installed Omarchy supplementary visibility scanner may differ from standard XDG resolution. Test Chrome regeneration and native launcher/icon refresh; do not assume persistence or instant refresh.

## Development steps

### 1. Plugin foundation and test harness

Create the Omarchy plugin manifest, QML panel structure, a small testable backend, and repeatable tests using temporary `HOME` and XDG directories. Stub package tools, Omarchy helpers and Hyprland calls. Add a stable test entry point such as `./tests/check`; define its supported selectors and document prerequisites.

**Done when:** `omarchy plugin validate .` succeeds; tests run without changing real launchers, bindings or packages; the panel opens in a development environment.

### 2. Desktop-entry discovery and safe overrides

Implement XDG precedence and desktop-ID mapping, including nested application paths; discover source, effective entry, visibility and ownership. Implement conflict-aware editing, atomic user-level overrides, backup and reversible restore.

**Done when:** isolated tests cover system entries, existing user overrides, nested IDs, unknown/localized keys, desktop actions, malformed entries, collisions, symlinks and external edits; none lose unrelated data.

### 3. Creation and editing

Implement create/edit flows for web apps, TUIs, applications, commands, Bash scripts, files and folders. Capture name, icon, executable or target, arguments, working directory and terminal behavior as appropriate. Reuse the installed Omarchy helpers only for compatible, safely owned cases.

**Done when:** each launcher type has isolated tests for successful creation and launching semantics, safe quoting and field codes, collisions, helper failure and cancellation. Inspection never executes the target.

### 4. Visibility, removal and recovery

Implement reversible hide/restore, remove-launcher and uninstall flows with separate confirmations and clear ownership/effect previews. Preserve pre-existing hidden states and warn when a lower-priority entry would be exposed.

**Done when:** tests prove helper removers are not called for unrecorded, externally modified or mismatched launcher paths or types; no unrelated package, launcher or shared icon is removed. Cover failures, cancellation, stale state and pre-existing user overrides.

### 5. Icons

Support choosing a local image or installed theme icon, previewing it, saving an override and resetting to the original. Do not silently download icons or delete shared assets.

**Done when:** isolated tests cover paths, overrides, owned and shared files, reset and collisions; actual launcher verification establishes whether refresh or restart is needed. Test Chrome-managed launcher regeneration and report its behavior honestly.

### 6. Keyboard shortcuts

Show effective bindings and conflicts; create, update and remove plugin-owned global shortcuts. Surface the displaced action and obtain approval for replacement. Validate the Hyprland configuration and recover from failed reloads without altering unrelated bindings.

**Done when:** tests cover existing defaults, user and dynamically loaded bindings, chord normalization, explicit replacement, rollback and subsequent external edits. Verify the live binding behavior in a safe development session.

### 7. Management panel

Implement a searchable, keyboard-accessible QML interface for listing entries and performing all above operations. Show source, effective target, visibility, ownership, errors and refresh state. Provide clear create/edit forms, icon selection, shortcut capture, reset and action-specific confirmations. Follow the current Omarchy theme and plain-text safety conventions.

**Done when:** every requested operation is available through the GUI, failures are actionable, and plugin validation and scoped UI tests pass.

### 8. End-to-end verification and handoff

Exercise the actual management panel and the actual native launcher for create, rename, icon change, hide, restore, scripts, files and shortcuts. Check browser-regenerated entries and non-default XDG behavior; verify refresh/restart behavior rather than assuming it. Document installation, configuration, recovery and limitations.

**Done when:** isolated tests, plugin validation and actual-surface verification pass; observations and any unsupported behavior are recorded. Use disposable entries or obtain consent before touching the user's existing live configuration.

## Dependency order

1 → 2 → 3/4/5/6 → 7 → 8. Steps 3–6 are independently implementable after step 2, provided their interfaces are agreed and file ownership is separate.

## Verification expectations

- Implement the proposed test harness; `./tests/check` and its selectors are **planned commands**, not existing or already-passing tests.
- Run `omarchy plugin validate .` after creating the plugin. Run focused tests after the last change to each behavior, and verify the final UI using the actual Omarchy surface.
- Avoid testing against the user's real home directories or package database. Test exact `.desktop` and keybinding results using temporary directories and stubs. Treat uninstall as a separate, confirmed real-world action, not as a test fixture.
- No application code has been written and no Aven tasks were created.
