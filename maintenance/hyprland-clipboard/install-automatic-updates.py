#!/usr/bin/python3 -I
"""One-time, explicitly authorized migration from the hold guard to build admission."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def main():
    if os.geteuid() != 0 or len(sys.argv) != 4:
        raise SystemExit('Run as root: install-automatic-updates.py ARCH_CONFIG_SOURCE SEED_PROOF BUILD_JOB')
    source, seed_path, job = map(Path, sys.argv[1:])
    state = Path('/var/lib/hyprland-clipboard-guard')
    backup = state / 'automatic-update-rollback'
    paths = ['etc/pacman.conf', 'etc/pacman.d/hyprland-clipboard.conf',
             'etc/pacman.d/hooks/00-hyprland-clipboard-guard.hook',
             'usr/local/libexec/hyprland-clipboard-guard',
             'usr/share/doc/hyprland-clipboard-guard/README.md']
    assert not Path('/var/lib/pacman/db.lck').exists(), 'Pacman is active'
    assert not backup.exists(), 'Migration backup exists; inspect the previous attempt before retrying'
    seed = json.loads(seed_path.read_text())
    candidate = json.loads((job / 'proof.json').read_text())
    # Check the exact installed binaries before changing any protection.
    for item in seed['packages']:
        binary = '/usr/bin/Hyprland' if item['name'] == 'hyprland' else '/usr/lib/omarchy-hyprland-titlebars/titlebars.so'
        assert hashlib.sha256(Path(binary).read_bytes()).hexdigest() == item['binary_sha256']
    backup.mkdir(mode=0o700)
    for relative in paths:
        target = backup / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path('/') / relative, target)
    try:
        # Only reviewed source inputs are installed; no user caches or result trees.
        for relative in ['usr/local/lib/hyprland_clipboard', 'usr/local/bin/hyprland-clipboard-update',
                         'usr/local/libexec/hyprland-clipboard-publish']:
            origin, target = source / relative, Path('/') / relative
            if origin.is_dir():
                shutil.copytree(origin, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
                target.chmod(0o755)
        recovery = Path('/usr/local/share/hyprland-clipboard')
        shutil.copytree(source / 'maintenance/hyprland-clipboard', recovery, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'evidence', 'validation', 'build-deps'))
        sys.path.insert(0, '/usr/local/lib')
        from hyprland_clipboard.common import atomic_json, digest, validate_proof
        from hyprland_clipboard.admit import publish, pacman_lock
        validate_proof(seed)
        validate_proof(candidate)
        repo = state / 'repo'; repo.mkdir(mode=0o755, exist_ok=True)
        with pacman_lock():
            for item in seed['packages']:
                archive = state / 'packages' / item['file']
                assert digest(archive) == item['sha256']
                shutil.copyfile(archive, repo / item['file'])
                (repo / item['file']).chmod(0o644)
            subprocess.run(['repo-add', str(repo / 'hyprland-clipboard.db.tar.gz'),
                            *[str(repo / item['file']) for item in seed['packages']]], check=True)
            atomic_json(state / 'approved.json', {'schema': 1, 'serial': 1, 'builds': [seed]})
        publish(job)
        for relative in paths[1:]:
            target = Path('/') / relative
            shutil.copyfile(source / relative, target)
            target.chmod(0o755 if relative.startswith('usr/local/libexec') else 0o644)
        config = Path('/etc/pacman.conf')
        text = (backup / 'etc/pacman.conf').read_text()
        text = re.sub(r'^Include = /etc/pacman.d/hyprland-clipboard.conf\n', '', text, flags=re.M)
        text = text.replace('# The validated Hyprland clipboard fix has a temporary package-pair hold.\n', '')
        match = re.search(r'^\[(?!options\])[^]]+\]', text, re.M)
        assert match, 'No repository insertion point'
        text = text[:match.start()] + 'Include = /etc/pacman.d/hyprland-clipboard.conf\n\n' + text[match.start():]
        temporary = config.with_name('pacman.conf.clipboard-new')
        temporary.write_text(text); temporary.chmod(0o644)
        held = subprocess.check_output(['pacman-conf', '--config', str(temporary), 'IgnorePkg'], text=True).split()
        assert not {'hyprland', 'omarchy-hyprland-titlebars'} & set(held)
        repos = subprocess.check_output(['pacman-conf', '--config', str(temporary), '--repo-list'], text=True).splitlines()
        assert repos[0] == 'hyprland-clipboard'
        temporary.replace(config)
        subprocess.run(['/usr/local/libexec/hyprland-clipboard-guard', '--check'], check=True)
        smoke = subprocess.run(['python', '-I', str(recovery / 'tests/guard-transactions.py')],
                               capture_output=True, text=True, timeout=120)
        (state / 'automatic-transaction-tests.log').write_text(smoke.stdout + smoke.stderr)
        assert smoke.returncode == 0, smoke.stdout + smoke.stderr
        atomic_json(state / 'automatic-installation.json', {'installed': True, 'candidate': str(job),
                    'backup': str(backup), 'negative_transactions': json.loads(smoke.stdout)})
        print('Automatic build admission enabled; package holds removed. Desktop session unchanged.')
    except BaseException:
        for relative in paths:
            shutil.copy2(backup / relative, Path('/') / relative)
        print('Migration failed; restored the previous guarded hold configuration.', file=sys.stderr)
        raise


if __name__ == '__main__':
    main()
