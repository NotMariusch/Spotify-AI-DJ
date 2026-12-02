"""Bounded confirmed DJ starts, not a claim that tracks were heard in full."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid
from json_store import write_json_atomic

PATH = Path(__file__).resolve().parents[1] / 'data' / 'listening_history.json'
LIMIT = 100


def read(path=None):
    try:
        data = json.loads(Path(path or PATH).read_text(encoding='utf-8'))
        if not isinstance(data, list):
            return []
        return [item for item in data[-LIMIT:] if isinstance(item, dict)
                and re.fullmatch(r'[a-zA-Z0-9]{22}', str(item.get('track_id', '')))
                and isinstance(item.get('id'), str)
                and all(isinstance(item.get(k), str) for k in ('artist', 'title', 'time'))]
    except (OSError, ValueError):
        return []


def record(track, artist, mode, path=None):
    uri = track.get('uri', '')
    if not re.fullmatch(r'spotify:track:[a-zA-Z0-9]{22}', uri):
        return
    target = Path(path or PATH)
    try:
        rows = read(target)
        rows.append(dict(id=uuid.uuid4().hex, track_id=uri.rsplit(':', 1)[1],
                         title=str(track.get('name', ''))[:512], artist=str(artist)[:512],
                         time=datetime.now(timezone.utc).isoformat(), mode=mode))
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(target, rows[-LIMIT:])
    except OSError:
        pass  # Failure to save history must not interrupt confirmed playback.


def find(entry_id):
    return next((row for row in read() if row['id'] == entry_id), None)
