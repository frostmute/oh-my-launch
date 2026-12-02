# Hyprland shortcut investigation

These are observations from a disposable nested instance of the installed Hyprland (0.57 Lua configuration), not guarantees for other versions. Its `HOME`, config and cache were temporary, and `hyprctl` commands targeted the nested instance's distinct `HYPRLAND_INSTANCE_SIGNATURE`. No changes were made to the user's configuration or running bindings.

The nested config bound `SUPER + A` with description `Static` and loaded a temporary fragment using Lua `dofile`. A runtime `hyprctl eval` added `SUPER + B` with description `Dynamic`. Both appeared in `hyprctl -j binds`. The following checks were then made:

1. An atomic rename replaced the fragment with a binding for `SUPER + C`. After one second, A and B remained; C was not active. In this test `dofile` did not register the fragment for automatic reload.
2. `hyprctl eval` added C without disturbing A or B. `hyprctl eval 'hl.unbind("SUPER + C")'` removed C and retained A and B.
3. `hyprctl reload config-only` returned `ok`. A and C were present afterward, and B was gone. Thus even a reload for an unrelated new shortcut can erase a dynamically registered binding.
4. A fresh nested Hyprland process using the same temporary config and fragment started with A and C present. B, which existed only at runtime, was absent.
5. Two distinct runtime binds were registered on `SUPER + B`, one `Dynamic` and one `Owned duplicate`. Calling `:unbind()` on the handle returned by the second `hl.bind` removed only that binding; `Dynamic` remained. `hyprctl repl` could inspect a global holding the handle.

For Lua bindings, the live JSON reported `HL.Dispatcher(exec_cmd)` and an opaque numeric `arg`, rather than the command itself. `omarchy-menu-keybindings` reconstructs some actions by running the user's Lua config under stubs; that is not a complete or passive provenance check for arbitrary dynamic bindings.

These observations led to the current design in `backend/shortcuts.py`: applying unconflicted or explicitly approved bindings with runtime `hyprctl eval`, retaining handles in `_G.__oml_binds[chord]`, and persisting them in an owned Lua fragment (`~/.config/hypr/oh-my-launch.lua`) avoids `hyprctl reload` (preserving unrelated dynamic bindings) and permits targeted `:unbind()` removal. Live `list` and `preview` queries enrich opaque `HL.Dispatcher(...)` bindings with `opaque: true` so the UI never guesses hidden actions. Isolated unit tests verify runtime handle management, conflict approval, rollback, and Lua syntax (`luac -p`); interactive live-session activation remains part of the manual acceptance checklist in `docs/TESTING.md`.

To reproduce safely, start a separate nested Hyprland process using a temporary HOME and a minimal `--config` with a static `hl.bind` and a `dofile` fragment. Identify its newly created IPC signature and pass that signature explicitly to every `hyprctl` invocation. Do not run the reload or `eval` probes against the primary session. Terminate only the nested process after collecting results. A headless attempt in this environment failed because no `/dev/dri` render device was exposed; the nested Wayland backend worked.
