#!/usr/bin/python3 -I
"""Explicit root-only ALPM smoke test: metadata-only packages and an isolated DB."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HOOK = '00-hyprland-clipboard-guard.hook'


def main():
    if os.geteuid() != 0:
        raise SystemExit('This isolated pacman transaction check requires root.')
    host_before = subprocess.check_output(['pacman', '-Q', 'hyprland'], text=True)
    with tempfile.TemporaryDirectory(prefix='hyprland-guard-alpm-') as directory:
        root = Path(directory)
        for name in ['db', 'cache', 'disabled', 'enabled']:
            (root / name).mkdir()
        for origin in [Path('/usr/share/libalpm/hooks'), Path('/etc/pacman.d/hooks')]:
            for hook in origin.glob('*.hook'):
                for mode in ['disabled', 'enabled']:
                    link = root / mode / hook.name
                    if not link.exists() and not link.is_symlink():
                        link.symlink_to('/dev/null')
        enabled = root / 'enabled' / HOOK
        enabled.unlink()
        shutil.copyfile(Path('/etc/pacman.d/hooks') / HOOK, enabled)
        config = root / 'pacman.conf'

        def package(name, version):
            source = root / (name + '-' + version)
            source.mkdir()
            (source / '.PKGINFO').write_text(
                f'pkgname = {name}\npkgver = {version}\npkgdesc = isolated metadata-only guard fixture\n'
                'arch = any\nsize = 0\nlicense = MIT\nbuilddate = 1\n')
            archive = root / f'{name}-{version}-any.pkg.tar.zst'
            subprocess.run(['bsdtar', '--zstd', '-cf', str(archive), '-C', str(source), '.PKGINFO'], check=True)
            # The fixtures cannot replace or delete any host payload, even if a guard fails.
            assert subprocess.check_output(['bsdtar', '-tf', str(archive)], text=True).splitlines() == ['.PKGINFO']
            return archive

        def transaction(mode, *args):
            config.write_text(f'[options]\nDBPath = {root / "db"}\nCacheDir = {root / "cache"}\n'
                              f'LogFile = {root / "pacman.log"}\nHookDir = {root / mode}\n'
                              'Architecture = auto\nSigLevel = Never\nLocalFileSigLevel = Never\n')
            return subprocess.run(['pacman', '--config', str(config), '--noconfirm', *map(str, args)],
                                  text=True, capture_output=True, timeout=30)

        results = {}
        for name in ['hyprland', 'omarchy-hyprland-titlebars']:
            seeded = transaction('disabled', '-U', package(name, '0.0-1'))
            assert seeded.returncode == 0, seeded.stdout + seeded.stderr
            blocked = transaction('enabled', '-U', package(name, '999.0-1'))
            message = blocked.stdout + blocked.stderr
            assert blocked.returncode != 0 and 'Refusing to replace or remove' in message, message
            version = subprocess.check_output(['pacman', '--dbpath', str(root / 'db'), '-Q', name], text=True).strip()
            assert version == name + ' 0.0-1', version
            results[name + '_upgrade'] = {'blocked': True, 'installed_fixture_version': version, 'output': message}
        removed = transaction('enabled', '-R', 'hyprland')
        assert removed.returncode != 0 and 'Refusing to replace or remove' in removed.stdout + removed.stderr
        results['hyprland_removal'] = {'blocked': True}
        unrelated = transaction('enabled', '-U', package('clipboard-guard-unrelated-fixture', '1.0-1'))
        assert unrelated.returncode == 0, unrelated.stdout + unrelated.stderr
        results['unrelated_transaction'] = {'allowed': True}
    assert subprocess.check_output(['pacman', '-Q', 'hyprland'], text=True) == host_before
    print(json.dumps({'passed': True, 'host_package_unchanged': host_before.strip(), 'cases': results}, indent=2))


if __name__ == '__main__':
    main()
