import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call as mock_call, patch

from backend import launcher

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

    def test_edit_refuses_external_change_between_discovery_and_write(self):
        original = b'[Desktop Entry]\nType=Application\nName=Before\nExec=true\n'
        for parent in (self.user, self.system):
            with self.subTest(parent=parent):
                path = parent / (parent.parent.name + '.desktop')
                path.write_bytes(original)
                entry = self.entry(path.name)
                external = original.replace(b'Before', b'External edit')
                read_target = launcher.target_and_original

                def concurrent_edit(*args):
                    path.write_bytes(external)
                    return read_target(*args)

                with patch.dict(os.environ, self.env, clear=True), patch.object(launcher, 'target_and_original', concurrent_edit):
                    with self.assertRaisesRegex(launcher.Conflict, 'changed'):
                        launcher.mutate({'id': path.name, 'token': entry['token'], 'fields': {'Name': 'Plugin edit'}}, 'edit')
                self.assertEqual(path.read_bytes(), external)
                if parent == self.system:
                    self.assertFalse((self.user / path.name).exists())

    def test_large_launcher_journal_remains_restorable_after_two_edits(self):
        path = self.user / 'large.desktop'
        original = b'[Desktop Entry]\nType=Application\nName=Original\nExec=true\nComment=' + b'x' * 3_200_000 + b'\n'
        path.write_bytes(original)
        for name in ('First edit', 'Second edit'):
            entry = self.entry(path.name)
            self.call('edit', {'id': path.name, 'token': entry['token'], 'fields': {'Name': name}})
        entry = self.entry(path.name)
        self.assertTrue(entry['owned'])
        self.call('restore', {'id': path.name, 'token': entry['token']})
        self.assertEqual(path.read_bytes(), original)

    def test_final_write_race_preserves_external_bytes(self):
        for action, checks in (('edit', 2), ('remove', 1)):
            with self.subTest(action=action):
                ident = action + '.desktop'
                self.call('create', {'id': ident, 'name': 'Original', 'argv': ['true']})
                path = self.user / ident
                entry = self.entry(ident)
                external = path.read_bytes().replace(b'Original', b'External')
                read_at = launcher.maybe_read_at
                reads = 0

                def external_edit(fd, name):
                    nonlocal reads
                    result = read_at(fd, name)
                    if name == ident:
                        reads += 1
                        if reads == checks:
                            staged = path.with_suffix('.tmp')
                            staged.write_bytes(external)
                            staged.replace(path)
                    return result

                body = {'id': ident, 'token': entry['token'], 'fields': {'Name': 'Plugin edit'}}
                with patch.dict(os.environ, self.env, clear=True), patch.object(launcher, 'maybe_read_at', external_edit):
                    with self.assertRaisesRegex(launcher.Conflict, 'changed'):
                        launcher.mutate(body, action)
                self.assertEqual(path.read_bytes(), external)

    def test_restore_preserves_existing_mode_and_extended_attributes(self):
        path = self.user / 'shared.desktop'
        original = b'[Desktop Entry]\nType=Application\nName=Shared\nExec=true\n'
        path.write_bytes(original)
        path.chmod(0o640)
        os.setxattr(path, 'user.oh-my-launch-test', b'metadata')
        self.call('hide', {'id': path.name, 'token': self.entry(path.name)['token']})
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.call('restore', {'id': path.name, 'token': self.entry(path.name)['token']})
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(os.getxattr(path, 'user.oh-my-launch-test'), b'metadata')

    def test_symlinked_user_entry_shadows_lower_and_is_read_only(self):
        target = Path(self.temp.name) / 'exported.desktop'
        target.write_text('[Desktop Entry]\nType=Application\nName=Exported\nExec=true\n')
        (self.user / 'demo.desktop').symlink_to(target)
        (self.system / 'demo.desktop').write_text('[Desktop Entry]\nType=Application\nName=System\nExec=true\n')
        entry = self.entry('demo.desktop')
        self.assertEqual(entry['name'], 'Exported')
        self.assertEqual(entry['source'], 'user')
        self.assertEqual(entry['lower'], [str(self.system / 'demo.desktop')])
        self.call('hide', {'id': entry['id'], 'token': entry['token']}, ok=False)
        self.assertTrue((self.user / 'demo.desktop').is_symlink())
        self.assertNotIn('Hidden=true', target.read_text())

    def test_hide_rules_loaded_once_per_scan_and_refreshed_next_scan(self):
        hides = Path(self.temp.name) / 'omarchy/default/omarchy/launcher.hides'
        hides.parent.mkdir(parents=True)
        hides.write_text('one.desktop\n')
        for ident in ('one.desktop', 'two.desktop'):
            (self.user / ident).write_text('[Desktop Entry]\nType=Application\nName=Demo\nExec=true\n')
        env = {**self.env, 'OMARCHY_PATH': str(hides.parents[2])}
        with patch.dict(os.environ, env, clear=True), patch.object(launcher, 'read_file', wraps=launcher.read_file) as reader:
            first = launcher.discover()
            self.assertEqual(reader.call_args_list.count(mock_call(hides)), 1)
            hides.write_text('two.desktop\n')
            second = launcher.discover()
        self.assertIn('Omarchy launcher hide list', first['one.desktop']['visibilityReasons'])
        self.assertNotIn('Omarchy launcher hide list', second['one.desktop']['visibilityReasons'])
        self.assertIn('Omarchy launcher hide list', second['two.desktop']['visibilityReasons'])

    def test_copy_hide_list_entry_to_visible_removable_launcher(self):
        hides = Path(self.temp.name) / 'omarchy/default/omarchy/launcher.hides'
        hides.parent.mkdir(parents=True)
        hides.write_text('btop\n')
        self.env['OMARCHY_PATH'] = str(hides.parents[2])
        source = self.system / 'btop.desktop'
        original = b'[Desktop Entry]\nType=Application\nName=btop++\nExec=btop\nTerminal=true\n'
        source.write_bytes(original)
        entry = self.entry(source.name)
        result = self.call('copy-visible', {'id': entry['id'], 'token': entry['token']})
        copy = self.entry(result['id'])
        self.assertEqual(copy['id'], 'oh-my-launch-btop.desktop')
        self.assertEqual(copy['visibilityReasons'], [])
        self.assertEqual(Path(copy['path']).read_bytes(), original)
        self.assertEqual(copy['provenance'], 'plugin-created')
        self.call('copy-visible', {'id': entry['id'], 'token': entry['token']}, ok=False)
        self.call('remove', {'id': copy['id'], 'token': copy['token']})
        self.assertFalse(Path(copy['path']).exists())
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(hides.read_text(), 'btop\n')

    def test_copy_does_not_expose_independently_hidden_entry(self):
        hides = Path(self.temp.name) / 'omarchy/default/omarchy/launcher.hides'
        hides.parent.mkdir(parents=True)
        hides.write_text('btop\n')
        self.env['OMARCHY_PATH'] = str(hides.parents[2])
        (self.system / 'btop.desktop').write_text('[Desktop Entry]\nType=Application\nName=btop\nExec=btop\nNoDisplay=true\n')
        entry = self.entry('btop.desktop')
        self.call('copy-visible', {'id': entry['id'], 'token': entry['token']}, ok=False)
        self.assertFalse((self.user / 'oh-my-launch-btop.desktop').exists())

    def test_lookup_reads_only_matching_desktop_id_and_its_lower_layers(self):
        same_id = self.user / 'tools-demo.desktop'
        nested = self.system / 'tools' / 'demo.desktop'
        unrelated = self.system / 'unrelated.desktop'
        nested.parent.mkdir()
        for path in (same_id, nested, unrelated):
            path.write_text('[Desktop Entry]\nType=Application\nName=Demo\nExec=true\n')
        with patch.dict(os.environ, self.env, clear=True), patch.object(launcher, 'read_file', wraps=launcher.read_file) as reader:
            result = launcher.discover(only=same_id.name)
        self.assertEqual(set(result), {same_id.name})
        self.assertEqual(result[same_id.name]['lower'], [str(nested)])
        self.assertNotIn(mock_call(unrelated), reader.call_args_list)

    def test_original_icon_distinguishes_absent_icon_from_untracked_reset(self):
        path = self.user / 'no-icon.desktop'
        path.write_text('[Desktop Entry]\nType=Application\nName=No icon\nExec=true\n')
        self.assertIsNone(self.entry(path.name)['originalIcon'])
        self.call('edit', {'id': path.name, 'token': self.entry(path.name)['token'], 'fields': {'Icon': 'folder'}})
        entry = self.entry(path.name)
        self.assertEqual(entry['originalIcon'], '')
        self.call('edit', {'id': path.name, 'token': entry['token'], 'fields': {'Icon': entry['originalIcon']}})
        self.assertNotIn('Icon=', path.read_text())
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

    def test_create_rejects_whitespace_only_name(self):
        self.call('create', {'id': 'blank.desktop', 'name': '   ', 'kind': 'command', 'argv': ['true']}, ok=False)
        self.assertFalse((self.user / 'blank.desktop').exists())

    def test_real_desktop_ids_with_spaces_and_plus_can_be_edited(self):
        src = self.system / 'My App+1.desktop'
        src.write_text('[Desktop Entry]\nType=Application\nName=My App\nExec=true\n')
        e = self.entry('My App+1.desktop')
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Name': 'Renamed App'}})
        self.assertIn('Name=Renamed App', (self.user / 'My App+1.desktop').read_text())
        self.call('create', {'id': 'bad space.desktop', 'name': 'Bad', 'kind': 'command', 'argv': ['true']}, ok=False)

    def test_parse_and_edit_handle_group_whitespace_comments_and_duplicates(self):
        src = self.user / 'quirky.desktop'
        src.write_text('[Desktop Entry] \n# Name=Commented\nType=Application\nName=First\nName=Duplicate\nExec=true\n')
        e = self.entry('quirky.desktop')
        self.assertEqual(e['name'], 'First')
        self.call('edit', {'id': e['id'], 'token': e['token'], 'fields': {'Name': 'Updated', 'Icon': 'app-icon', 'Comment': 'Note'}})
        text = src.read_text()
        self.assertIn('# Name=Commented\n', text)
        self.assertEqual([line for line in text.splitlines() if line.startswith('Name=')], ['Name=Updated'])
        self.assertLess(text.index('Comment=Note'), text.index('Icon=app-icon'))

    def test_launcher_hides_ignores_blank_and_comment_lines(self):
        hides = Path(self.temp.name) / 'omarchy/default/omarchy/launcher.hides'
        hides.parent.mkdir(parents=True)
        hides.write_text('\n# comment.desktop\n  \nreal-hidden\n')
        self.env['OMARCHY_PATH'] = str(hides.parents[2])
        (self.user / '# comment.desktop').write_text('[Desktop Entry]\nType=Application\nName=Comment\nExec=true\n')
        (self.user / 'real-hidden.desktop').write_text('[Desktop Entry]\nType=Application\nName=Hidden\nExec=true\n')
        self.assertEqual(self.entry('# comment.desktop')['visibilityReasons'], [])
        self.assertEqual(self.entry('real-hidden.desktop')['visibilityReasons'], ['Omarchy launcher hide list'])

    def test_atomic_replace_handles_unsupported_xattrs(self):
        import errno
        p = self.user / 'xattr.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Before\nExec=true\n')
        e = self.entry('xattr.desktop')
        with patch.dict(os.environ, self.env, clear=True), \
             patch('backend.launcher.os.listxattr', side_effect=OSError(errno.ENOTSUP, 'unsupported')):
            launcher.mutate({'id': e['id'], 'token': e['token'], 'fields': {'Name': 'After'}}, 'edit')
        self.assertIn('Name=After', p.read_text())

    def test_icons_validation_and_path_component_matching(self):
        self.call('icons', {'limit': True}, ok=False)
        self.call('icons', {'limit': 'abc'}, ok=False)
        bogus_parent = Path(self.temp.name) / 'apps-root' / 'user'
        bogus_icon = bogus_parent / 'icons' / 'hicolor' / 'scalable' / 'actions' / 'action-only.svg'
        top_icon = bogus_parent / 'icons' / 'top-level.png'
        for p in (bogus_icon, top_icon):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('icon')
        env = dict(self.env, XDG_DATA_HOME=str(bogus_parent))
        p = subprocess.run([sys.executable, str(CLI), 'icons'], input=json.dumps({'query': ''}), text=True, capture_output=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        names = [item['name'] for item in json.loads(p.stdout)['icons']]
        self.assertIn('top-level', names)
        self.assertNotIn('action-only', names)

    def test_prefs_persistence_safe_defaults_and_corruption_recovery(self):
        state_dir = Path(self.temp.name) / 'state' / 'oh-my-launch'
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'list'})
        self.assertFalse(state_dir.exists())

        saved = self.call('prefs', {'entriesView': 'grid'})
        self.assertEqual(saved['prefs'], {'entriesView': 'grid'})
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'grid'})

        self.call('prefs', {'entriesView': 'invalid'}, ok=False)
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'grid'})

        prefs_file = state_dir / 'prefs.json'
        prefs_file.write_text('{corrupt json')
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'list'})
        self.assertEqual(self.call('prefs', {'entriesView': 'grid'})['prefs'], {'entriesView': 'grid'})

        prefs_file.write_text(json.dumps({'entriesView': 'bogus'}))
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'list'})

        outside = Path(self.temp.name) / 'outside-prefs.json'
        outside.write_text('{"entriesView": "grid"}')
        prefs_file.unlink()
        prefs_file.symlink_to(outside)
        self.assertEqual(self.call('list')['prefs'], {'entriesView': 'list'})
        self.call('prefs', {'entriesView': 'list'}, ok=False)
        self.assertEqual(outside.read_text(), '{"entriesView": "grid"}')

if __name__ == '__main__':
    unittest.main()
