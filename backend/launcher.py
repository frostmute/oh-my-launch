#!/usr/bin/env python3
"""Local, JSON-in/JSON-out desktop-entry management; never executes entries."""
import base64
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

DESKTOP_LIMIT = 4 * 1024 * 1024
# A pending journal can contain two base64 copies of the original.
STATE_LIMIT = 16 * 1024 * 1024
PREFS_LIMIT = 64 * 1024
VALID_ENTRIES_VIEWS = ('list', 'grid')
RENAME_NOREPLACE = 1
RENAME_EXCHANGE = 2


class Conflict(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def entry_token(path, data):
    return digest(os.fsencode(path) + b'\0' + data)


def safe_dir(path, create=False):
    path = Path(os.path.abspath(path))
    current = Path('/')
    for part in path.parts[1:]:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            if not create:
                raise
            try:
                current.mkdir(mode=0o700)
            except FileExistsError:
                pass
            mode = current.lstat().st_mode
        if not stat.S_ISDIR(mode):
            raise Conflict('Unsafe directory: ' + str(current))
    return path


def read_file(path, limit=DESKTOP_LIMIT):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Conflict('Not a regular file: ' + str(path))
        with os.fdopen(fd, 'rb', closefd=False) as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise Conflict('File exceeds size limit: ' + str(path))
        return data
    finally:
        os.close(fd)


def open_dir(path, create=False):
    """Pin each component without following symlinks while walking from root."""
    path = Path(os.path.abspath(path))
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for component in path.parts[1:]:
            try:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_at(fd, name):
    file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    try:
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            raise Conflict('Not a regular file: ' + name)
        with os.fdopen(file_fd, 'rb', closefd=False) as f:
            data = f.read(STATE_LIMIT + 1)
        if len(data) > STATE_LIMIT:
            raise Conflict('File exceeds size limit')
        return data
    finally:
        os.close(file_fd)


def maybe_read_at(fd, name):
    try:
        return read_at(fd, name)
    except FileNotFoundError:
        return None


def rename_at(fd, source, destination, flags):
    # Linux renameat2 preserves the displaced inode as part of the same
    # operation, so a writer arriving after our last check cannot lose data.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameat2(fd, os.fsencode(source), fd, os.fsencode(destination), flags):
        error = ctypes.get_errno()
        if error in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise Conflict('Filesystem does not support safe launcher replacement')
        raise OSError(error, os.strerror(error), destination)


def copy_metadata(source, destination):
    old = os.fstat(source)
    new = os.fstat(destination)
    if (old.st_uid, old.st_gid) != (new.st_uid, new.st_gid):
        os.fchown(destination, old.st_uid, old.st_gid)
    os.fchmod(destination, stat.S_IMODE(old.st_mode))
    attributes = read_xattrs(source)
    existing = read_xattrs(destination)
    for key in existing.keys() - attributes.keys():
        try:
            os.removexattr(destination, key)
        except OSError as exc:
            if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
                raise
    for key, value in attributes.items():
        if existing.get(key) != value:
            os.setxattr(destination, key, value)
    return attributes


def read_xattrs(fd):
    try:
        keys = os.listxattr(fd)
    except OSError as exc:
        if exc.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
            return {}
        raise
    attrs = {}
    for key in keys:
        try:
            attrs[key] = os.getxattr(fd, key)
        except OSError as exc:
            if exc.errno in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP):
                continue
            raise
    return attrs


def same_inode(a, b):
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def matches_file(fd, name, before, expected):
    try:
        after = os.stat(name, dir_fd=fd, follow_symlinks=False)
        return (same_inode(after, before)
                and (after.st_mode, after.st_uid, after.st_gid, after.st_mtime_ns)
                == (before.st_mode, before.st_uid, before.st_gid, before.st_mtime_ns)
                and maybe_read_at(fd, name) == expected)
    except (OSError, Conflict):
        return False


def atomic(path, data, expected=None):
    # Open each directory component without following symlinks. New files use
    # link(2) so a competing creator cannot be overwritten.
    parent_fd = open_dir(path.parent, True)
    temp = '.oh-my-launch-' + secrets.token_hex(16)
    made = False
    old_fd = None
    try:
        if maybe_read_at(parent_fd, path.name) != expected:
            raise Conflict('File changed since it was read: ' + str(path))
        if expected is not None:
            old_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            old_stat = os.fstat(old_fd)
            if not stat.S_ISREG(old_stat.st_mode):
                raise Conflict('File changed during write: ' + str(path))
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd)
        made = True
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            if old_fd is not None:
                old_attributes = copy_metadata(old_fd, f.fileno())
            os.fsync(f.fileno())
            new_stat = os.fstat(f.fileno())
        if maybe_read_at(parent_fd, path.name) != expected:
            raise Conflict('File changed during write: ' + str(path))
        if expected is None:
            try:
                os.link(temp, path.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
            except FileExistsError:
                raise Conflict('Destination appeared during write: ' + str(path))
            os.unlink(temp, dir_fd=parent_fd)
        else:
            rename_at(parent_fd, temp, path.name, RENAME_EXCHANGE)
            # From here temp holds the displaced file. Keep it on any error
            # unless we can prove it was expected or that we restored it.
            made = False
            try:
                if matches_file(parent_fd, temp, old_stat, expected) and read_xattrs(old_fd) == old_attributes:
                    os.unlink(temp, dir_fd=parent_fd)
                else:
                    if matches_file(parent_fd, path.name, new_stat, data):
                        rename_at(parent_fd, temp, path.name, RENAME_EXCHANGE)
                        # A second racing writer may now be at temp. Keep it
                        # unless it is still the inode and bytes we installed.
                        if matches_file(parent_fd, temp, new_stat, data):
                            os.unlink(temp, dir_fd=parent_fd)
                    raise Conflict('File changed during replacement: ' + str(path))
            except (OSError, Conflict) as exc:
                os.fsync(parent_fd)
                backup = path.with_name(temp)
                raise Conflict(f'File changed during replacement: {path}. If present, recover the displaced file from {backup}.') from exc
        made = False
        os.fsync(parent_fd)
    finally:
        if made:
            os.unlink(temp, dir_fd=parent_fd)
        if old_fd is not None:
            os.close(old_fd)
        os.close(parent_fd)


def remove_checked(path, expected):
    parent_fd = open_dir(path.parent)
    backup = '.oh-my-launch-' + secrets.token_hex(16)
    try:
        before = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        if maybe_read_at(parent_fd, path.name) != expected:
            raise Conflict('File changed during removal: ' + str(path))
        rename_at(parent_fd, path.name, backup, RENAME_NOREPLACE)
        try:
            if not matches_file(parent_fd, backup, before, expected):
                rename_at(parent_fd, backup, path.name, RENAME_NOREPLACE)
                raise Conflict('File changed during removal: ' + str(path))
            os.unlink(backup, dir_fd=parent_fd)
        except (OSError, Conflict) as exc:
            raise Conflict(f'File changed during removal: {path}. If present, recover the displaced file from {path.with_name(backup)}.') from exc
        finally:
            os.fsync(parent_fd)
    finally:
        os.close(parent_fd)


def xdg():
    home = Path(os.environ.get('HOME', str(Path.home())))
    data = Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share')
    dirs = [data] + [Path(p) for p in (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':') if p]
    state = Path(os.environ.get('XDG_STATE_HOME') or home / '.local/state') / 'oh-my-launch'
    return data / 'applications', dirs, state


def parse(data):
    text = data.decode('utf-8')
    group = None
    has_desktop_entry = False
    values = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            group = stripped[1:-1]
            if group == 'Desktop Entry':
                has_desktop_entry = True
        elif group == 'Desktop Entry' and '=' in line and not stripped.startswith('#'):
            key, value = line.split('=', 1)
            values.setdefault(key, value)
    if not has_desktop_entry:
        raise Conflict('Missing Desktop Entry group')
    return values


def unescape(value):
    return re.sub(r'\\([sntr\\])', lambda m: {'s':' ', 'n':'\n', 't':'\t', 'r':'\r', '\\':'\\'}[m.group(1)], value)


def string_value(value):
    if not isinstance(value, str) or '\x00' in value:
        raise Conflict('Invalid text value')
    escaped = value.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
    if escaped.startswith(' '):
        escaped = '\\s' + escaped[1:]
    return escaped


def normalize_web_url(value):
    if not isinstance(value, str):
        raise Conflict('URL must be a string')
    url = value.strip()
    if not url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise Conflict('Web URL must not be empty or contain whitespace')
    if not re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', url):
        url = 'https://' + url
    if not re.match(r'^https?://', url, re.IGNORECASE):
        raise Conflict('Web URL must use http or https')
    return url


def require_target(value, label):
    if not isinstance(value, str) or not value or any(c in value for c in '\x00\n\r'):
        raise Conflict(label + ' is required and must be a single-line string')
    return value


def edit_text(data, fields):
    allowed = {'Name', 'Icon', 'Exec', 'Path', 'Terminal', 'Hidden', 'NoDisplay', 'Comment'}
    if not isinstance(fields, dict) or not fields or not set(fields) <= allowed:
        raise Conflict('Unsupported or empty fields')
    parse(data)
    lines = data.decode('utf-8').splitlines(keepends=True)
    group = None
    found = set()
    result = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            if group == 'Desktop Entry':
                for key in sorted(fields.keys() - found):
                    if fields[key] is not None:
                        result.append(key + '=' + fields[key] + '\n')
                found.update(fields)
            group = stripped[1:-1]
        raw = line.rstrip('\r\n')
        key = raw.split('=', 1)[0] if '=' in raw else None
        if group == 'Desktop Entry' and not stripped.startswith('#') and key in fields:
            if key not in found:
                if fields[key] is not None:
                    result.append(key + '=' + fields[key] + '\n')
                found.add(key)
        else:
            result.append(line)
    if group == 'Desktop Entry':
        if result and not result[-1].endswith(('\n', '\r')):
            result[-1] += '\n'
        for key in sorted(fields.keys() - found):
            if fields[key] is not None:
                result.append(key + '=' + fields[key] + '\n')
    return ''.join(result).encode('utf-8')


def valid_id(value, strict=False):
    if not isinstance(value, str) or not value.endswith('.desktop') or value.startswith('.'):
        raise Conflict('Invalid desktop ID')
    if strict:
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.desktop', value):
            raise Conflict('Invalid desktop ID')
    elif '/' in value or '\\' in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise Conflict('Invalid desktop ID')
    return value


def visibility(values, ident, desktops, hides):
    reasons = []
    if values.get('Hidden', '').lower() == 'true':
        reasons.append('Hidden=true')
    if values.get('NoDisplay', '').lower() == 'true':
        reasons.append('NoDisplay=true')
    only = set(filter(None, values.get('OnlyShowIn', '').split(';')))
    exclude = set(filter(None, values.get('NotShowIn', '').split(';')))
    if only and not only.intersection(desktops):
        reasons.append('OnlyShowIn excludes current desktop')
    if exclude.intersection(desktops):
        reasons.append('NotShowIn excludes current desktop')
    if ident.removesuffix('.desktop') in hides:
        reasons.append('Omarchy launcher hide list')
    return reasons


def launcher_hides():
    hide_file = Path(os.environ.get('OMARCHY_PATH', '/usr/share/omarchy')) / 'default/omarchy/launcher.hides'
    try:
        hides = read_file(hide_file).decode('utf-8').splitlines()
        return {
            line.strip().removesuffix('.desktop')
            for line in hides
            if line.strip() and not line.strip().startswith('#')
        }
    except (OSError, UnicodeError, Conflict):
        return set()


def discover(only=None):
    user, dirs, _ = xdg()
    hides = launcher_hides()
    desktops = set(filter(None, ':'.join(os.environ.get(key, '') for key in
        ('XDG_CURRENT_DESKTOP', 'XDG_SESSION_DESKTOP', 'DESKTOP_SESSION')).split(':')))
    entries = {}
    for index, base in enumerate(dirs):
        appdir = base / 'applications'
        if not appdir.exists():
            continue
        try:
            safe_dir(appdir)
        except (OSError, Conflict):
            continue
        candidates = []
        for root, subdirs, files in os.walk(appdir, followlinks=False):
            subdirs[:] = sorted(d for d in subdirs if not (Path(root) / d).is_symlink())
            for name in sorted(files):
                if name.endswith('.desktop'):
                    path = Path(root) / name
                    ident = str(path.relative_to(appdir)).replace('/', '-')
                    if only is None or ident == only:
                        candidates.append((ident, path))
        for ident, path in sorted(candidates):
            error = ''
            data = None
            values = {}
            try:
                if path.is_symlink():
                    error = 'Symlinked desktop entry is read-only'
                    data = read_file(path.resolve(strict=True))
                else:
                    data = read_file(path)
                values = parse(data)
            except (OSError, UnicodeError, RuntimeError, Conflict) as exc:
                error = str(exc)
            record = {'id': ident, 'path': str(path), 'source': 'user' if index == 0 else 'system',
                      'name': unescape(values.get('Name', ident)), 'icon': unescape(values.get('Icon', '')),
                      'comment': unescape(values.get('Comment', '')),
                      'exec': values.get('Exec', ''), 'type': values.get('Type', ''),
                      'hidden': values.get('Hidden', '').lower() == 'true',
                      'noDisplay': values.get('NoDisplay', '').lower() == 'true',
                      'onlyShowIn': values.get('OnlyShowIn', ''), 'notShowIn': values.get('NotShowIn', ''),
                      'terminal': values.get('Terminal', '').lower() == 'true', 'workingDirectory': unescape(values.get('Path', '')),
                      'token': entry_token(path, data) if data is not None else None,
                      'lower': [], 'ambiguous': False, '_rank': index,
                      'overridePath': str(path if index == 0 else user / ident), 'error': error,
                      'visibilityReasons': visibility(values, ident, desktops, hides),
                      'provenance': 'browser-managed' if index == 0 and (ident.startswith('chrome-') or any(k.startswith('X-Google-Chrome') for k in values)) else ('user' if index == 0 else 'system')}
            if ident in entries:
                entries[ident]['lower'].append(str(path))
                if entries[ident]['_rank'] == index:
                    entries[ident]['ambiguous'] = True
            else:
                entries[ident] = record
    for entry in entries.values():
        del entry['_rank']
    return entries


def state_path(ident):
    return xdg()[2] / (hashlib.sha256(ident.encode()).hexdigest() + '.json')


def state_read(ident):
    try:
        record = json.loads(read_file(state_path(ident), STATE_LIMIT))
    except FileNotFoundError:
        return None
    if not record.get('pending'):
        return record
    # A journal survives termination on either side of the target update.
    # Do not guess when another writer changed the file in the meantime.
    target = Path(record['target'])
    parent_fd = open_dir(target.parent, False)
    try:
        current = maybe_read_at(parent_fd, target.name)
    finally:
        os.close(parent_fd)
    current_hash = digest(current) if current is not None else None
    if current_hash == record['before']:
        return record['prior']
    if current_hash == record['after']:
        return record['next']
    raise Conflict('Interrupted update conflicts with a later file change; recover manually')


def state_write(ident, obj):
    path = state_path(ident)
    data = json.dumps(obj, ensure_ascii=False).encode()
    if len(data) > STATE_LIMIT:
        raise Conflict('Recovery journal exceeds size limit')
    try:
        old = read_file(path, STATE_LIMIT)
    except FileNotFoundError:
        old = None
    atomic(path, data, old)
    return data


def transaction(ident, target, current, updated, prior, following):
    """Journal both outcomes before touching the target; recovery is read-only."""
    if updated is not None and len(updated) > DESKTOP_LIMIT:
        raise Conflict('Updated launcher would exceed the desktop file size limit')
    before = digest(current) if current is not None else None
    after = digest(updated) if updated is not None else None
    journal = {'pending': True, 'target': str(target), 'before': before,
               'after': after, 'prior': prior, 'next': following}
    journal_bytes = state_write(ident, journal)
    if updated is None:
        remove_checked(target, current)
    else:
        atomic(target, updated, current)
    if following is None:
        remove_checked(state_path(ident), journal_bytes)
    else:
        atomic(state_path(ident), json.dumps(following, ensure_ascii=False).encode(), journal_bytes)


def request_entry(req):
    ident = valid_id(req.get('id'))
    entry = discover(only=ident).get(ident)
    if not entry:
        raise Conflict('Desktop entry no longer exists')
    if entry['ambiguous']:
        raise Conflict('Multiple entries have the same desktop ID at the same priority; resolve the collision first')
    if entry['error']:
        raise Conflict(entry['error'])
    if req.get('token') != entry['token']:
        raise Conflict('Desktop entry changed; refresh and review it again')
    return ident, entry


def exec_argv(argv):
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x and '\x00' not in x and '\n' not in x and '\r' not in x for x in argv):
        raise Conflict('argv must be a non-empty list of non-empty single-line strings')
    # Desktop Exec quoting has a second layer of backslash escaping from the
    # desktop value syntax. Percent signs in literal arguments must be doubled.
    def quote(s):
        s = s.replace('%', '%%').replace('\\', '\\\\\\\\').replace('"', '\\\\"').replace('`', '\\\\`').replace('$', '\\\\$')
        return '"' + s + '"'
    return ' '.join(quote(x) for x in argv)


def target_and_original(ident, entry):
    user, _, _ = xdg()
    if entry['source'] == 'user':
        target = Path(entry['path'])
    else:
        target = user / ident
    safe_dir(target.parent, True)
    try:
        original = read_file(target)
    except FileNotFoundError:
        original = None
    return target, original


def mutate(req, action):
    ident, entry = request_entry(req)
    if action == 'copy-visible':
        if entry['visibilityReasons'] != ['Omarchy launcher hide list']:
            raise Conflict('A visible copy requires the Omarchy hide list to be the only visibility restriction')
        copy_id = valid_id('oh-my-launch-' + ident)
        if copy_id.removesuffix('.desktop') in launcher_hides():
            raise Conflict('The copy ID is also on the Omarchy launcher hide list')
        if copy_id in discover(only=copy_id) or state_read(copy_id):
            raise Conflict('Visible copy already exists or its desktop ID is in use')
        source = read_file(Path(entry['path']))
        if entry_token(Path(entry['path']), source) != entry['token']:
            raise Conflict('Desktop entry changed; refresh and review it again')
        target = xdg()[0] / copy_id
        record = {'id': copy_id, 'target': str(target), 'original': None,
                  'created': True, 'kind': 'copy', 'written': digest(source)}
        transaction(copy_id, target, None, source, None, record)
        return {'ok': True, 'id': copy_id, 'path': str(target)}
    target, current = target_and_original(ident, entry)
    record = state_read(ident)
    if record and (record['target'] != str(target) or current is None or digest(current) != record['written']):
        raise Conflict('Plugin-managed file changed externally; recovery requires manual review')
    source_path = Path(entry['path'])
    if entry['source'] == 'system' and current is not None:
        raise Conflict('A user override appeared; refresh and review it again')
    source = current if entry['source'] == 'user' else read_file(source_path)
    if source is None or entry_token(source_path, source) != entry['token']:
        raise Conflict('Desktop entry changed; refresh and review it again')
    if action == 'restore':
        if not record:
            raise Conflict('No plugin changes to restore')
        original = base64.b64decode(record['original']) if record['original'] is not None else None
        transaction(ident, target, current, original, record, None)
        return {'ok': True, 'id': ident}
    if action == 'remove':
        if not record or not record.get('created'):
            raise Conflict('Only plugin-created launchers can be removed; hide this entry instead')
        transaction(ident, target, current, None, record, None)
        return {'ok': True, 'id': ident, 'reveals': entry['lower']}
    if action == 'unhide':
        fields = {'Hidden': None}
    elif action == 'hide':
        fields = {'Hidden': True}
    else:
        fields = req.get('fields')
    if not isinstance(fields, dict):
        raise Conflict('fields must be an object')
    prepared = {}
    for k, v in fields.items():
        if v is None:
            if k in ('Name', 'Exec'):
                raise Conflict(k + ' cannot be empty')
            prepared[k] = None
        elif k in ('Icon', 'Path', 'Comment') and v == '':
            prepared[k] = None
        elif k == 'Name':
            if not isinstance(v, str) or not v.strip():
                raise Conflict('Name cannot be empty')
            prepared[k] = string_value(v)
        elif k == 'Exec':
            # Raw Exec is accepted to preserve field codes when editing an existing entry;
            # reject line injection and do not execute it during inspection.
            if not isinstance(v, str) or not v.strip() or any(c in v for c in '\n\r\x00'):
                raise Conflict('Invalid Exec value')
            prepared[k] = v
        elif k in ('Hidden', 'NoDisplay', 'Terminal'):
            if not isinstance(v, bool):
                raise Conflict(k + ' must be boolean')
            prepared[k] = str(v).lower()
        else:
            prepared[k] = string_value(v)
    updated = edit_text(source, prepared)
    previous = dict(record) if record else {'id': ident, 'target': str(target), 'original': base64.b64encode(current).decode() if current is not None else None, 'created': False}
    previous['written'] = digest(updated)
    transaction(ident, target, current, updated, record, previous)
    return {'ok': True, 'id': ident, 'path': str(target)}


def create(req):
    ident = valid_id(req.get('id'), strict=True)
    user, _, _ = xdg()
    if ident in discover(only=ident) or state_read(ident):
        raise Conflict('Desktop ID already exists')
    target = user / ident
    safe_dir(user, True)
    try:
        read_file(target)
    except FileNotFoundError:
        pass
    else:
        raise Conflict('Destination already exists')
    raw_name = req.get('name')
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise Conflict('Name is required')
    name = string_value(raw_name)
    kind = req.get('kind', 'application')
    if kind == 'web':
        argv = ['xdg-open', normalize_web_url(req.get('target'))]
    elif kind in ('file', 'folder'):
        argv = ['xdg-open', require_target(req.get('target'), 'Target path')]
    elif kind == 'script':
        extra = req.get('argv', [])
        if not isinstance(extra, list):
            raise Conflict('argv must be a list')
        argv = ['/bin/bash', require_target(req.get('target'), 'Script path')] + extra
    elif kind in ('application', 'command', 'tui'):
        argv = req.get('argv')
    else:
        raise Conflict('Unsupported launcher type')
    command = exec_argv(argv)
    lines = ['[Desktop Entry]', 'Type=Application', 'Version=1.0', 'Name=' + name, 'Exec=' + command,
             'Terminal=' + ('true' if kind == 'tui' or req.get('terminal') is True else 'false')]
    for field, key in [('comment', 'Comment'), ('icon', 'Icon'), ('workingDirectory', 'Path')]:
        if req.get(field):
            lines.append(key + '=' + string_value(req[field]))
    data = ('\n'.join(lines) + '\n').encode()
    record = {'id': ident, 'target': str(target), 'original': None, 'created': True, 'kind': kind, 'written': digest(data)}
    transaction(ident, target, None, data, None, record)
    return {'ok': True, 'id': ident, 'path': str(target)}


def uninstall_preview(req):
    ident, entry = request_entry(req)
    if entry['source'] != 'system':
        raise Conflict('Package ownership cannot be inferred from a user or browser launcher')
    def query(args):
        try:
            result = subprocess.run(['pacman'] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, timeout=10, check=False, env={**os.environ, 'LC_ALL':'C'})
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Conflict('Package inspection unavailable: ' + str(exc)) from exc
        if result.returncode != 0:
            raise Conflict('Package inspection failed: ' + result.stderr.strip()[:1000])
        lines = result.stdout.splitlines()
        if not lines or len(lines) > 200 or not all(re.fullmatch(r'[A-Za-z0-9@._+:-]+', line) for line in lines):
            raise Conflict('Unexpected package manager output')
        return lines
    owners = query(['-Qqo', '--', entry['path']])
    if len(owners) != 1:
        raise Conflict('The launcher does not have exactly one package owner')
    targets = query(['-Rp', '--print-format', '%n', '--', owners[0]])
    if owners[0] not in targets:
        raise Conflict('Package removal preview did not include its owner')
    # Ownership describes a file, not proof the package corresponds to the
    # user's intent. This is read-only and intentionally offers no execution.
    return {'id': ident, 'path': entry['path'], 'manager': 'pacman', 'package': owners[0],
            'removePackages': targets, 'readOnly': True}


def uninstall(req):
    if req.get('confirmed') is not True:
        raise Conflict('Review and confirm the package preview before opening a terminal')
    preview = uninstall_preview(req)
    if req.get('package') != preview['package'] or req.get('removePackages') != preview['removePackages']:
        raise Conflict('Package transaction changed; review the new preview')
    # Pacman performs its own locked transaction and prompts in the terminal.
    # Never use --noconfirm: the person must approve its actual current plan.
    try:
        subprocess.Popen(['omarchy-launch-tui', 'sudo', 'pacman', '-R', '--', preview['package']],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as exc:
        raise Conflict('Could not launch the confirmation terminal: ' + str(exc)) from exc
    return {'status': 'terminal-started', 'package': preview['package'],
            'message': 'Review and confirm or cancel the actual transaction in the terminal.'}


def original_icon_for(entry, record):
    try:
        if record and record.get('original') is not None:
            return unescape(parse(base64.b64decode(record['original'])).get('Icon', ''))
        if record and not record.get('created') and entry.get('lower'):
            return unescape(parse(read_file(Path(entry['lower'][0]))).get('Icon', ''))
    except (Conflict, OSError, UnicodeError, ValueError):
        return None
    return None


def list_icons(req):
    query = str(req.get('query', '') or '').strip().casefold()
    raw_limit = req.get('limit', 80)
    if isinstance(raw_limit, bool):
        raise Conflict('Invalid icon limit')
    try:
        limit = min(max(int(80 if raw_limit is None else raw_limit), 1), 200)
    except (ValueError, TypeError) as exc:
        raise Conflict('Invalid icon limit') from exc
    home = Path(os.environ.get('HOME', str(Path.home())))
    _, dirs, _ = xdg()
    icon_dirs = [home / '.icons'] + [d / 'icons' for d in dirs]
    if Path('/usr/share') in dirs:
        icon_dirs.append(Path('/usr/share/pixmaps'))
    best = {}
    size_re = re.compile(r'/(\d+)x\d+[@/]')
    for rank, base in enumerate(icon_dirs):
        if not base.exists() or base.is_symlink() or not base.is_dir():
            continue
        is_pixmaps = base == Path('/usr/share/pixmaps')
        for root_dir, subdirs, files in os.walk(base, followlinks=False):
            subdirs[:] = sorted(d for d in subdirs if not (Path(root_dir) / d).is_symlink())
            if is_pixmaps:
                subdirs[:] = []
            current = Path(root_dir)
            rel = str(current)
            rel_parts = current.relative_to(base).parts
            if not is_pixmaps and 'apps' not in rel_parts and 'devices' not in rel_parts and current != base:
                continue
            tier = 0 if ('/Adwaita/' in rel or '/AdwaitaLegacy/' in rel or '/hicolor/' in rel) else (2 if '/HighContrast/' in rel else 1)
            m = size_re.search(rel + '/')
            sz = int(m.group(1)) if m else 0
            for fname in sorted(files):
                if not fname.endswith(('.svg', '.png')):
                    continue
                full = Path(root_dir) / fname
                if full.is_symlink():
                    continue
                name = fname.rsplit('.', 1)[0]
                if query and query not in name.casefold():
                    continue
                is_png = 1 if fname.endswith('.png') else 0
                score = (is_png, rank if is_png else 0, tier, -sz if is_png else 0, rank)
                if name not in best or score < best[name][0]:
                    best[name] = (score, str(full))
    def sort_key(kv):
        name = kv[0].casefold()
        rank = 0 if not query else (0 if name == query else (1 if name.startswith(query) else 2))
        return (rank, name)
    items = [{'name': name, 'path': path} for name, (_, path) in sorted(best.items(), key=sort_key)[:limit]]
    return {'icons': items}


def prefs_path():
    return xdg()[2] / 'prefs.json'


def _normalize_prefs(data):
    view = data.get('entriesView') if isinstance(data, dict) else None
    return {'entriesView': view if view in VALID_ENTRIES_VIEWS else 'list'}


def read_prefs():
    path = prefs_path()
    try:
        dir_fd = open_dir(path.parent, False)
    except (FileNotFoundError, OSError, Conflict):
        return {'entriesView': 'list'}
    try:
        raw = maybe_read_at(dir_fd, path.name)
    except (OSError, Conflict):
        return {'entriesView': 'list'}
    finally:
        os.close(dir_fd)
    if raw is None or len(raw) > PREFS_LIMIT:
        return {'entriesView': 'list'}
    try:
        parsed = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError):
        return {'entriesView': 'list'}
    return _normalize_prefs(parsed)


def write_prefs(req):
    view = req.get('entriesView')
    if view not in VALID_ENTRIES_VIEWS:
        raise Conflict('Unsupported entriesView preference')
    path = prefs_path()
    dir_fd = open_dir(path.parent, True)
    try:
        current = maybe_read_at(dir_fd, path.name)
    finally:
        os.close(dir_fd)
    merged = {}
    if current is not None and len(current) <= PREFS_LIMIT:
        try:
            parsed = json.loads(current.decode('utf-8'))
            if isinstance(parsed, dict):
                merged = dict(parsed)
        except (UnicodeError, ValueError):
            merged = {}
    merged['entriesView'] = view
    data = (json.dumps(merged, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    atomic(path, data, current)
    return {'ok': True, 'prefs': _normalize_prefs(merged)}


def main():
    if len(sys.argv) != 2:
        raise Conflict('Expected one action')
    action = sys.argv[1]
    req = json.load(sys.stdin)
    if not isinstance(req, dict):
        raise Conflict('Request must be an object')
    if action == 'icons':
        return list_icons(req)
    if action == 'list':
        entries = discover()
        for ident, entry in entries.items():
            try:
                record = state_read(ident)
                entry['owned'] = bool(record and not entry['error'] and record.get('target') == entry['path'] and record.get('written') == digest(read_file(Path(entry['path']))))
                entry['managed'] = bool(record)
                if entry['owned'] and record.get('created'):
                    entry['provenance'] = 'plugin-created'
                entry['originalIcon'] = original_icon_for(entry, record)
            except (Conflict, OSError, ValueError, KeyError) as exc:
                entry['owned'] = False
                entry['managed'] = True
                entry['error'] = str(exc)
        return {'entries': sorted(entries.values(), key=lambda x: (x['name'].casefold(), x['id'])), 'prefs': read_prefs()}
    if action == 'uninstall-preview':
        return uninstall_preview(req)
    if action == 'uninstall':
        return uninstall(req)
    safe_dir(xdg()[2], True)
    lock = xdg()[2] / 'lock'
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if action == 'create':
            return create(req)
        if action == 'prefs':
            return write_prefs(req)
        if action in ('edit', 'hide', 'unhide', 'restore', 'remove', 'copy-visible'):
            return mutate(req, action)
        raise Conflict('Unknown action')
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (Conflict, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)
