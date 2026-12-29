"""Read-only snapshot streamed over SSH; never prints credential contents as logs."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile

DATA_FILES = ('ai_balance.json', 'ai_costs.json', 'banned_artists.json',
              'banned_tracks.json', 'discovered_artists.json', 'dj_memory.json',
              'recent_tracks.json', 'track_cache.json', 'mix_settings.json', 'listening_history.json', 'standard_session.json', 'recording_history.json')
MAX_BYTES = 256 * 1024 * 1024


def snapshot(root, service=Path('/etc/systemd/system/spotify-dj.service')):
    sources = {'.env': root / '.env', '.cache-dj': root / '.cache-dj'}
    sources.update({f'data/{name}': root / 'data' / name for name in DATA_FILES})
    sources['config/spotify-dj.service'] = service
    for attempt in range(3):
        contents = {}
        for name, path in sources.items():
            if not path.exists():
                if name in ('.env', '.cache-dj', 'config/spotify-dj.service'):
                    raise ValueError('Required backup file missing')
                continue
            if path.is_symlink() or path.stat().st_size > MAX_BYTES:
                raise ValueError('Invalid snapshot source')
            contents[name] = path.read_bytes()
        if sum(map(len, contents.values())) > MAX_BYTES:
            raise ValueError('Snapshot too large')
        if all((path.exists() and path.read_bytes() == contents[name]) if name in contents
               else not path.exists() for name, path in sources.items()):
            break
        time.sleep(.2)
    else:
        raise RuntimeError('Files changed during snapshot; retry later')
    for name, value in contents.items():
        if name.endswith('.json') or name == '.cache-dj':
            json.loads(value)
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    manifest = dict(version=1, commit=commit,
                    files={name: hashlib.sha256(value).hexdigest() for name, value in contents.items()})
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, value in contents.items():
            archive.writestr(name, value)
        archive.writestr('manifest.json', json.dumps(manifest))
    return output.getvalue()


if __name__ == '__main__':
    try:
        sys.stdout.buffer.write(snapshot(Path.home() / 'Spotify-AI-DJ'))
    except Exception as error:
        print('Snapshot failed: ' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
