import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'usr/local/lib'))
from hyprland_clipboard import common
from hyprland_clipboard.common import (
    CASES,
    digest,
    print_arguments,
    validate_pair,
    validate_plan,
    validate_proof,
)


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Resolve symlinked temporary roots, such as /var on macOS, as the code does.
        self.repo = Path(self.temp.name).resolve()
        self.file = self.repo / 'hyprland-1.0-1-x86_64.pkg.tar.zst'
        self.file.write_bytes(b'explicit synthetic archive fixture')
        self.item = {'name': 'hyprland', 'version': '1.0-1', 'file': self.file.name, 'sha256': digest(self.file)}
        self.catalog = {'builds': [{'packages': [self.item]}]}

    def test_exact_approved_archive_is_admitted(self):
        line = f'hyprland\t1.0-1\tfile://{self.file}\n'
        self.assertEqual(validate_plan(line, self.catalog, self.repo)['hyprland'], self.item)

    def test_same_version_from_remote_or_different_archive_is_rejected(self):
        for location in ['https://example.invalid/' + self.file.name, str(self.repo / 'other.pkg.tar.zst')]:
            with self.subTest(location=location), self.assertRaises(ValueError):
                validate_plan(f'hyprland\t1.0-1\t{location}', self.catalog, self.repo)
        self.file.write_bytes(b'different bytes under the same filename')
        with self.assertRaises(ValueError):
            validate_plan(f'hyprland\t1.0-1\t{self.file}', self.catalog, self.repo)

    def test_unapproved_versions_and_archives_outside_repository_are_rejected(self):
        for version, location in [('2.0-1', str(self.file)), ('1.0-1', '/tmp/' + self.file.name)]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                validate_plan(f'hyprland\t{version}\t{location}', self.catalog, self.repo)

    def cache_copy(self):
        self.cache = self.repo / 'cache'
        self.cache.mkdir()
        self.cached = self.cache / self.file.name
        self.cached.write_bytes(self.file.read_bytes())
        return self.cache_owned_by(0)

    def cache_owned_by(self, uid):
        # Fake the cache owner so results do not depend on the user running the tests.
        original_stat = Path.stat

        def owned_stat(path, *args, **kwargs):
            result = original_stat(path, *args, **kwargs)
            if path in (self.cache, self.cached):
                fields = list(result)
                fields[4] = uid
                return os.stat_result(fields)
            return result
        return owned_stat

    def test_approved_root_cache_copy_is_admitted_after_download(self):
        root_stat = self.cache_copy()
        with mock.patch.object(common, 'PACKAGE_CACHE', self.cache, create=True), mock.patch.object(Path, 'stat', root_stat):
            selected = validate_plan(f'hyprland\t1.0-1\tfile://{self.cached}', self.catalog, self.repo)
            self.assertEqual(selected['hyprland'], self.item)
            self.cached.write_bytes(b'corrupted download')
            with self.assertRaises(ValueError):
                validate_plan(f'hyprland\t1.0-1\tfile://{self.cached}', self.catalog, self.repo)

    def test_cache_requires_root_ownership_and_canonical_approved_archive(self):
        root_stat = self.cache_copy()
        user_stat = self.cache_owned_by(1000)
        with mock.patch.object(common, 'PACKAGE_CACHE', self.cache, create=True):
            with mock.patch.object(Path, 'stat', user_stat), self.assertRaises(ValueError):
                validate_plan(f'hyprland\t1.0-1\tfile://{self.cached}', self.catalog, self.repo)
            with mock.patch.object(Path, 'stat', root_stat):
                self.cached.chmod(0o666)
                with self.assertRaises(ValueError):
                    validate_plan(f'hyprland\t1.0-1\tfile://{self.cached}', self.catalog, self.repo)
                self.cached.chmod(0o644)
                self.file.write_bytes(b'canonical archive changed')
                with self.assertRaises(ValueError):
                    validate_plan(f'hyprland\t1.0-1\tfile://{self.cached}', self.catalog, self.repo)

    def test_read_only_resolution_preserves_transaction_and_drops_refresh(self):
        args = print_arguments(['pacman', '--config', '/tmp/policy.conf', '-Syyu', '--noconfirm', 'hyprland'])
        self.assertIn('-Su', args)
        self.assertIn('/tmp/policy.conf', args)
        self.assertEqual(args[-3:], ['--print', '--print-format', '%n\t%v\t%l'])
        args = print_arguments(['pacman', '-U', str(self.file)])
        self.assertIn(str(self.file), args)
        for flags in [['-R', 'hyprland'], ['--remove', 'hyprland'], ['-Q', 'hyprland']]:
            with self.assertRaises(ValueError):
                print_arguments(['pacman', *flags])

    def test_pair_and_snapshot_must_match_the_same_tested_build(self):
        packages = [{'name': 'hyprland', 'version': '2-1'},
                    {'name': 'omarchy-hyprland-titlebars', 'version': '1-2'}]
        database = self.repo / 'extra.db'
        database.write_bytes(b'tested repository snapshot')
        catalog = {'builds': [{'packages': packages, 'upstream': {'databases': {'extra': digest(database)}}}]}
        installed = {'hyprland': '1-1', 'omarchy-hyprland-titlebars': '1-1'}
        with self.assertRaises(ValueError):
            validate_pair({'hyprland': packages[0]}, installed, catalog, self.repo)
        selected = {item['name']: item for item in packages}
        validate_pair(selected, installed, catalog, self.repo)
        database.write_bytes(b'concurrently refreshed snapshot')
        with self.assertRaises(ValueError):
            validate_pair(selected, installed, catalog, self.repo)

    def test_build_log_preserves_output_and_failure_status(self):
        common.LOG = self.repo / 'build.log'
        self.addCleanup(setattr, common, 'LOG', None)
        console = io.StringIO()
        with contextlib.redirect_stdout(console), self.assertRaises(subprocess.CalledProcessError):
            common.run(sys.executable, '-c', 'import sys; print("build diagnostic"); sys.exit(7)')
        self.assertIn('build diagnostic', console.getvalue())
        self.assertIn('build diagnostic', common.LOG.read_text())

    def proof(self):
        sizes = {name: 33554432 for name in CASES}
        sizes.update({'small-direct': 1024, 'primary-backpressure': 8388608, 'wayland-to-x11': 8388608})
        return {'regression': {'passed': True, 'compositor_alive': True, 'plugin_load': 'ok',
                'anonymous_growth_kib': 0, 'cases': [{'name': n, 'bytes': sizes[n], 'exact': True} for n in CASES]},
                'packages': [{'name': 'hyprland'}, {'name': 'omarchy-hyprland-titlebars'}]}

    def test_complete_regression_is_required(self):
        valid = self.proof()
        validate_proof(valid)
        for field, value in [('plugin_load', 'failed'), ('anonymous_growth_kib', 65536), ('compositor_alive', False)]:
            proof = self.proof()
            proof['regression'][field] = value
            with self.assertRaises(ValueError):
                validate_proof(proof)
        proof = self.proof()
        proof['regression']['cases'][0]['bytes'] = 1
        with self.assertRaises(ValueError):
            validate_proof(proof)
        proof = self.proof()
        proof['regression']['cases'].pop()
        with self.assertRaises(ValueError):
            validate_proof(proof)
        proof = self.proof()
        proof['packages'].pop()
        with self.assertRaises(ValueError):
            validate_proof(proof)

class BuilderContainerTests(unittest.TestCase):
    def test_container_installs_omarchy_patched_aquamarine(self):
        # CachyOS can publish a higher-release aquamarine without Omarchy's
        # IOutput::showsAdoptedPicture, which the Hyprland recipe compiles against.
        from hyprland_clipboard import builder
        text = builder.containerfile('docker.io/library/archlinux@sha256:0')
        install = next(line for line in text.splitlines() if 'pacman -S --needed' in line)
        self.assertIn(' omarchy/aquamarine', install)
        self.assertTrue(text.startswith('FROM docker.io/library/archlinux@sha256:0\n'))
        self.assertIn("NOPASSWD: /usr/bin/pacman\\n' >", text)
