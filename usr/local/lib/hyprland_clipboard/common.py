import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlparse

STATE = Path('/var/lib/hyprland-clipboard-guard')
REPO = STATE / 'repo'
PACKAGE_CACHE = Path('/var/cache/pacman/pkg')
NAMES = {'hyprland', 'omarchy-hyprland-titlebars'}
LOG = None
CASES = {'small-direct', 'large-fast', 'large-backpressure', 'concurrent-0', 'concurrent-1',
         'after-aborted-reader', 'primary-backpressure', 'wayland-to-x11'}


def digest(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def run(*args, **kwargs):
    command = list(map(str, args))
    if LOG is None:
        return subprocess.run(command, check=True, text=True, **kwargs)
    with Path(LOG).open('a') as log:
        log.write('$ ' + ' '.join(command) + '\n')
        with subprocess.Popen(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs) as process:
            for line in process.stdout:
                log.write(line); log.flush()
                sys.stdout.write(line); sys.stdout.flush()
            code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, command)
        return subprocess.CompletedProcess(command, 0)


def capture(*args):
    return subprocess.check_output(list(map(str, args)), text=True).strip()


def metadata(path):
    result = {}
    for line in capture('bsdtar', '-xOf', path, '.PKGINFO').splitlines():
        if ' = ' in line:
            key, value = line.split(' = ', 1)
            result.setdefault(key, []).append(value)
    return result


def validate_proof(proof):
    results = proof['regression']
    cases = results['cases']
    if (not results.get('passed') or not results.get('compositor_alive')
            or results.get('plugin_load') != 'ok'
            or {case['name'] for case in cases} != CASES or len(cases) != len(CASES)
            or not all(case.get('exact') for case in cases)
            or results['anonymous_growth_kib'] >= 16384):
        raise ValueError('The complete clipboard, memory and plugin regression has not passed')
    expected_sizes = {name: 33554432 for name in CASES}
    expected_sizes.update({'small-direct': 1024, 'primary-backpressure': 8388608, 'wayland-to-x11': 8388608})
    for case in cases:
        if case['bytes'] != expected_sizes[case['name']]:
            raise ValueError('Regression did not deliver the complete expected payload')
    if {item['name'] for item in proof['packages']} != NAMES or len(proof['packages']) != 2:
        raise ValueError('A tested compositor and matching titlebars package are required')


def validate_plan(lines, catalog, repo=REPO):
    """Bind the incoming transaction to approved archive bytes, not just versions."""
    approved = {(item['name'], item['version']): item for build in catalog['builds'] for item in build['packages']}
    selected = {}
    for line in lines.splitlines():
        fields = line.split('\t')
        if len(fields) != 3 or fields[0] not in NAMES:
            continue
        name, version, location = fields
        item = approved.get((name, version))
        parsed = urlparse(location)
        if parsed.scheme not in ('', 'file'):
            raise ValueError('Unvalidated remote replacement: ' + name)
        path = Path(unquote(parsed.path if parsed.scheme else location)).resolve()
        if (not item or path.name != item['file'] or not path.is_file()
                or digest(path) != item['sha256']):
            raise ValueError('Unvalidated package archive: ' + name)
        if path.parent == PACKAGE_CACHE.resolve():
            # Once downloaded, pacman's %l resolves to its cache rather than
            # the repository URL. Bind both copies to the same approved bytes.
            for entry in (path, path.parent):
                info = entry.stat()
                if info.st_uid != 0 or info.st_mode & 0o022:
                    raise ValueError('Untrusted package cache permissions: ' + name)
            canonical = repo / item['file']
            if not canonical.is_file() or digest(canonical) != item['sha256']:
                raise ValueError('Canonical approved archive is missing or changed: ' + name)
        elif path.parent != repo.resolve():
            raise ValueError('Unvalidated package archive location: ' + name)
        selected[name] = item
    return selected


def validate_pair(selected, installed, catalog, sync=Path('/var/lib/pacman/sync')):
    versions = {**installed, **{name: item['version'] for name, item in selected.items()}}
    for build in reversed(catalog['builds']):
        if all(versions.get(item['name']) == item['version'] for item in build['packages']):
            for name, expected in build.get('upstream', {}).get('databases', {}).items():
                if digest(sync / (name + '.db')) != expected:
                    raise ValueError('Repository snapshot changed after validation; prepare a new candidate')
            return
    raise ValueError('Transaction would mix compositor and titlebars from different tested builds')


def print_arguments(argv):
    """Re-resolve the locked pacman transaction read-only, without another refresh."""
    result = []
    sync = local = False
    for arg in argv[1:]:
        if arg == '--refresh':
            continue
        if arg in ('--remove', '--query', '--database', '--files'):
            raise ValueError('Protected package removal or unsupported operation')
        if arg == '--sync': sync = True
        if arg == '--upgrade': local = True
        if re.fullmatch(r'-[A-Za-z]+', arg):
            if any(flag in arg[1:] for flag in 'RQDF'):
                raise ValueError('Protected package removal or unsupported operation')
            sync |= 'S' in arg
            local |= 'U' in arg
            arg = '-' + arg[1:].replace('y', '')
            if arg == '-': continue
        if arg in ('--print', '--print-format') or arg.startswith('--print-format='):
            raise ValueError('Unsupported nested print invocation')
        result.append(arg)
    if not (sync or local):
        raise ValueError('Unsupported package frontend: use pacman or the Omarchy updater')
    return ['/usr/bin/pacman', *result, '--print', '--print-format', '%n\t%v\t%l']


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.new')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    tmp.chmod(0o644)
    tmp.replace(path)
