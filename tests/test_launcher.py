import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'backend' / 'launcher.py'

class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.user = root / 'user' / 'applications'
        self.system = root / 'system' / 'applications'
        self.user.mkdir(parents=True)
        self.system.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(root), XDG_DATA_HOME=str(root / 'user'), XDG_DATA_DIRS=str(root / 'system'), XDG_STATE_HOME=str(root / 'state'))
    def call(self, action, body=None, ok=True):
        p = subprocess.run([sys.executable, str(CLI), action], input=json.dumps(body or {}), text=True, capture_output=True, env=self.env)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        else:
            self.assertNotEqual(p.returncode, 0, p.stdout)
        return json.loads(p.stdout)
    def entry(self, id):
        return next(e for e in self.call('list')['entries'] if e['id'] == id)
    def test_nested_override_preserves_actions_and_restore(self):
        source = self.system / 'tools' / 'thing.desktop'
        source.parent.mkdir()
        original = '[Desktop Entry]\nType=Application\nName=Old\nName[fr]=Ancien\nExec=thing %U\nX-Extra=yes\n\n[Desktop Action Test]\nName=Action\nExec=thing --action\n'
        source.write_text(original)
        e = self.entry('tools-thing.desktop')
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Name': 'New'}})
        changed = (self.user / 'tools-thing.desktop').read_text()
        self.assertIn('Name[fr]=Ancien', changed)
        self.assertIn('[Desktop Action Test]', changed)
        self.assertIn('Exec=thing %U', changed)
        self.call('restore', {'id': e['id'], 'token': self.entry(e['id'])['token']})
        self.assertFalse((self.user / 'tools-thing.desktop').exists())
        self.assertEqual(source.read_text(), original)
    def test_external_change_blocks_restore_and_edit(self):
        p = self.user / 'owned.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Before\nExec=before\n')
        e = self.entry('owned.desktop')
        self.call('hide', {'id': e['id'], 'token': e['token']})
        p.write_text(p.read_text() + 'X-External=yes\n')
        e = self.entry(e['id'])
        self.call('restore', {'id': e['id'], 'token': e['token']}, ok=False)
        self.assertIn('X-External=yes', p.read_text())
    def test_create_literal_argv_and_collision(self):
        self.call('create', {'id':'my-app.desktop', 'name':'My App', 'kind':'application', 'argv':['/tmp/a b', '100%', 'a"b']})
        text = (self.user / 'my-app.desktop').read_text()
        self.assertIn('Exec="/tmp/a b" "100%%" "a\\\\"b"', text)
        self.call('create', {'id':'my-app.desktop', 'name':'Other', 'kind':'application', 'argv':['other']}, ok=False)
        self.assertEqual((self.user / 'my-app.desktop').read_text(), text)
    def test_interrupted_create_recovers_before_and_after_target_write(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('launcher_crash_test', CLI)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original_atomic = module.atomic
        for mode in ('before', 'after'):
            ident = mode + '.desktop'
            def interrupted(path, data, expected=None):
                if path.name == ident:
                    if mode == 'after':
                        original_atomic(path, data, expected)
                    raise SystemExit('simulated power loss')
                return original_atomic(path, data, expected)
            with patch.dict(os.environ, self.env, clear=True), patch.object(module, 'atomic', side_effect=interrupted):
                with self.assertRaises(SystemExit):
                    module.create({'id':ident, 'name':mode, 'kind':'command', 'argv':['true']})
            with patch.dict(os.environ, self.env, clear=True):
                record = module.state_read(ident)
                if mode == 'before':
                    self.assertIsNone(record)
                else:
                    self.assertTrue(record['created'])
                    self.assertEqual(record['written'], module.digest((self.user / ident).read_bytes()))

    def test_interrupted_edit_reconciles_or_reports_external_conflict(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('launcher_journal_test', CLI)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        p = self.user / 'journal.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Original\nExec=true\n')
        initial = self.entry('journal.desktop')
        original_atomic = module.atomic
        def interrupted(path, data, expected=None):
            if path == p:
                original_atomic(path, data, expected)
                raise SystemExit('simulated power loss')
            return original_atomic(path, data, expected)
        with patch.dict(os.environ, self.env, clear=True), patch.object(module, 'atomic', side_effect=interrupted):
            with self.assertRaises(SystemExit):
                module.mutate({'id':initial['id'], 'token':initial['token'], 'fields':{'Name':'Updated'}}, 'edit')
        e = self.entry('journal.desktop')
        self.assertTrue(e['owned'])
        self.call('restore', {'id':e['id'], 'token':e['token']})
        self.assertIn('Name=Original', p.read_text())
        initial = self.entry('journal.desktop')
        with patch.dict(os.environ, self.env, clear=True), patch.object(module, 'atomic', side_effect=interrupted):
            with self.assertRaises(SystemExit):
                module.mutate({'id':initial['id'], 'token':initial['token'], 'fields':{'Name':'Updated'}}, 'edit')
        p.write_text(p.read_text() + 'Comment=external\n')
        result = self.entry('journal.desktop')
        self.assertIn('Interrupted update conflicts', result['error'])
        self.call('restore', {'id':result['id'], 'token':result['token']}, ok=False)
        self.assertIn('Comment=external', p.read_text())

    def test_failed_target_write_does_not_leave_phantom_ownership(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('launcher_test_module', CLI)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original_atomic = module.atomic
        def failing_atomic(path, data, expected=None):
            if path.name == 'failed.desktop':
                raise OSError('simulated write failure')
            return original_atomic(path, data, expected)
        with patch.dict(os.environ, self.env, clear=True), patch.object(module, 'atomic', side_effect=failing_atomic):
            with self.assertRaises(OSError):
                module.create({'id':'failed.desktop', 'name':'Failed', 'kind':'command', 'argv':['true']})
            self.assertIsNone(module.state_read('failed.desktop'))

    def test_created_entry_launches_literal_arguments(self):
        import time
        output = Path(self.temp.name) / 'args.json'
        script = Path(self.temp.name) / 'capture.py'
        script.write_text('#!/usr/bin/env python3\nimport json, sys\nopen(sys.argv[1], "w").write(json.dumps(sys.argv[2:]))\n')
        script.chmod(0o755)
        args = ['space here', '100%', 'a"b', '$HOME', 'back\\slash', '日本語']
        self.call('create', {'id':'launch.desktop', 'name':'Launch', 'kind':'command', 'argv':[str(script), str(output)] + args})
        p = subprocess.run(['gio', 'launch', str(self.user / 'launch.desktop')], env=self.env, text=True, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        for _ in range(100):
            if output.exists():
                break
            time.sleep(0.02)
        self.assertEqual(json.loads(output.read_text()), args)

    def test_created_entry_passes_validator(self):
        self.call('create', {'id':'valid.desktop', 'name':'Valid', 'kind':'command', 'argv':['printf', 'with spaces', '100%', 'a"b', '$HOME', 'back\\slash']})
        result = subprocess.run(['desktop-file-validate', str(self.user / 'valid.desktop')], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_each_launcher_type_validates_without_running_target(self):
        marker = Path(self.temp.name) / 'executed'
        target = str(Path(self.temp.name) / 'example with spaces')
        cases = {
            'application': {'argv':['/bin/true', str(marker)]},
            'command': {'argv':['/bin/true', str(marker)]},
            'tui': {'argv':['/bin/true', str(marker)]},
            'script': {'target':target, 'argv':['--flag']},
            'file': {'target':target},
            'folder': {'target':target},
            'web': {'target':'https://example.org/a?x=1&y=2'},
        }
        for kind, fields in cases.items():
            with self.subTest(kind=kind):
                self.call('create', {'id':kind + '.desktop', 'name':kind, 'kind':kind, **fields})
                path = self.user / (kind + '.desktop')
                p = subprocess.run(['desktop-file-validate', str(path)], text=True, capture_output=True)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                data = path.read_text()
                if kind in ('file', 'folder', 'web'):
                    self.assertIn('Exec="xdg-open"', data)
                if kind == 'script':
                    self.assertIn('Exec="/bin/bash"', data)
                if kind == 'tui':
                    self.assertIn('Terminal=true', data)
        self.call('list')
        self.assertFalse(marker.exists())

    def test_browser_regeneration_is_detected(self):
        p = self.user / 'chrome-test.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Browser\nExec=chrome\n')
        e = self.entry('chrome-test.desktop')
        self.call('edit', {'id':e['id'], 'token':e['token'], 'fields':{'Name':'Customized'}})
        p.write_text('[Desktop Entry]\nType=Application\nName=Regenerated\nExec=chrome\n')
        e = self.entry('chrome-test.desktop')
        self.assertTrue(e['managed'])
        self.assertFalse(e['owned'])
        self.call('restore', {'id':e['id'], 'token':e['token']}, ok=False)
        self.assertIn('Regenerated', p.read_text())

    def test_same_directory_desktop_id_collision_cannot_be_mutated(self):
        nested = self.system / 'tools' / 'app.desktop'
        nested.parent.mkdir()
        flat = self.system / 'tools-app.desktop'
        nested.write_text('[Desktop Entry]\nType=Application\nName=Nested\nExec=true\n')
        flat.write_text('[Desktop Entry]\nType=Application\nName=Flat\nExec=true\n')
        e = self.entry('tools-app.desktop')
        self.assertTrue(e['ambiguous'])
        self.call('hide', {'id':e['id'], 'token':e['token']}, ok=False)
        self.assertFalse((self.user / e['id']).exists())

    def test_malformed_user_entry_masks_lower_priority_entry(self):
        (self.user / 'broken.desktop').write_text('not a desktop entry')
        (self.system / 'broken.desktop').write_text('[Desktop Entry]\nType=Application\nName=System\nExec=true\n')
        e = self.entry('broken.desktop')
        self.assertEqual(e['source'], 'user')
        self.assertTrue(e['error'])
        self.call('edit', {'id':e['id'], 'token':e['token'], 'fields':{'Name':'Oops'}}, ok=False)
        self.assertEqual((self.user / 'broken.desktop').read_text(), 'not a desktop entry')

    def test_visibility_and_chrome_provenance(self):
        self.env['XDG_CURRENT_DESKTOP'] = 'Hyprland'
        omarchy = Path(self.temp.name) / 'omarchy'
        hide_file = omarchy / 'default' / 'omarchy' / 'launcher.hides'
        hide_file.parent.mkdir(parents=True)
        hide_file.write_text('browser.desktop\n')
        self.env['OMARCHY_PATH'] = str(omarchy)
        (self.user / 'browser.desktop').write_text('[Desktop Entry]\nType=Application\nName=Browser\nExec=google-chrome --app=https://example.org\nOnlyShowIn=GNOME;\nX-Google-Chrome-Version=1\n')
        e = self.entry('browser.desktop')
        self.assertIn('OnlyShowIn excludes current desktop', e['visibilityReasons'])
        self.assertIn('Omarchy launcher hide list', e['visibilityReasons'])
        self.assertEqual(e['provenance'], 'browser-managed')

    def test_preserves_original_hidden_state(self):
        p = self.user / 'hidden.desktop'
        original = '[Desktop Entry]\nType=Application\nName=Hidden\nExec=true\nNoDisplay=true\n'
        p.write_text(original)
        e = self.entry('hidden.desktop')
        self.call('hide', {'id': e['id'], 'token': e['token']})
        e = self.entry(e['id'])
        self.call('restore', {'id': e['id'], 'token': e['token']})
        self.assertEqual(p.read_text(), original)

    def test_stale_token_rejected(self):
        p = self.system / 'stale.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Before\nExec=true\n')
        e = self.entry('stale.desktop')
        p.write_text(p.read_text() + 'Comment=Changed\n')
        self.call('edit', {'id':e['id'], 'token':e['token'], 'fields':{'Name':'After'}}, ok=False)
        self.assertFalse((self.user / e['id']).exists())

    def test_uninstall_requires_confirmation_and_opens_interactive_transaction(self):
        import time
        bindir = Path(self.temp.name) / 'bin'
        bindir.mkdir()
        marker = Path(self.temp.name) / 'terminal-args'
        (bindir / 'pacman').write_text('#!/bin/sh\ncase "$1" in -Qqo|-Rp) printf "test-pkg\\n" ;; *) exit 9 ;; esac\n')
        (bindir / 'pacman').chmod(0o755)
        (bindir / 'omarchy-launch-tui').write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$MARKER"\n')
        (bindir / 'omarchy-launch-tui').chmod(0o755)
        self.env['PATH'] = str(bindir) + os.pathsep + self.env['PATH']
        self.env['MARKER'] = str(marker)
        (self.system / 'pkg.desktop').write_text('[Desktop Entry]\nType=Application\nName=Package\nExec=true\n')
        e = self.entry('pkg.desktop')
        request = {'id':e['id'], 'token':e['token'], 'package':'test-pkg', 'removePackages':['test-pkg']}
        self.call('uninstall', {**request, 'confirmed':False}, ok=False)
        self.assertFalse(marker.exists())
        self.call('uninstall', {**request, 'confirmed':True, 'package':'other'}, ok=False)
        self.assertFalse(marker.exists())
        result = self.call('uninstall', {**request, 'confirmed':True})
        self.assertEqual(result['status'], 'terminal-started')
        for _ in range(100):
            if marker.exists(): break
            time.sleep(0.02)
        args = marker.read_text().splitlines()
        self.assertEqual(args, ['sudo', 'pacman', '-R', '--', 'test-pkg'])
        self.assertNotIn('--noconfirm', args)

    def test_uninstall_preview_identifies_only_verified_system_package(self):
        bindir = Path(self.temp.name) / 'bin'
        bindir.mkdir()
        fake = bindir / 'pacman'
        fake.write_text('#!/bin/sh\ncase "$1" in\n  -Qqo) printf "example-package\\n" ;;\n  -Rp) printf "example-package\\n" ;;\n  *) exit 9 ;;\nesac\n')
        fake.chmod(0o755)
        self.env['PATH'] = str(bindir) + os.pathsep + self.env['PATH']
        (self.system / 'package.desktop').write_text('[Desktop Entry]\nType=Application\nName=Package\nExec=true\n')
        e = self.entry('package.desktop')
        preview = self.call('uninstall-preview', {'id':e['id'], 'token':e['token']})
        self.assertEqual(preview['package'], 'example-package')
        self.assertEqual(preview['removePackages'], ['example-package'])
        self.assertEqual(preview['path'], str(self.system / 'package.desktop'))
        (self.user / 'unowned.desktop').write_text('[Desktop Entry]\nType=Application\nName=User\nExec=true\n')
        e = self.entry('unowned.desktop')
        self.call('uninstall-preview', {'id':e['id'], 'token':e['token']}, ok=False)
        fake.write_text('#!/bin/sh\nexit 1\n')
        e = self.entry('package.desktop')
        self.call('uninstall-preview', {'id':e['id'], 'token':e['token']}, ok=False)

    def test_removal_is_restricted_to_owned_entries(self):
        p = self.user / 'foreign.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Foreign\nExec=true\n')
        e = self.entry('foreign.desktop')
        self.call('remove', {'id':e['id'], 'token':e['token']}, ok=False)
        self.assertTrue(p.exists())
        self.call('create', {'id':'mine.desktop', 'name':'Mine', 'kind':'command', 'argv':['true']})
        e = self.entry('mine.desktop')
        self.call('remove', {'id':e['id'], 'token':e['token']})
        self.assertFalse((self.user / e['id']).exists())

    def test_symlink_destination_is_rejected(self):
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('untouched')
        (self.user / 'trap.desktop').symlink_to(outside)
        self.call('create', {'id':'trap.desktop', 'name':'Trap', 'kind':'application', 'argv':['true']}, ok=False)
        self.assertEqual(outside.read_text(), 'untouched')

    def test_unhide_clears_hidden_without_exposing_nodisplay(self):
        p = self.user / 'nodisplay.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=HiddenApp\nExec=true\nNoDisplay=true\n')
        e = self.entry('nodisplay.desktop')
        self.call('hide', {'id': e['id'], 'token': e['token']})
        self.assertTrue(self.entry('nodisplay.desktop')['hidden'])
        e = self.entry('nodisplay.desktop')
        self.call('unhide', {'id': e['id'], 'token': e['token']})
        after = self.entry('nodisplay.desktop')
        self.assertFalse(after['hidden'])
        self.assertTrue(after['noDisplay'])

    def test_edit_validates_required_and_clears_optional_fields(self):
        src = self.system / 'app.desktop'
        src.write_text('[Desktop Entry]\nType=Application\nName=App\nComment=Initial\nIcon=system-icon\nPath=/tmp\nExec=true\n')
        e = self.entry('app.desktop')
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Name': ''}}, ok=False)
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Exec': ''}}, ok=False)
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Icon': 'custom-icon', 'Path': '', 'Comment': ''}})
        updated = self.entry('app.desktop')
        self.assertEqual(updated['icon'], 'custom-icon')
        self.assertEqual(updated['originalIcon'], 'system-icon')
        text = (self.user / 'app.desktop').read_text()
        self.assertNotIn('Path=', text)
        self.assertNotIn('Comment=', text)
        res = subprocess.run(['desktop-file-validate', str(self.user / 'app.desktop')], text=True, capture_output=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_web_and_target_validation_rejects_unsafe_inputs(self):
        for bad in ('javascript:alert(1)', 'file:///etc/passwd', 'https://example.org/with space', ''):
            self.call('create', {'id': 'bad-web.desktop', 'name': 'Bad', 'kind': 'web', 'target': bad}, ok=False)
        for kind in ('file', 'folder', 'script'):
            self.call('create', {'id': f'bad-{kind}.desktop', 'name': 'Bad', 'kind': kind, 'target': ''}, ok=False)
        self.call('create', {'id': 'good-web.desktop', 'name': 'Good', 'kind': 'web', 'target': 'example.org/docs'})
        self.assertIn('https://example.org/docs', (self.user / 'good-web.desktop').read_text())

    def test_icons_discovery_is_local_and_respects_xdg_order(self):
        user_svg = Path(self.temp.name) / 'user' / 'icons' / 'hicolor' / 'scalable' / 'apps' / 'demo-app.svg'
        sys_png = Path(self.temp.name) / 'system' / 'icons' / 'Adwaita' / '48x48' / 'apps' / 'demo-app.png'
        other_svg = Path(self.temp.name) / 'system' / 'icons' / 'hicolor' / 'scalable' / 'apps' / 'other-tool.svg'
        for p in (user_svg, sys_png, other_svg):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('icon')
        res = self.call('icons', {'query': 'demo', 'limit': 20})
        self.assertEqual(res['icons'], [{'name': 'demo-app', 'path': str(user_svg)}])

    def test_markup_shaped_entry_name_round_trips_safely(self):
        payload = '<img src="https://evil.invalid/track">'
        self.call('create', {'id': 'markup.desktop', 'name': payload, 'kind': 'command', 'argv': ['true']})
        e = self.entry('markup.desktop')
        self.assertEqual(e['name'], payload)

    def test_duplicate_unrelated_keys_like_startup_wm_class_are_preserved(self):
        src = self.system / 'chrome-like.desktop'
        src.write_text('[Desktop Entry]\nType=Application\nName=Browser\nExec=browser\nStartupWMClass=Browser-one\nStartupWMClass=browser-two\n')
        e = self.entry('chrome-like.desktop')
        self.assertEqual(e['error'], '')
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Name': 'Custom Browser'}})
        text = (self.user / 'chrome-like.desktop').read_text()
        self.assertIn('StartupWMClass=Browser-one', text)
        self.assertIn('StartupWMClass=browser-two', text)

if __name__ == '__main__':
    unittest.main()
