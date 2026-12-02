# Oh-My-Launch: Native launcher customizer

Status: Design approved by user; review safeguards incorporated. Implementation not started.

## Goal and boundary

Provide an Omarchy shell management panel for the existing native app launcher. Do not replace or patch Omarchy's packaged menu or other system files. Desktop-entry changes must be consumed by the native launcher and checked against a running shell. Support installed and user-created launchers, web apps, terminal apps, commands, Bash scripts, and files or folders opened with their associated application.

## Chosen approach

Use an Omarchy QML panel and a small testable local backend. Enumerate effective desktop entries by XDG desktop ID and precedence, including nested paths; distinguish system entries, pre-existing user entries, browser-managed entries and plugin-owned entries. Keep original files, desktop IDs, unknown fields, localized names and desktop actions intact. For system entries, create user-level overrides with the same effective ID; never edit vendor files. For existing user entries, preserve pre-existing overrides and track exactly what the plugin changes. Expose name, icon, target, arguments, working directory and terminal settings, with preview and revert.

Use Omarchy webapp and TUI creation helpers only when their actual behavior fits and destination and icon collisions have been checked. Invoke their name-derived removal helpers only for launchers this plugin created and recorded by exact path and type, after verifying current identity and that no shared assets will be removed. Otherwise offer a user-level hide or override, or a provenance-specific uninstall flow with explicit confirmation; never infer ownership from the display name.

Treat hide, remove a launcher, and uninstall an application as separate operations. A user-level Hidden=true override may mask a lower-priority system entry; preserve pre-existing user overrides and explain existing NoDisplay, OnlyShowIn, NotShowIn, Omarchy hide-list and shadowing effects. Restoring removes only plugin-owned changes and must not expose an independently hidden entry. Show whether removal reveals a lower-priority entry. Never uninstall or delete shared assets without explicit confirmation of exact scope and verified ownership; surface cancellation and failures.

Manage global keybindings in a separately owned configuration fragment. Detect conflicts from the effective Hyprland bindings plus relevant source metadata, show the displaced action and require explicit replacement approval. Do not rewrite unrelated Lua. Validate reloads and roll back safely if the change fails; restoring must not erase another binding or later user edit. Design explicit behavior for shell restarts and in-place reloads based on tests.

Parse and serialize desktop entries according to their specification: preserve field codes and unrelated fields; handle quoting, spaces, percent signs, Unicode and URLs correctly. Use argument vectors, not shell interpolation. Shell evaluation is permitted only as an explicit user-selected mode; do not execute an entry simply to inspect it. Open arbitrary files using the platform file association, not by treating their contents as a command.

Write only to intended user-owned locations. Detect path and symlink attacks, pre-existing destinations, shared icons and external edits before mutation; report conflicts instead of overwriting. Use same-directory atomic writes and recoverable backups for approved replacements. Render untrusted names as plain text. No automatic network requests are required for the initial design.

## Constraints and compatibility

- Omarchy's supplementary hide scanner on this machine checks the default user applications directory; test and disclose differences when XDG_DATA_HOME is non-default.
- Chrome and other applications may regenerate their user-owned desktop files; persistence must be tested and conflict-safe, not assumed.
- Omarchy and Quickshell may cache launcher metadata or icons. Test create, edit, hide, restore and icon changes against the real launcher; provide a refresh or documented restart path when required.
- Preserve ownership and provenance. Detect whether helpers, an app update, or the user modified an entry since it was read.
- Support current Omarchy plugin installation and QML validation conventions. Keep UI responsive and keyboard accessible.

## Design alternatives considered

A separate management panel was selected: it changes user-level entries but keeps the native launcher intact, reducing upstream coupling. Cloning the Omarchy menu would put editing directly into the native UI, but requires maintaining a fork across Omarchy updates. A standalone desktop application could use the same backend but would not provide the requested integrated shell panel.

## Independent review

Two independent reviews covered architecture/compatibility and security/data loss. Blocking concerns were incorporated above: desktop-ID precedence and pre-existing overrides; collisions and external edits; correct Exec syntax; explicit distinctions among hide, remove, and uninstall; and effective binding conflicts. Additional requirements include safe symlink handling, non-default XDG behavior and isolated tests. No implementation or live user configuration was changed during review.

## Acceptance

- The panel can list, search, create, edit, hide, restore and safely remove the requested launcher types, with icon and shortcut management.
- Existing entries, user overrides, localized keys, desktop actions, and unrelated bindings survive operations and failures.
- Changes are demonstrated in the actual Omarchy launcher, including refresh and icon behavior. Chrome-managed entries are tested for regeneration.
- Automated tests use temporary HOME/XDG directories, stub external commands, and cover desktop IDs, conflicts, escapes, symlinks, failures, rollback and side-effect boundaries. GUI verification exercises the real panel and launcher separately from isolation tests.
- Tests prove that helper removers are never called for unrecorded, externally modified, or mismatched launcher paths or types, and cannot delete shared assets.
- Development work starts from the Markdown handoff; Aven tracking is not required on this machine.
