"""Scheduled Windows pull backup. No playback, AI requests, or server stop."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from backup_store import load_key, restore, save_backup, validate_archive
from cryptography.fernet import Fernet
from desktop_client import configuration
from instance_lock import InstanceLock
from json_store import write_json_atomic

CONFIG = ROOT / 'data' / 'backup_config.json'
STATUS = ROOT / 'data' / 'backup_status.json'


def fetch_snapshot(config):
    target = config['ssh_target']
    if not target or target.startswith('-') or any(c.isspace() for c in target):
        raise ValueError('Invalid SSH target')
    result = subprocess.run(
        ['ssh.exe' if os.name == 'nt' else 'ssh', '-T', '-i', config['ssh_key'],
         '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8',
         target, 'python3 -'], input=(ROOT / 'scripts' / 'nuc_snapshot.py').read_bytes(),
        capture_output=True, timeout=120,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if result.returncode:
        # Deliberately do not include remote stdout/stderr in logs.
        raise RuntimeError('NUC snapshot unavailable; retry at next scheduled run')
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--restore', type=Path, help='New, non-existing destination folder')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--recovery-key', type=Path)
    parser.add_argument('--export-recovery-key', type=Path)
    args = parser.parse_args()
    # Disaster recovery on a different PC needs no old config or DPAPI profile.
    if args.archive and args.recovery_key and (args.restore or args.verify):
        key = args.recovery_key.read_bytes().strip()
        if args.restore:
            manifest = restore(args.archive, args.restore, key)
        else:
            _, manifest = validate_archive(Fernet(key).decrypt(args.archive.read_bytes()))
        print(f"Verified {len(manifest['files'])} files; commit {manifest['commit'][:8]}.")
        return
    config = json.loads(CONFIG.read_text(encoding='utf-8-sig'))
    folder = Path(config['directory']).resolve()
    if not folder.is_dir():
        raise ValueError('Create the protected backup folder first')
    lock = InstanceLock(folder / '.backup.lock')
    if not lock.acquire():
        return
    try:
        key = (args.recovery_key.read_bytes().strip() if args.recovery_key else load_key(folder))
        Fernet(key)  # Validate before any export or download.
        if args.export_recovery_key:
            with args.export_recovery_key.open('xb') as output:
                output.write(key + b'\n')
            print('Recovery key exported; keep it separate and private.')
            return
        archives = sorted(folder.glob('dj-*.fernet'), reverse=True)
        if args.verify or args.restore:
            archive = args.archive or archives[0]
            if args.restore:
                manifest = restore(archive, args.restore, key)
            else:
                _, manifest = validate_archive(Fernet(key).decrypt(archive.read_bytes()))
            print(f"Verified {len(manifest['files'])} files; commit {manifest['commit'][:8]}.")
            return
        if archives and not args.force and time.time() - archives[0].stat().st_mtime < 86400:
            return
        raw = fetch_snapshot(configuration())
        now = datetime.now(timezone.utc)
        name = 'dj-' + now.strftime('%Y%m%dT%H%M%S%fZ') + '.fernet'
        path = save_backup(folder, raw, key, name)
        write_json_atomic(STATUS, dict(last_success=now.isoformat(), archive=path.name,
                                      bytes=path.stat().st_size, status='ok'))
        print('Backup saved and verified: ' + path.name)
    finally:
        lock.release()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        try:
            previous = json.loads(STATUS.read_text()) if STATUS.exists() else {}
            previous.update(status='failed', error=type(error).__name__,
                            last_attempt=datetime.now(timezone.utc).isoformat())
            write_json_atomic(STATUS, previous)
        except Exception:
            pass
        print('Backup operation failed: ' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
