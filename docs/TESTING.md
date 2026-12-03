# Testing Oh-My-Launch

The automated tests and the live desktop checks answer different questions. The
tests should use disposable home and XDG directories, with external commands
stubbed; they must never alter your real launchers, bindings, or installed
packages. A passing isolated test does not establish that Omarchy's running
launcher has refreshed or that a browser will preserve an edited entry.

## Automated checks

From the repository root, run `./tests/check`. The default run requires Python 3,
the Omarchy CLI, `gio` (GLib), and `desktop-file-validate` (desktop-file-utils).
The unit suites use Python's standard library and temporary user directories.
They run a disposable local fixture via `gio`; they do not launch real entries.
Selectors are:

| Command | Scope |
| --- | --- |
| `./tests/check unit` | Launcher and shortcut backend unit suites |
| `./tests/check launcher` | Launcher backend suite |
| `./tests/check desktop-entries`, `launcher-types`, `visibility-removal`, or `icons` | Aliases for the full launcher backend suite; these do not imply complete coverage of each planned feature |
| `./tests/check shortcuts` | Shortcut backend suite |
| `./tests/check validation` | `omarchy plugin validate .` |
| `./tests/check ui` | Manifest validation and QML `textFormat: Text.PlainText` check; interactive GUI checks are separate |
| `./tests/check all` | Both unit suites, manifest validation, and QML `PlainText` check (the default) |

Unknown selectors fail. A successful `ui` or `all` run verifies manifest schema and `PlainText` sinks, not interactive clicks or native-launcher cache behavior. Complete the live checklist below separately and record its results.

## Verified Checks (2026-12-02)

- `./tests/check` runs launcher and shortcut regressions, Omarchy manifest
  validation, and the QML plain-text check.
- The shortcut safety fix was exercised through the backend CLI in a disposable
  nested Hyprland 0.57.2 session. Assigning an occupied chord preserved its
  dynamic binding, and assigning, updating, and removing a free chord preserved
  unrelated static and dynamic bindings.
- `omarchy-agent-look-plugin /home/frost/Projects/oh-my-launch` and `--set previewOpen=true`: **passed** (rendered `27x26` widget with zero QML errors or warnings).
- Live read-only backend probes on Hyprland `0.57.2`:
  - `python3 backend/launcher.py list`: **passed** (discovered 135 entries: 96 system, 24 user, 15 browser-managed; 0 parse errors).
  - `python3 backend/shortcuts.py` (`list` and `preview` on `SUPER + E`): **passed** (240 live bindings, conflict detection on `File manager` marked `opaque: true`).
- Interactive live mutation checklist (creating/hiding/restoring disposable entries, live shortcut activation, browser regeneration, non-default `XDG_DATA_HOME`): **not run** against the user's live session (requires disposable entries or explicit consent).

## Live desktop checklist

Use a disposable launcher and a nonessential shortcut in a development
session. Do not uninstall an application as a test. Record the Omarchy and
Hyprland versions, the plugin revision, and any unexpected behavior alongside
the results. Check both the management panel and the **native launcher**:

1. Create a launcher, find it in the native launcher, and launch it. Rename it
   and check that the new name appears. Change its icon to a local image and
   then an installed theme icon; check both in the native launcher.
2. Hide the disposable entry, verify its absence, restore it, and verify its
   return. Remove the disposable launcher and check whether another entry with
   the same desktop ID is revealed.
3. Create and launch examples for an application, a URL, a terminal program,
   a command, a Bash script, and a file and a folder. Include a target and an
   argument containing spaces. Verify that a file opens through its associated
   application and that inspecting an entry does not run it.
4. Assign a nonessential shortcut, check its action in Hyprland, update it, and
   remove it. Try to assign an occupied chord. The existing action should be
   shown and remain active. Verify unrelated runtime bindings throughout.
5. Test a browser-managed launcher with a disposable browser profile. Regenerate
   it and check whether an edit persists or is reported as a conflict.
6. Repeat discovery and visibility checks with a non-default `XDG_DATA_HOME`.
   Omarchy's supplementary visibility scanner may use the default user
   applications directory even when XDG resolution uses another directory.

For each operation, record whether changes appeared immediately, needed a
refresh, or required a shell restart. Do not assume a restart is necessary or
sufficient without observing it. Stop if a check would affect an existing
launcher or binding whose ownership is uncertain.

## Conflict and recovery checks

Using disposable files, edit an entry externally after the panel has read it,
then attempt an edit or restore. The operation should report a conflict and
preserve the external edit. Repeat for an existing user override and for a
plugin-managed shortcut fragment. Check that cancellation and failed reloads
leave the prior state recoverable. Never infer ownership from the display name.

Keep the test evidence distinct from expectations: mark each check as passed,
failed, or not run, and describe the observed refresh and regeneration behavior.
