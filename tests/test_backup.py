import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'scripts')]
try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:
    raise unittest.SkipTest('Optional Windows backup dependencies not installed')
from backup_store import validate_archive, save_backup, restore, dpapi, load_key
from nuc_snapshot import snapshot


def archive(extra=None):
    files = {'.env': b'TEST_ONLY=yes', '.cache-dj': b'{"test":true}',
             'config/spotify-dj.service': b'[Service]\nUser=test',
             'data/ai_balance.json': b'{"test_balance":1}',
             'data/mix_settings.json': b'{"version":1,"discovery_level":2}',
             'data/listening_history.json': b'[]',
             'data/standard_session.json': b'{"version":1}'}
    files.update(extra or {})
    manifest = dict(version=1, commit='abc', files={
        name: hashlib.sha256(value).hexdigest() for name, value in files.items()})
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        for name, value in files.items():
            z.writestr(name, value)
        z.writestr('manifest.json', json.dumps(manifest))
    return output.getvalue()


class BackupTests(unittest.TestCase):
    def test_portable_restore_does_not_require_old_windows_configuration(self):
        import dj_backup
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            key = Fernet.generate_key()
            saved = save_backup(folder, archive(), key, 'dj-01.fernet')
            recovery = folder / 'recovery'
            recovery.write_bytes(key)
            with patch.object(dj_backup, 'CONFIG', folder / 'missing-config'), \
                    patch.object(sys, 'argv', ['backup', '--archive', str(saved),
                        '--recovery-key', str(recovery), '--restore', str(folder / 'restored')]), \
                    patch('builtins.print'):
                dj_backup.main()
            self.assertEqual((folder / 'restored/.env').read_bytes(), b'TEST_ONLY=yes')

    def test_encrypted_backup_roundtrip_and_restore_to_new_folder(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            key = Fernet.generate_key()
            path = save_backup(folder, archive(), key, 'dj-01.fernet')
            self.assertNotIn(b'TEST_ONLY', path.read_bytes())
            restore(path, folder / 'restore', key)
            self.assertEqual((folder / 'restore/.env').read_bytes(), b'TEST_ONLY=yes')
            with self.assertRaises(FileExistsError):
                restore(path, folder / 'restore', key)

    def test_modified_encrypted_backup_rejected_before_creating_directory(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            key = Fernet.generate_key()
            path = save_backup(folder, archive(), key, 'dj-01.fernet')
            data = bytearray(path.read_bytes())
            data[len(data) // 2] ^= 1
            path.write_bytes(data)
            with self.assertRaises(InvalidToken):
                restore(path, folder / 'restore', key)
            self.assertFalse((folder / 'restore').exists())

    def test_traversal_and_unexpected_files_rejected(self):
        for name in ('../escape', '/absolute', 'data/dj_input.txt', 'data/../../escape'):
            with self.assertRaises(ValueError):
                validate_archive(archive({name: b'bad'}))

    def test_invalid_snapshot_never_prunes_existing_backup(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            key = Fernet.generate_key()
            old = save_backup(folder, archive(), key, 'dj-01.fernet')
            with self.assertRaises(zipfile.BadZipFile):
                save_backup(folder, b'invalid', key, 'dj-02.fernet', keep=1)
            self.assertTrue(old.exists())
            save_backup(folder, archive(), key, 'dj-02.fernet', keep=1)
            self.assertFalse(old.exists())

    def test_missing_key_does_not_generate_new_key_for_old_archives(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / 'dj-old.fernet').write_bytes(b'old')
            with self.assertRaises(RuntimeError):
                load_key(folder)

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI')
    def test_dpapi_key_roundtrip(self):
        key = Fernet.generate_key()
        protected = dpapi(key)
        self.assertNotIn(key, protected)
        self.assertEqual(dpapi(protected, decrypt=True), key)

    def test_snapshot_includes_data_and_excludes_runtime_signals(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'data').mkdir()
            (root / '.env').write_text('TEST_ONLY=1')
            (root / '.cache-dj').write_text('{}')
            (root / 'data/dj_input.txt').write_text('quit')
            (root / 'data/ai_costs.json').write_text('{}')
            (root / 'data/recording_history.json').write_text('{"version":1,"entries":[]}')
            service = root / 'unit'
            service.write_text('[Service]')
            with patch('nuc_snapshot.subprocess.check_output', return_value='abc'):
                contents, _ = validate_archive(snapshot(root, service))
            self.assertIn('data/ai_costs.json', contents)
            self.assertIn('data/recording_history.json', contents)
            self.assertNotIn('data/dj_input.txt', contents)

    def test_failed_remote_fetch_does_not_return_stdout_as_archive_or_log(self):
        from dj_backup import fetch_snapshot
        from unittest.mock import Mock
        with patch('dj_backup.subprocess.run', return_value=Mock(
                returncode=1, stdout=b'private', stderr=b'private')):
            with self.assertRaisesRegex(RuntimeError, 'snapshot unavailable') as caught:
                fetch_snapshot(dict(ssh_target='user@host', ssh_key='key'))
        self.assertNotIn('private', str(caught.exception))
