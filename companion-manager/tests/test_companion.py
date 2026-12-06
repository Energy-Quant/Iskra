#!/usr/bin/env python3
"""Fixture tests for the companion manager: no network, no real pet."""
import hashlib
import io
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import iskra_companion as ic


def fake_elf():
    blob = bytearray(b'\x7fELF\x02\x01\x01\x00' + b'\0' * 56)
    blob[18:20] = b'\x3e\x00'
    blob.extend(b'\0' * 128)
    return bytes(blob)


def make_zip(blob_map):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in blob_map.items():
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(info, data)
    return buf.getvalue()


def valid_zip():
    files = {'bin/zeron-pet': fake_elf(), 'README.md': b'readme', 'LICENSE': b'license'}
    for look in ('Workshop', 'Classic', 'Studio'):
        files[f'assets/wardrobe/{look}/manifest.json'] = b'{}'
        files[f'assets/wardrobe/{look}/frames/x/00.png'] = b'\x89PNG'
    files['licenses/rust-licenses/notice'] = b'notice'
    return make_zip(files)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'companions'
        self.blob = valid_zip()
        self.digest = sha(self.blob)
        self.fetches = []

    def fetch_ok(self, url, dest):
        self.fetches.append(url)
        with open(dest, 'xb') as f:
            f.write(self.blob)

    def fetch_wrong(self, url, dest):
        with open(dest, 'xb') as f:
            f.write(valid_zip() + b'tampered')

    def fetch_explode(self, url, dest):
        raise AssertionError('network must not be touched')

    def sync(self, version='1.0.0', digest=None, fetch=None):
        return ic.sync(self.root, version, digest or self.digest, 'linux', fetch or self.fetch_ok)


class TestSync(Fixture):
    def test_valid_zip_installs(self):
        target = self.sync()
        self.assertEqual(target, self.root / f'1.0.0-{self.digest}')
        self.assertTrue((target / '.ready').is_file())
        binary = target / 'bin/zeron-pet'
        self.assertEqual(binary.stat().st_mode & 0o777, 0o755)
        self.assertEqual(binary.read_bytes(), fake_elf())
        self.assertEqual(len(self.fetches), 1)
        self.assertIn('v1.0.0/iskra-companion-1.0.0-linux-x86_64.zip', self.fetches[0])

    def test_idempotent_offline_no_fetch(self):
        self.sync()
        again = ic.sync(self.root, '1.0.0', self.digest, 'linux', self.fetch_explode)
        self.assertEqual(len(self.fetches), 1)
        self.assertTrue(ic.validate_install(again, 'linux'))

    def test_upgrade_next_version(self):
        self.sync('1.0.0')
        blob2 = valid_zip()
        digest2 = sha(blob2)
        ic.sync(self.root, '1.0.1', digest2, 'linux', self.fetch_ok)
        best = ic.highest_install(self.root, 'linux')
        self.assertEqual(best.name, f'1.0.1-{digest2}')

    def test_hash_mismatch_preserves_previous(self):
        first = self.sync('1.0.0')
        digest2 = sha(b'other')
        with self.assertRaises(ic.CompanionError):
            ic.sync(self.root, '1.0.1', digest2, 'linux', self.fetch_wrong)
        self.assertTrue(ic.validate_install(first, 'linux'))
        self.assertFalse((self.root / f'1.0.1-{digest2}').exists())
        leftovers = [p for p in self.root.iterdir() if p.name != first.name]
        self.assertEqual(leftovers, [])

    def test_missing_binary_rejected(self):
        blob = make_zip({'README.md': b'x',
                         **{f'assets/wardrobe/{look}/manifest.json': b'{}'
                            for look in ('Workshop', 'Classic', 'Studio')}})
        with self.assertRaises(ic.CompanionError):
            ic.sync(self.root, '1.0.0', sha(blob), 'linux',
                    lambda url, dest: open(dest, 'xb').write(blob))

    def test_conflicting_digest_same_version_refused(self):
        self.sync('1.0.0')
        with self.assertRaises(ic.CompanionError):
            ic.sync(self.root, '1.0.0', sha(b'conflict'), 'linux', self.fetch_ok)

    def test_incomplete_existing_refused(self):
        target = self.root / f'1.0.0-{self.digest}'
        target.mkdir(parents=True)
        (target / 'bin').mkdir()
        with self.assertRaises(ic.CompanionError):
            self.sync()

    def test_version_and_hash_validation(self):
        for bad in ('1.0', 'v1.0.0', '01.0.0', '1.0.0.0', '1..0'):
            with self.assertRaises(ic.CompanionError, msg=bad):
                self.sync(bad)
        with self.assertRaises(ic.CompanionError):
            self.sync('1.0.0', 'A' * 64)
        with self.assertRaises(ic.CompanionError):
            self.sync('1.0.0', 'abcd')


class TestArchiveSafety(Fixture):
    def install_blob(self, files):
        blob = make_zip(files)
        return ic.sync(self.root, '1.0.0', sha(blob), 'linux',
                       lambda url, dest: open(dest, 'xb').write(blob))

    def base(self):
        files = {'bin/zeron-pet': fake_elf()}
        for look in ('Workshop', 'Classic', 'Studio'):
            files[f'assets/wardrobe/{look}/manifest.json'] = b'{}'
        return files

    def test_traversal_rejected(self):
        files = self.base()
        files['assets/../evil.png'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_absolute_rejected(self):
        files = self.base()
        files['assets//etc/passwd.png'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_backslash_rejected(self):
        files = self.base()
        files['assets/wardrobe/Workshop/evil\\x.png'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_reserved_name_rejected(self):
        files = self.base()
        files['licenses/CON'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_casefold_collision_rejected(self):
        files = self.base()
        files['licenses/Notice.txt'] = b'a'
        files['licenses/notice.TXT'] = b'b'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_disallowed_member_rejected(self):
        files = self.base()
        files['bin/evil.sh'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)
        files = self.base()
        files['assets/wardrobe/Workshop/frames/x/00.gif'] = b'x'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)

    def test_symlink_member_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            for name, data in self.base().items():
                z.writestr(name, data)
            info = zipfile.ZipInfo('licenses/link')
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, b'/etc/passwd')
        with self.assertRaises(ic.CompanionError):
            self.install_blob_raw(buf.getvalue())

    def install_blob_raw(self, blob):
        return ic.sync(self.root, '1.0.0', sha(blob), 'linux',
                       lambda url, dest: open(dest, 'xb').write(blob))

    def test_nonnative_binary_rejected(self):
        files = self.base()
        files['bin/zeron-pet'] = b'#!/bin/sh\nexit 0\n'
        with self.assertRaises(ic.CompanionError):
            self.install_blob(files)


class RunnerFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.real_dispatch = ic.dispatch
        ic.dispatch = self.fake_dispatch
        self.addCleanup(self.restore)

    def restore(self):
        ic.dispatch = self.real_dispatch

    def fake_dispatch(self, binary, args):
        self.calls.append((Path(binary), list(args)))
        return 7


class TestExecAndRun(RunnerFixture):
    def test_start_exact_with_outfit_studio(self):
        rc = ic.cmd_exec(self.root, '1.0.0', self.digest, '0' * 64, 'linux',
                         self.fetch_ok, ['--launch', '--outfit', 'Studio'])
        self.assertEqual(rc, 7)
        binary, args = self.calls[0]
        self.assertEqual(binary, self.root / f'1.0.0-{self.digest}' / 'bin/zeron-pet')
        self.assertEqual(args, ['--launch', '--outfit', 'Studio'])

    def test_control_never_fetches(self):
        self.sync()
        with self.assertRaises(ic.CompanionError):
            # --click-through on is not whitelisted: refused before anything.
            ic.cmd_exec(self.root, '1.0.0', self.digest, '0' * 64, 'linux',
                        self.fetch_explode, ['--click-through', 'on'])
        rc = ic.cmd_exec(self.root, '1.0.0', self.digest, '0' * 64, 'linux',
                         self.fetch_explode, ['--quit'])
        self.assertEqual(rc, 7)
        self.assertEqual(self.calls[0][1], ['--quit'])
        self.assertEqual(len(self.fetches), 1)

    def test_control_falls_back_to_highest_local(self):
        self.sync('1.0.0')
        rc = ic.cmd_exec(self.root, '9.9.9', 'f' * 64, '0' * 64, 'linux',
                         self.fetch_explode, ['--status'])
        self.assertEqual(rc, 7)
        self.assertIn('1.0.0-', self.calls[0][0].parent.parent.name)

    def test_control_without_install_fails_offline(self):
        with self.assertRaises(ic.CompanionError):
            ic.cmd_exec(self.root, '1.0.0', self.digest, '0' * 64, 'linux',
                        self.fetch_explode, ['--quit'])

    def test_run_picks_highest_completed(self):
        self.sync('1.0.0')
        blob2 = valid_zip()
        ic.sync(self.root, '1.2.0', sha(blob2), 'linux', self.fetch_ok)
        # An incomplete newer directory must never win.
        bogus = self.root / f'9.9.9-{"e" * 64}'
        bogus.mkdir()
        rc = ic.cmd_run(self.root, 'linux', ['--launch', '--outfit', 'Classic'])
        self.assertEqual(rc, 7)
        self.assertIn('1.2.0-', self.calls[0][0].parent.parent.name)
        self.assertEqual(self.calls[0][1], ['--launch', '--outfit', 'Classic'])

    def test_run_without_install_fails(self):
        with self.assertRaises(ic.CompanionError):
            ic.cmd_run(self.root, 'linux', ['--status'])

    def test_arg_whitelist(self):
        for good in (['--launch'], ['--launch', '--outfit', 'Workshop'], ['--quit'],
                     ['--status'], ['--pause'], ['--resume'], ['--live'],
                     ['--click-through', 'off']):
            self.assertEqual(ic.parse_pet_args(good), good)
        for bad in ([], ['--outfit', 'Studio'], ['--click-through', 'on'],
                    ['--launch', '--outfit', 'evil'], ['--launch', '--status'],
                    ['--quit', '--status'], ['--unknown']):
            with self.assertRaises(ic.CompanionError, msg=str(bad)):
                ic.parse_pet_args(bad)


class TestHardening(Fixture):
    def test_invalid_version_rejected_on_offline_control(self):
        self.sync('1.0.0')
        for bad in ('1.0', '01.0.0', 'x.y.z'):
            with self.assertRaises(ic.CompanionError, msg=bad):
                ic.cmd_exec(self.root, bad, self.digest, '0' * 64, 'linux',
                            self.fetch_explode, ['--quit'])

    def test_wrong_marker_fails_closed(self):
        target = self.sync('1.0.0')
        (target / '.ready').write_text('1.0.0\n' + '0' * 64 + '\n', encoding='ascii')
        self.assertFalse(ic.validate_install(target, 'linux'))
        self.assertIsNone(ic.highest_install(self.root, 'linux'))
        with self.assertRaises(ic.CompanionError):
            ic.sync(self.root, '1.0.0', self.digest, 'linux', self.fetch_explode)

    def test_correct_marker_accepted(self):
        target = self.sync('1.0.0')
        self.assertTrue(ic.validate_install(target, 'linux'))
        # absent marker file also fails closed
        (target / '.ready').unlink()
        self.assertFalse(ic.validate_install(target, 'linux'))


class TestBinaryMarker(Fixture):
    def test_binary_marker_skipped_valid_version_wins(self):
        good = self.sync('1.0.0')
        blob2 = valid_zip()
        newer = ic.sync(self.root, '1.2.0', sha(blob2), 'linux', self.fetch_ok)
        (newer / '.ready').write_bytes(b'\xff\xfebinary-garbage' + b'\0' * 100)
        self.assertEqual(ic.highest_install(self.root, 'linux'), good)
        self.assertFalse(ic.validate_install(newer, 'linux'))


class TestSetOutfit(RunnerFixture):
    def test_set_outfit_offline_control(self):
        self.sync()
        rc = ic.cmd_exec(self.root, '1.0.2', self.digest, '0' * 64, 'linux',
                         self.fetch_explode, ['--set-outfit', 'Classic'])
        self.assertEqual(rc, 7)
        self.assertEqual(self.calls[0][1], ['--set-outfit', 'Classic'])
        self.assertEqual(len(self.fetches), 1)  # only the initial sync

    def test_set_outfit_rejects_invalid(self):
        for bad in (['--set-outfit'], ['--set-outfit', 'evil'],
                    ['--set-outfit', 'Workshop', '--quit'],
                    ['--set-outfit', '--quit']):
            with self.assertRaises(ic.CompanionError, msg=str(bad)):
                ic.parse_pet_args(bad)
        for look in ic.OUTFITS:
            self.assertEqual(ic.parse_pet_args(['--set-outfit', look]), ['--set-outfit', look])


if __name__ == '__main__':
    unittest.main()
