import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager

from .common import STATE, REPO, NAMES, atomic_json, capture, digest, metadata, run, validate_proof


@contextmanager
def pacman_lock():
    path = Path('/var/lib/pacman/db.lck')
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        raise RuntimeError('Pacman is busy; retry publication after the other transaction finishes')
    try:
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        os.close(fd)
        path.unlink()


def publish(job):
    if os.geteuid() != 0:
        raise PermissionError('Publishing requires the normal sudo authorization used for package updates')
    job = Path(job).resolve()
    proof = json.loads((job / 'proof.json').read_text())
    validate_proof(proof)
    STATE.mkdir(exist_ok=True)
    REPO.mkdir(mode=0o755, exist_ok=True)
    lock = (STATE / 'publish.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX)
    with pacman_lock(), tempfile.TemporaryDirectory(prefix='admit-', dir=STATE) as directory:
        stage = Path(directory)
        for item in proof['packages']:
            filename = item['file']
            if Path(filename).name != filename or not filename.endswith('.pkg.tar.zst'):
                raise ValueError('Invalid package archive name')
            source = job / 'out' / filename
            if source.is_symlink() or not source.is_file():
                raise ValueError('Package archive must be a regular file')
            target = stage / filename
            shutil.copyfile(source, target)
            target.chmod(0o644)
            info = metadata(target)
            if (digest(target) != item['sha256'] or info['pkgname'] != [item['name']]
                    or info['pkgver'] != [item['version']] or info['arch'] != ['x86_64']):
                raise ValueError('Tested artifact changed or package identity differs')
            paths = capture('bsdtar', '-tf', target).splitlines()
            if any(Path(path).is_absolute() or '..' in Path(path).parts for path in paths):
                raise ValueError('Unsafe package paths')
            binary = 'usr/bin/Hyprland' if item['name'] == 'hyprland' else 'usr/lib/omarchy-hyprland-titlebars/titlebars.so'
            data = subprocess.check_output(['bsdtar', '-xOf', str(target), binary])
            import hashlib
            if hashlib.sha256(data).hexdigest() != item['binary_sha256']:
                raise ValueError('Tested binary differs from package contents')
        catalog_path = STATE / 'approved.json'
        catalog = json.loads(catalog_path.read_text()) if catalog_path.exists() else {'schema': 1, 'builds': []}
        if proof['serial'] <= catalog.get('serial', 0):
            raise ValueError('A newer candidate was already published; rebuild against current state')
        previous = {item['name']: item for build in catalog['builds'] for item in build['packages']}
        for item in proof['packages']:
            if item['name'] in previous and int(capture('vercmp', item['version'], previous[item['name']]['version'])) <= 0:
                raise ValueError('Candidate version must advance the last approved version')
        for item in proof['packages']:
            destination = REPO / item['file']
            if destination.exists() and digest(destination) != item['sha256']:
                raise ValueError('Refusing to replace different bytes under an approved filename')
            shutil.copyfile(stage / item['file'], destination)
            destination.chmod(0o644)
        # A repository switch is last: an interrupted publish leaves the old DB usable.
        run('repo-add', REPO / 'hyprland-clipboard.db.tar.gz', *[REPO / item['file'] for item in proof['packages']])
        proof['proof_sha256'] = digest(job / 'proof.json')
        history = catalog['builds'] + [proof]
        installed = {name: capture('pacman', '-Q', name).split()[1] for name in NAMES}
        # Retain the running installation and two newest complete rollback pairs.
        catalog['builds'] = [build for index, build in enumerate(history)
                             if index >= len(history) - 2 or any(
                                 installed[item['name']] == item['version'] for item in build['packages'])]
        catalog['serial'] = max(proof['serial'], catalog.get('serial', 0))
        atomic_json(catalog_path, catalog)
        sync = Path('/var/lib/pacman/sync/hyprland-clipboard.db')
        temporary = sync.with_suffix('.db.new')
        shutil.copyfile(REPO / 'hyprland-clipboard.db.tar.gz', temporary)
        temporary.chmod(0o644)
        temporary.replace(sync)
        atomic_json(STATE / 'last-success.json', proof)
        retained = {item['file'] for build in catalog['builds'] for item in build['packages']}
        for archive in REPO.glob('*.pkg.tar.zst'):
            if archive.name not in retained:
                archive.unlink()
    print('Validated Hyprland/titlebars pair admitted to the local update repository.')


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: hyprland-clipboard-publish BUILD_DIRECTORY')
    publish(sys.argv[1])
