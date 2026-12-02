import json
import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from backend.shortcuts import ShortcutManager, main


class ShortcutsTest(unittest.TestCase):
    def test_cli_lists_enriched_bindings_and_sourced_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp)
            hypr = cfg / "hypr"
            hypr.mkdir(parents=True)
            frag = hypr / "oh-my-launch.lua"
            live = [{"modmask": 64, "key": "E", "description": "Files", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "42", "submap": ""}]
            output = StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg)}), \
                 patch("sys.stdin", StringIO('{"action":"list"}')), \
                 patch("sys.stdout", output), \
                 patch("backend.shortcuts.query_bindings", return_value=live):
                self.assertEqual(main(), 0)
            data = json.loads(output.getvalue())
            self.assertEqual(data["status"], "ok")
            self.assertFalse(data["sourced"])
            self.assertEqual(data["fragmentPath"], str(frag))
            self.assertTrue(data["bindings"][0]["opaque"])
            self.assertEqual(data["bindings"][0]["chord"], "SUPER + E")

            (hypr / "hyprland.lua").write_text(f'pcall(dofile, "{frag}")\n')
            output = StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg)}), \
                 patch("sys.stdin", StringIO('{"action":"list"}')), \
                 patch("sys.stdout", output), \
                 patch("backend.shortcuts.query_bindings", return_value=live):
                self.assertEqual(main(), 0)
            self.assertTrue(json.loads(output.getvalue())["sourced"])

    def test_cli_previews_conflicts_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            frag = Path(tmp) / "oh-my-launch.lua"
            output = StringIO()
            bindings = [{"modmask": 64, "key": "E", "description": "Files", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "42", "submap": ""},
                        {"modmask": 64, "key": "B", "description": "Browser", "submap": ""}]
            req = json.dumps({"action": "preview", "chord": "super + e", "fragment_path": str(frag)})
            with patch("sys.stdin", StringIO(req)), patch("sys.stdout", output), patch("backend.shortcuts.query_bindings", return_value=bindings):
                self.assertEqual(main(), 0)
            res = json.loads(output.getvalue())
            self.assertEqual(len(res["conflicts"]), 1)
            self.assertEqual(res["conflicts"][0]["description"], "Files")
            self.assertTrue(res["conflicts"][0]["opaque"])
            self.assertFalse(frag.exists())

    def test_cli_set_and_remove_runtime_handles_without_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            frag = Path(tmp) / "oh-my-launch.lua"
            live = []
            eval_calls = []

            def fake_eval(code):
                eval_calls.append(code)
                if "hl.bind" in code:
                    live.append({"modmask": 64, "key": "A", "description": "App", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "7", "submap": ""})
                elif ":unbind()" in code:
                    live.clear()
                return "ok"

            with patch("backend.shortcuts.query_bindings", side_effect=lambda: list(live)), \
                 patch("backend.shortcuts.eval_lua", side_effect=fake_eval), \
                 patch("backend.shortcuts.reload_config", side_effect=AssertionError("reload must not run")):
                out1 = StringIO()
                req1 = json.dumps({"action": "set", "chord": "super + a", "name": "App", "desktop_id": "app.desktop", "fragment_path": str(frag)})
                with patch("sys.stdin", StringIO(req1)), patch("sys.stdout", out1):
                    self.assertEqual(main(), 0)
                self.assertEqual(json.loads(out1.getvalue())["status"], "saved")
                self.assertIn("_G.__oml_binds", frag.read_text())
                if shutil.which("luac"):
                    p = subprocess.run(["luac", "-p", str(frag)], capture_output=True, text=True)
                    self.assertEqual(p.returncode, 0, p.stderr)

                out2 = StringIO()
                req2 = json.dumps({"action": "remove", "chord": "SUPER + A", "fragment_path": str(frag)})
                with patch("sys.stdin", StringIO(req2)), patch("sys.stdout", out2):
                    self.assertEqual(main(), 0)
                self.assertEqual(json.loads(out2.getvalue())["status"], "removed")
                self.assertEqual(live, [])
                self.assertIn(":unbind()", eval_calls[-1])

    def test_unsourced_reload_mode_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            manager = ShortcutManager(path, query=lambda: [], reload=lambda: True, eval_fn=None)
            with self.assertRaisesRegex(RuntimeError, "not active"):
                manager.set("SUPER + A", "App", "app.desktop")
            self.assertFalse(path.exists())

    def test_existing_binding_requires_approval_and_reports_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            manager = ShortcutManager(path, query=lambda: [{"modmask": 64, "key": "E", "dispatcher": "exec", "arg": "old", "submap": ""}], eval_fn=lambda _: "ok")
            result = manager.set("SUPER + E", "Editor", "editor.desktop")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual(result["conflicts"][0]["arg"], "old")
            self.assertFalse(path.exists())

    def test_approved_replacement_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            conflict = {"modmask": 65, "key": "E", "dispatcher": "exec", "arg": "old", "submap": ""}
            eval_calls = []
            manager = ShortcutManager(path, query=lambda: [conflict], eval_fn=lambda code: eval_calls.append(code) or "ok", verify=lambda bindings: True)
            result = manager.set("shift + super + e", "Editor", "editor.desktop", replace=True, expected_conflicts=[conflict])
            self.assertEqual(result["status"], "saved")
            self.assertEqual(len(result["conflicts"]), 1)
            self.assertIn('_oml_bind("SHIFT + SUPER + E"', path.read_text())
            self.assertIn('hl.unbind("SHIFT + SUPER + E")', eval_calls[0])
            manager.remove("SUPER + SHIFT + E")
            self.assertNotIn('"SHIFT + SUPER + E"', path.read_text())
            self.assertIn(":unbind()", eval_calls[1])

    def test_changed_conflict_requires_new_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            conflict = {"modmask": 64, "key": "E", "arg": "new action", "submap": ""}
            manager = ShortcutManager(path, query=lambda: [conflict], eval_fn=lambda _: "ok")
            result = manager.set("SUPER + E", "Editor", "editor.desktop", replace=True,
                                 expected_conflicts=[{"modmask": 64, "key": "E", "arg": "old action", "submap": ""}])
            self.assertEqual(result["status"], "conflict")
            self.assertEqual(result["conflicts"][0]["arg"], "new action")
            self.assertFalse(path.exists())

    def test_eval_failure_restores_previous_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            manager = ShortcutManager(path, query=lambda: [], eval_fn=lambda _: "ok", verify=lambda bindings: True)
            manager.set("SUPER + A", "App", "app.desktop")
            before = path.read_bytes(), manager.state.read_bytes()

            def failing_eval(code):
                if "other.desktop" in code:
                    raise RuntimeError("eval boom")
                return "ok"

            manager.eval_fn = failing_eval
            with self.assertRaises(RuntimeError):
                manager.set("SUPER + B", "Other", "other.desktop")
            self.assertEqual(before, (path.read_bytes(), manager.state.read_bytes()))

    def test_external_edits_and_symlinks_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shortcuts.lua"
            manager = ShortcutManager(path, query=lambda: [], eval_fn=lambda _: "ok", verify=lambda bindings: True)
            manager.set("SUPER + A", "App", "app.desktop")
            path.write_text("-- user edit\n")
            with self.assertRaisesRegex(ValueError, "externally"):
                manager.remove("SUPER + A")
            self.assertEqual(path.read_text(), "-- user edit\n")
            path.unlink()
            target = Path(tmp) / "target"
            target.write_text("keep")
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                manager.set("SUPER + B", "App", "app.desktop")
            self.assertEqual(target.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
