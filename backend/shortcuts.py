"""Conflict-aware management of Hyprland shortcuts via runtime handles and an owned Lua fragment."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys

if __package__:
    from .launcher import Conflict, atomic, open_dir, read_at, remove_checked
else:
    from launcher import Conflict, atomic, open_dir, read_at, remove_checked

MODIFIERS = {"SHIFT": 1, "CAPS": 2, "CTRL": 4, "ALT": 8,
             "MOD2": 16, "MOD3": 32, "SUPER": 64, "MOD5": 128}
ALIASES = {"CONTROL": "CTRL", "META": "SUPER", "WIN": "SUPER"}


def normalize(chord):
    if not isinstance(chord, str):
        raise ValueError("Invalid shortcut")
    parts = [p.strip().upper() for p in chord.split("+")]
    if not parts or any(not p for p in parts):
        raise ValueError("Invalid shortcut")
    key = parts.pop()
    if not re.fullmatch(r"[A-Z0-9_]+", key):
        raise ValueError("Invalid shortcut key")
    mods = [ALIASES.get(p, p) for p in parts]
    if any(p not in MODIFIERS for p in mods) or len(set(mods)) != len(mods):
        raise ValueError("Invalid shortcut modifiers")
    return " + ".join([m for m in MODIFIERS if m in mods] + [key]), sum(MODIFIERS[m] for m in mods), key


def format_chord(modmask, key):
    mods = [name for name, bit in MODIFIERS.items() if (modmask or 0) & bit]
    return " + ".join(mods + [str(key or "").upper()])


def default_fragment_path():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config_home / "hypr" / "oh-my-launch.lua"


def is_fragment_sourced(fragment_path):
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    hyprland_lua = config_home / "hypr" / "hyprland.lua"
    if hyprland_lua.is_symlink() or not hyprland_lua.is_file():
        return False
    try:
        text = hyprland_lua.read_text(encoding="utf-8")
    except OSError:
        return False
    stem = Path(fragment_path).stem
    for line in text.splitlines():
        code = line.split("--", 1)[0].strip()
        if not code:
            continue
        if stem in code and re.search(r"\b(?:dofile|require)\b", code):
            return True
    return False


def query_bindings():
    result = subprocess.run(["hyprctl", "-j", "binds"], check=True, capture_output=True, text=True, timeout=10)
    bindings = json.loads(result.stdout)
    if not isinstance(bindings, list):
        raise ValueError("Unexpected Hyprland bindings response")
    return bindings


def eval_lua(code):
    result = subprocess.run(["hyprctl", "eval", code], capture_output=True, text=True, timeout=10)
    out = (result.stdout or "").strip()
    err = (result.stderr or "").strip()
    if result.returncode != 0 or out.startswith("error:"):
        raise RuntimeError(err or out or "Hyprland eval rejected shortcut update")
    return out


def reload_config():
    result = subprocess.run(["hyprctl", "reload"], capture_output=True, text=True, timeout=10)
    errors = subprocess.run(["hyprctl", "configerrors"], capture_output=True, text=True, timeout=10)
    return result.returncode == 0 and errors.returncode == 0 and errors.stdout.strip() in ("", "ok")


def enrich_binding(binding):
    item = dict(binding)
    dispatcher = str(item.get("dispatcher") or "")
    arg = str(item.get("arg") or "")
    opaque = (dispatcher.startswith("HL.Dispatcher") or dispatcher.startswith("function:")) and arg.isdigit()
    item["opaque"] = opaque
    item["chord"] = format_chord(item.get("modmask", 0), item.get("key", ""))
    if isinstance(item.get("description"), str):
        item["description"] = re.sub(r" \[oh-my-launch:[a-f0-9]{32}\]$", "", item["description"])
    return item


def _lua(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control characters are not supported")
    return json.dumps(value, ensure_ascii=False)


def _launch_command(desktop_id):
    if desktop_id == "@oh-my-launch":
        return "omarchy-shell frostmute.oh-my-launch toggle"
    return "gtk-launch -- " + shlex.quote(desktop_id)


def _description(item):
    marker = item.get("marker")
    return f'{item["name"]} [oh-my-launch:{marker}]' if marker else item["name"]


def _read_optional(path):
    try:
        directory = open_dir(path.parent)
        try:
            return read_at(directory, path.name).decode()
        finally:
            os.close(directory)
    except FileNotFoundError:
        return None


@contextmanager
def _write_lock(path):
    directory = open_dir(path.parent, create=True)
    try:
        fd = os.open(".oh-my-launch.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _matching_live(bindings, mask, key):
    return [b for b in bindings
            if not b.get("submap") and b.get("modmask") == mask and str(b.get("key", "")).upper() == key]


_UNSET = object()


class ShortcutManager:
    def __init__(self, path, query=None, reload=None, verify=None, eval_fn=_UNSET):
        self.path = Path(path)
        self.state = self.path.with_suffix(self.path.suffix + ".json")
        self.query = query or query_bindings
        self.reload = reload or reload_config
        self.eval_fn = eval_lua if eval_fn is _UNSET else eval_fn
        self.verify = verify or self._verify_active

    def _matches_owned(self, live_binding, item):
        dispatcher = str(live_binding.get("dispatcher") or "")
        return (bool(item.get("marker"))
                and dispatcher.startswith("HL.Dispatcher")
                and live_binding.get("description") == _description(item))

    def _verify_active(self, bindings):
        live = self.query()
        for chord, item in bindings.items():
            _, mask, key = normalize(chord)
            if not any(self._matches_owned(b, item) for b in _matching_live(live, mask, key)):
                return False
        return True

    def _read(self):
        if self.path.is_symlink() or self.state.is_symlink():
            raise ValueError("Unsafe shortcut file")
        source = _read_optional(self.path)
        saved = _read_optional(self.state)
        if source is None and saved is None:
            return {}, None, None
        if source is None or saved is None:
            raise ValueError("Shortcut fragment or state is missing")
        data = json.loads(saved)
        if hashlib.sha256(source.encode()).hexdigest() != data.get("sha256"):
            raise ValueError("Shortcut fragment was modified externally")
        return data["bindings"], source, saved

    def owned(self):
        bindings, _, _ = self._read()
        return bindings

    def migrate(self):
        bindings, source, state = self._read()
        if not any(item.get("replace") for item in bindings.values()):
            return {"status": "current"}
        self._write_and_apply(bindings, source, state, lambda: None, lambda: True)
        return {"status": "migrated"}

    def _render_fragment(self, bindings):
        lines = [
            "-- Generated by Oh-My-Launch. Source this file from hyprland.lua after your other bindings.",
            "_G.__oml_binds = _G.__oml_binds or {}",
            "local function _oml_bind(chord, desc, cmd)",
            "  if _G.__oml_binds[chord] then pcall(function() _G.__oml_binds[chord]:unbind() end) end",
            "  _G.__oml_binds[chord] = hl.bind(chord, hl.dsp.exec_cmd(cmd), { description = desc })",
            "end",
        ]
        for chord, item in sorted(bindings.items()):
            if item.get("suspended") or item.get("replace"):
                continue
            command = _launch_command(item["desktop_id"])
            lines.append(
                f'_oml_bind({_lua(chord)}, {_lua(_description(item))}, {_lua(command)})'
            )
        return "\n".join(lines) + "\n"

    def _runtime_set(self, chord, item, had_owned):
        command = _launch_command(item["desktop_id"])
        parts = ["_G.__oml_binds = _G.__oml_binds or {}"]
        if had_owned:
            parts.append(f"if _G.__oml_binds[{_lua(chord)}] then pcall(function() _G.__oml_binds[{_lua(chord)}]:unbind() end); _G.__oml_binds[{_lua(chord)}] = nil end")
        parts.append(
            f"_G.__oml_binds[{_lua(chord)}] = hl.bind({_lua(chord)}, hl.dsp.exec_cmd({_lua(command)}), {{ description = {_lua(_description(item))} }})"
        )
        self.eval_fn("; ".join(parts))

    def _runtime_remove(self, chord):
        code = (
            f"if _G.__oml_binds and _G.__oml_binds[{_lua(chord)}] then "
            f"_G.__oml_binds[{_lua(chord)}]:unbind(); _G.__oml_binds[{_lua(chord)}] = nil end"
        )
        self.eval_fn(code)

    def _write_and_apply(self, bindings, old_source, old_state, apply_fn, verify, rollback_runtime=None):
        # Strip the flag written by older versions so any rewritten fragment
        # preserves foreign chords even after a compositor restart.
        bindings = {chord: {**{key: value for key, value in item.items() if key != "replace"},
                            **({"suspended": True} if item.get("replace") else {})}
                    for chord, item in bindings.items()}
        source = self._render_fragment(bindings)
        state = json.dumps(
            {"sha256": hashlib.sha256(source.encode()).hexdigest(), "bindings": bindings},
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        written = []
        runtime_attempted = False
        try:
            atomic(self.path, source.encode(), old_source.encode() if old_source is not None else None)
            written.append((self.path, source, old_source))
            atomic(self.state, state.encode(), old_state.encode() if old_state is not None else None)
            written.append((self.state, state, old_state))
            runtime_attempted = True
            apply_fn()
            if not verify():
                raise RuntimeError("Could not verify shortcut update in Hyprland")
        except Exception as original:
            runtime_error = None
            if runtime_attempted and rollback_runtime is not None:
                try:
                    rollback_runtime()
                except Exception as exc:
                    runtime_error = exc
            for path, new, old in reversed(written):
                if old is None:
                    remove_checked(path, new.encode())
                else:
                    atomic(path, old.encode(), new.encode())
            if runtime_attempted and self.eval_fn is None:
                self.reload()
            if runtime_error:
                raise RuntimeError(f"{original}; runtime recovery also failed: {runtime_error}") from original
            raise

    def _conflicts_for(self, mask, key, own_item=None):
        matches = _matching_live(self.query(), mask, key)
        if own_item is not None:
            filtered = []
            skipped = False
            for b in matches:
                if not skipped and self._matches_owned(b, own_item):
                    skipped = True
                    continue
                filtered.append(b)
            matches = filtered
        return matches

    def preview(self, chord):
        chord, mask, key = normalize(chord)
        bindings, _, _ = self._read()
        conflicts = self._conflicts_for(mask, key, bindings.get(chord))
        return {"chord": chord, "conflicts": [enrich_binding(c) for c in conflicts], "owned": chord in bindings}

    def set(self, chord, name, desktop_id, replace=False, expected_conflicts=None):
        chord, mask, key = normalize(chord)
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(desktop_id, str)
            or not desktop_id.strip()
            or (
                desktop_id != "@oh-my-launch"
                and (
                    not desktop_id.endswith(".desktop")
                    or desktop_id != desktop_id.strip()
                    or desktop_id.startswith(".")
                    or "/" in desktop_id
                    or "\\" in desktop_id
                    or any(ord(c) < 32 or ord(c) == 127 for c in desktop_id)
                )
            )
        ):
            raise ValueError("Provide a name and desktop ID")
        name = name.strip()
        _lua(name)
        _lua(desktop_id)
        bindings, source, state = self._read()
        old_item = bindings.get(chord)
        conflicts = self._conflicts_for(mask, key, old_item)
        if conflicts:
            return {"status": "conflict", "chord": chord, "conflicts": [enrich_binding(c) for c in conflicts]}
        new_bindings = dict(bindings)
        new_item = {"name": name, "desktop_id": desktop_id, "marker": secrets.token_hex(16)}
        new_bindings[chord] = new_item
        previous_active = self._verify_active({chord: old_item}) if old_item and old_item.get("marker") else False

        if self.eval_fn is not None:
            def apply_fn():
                self._runtime_set(chord, new_item, old_item is not None)

            def rollback_runtime():
                self._runtime_remove(chord)
                if old_item and old_item.get("marker") and previous_active:
                    self._runtime_set(chord, old_item, False)
        else:
            def apply_fn():
                if not self.reload():
                    raise RuntimeError("Hyprland rejected shortcut configuration")
            rollback_runtime = None

        def verify():
            return self.verify({chord: new_item}) and not self._conflicts_for(mask, key, new_item)

        self._write_and_apply(new_bindings, source, state, apply_fn, verify, rollback_runtime)
        return {"status": "saved", "chord": chord, "conflicts": []}

    def remove(self, chord):
        chord, mask, key = normalize(chord)
        bindings, source, state = self._read()
        if chord not in bindings:
            raise ValueError("Shortcut is not owned by Oh-My-Launch")
        old_item = bindings[chord]
        previous_active = self._verify_active({chord: old_item}) if old_item.get("marker") else False
        new_bindings = dict(bindings)
        del new_bindings[chord]

        if self.eval_fn is not None:
            def apply_fn():
                self._runtime_remove(chord)

            def rollback_runtime():
                if previous_active and not self._verify_active({chord: old_item}):
                    self._runtime_set(chord, old_item, False)
        else:
            def apply_fn():
                if not self.reload():
                    raise RuntimeError("Hyprland rejected shortcut configuration")
            rollback_runtime = None

        def verify():
            return not any(self._matches_owned(binding, old_item)
                           for binding in _matching_live(self.query(), mask, key))

        self._write_and_apply(new_bindings, source, state, apply_fn, verify, rollback_runtime)
        return {"status": "removed", "chord": chord}


def main():
    """JSON-over-stdio entry point. Only edits Oh-My-Launch's owned fragment and runtime handles."""
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("Request must be an object")
        action = request["action"]
        fragment = default_fragment_path()
        if request.get("fragment_path") and Path(request["fragment_path"]) != fragment:
            raise ValueError("Only the managed fragment at " + str(fragment) + " is supported")
        manager = ShortcutManager(fragment)
        sourced = is_fragment_sourced(manager.path)
        if action == "list":
            live = [enrich_binding(b) for b in manager.query()]
            owned = manager.owned()
            result = {
                "status": "ok",
                "bindings": live,
                "owned": owned,
                "legacyReplacement": any(item.get("replace") for item in owned.values()),
                "fragmentPath": str(manager.path),
                "sourced": sourced,
            }
        elif action == "preview":
            preview = manager.preview(request["chord"])
            result = {
                "status": "ok",
                **preview,
                "fragmentPath": str(manager.path),
                "sourced": sourced,
            }
        elif action == "set":
            with _write_lock(fragment):
                res = manager.set(request["chord"], request["name"], request["desktop_id"])
            result = {**res, "fragmentPath": str(manager.path), "sourced": sourced}
        elif action == "remove":
            with _write_lock(fragment):
                res = manager.remove(request["chord"])
            result = {**res, "fragmentPath": str(manager.path), "sourced": sourced}
        elif action == "migrate":
            with _write_lock(fragment):
                result = manager.migrate()
        else:
            raise ValueError("Unknown shortcut action")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (Conflict, KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
