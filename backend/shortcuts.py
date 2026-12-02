"""Conflict-aware management of Hyprland shortcuts via runtime handles and an owned Lua fragment."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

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
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        if stem in stripped and ("dofile" in stripped or "require" in stripped):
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
    return item


def _lua(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control characters are not supported")
    return json.dumps(value, ensure_ascii=False)


def _launch_command(desktop_id):
    return "gtk-launch -- " + shlex.quote(desktop_id)


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe shortcut file")
    fd, name = tempfile.mkstemp(prefix=".oh-my-launch-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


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
        command = _launch_command(item["desktop_id"])
        dispatcher = str(live_binding.get("dispatcher") or "")
        if dispatcher == "exec" and live_binding.get("arg") == command:
            return True
        if dispatcher.startswith("HL.Dispatcher") and live_binding.get("description") == item["name"]:
            return True
        return False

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
        if not self.path.exists() and not self.state.exists():
            return {}, None, None
        if not self.path.is_file() or not self.state.is_file():
            raise ValueError("Shortcut fragment or state is missing")
        source = self.path.read_text(encoding="utf-8")
        saved = self.state.read_text(encoding="utf-8")
        data = json.loads(saved)
        if hashlib.sha256(source.encode()).hexdigest() != data.get("sha256"):
            raise ValueError("Shortcut fragment was modified externally")
        return data["bindings"], source, saved

    def owned(self):
        bindings, _, _ = self._read()
        return bindings

    def _render_fragment(self, bindings):
        lines = [
            "-- Generated by Oh-My-Launch. Source this file from hyprland.lua after your other bindings.",
            "_G.__oml_binds = _G.__oml_binds or {}",
            "local function _oml_bind(chord, desc, cmd, replace)",
            "  if _G.__oml_binds[chord] then pcall(function() _G.__oml_binds[chord]:unbind() end) end",
            "  if replace then hl.unbind(chord) end",
            "  _G.__oml_binds[chord] = hl.bind(chord, hl.dsp.exec_cmd(cmd), { description = desc })",
            "end",
        ]
        for chord, item in sorted(bindings.items()):
            command = _launch_command(item["desktop_id"])
            lines.append(
                f'_oml_bind({_lua(chord)}, {_lua(item["name"])}, {_lua(command)}, {"true" if item.get("replace") else "false"})'
            )
        return "\n".join(lines) + "\n"

    def _runtime_set(self, chord, item, had_owned, replace):
        command = _launch_command(item["desktop_id"])
        parts = ["_G.__oml_binds = _G.__oml_binds or {}"]
        if had_owned:
            parts.append(f"if _G.__oml_binds[{_lua(chord)}] then pcall(function() _G.__oml_binds[{_lua(chord)}]:unbind() end); _G.__oml_binds[{_lua(chord)}] = nil end")
        if replace:
            parts.append(f"hl.unbind({_lua(chord)})")
        parts.append(
            f"_G.__oml_binds[{_lua(chord)}] = hl.bind({_lua(chord)}, hl.dsp.exec_cmd({_lua(command)}), {{ description = {_lua(item['name'])} }})"
        )
        self.eval_fn("; ".join(parts))

    def _runtime_remove(self, chord):
        code = (
            f"if _G.__oml_binds and _G.__oml_binds[{_lua(chord)}] then "
            f"_G.__oml_binds[{_lua(chord)}]:unbind(); _G.__oml_binds[{_lua(chord)}] = nil end"
        )
        self.eval_fn(code)

    def _write_and_apply(self, bindings, old_source, old_state, apply_fn, rollback_runtime=None):
        source = self._render_fragment(bindings)
        state = json.dumps(
            {"sha256": hashlib.sha256(source.encode()).hexdigest(), "bindings": bindings},
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        written = []
        try:
            _atomic(self.path, source)
            written.append((self.path, source, old_source))
            _atomic(self.state, state)
            written.append((self.state, state, old_state))
            apply_fn()
            if not self.verify(bindings):
                raise RuntimeError("Shortcut is not active in Hyprland")
        except Exception:
            if rollback_runtime is not None:
                try:
                    rollback_runtime()
                except Exception:
                    pass
            for path, new, old in reversed(written):
                if path.is_symlink() or not path.is_file() or path.read_text(encoding="utf-8") != new:
                    raise RuntimeError("Shortcut recovery stopped: file changed externally")
                if old is None:
                    path.unlink()
                else:
                    _atomic(path, old)
            if self.eval_fn is None:
                self.reload()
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
        if not isinstance(name, str) or not name.strip() or not isinstance(desktop_id, str) or not desktop_id or "/" in desktop_id or not desktop_id.endswith(".desktop"):
            raise ValueError("Provide a name and desktop ID")
        name = name.strip()
        _lua(name)
        _lua(desktop_id)
        bindings, source, state = self._read()
        old_item = bindings.get(chord)
        conflicts = self._conflicts_for(mask, key, old_item)
        if conflicts:
            norm_expected = [dict(c) for c in (expected_conflicts or [])]
            enriched = [enrich_binding(c) for c in conflicts]
            # Compare against raw or enriched conflicts supplied by the caller.
            if not replace or (conflicts != norm_expected and enriched != norm_expected):
                return {"status": "conflict", "chord": chord, "conflicts": enriched}
        new_bindings = dict(bindings)
        new_item = {"name": name, "desktop_id": desktop_id, "replace": bool(conflicts)}
        new_bindings[chord] = new_item

        if self.eval_fn is not None:
            def apply_fn():
                self._runtime_set(chord, new_item, old_item is not None, bool(conflicts))

            def rollback_runtime():
                self._runtime_remove(chord)
                if old_item is not None:
                    self._runtime_set(chord, old_item, False, False)
        else:
            def apply_fn():
                if not self.reload():
                    raise RuntimeError("Hyprland rejected shortcut configuration")
            rollback_runtime = None

        self._write_and_apply(new_bindings, source, state, apply_fn, rollback_runtime)
        return {"status": "saved", "chord": chord, "conflicts": [enrich_binding(c) for c in conflicts]}

    def remove(self, chord):
        chord, _, _ = normalize(chord)
        bindings, source, state = self._read()
        if chord not in bindings:
            raise ValueError("Shortcut is not owned by Oh-My-Launch")
        old_item = bindings[chord]
        new_bindings = dict(bindings)
        del new_bindings[chord]

        if self.eval_fn is not None:
            def apply_fn():
                self._runtime_remove(chord)

            def rollback_runtime():
                self._runtime_set(chord, old_item, False, False)
        else:
            def apply_fn():
                if not self.reload():
                    raise RuntimeError("Hyprland rejected shortcut configuration")
            rollback_runtime = None

        self._write_and_apply(new_bindings, source, state, apply_fn, rollback_runtime)
        return {"status": "removed", "chord": chord}


def main():
    """JSON-over-stdio entry point. Only edits Oh-My-Launch's owned fragment and runtime handles."""
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("Request must be an object")
        action = request["action"]
        fragment = Path(request["fragment_path"]) if request.get("fragment_path") else default_fragment_path()
        manager = ShortcutManager(fragment)
        sourced = is_fragment_sourced(manager.path)
        if action == "list":
            live = [enrich_binding(b) for b in manager.query()]
            owned = manager.owned()
            result = {
                "status": "ok",
                "bindings": live,
                "owned": owned,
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
            res = manager.set(
                request["chord"],
                request["name"],
                request["desktop_id"],
                replace=bool(request.get("replace", False)),
                expected_conflicts=request.get("expected_conflicts"),
            )
            result = {**res, "fragmentPath": str(manager.path), "sourced": sourced}
        elif action == "remove":
            res = manager.remove(request["chord"])
            result = {**res, "fragmentPath": str(manager.path), "sourced": sourced}
        else:
            raise ValueError("Unknown shortcut action")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (KeyError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
