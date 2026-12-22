"""Build and test a package pair without changing the host's installed libraries."""
import argparse
import base64
import tarfile
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from . import common
from .common import STATE, NAMES, atomic_json, capture, digest, metadata, run, validate_proof

SOURCE = Path('/usr/local/share/hyprland-clipboard')
CACHE = Path.home() / '.cache/hyprland-clipboard'


def repository_info(config, *targets):
    proc = subprocess.run(['pacman', '--config', str(config), '-Si', *targets], text=True,
                          capture_output=True, env={**os.environ, 'LC_ALL': 'C'})
    records = []
    record = {}
    field = None
    for line in proc.stdout.splitlines() + ['']:
        match = re.match(r'^([^ :][^:]+?)\s+:\s*(.*)$', line)
        if match:
            field, value = match.groups()
            record[field] = value
        elif not line.strip():
            if record.get('Name'):
                records.append(record)
            record, field = {}, None
        elif field:
            record[field] += ' ' + line.strip()
    return records


def candidate_key(config):
    records = repository_info(config, 'omarchy/hyprland', 'omarchy/omarchy-hyprland-titlebars')
    if {r['Name'] for r in records} != NAMES:
        raise RuntimeError('The configured Omarchy repository does not provide a complete package pair')
    deps = set()
    for record in records:
        for dep in record['Depends On'].split():
            dep = re.split(r'[<>=]', dep)[0]
            if '.so' not in dep and re.fullmatch(r'[a-z0-9@._+-]+', dep):
                deps.add(dep)
    libraries = repository_info(config, *sorted(deps - NAMES))
    versions = {r['Name']: r['Version'] for r in records}
    databases = {name: digest(Path('/var/lib/pacman/sync') / (name + '.db'))
                 for name in capture('pacman-conf', '--config', config, '--repo-list').splitlines()
                 if name != 'hyprland-clipboard'}
    fingerprint = {'databases': databases, 'packages': versions, 'dependencies': {r['Name']: [r['Repository'], r['Version']] for r in libraries}}
    return hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest(), fingerprint


def container_config(config):
    sections = re.split(r'(?m)^\[', capture('pacman-conf', '--config', config))
    repos = []
    for section in sections[1:]:
        name = section.split(']', 1)[0]
        if name not in ('options', 'hyprland-clipboard'):
            repos.append('[' + section.rstrip() + '\n')
    # Nested rootless containers cannot create pacman's extra hook network namespace.
    # This affects only the disposable container; package signatures remain required.
    return ('[options]\nArchitecture = x86_64 x86_64_v4\nSigLevel = Required DatabaseOptional\n'
            'LocalFileSigLevel = Optional\nDisableSandboxNetwork\nXferCommand = /usr/local/bin/snapshot-download %u %o\n\n' + '\n'.join(repos))


def add_patch(recipe, patch, serial):
    """Preserve upstream packaging, checksum the carry, and keep failed rebases gated."""
    text = recipe.read_text()
    if not re.search(r'^sha256sums=', text, re.M):
        raise RuntimeError('Recipe checksum layout changed; review before carrying the patch')
    text += '\n# Local clipboard regression gate; upstream sources and patches remain unchanged.\n'
    text += f'pkgrel="${{pkgrel}}.{serial}"\n'
    if patch:
        shutil.copyfile(patch, recipe.parent / 'clipboard-backpressure.patch')
        text += f'''source+=(clipboard-backpressure.patch)
sha256sums+=('{digest(patch)}')
_clipboard_old_prepare=$(declare -f prepare || true)
if [[ -n $_clipboard_old_prepare ]]; then
  eval "${{_clipboard_old_prepare/#prepare/_clipboard_original_prepare}}"
fi
prepare() {{
  if declare -F _clipboard_original_prepare >/dev/null; then _clipboard_original_prepare; fi
  local file root
  file=$(find "$srcdir" -type f -path '*/src/xwayland/XWM.cpp' -print -quit)
  if [[ -n $file ]]; then
    root=$(dirname "$(dirname "$(dirname "$file")")")
    if patch --dry-run --batch --fuzz=0 -Np1 -d "$root" -i "$srcdir/clipboard-backpressure.patch"; then
      patch --batch --fuzz=0 -Np1 -d "$root" -i "$srcdir/clipboard-backpressure.patch"
      echo carried > /work/patch-mode
      return
    fi
  fi
  echo upstream-candidate > /work/patch-mode
  echo 'Patch cannot apply cleanly; only a complete passing regression can admit this unpatched upstream candidate.'
}}
'''
    recipe.write_text(text)


def prepare_recipes(job, versions, serial):
    git = CACHE / 'recipes.git'
    if not git.exists():
        run('git', 'clone', '--bare', '--filter=blob:none', 'https://github.com/omacom/omarchy-pkgs.git', git)
    run('git', f'--git-dir={git}', 'fetch', '--depth=80', 'origin', 'master')
    commits = capture('git', f'--git-dir={git}', 'log', '--format=%H', 'FETCH_HEAD', '--', 'pkgbuilds/hyprland/PKGBUILD', 'pkgbuilds/omarchy-hyprland-titlebars/PKGBUILD').splitlines()
    selected = None
    for commit in commits:
        matches = True
        for name in NAMES:
            text = capture('git', f'--git-dir={git}', 'show', f'{commit}:pkgbuilds/{name}/PKGBUILD')
            values = {key: value for key, value in re.findall(r'^(pkgver|pkgrel)=([0-9.]+)$', text, re.M)}
            matches &= values.get('pkgver', '') + '-' + values.get('pkgrel', '') == versions[name]
        if matches:
            selected = commit
            break
    if not selected:
        raise RuntimeError('Published package pair and recipe history are not aligned; keeping the working pair')
    archive = subprocess.Popen(['git', f'--git-dir={git}', 'archive', selected, *['pkgbuilds/' + n for n in sorted(NAMES)]], stdout=subprocess.PIPE)
    run('bsdtar', '-xf', '-', '-C', job, stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait(): raise RuntimeError('Recipe export failed')
    for name in NAMES:
        add_patch(job / 'pkgbuilds' / name / 'PKGBUILD',
                  SOURCE / 'package/xwayland-clipboard-backpressure.patch' if name == 'hyprland' else None, serial)
    return selected


# Omarchy ships patched builds of these Hyprland dependencies. A CachyOS
# rebuild of the same upstream version can outrank them (aquamarine 0.16.0-2.1
# over Omarchy's 0.16.0-1.2) while lacking the API the recipe needs, such as
# IOutput::showsAdoptedPicture. Pin them to the Omarchy repository.
OMARCHY_BUILDS = ('aquamarine',)


def containerfile(pinned_base):
    omarchy = ' '.join('omarchy/' + name for name in OMARCHY_BUILDS)
    return f'''FROM {pinned_base}
COPY pacman.conf /etc/pacman.conf
COPY keyrings/ /usr/share/pacman/keyrings/
COPY sync/ /var/lib/pacman/sync/
COPY signatures/ /snapshot-signatures/
COPY snapshot-download /usr/local/bin/snapshot-download
RUN pacman-key --init && pacman-key --populate && pacman -Suu --noconfirm && pacman -S --needed --noconfirm base-devel git sudo python cmake ninja glaze hyprland-protocols hyprwayland-scanner xorgproto mesa xorg-xwayland wl-clipboard xclip {omarchy}
RUN useradd -m -u 1000 builder && printf 'builder ALL=(root) NOPASSWD: /usr/bin/pacman\\n' > /etc/sudoers.d/builder-pacman && chmod 440 /etc/sudoers.d/builder-pacman
LABEL io.panda.hyprland-clipboard=true
USER 1000:1000
WORKDIR /work
'''


def build(job, config):
    context = job / 'context'
    context.mkdir()
    rendered = container_config(config)
    (context / 'pacman.conf').write_text(rendered)
    # Repository records carry the packager's detached signature. Materialize
    # those signed bytes in the download cache rather than depending on a
    # mirror's separate .sig endpoint. Pacman still verifies every signature.
    signatures = context / 'signatures'; signatures.mkdir()
    for name in re.findall(r'^\[([^]]+)\]', rendered, re.M):
        database = Path('/var/lib/pacman/sync') / (name + '.db')
        if not database.exists(): continue
        with tarfile.open(database) as archive:
            for member in archive:
                if not member.name.endswith('/desc'): continue
                fields = archive.extractfile(member).read().decode().split('\n\n')
                record = {part.split('\n', 1)[0].strip('%'): part.split('\n', 1)[1].strip()
                          for part in fields if '\n' in part}
                filename = record.get('FILENAME', '')
                if record.get('PGPSIG') and filename and Path(filename).name == filename:
                    target = signatures / (filename + '.sig')
                    if not target.exists(): target.write_bytes(base64.b64decode(record['PGPSIG'], validate=True))

    (context / 'snapshot-download').write_text("""#!/bin/bash
set -euo pipefail
filename=${1##*/}
if [[ $filename == *.sig && -f /snapshot-signatures/$filename ]]; then
  cp -- "/snapshot-signatures/$filename" "$2"
else
  curl --fail --location --silent --show-error --connect-timeout 20 --max-time 600 --retry 2 --output "$2" "$1"
  echo "Fetched $filename"
fi
""")
    (context / 'snapshot-download').chmod(0o755)
    shutil.copytree('/usr/share/pacman/keyrings' , context / 'keyrings')
    shutil.copytree('/var/lib/pacman/sync', context / 'sync', ignore=shutil.ignore_patterns('*.files*', 'hyprland-clipboard*'))
    run('podman', 'pull', 'docker.io/library/archlinux:base-devel')
    base = json.loads(capture('podman', 'image', 'inspect', 'docker.io/library/archlinux:base-devel'))[0]
    pinned_base = base['RepoDigests'][0]
    dockerfile = containerfile(pinned_base)
    (context / 'Containerfile').write_text(dockerfile)
    image = 'localhost/hyprland-clipboard-base:' + job.name
    run('podman', 'build', '--layers', '--memory=6g', '--cpu-quota=800000', '-t', image, context)
    for name in ['out', 'builds', 'sources', 'regression', 'regression/evidence']:
        (job / name).mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE / 'tests', job / 'regression/tests', ignore=shutil.ignore_patterns('__pycache__', 'guard-transactions.py'))
    (job / 'makepkg.conf').write_text('source /etc/makepkg.conf\nMAKEFLAGS="-j2"\nPKGDEST=/work/out\nBUILDDIR=/work/builds\nSRCDEST=/work/sources\nOPTIONS=(strip docs !libtool !staticlibs emptydirs zipman purge !debug !lto)\n')
    script = '''#!/bin/bash
set -euo pipefail
export CMAKE_BUILD_PARALLEL_LEVEL=2
cd /work/pkgbuilds/hyprland
makepkg --printsrcinfo > .SRCINFO
makepkg --config /work/makepkg.conf --syncdeps --noconfirm
sudo /usr/bin/pacman -U --noconfirm /work/out/hyprland-[0-9]*-x86_64.pkg.tar.zst
cd /work/pkgbuilds/omarchy-hyprland-titlebars
makepkg --printsrcinfo > .SRCINFO
makepkg --config /work/makepkg.conf --syncdeps --noconfirm
sudo /usr/bin/pacman -U --noconfirm /work/out/omarchy-hyprland-titlebars-*.pkg.tar.zst
cd /work/regression
g++ -std=c++20 -O2 tests/clipboard-owner.cpp -lxcb -o tests/clipboard-owner
'''
    (job / 'build.sh').write_text(script)
    container = 'hyprland-clipboard-' + job.name
    tested = 'localhost/hyprland-clipboard-tested:' + job.name
    try:
        run('podman', 'run', '--name', container, '--userns=keep-id', '--user=1000:1000',
            '--cpus=4', '--memory=6g', '--memory-swap=6g', '-v', str(job) + ':/work', image, 'bash', '/work/build.sh')
        run('podman', 'commit', '--change', 'LABEL io.panda.hyprland-clipboard=true', container, tested)
        test_candidate(job, tested)
        return pinned_base, image, tested
    finally:
        subprocess.run(['podman', 'rm', '-f', container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(['podman', 'rmi', tested, image], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_candidate(job, image):
    parent = Path(os.environ['XDG_RUNTIME_DIR']) / os.environ['WAYLAND_DISPLAY']
    devices = []
    # Aquamarine's nested allocator needs the parent's render node. Expose
    # render nodes only; never pass primary DRM devices or modesetting control.
    for node in sorted(Path('/dev/dri').glob('renderD*')):
        devices.extend(['--device', str(node)])
    run('podman', 'run', '--rm', '--userns=keep-id', '--user=1000:1000', '--cpus=4', '--memory=2g',
        '--group-add=keep-groups', *devices,
        '-v', str(job) + ':/work', '-v', str(parent) + ':/tmp/parent.sock:ro',
        '-e', 'XDG_RUNTIME_DIR=/tmp', '-e', 'WAYLAND_DISPLAY=parent.sock',
        '-w', '/work/regression', image, 'python', 'tests/clipboard-regression.py',
        '--binary', '/usr/bin/Hyprland', '--plugin', '/usr/lib/omarchy-hyprland-titlebars/titlebars.so', '--label', 'candidate')


def collect_proof(job, key, fingerprint, recipe_commit, base, serial):
    regression = json.loads((job/'regression/evidence/candidate-results.json').read_text())
    packages = []
    for archive in (job/'out').glob('*.pkg.tar.zst'):
        info = metadata(archive)
        if info['pkgname'][0] not in NAMES: continue
        name = info['pkgname'][0]
        path = 'usr/bin/Hyprland' if name == 'hyprland' else 'usr/lib/omarchy-hyprland-titlebars/titlebars.so'
        binary = subprocess.check_output(['bsdtar', '-xOf', str(archive), path])
        packages.append({'name': name, 'version': info['pkgver'][0], 'file': archive.name,
                         'sha256': digest(archive), 'binary_sha256': hashlib.sha256(binary).hexdigest()})
    proof = {'schema': 1, 'key': key, 'serial': serial, 'upstream': fingerprint, 'recipe_commit': recipe_commit,
             'base_image': base, 'patch_mode': (job/'patch-mode').read_text().strip(),
             'regression': regression, 'packages': packages}
    validate_proof(proof)
    return proof


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--configured', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--config', default='/etc/pacman.conf')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--no-refresh', action='store_true')
    parser.add_argument('--no-publish', action='store_true')
    args = parser.parse_args()
    if args.configured:
        configured = (STATE/'approved.json').is_file() and 'hyprland-clipboard' in capture('pacman-conf', '--config', args.config, '--repo-list').splitlines()
        raise SystemExit(0 if configured else 1)
    if os.geteuid() == 0:
        raise SystemExit('Run the builder as the desktop user; only publication uses sudo')
    if args.prepare:
        parent = Path(os.environ.get('XDG_RUNTIME_DIR', '/nonexistent')) / os.environ.get('WAYLAND_DISPLAY', '')
        if not os.environ.get('WAYLAND_DISPLAY') or not parent.is_socket():
            raise SystemExit('Clipboard regression needs an active Wayland session; run the update from the desktop')
    CACHE.mkdir(parents=True, mode=0o700, exist_ok=True)
    catalog = json.loads((STATE / 'approved.json').read_text()) if (STATE / 'approved.json').exists() else {'serial': 1, 'builds': []}
    if args.status:
        print(json.dumps({'published': catalog, 'last_attempt': json.loads((CACHE/'status.json').read_text()) if (CACHE/'status.json').exists() else None}, indent=2))
        return
    if not args.prepare:
        parser.error('choose --prepare or --status')
    lock = (CACHE / 'build.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX)
    if not args.no_refresh:
        run('sudo', '/usr/bin/pacman', '--config', args.config, '-Sy', '--noconfirm')
    key, fingerprint = candidate_key(args.config)
    if not args.force and catalog['builds'] and catalog['builds'][-1]['key'] == key:
        print('The published Hyprland package pair already passed this source/dependency snapshot.')
        return
    serial = catalog.get('serial', 1) + 1
    jobs = CACHE / 'jobs'; jobs.mkdir(exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix=f'build-{serial}-', dir=jobs))
    common.LOG = job / 'build.log'
    atomic_json(CACHE/'status.json', {'stage': 'building', 'job': str(job), 'key': key})
    try:
        recipe_commit = prepare_recipes(job, fingerprint['packages'], serial)
        base, image, tested = build(job, args.config)
        proof = collect_proof(job, key, fingerprint, recipe_commit, base, serial)
        current_key, _ = candidate_key(args.config)
        if current_key != key:
            raise RuntimeError('The pending dependency snapshot changed during the build; retry against the new snapshot')
        atomic_json(job/'proof.json', proof)
        if not args.no_publish:
            run('sudo', '/usr/local/libexec/hyprland-clipboard-publish', job)
        atomic_json(CACHE/'status.json', {'stage': 'validated' if args.no_publish else 'published', 'job': str(job), 'key': key})
        print('Passing candidate:', job)
        # Root-owned admitted archives and proofs remain independently recoverable.
        # Keep three recent unprivileged workspaces, never prune another tool's cache.
        history = sorted((path for path in jobs.glob('build-*') if path.is_dir() and not path.is_symlink()),
                         key=lambda path: path.stat().st_mtime, reverse=True)
        for obsolete in history[3:]:
            if obsolete != job:
                shutil.rmtree(obsolete)
    except Exception as error:
        atomic_json(CACHE/'status.json', {'stage': 'failed', 'job': str(job), 'key': key, 'error': str(error)})
        raise SystemExit('Hyprland candidate failed; working packages retained. ' + str(error))
