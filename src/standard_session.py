"""Bounded Standard selection checkpoint; never restores playback ownership."""
from collections import Counter, deque
from datetime import datetime, timezone
import json
from pathlib import Path
from personal_director import MusicBlock
from json_store import write_json_atomic
import diagnostics

PATH = Path(__file__).resolve().parents[1] / 'data' / 'standard_session.json'
MAX_BYTES = 2 * 1024 * 1024


def pair(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(isinstance(s, str) for s in value):
        raise ValueError('Invalid identity')
    return tuple(value)


def block_data(block):
    if block is None:
        return None
    tracks = []
    for track in block.tracks[:200]:
        tracks.append({k: track[k] for k in ('id', 'uri', 'name', 'duration_ms', 'artists', 'album', 'external_ids') if k in track})
    return dict(block_id=block.block_id, kind=block.kind, title=block.title, intro=block.intro, direction=block.direction,
                tracks=tracks, played=block.played, heard=list(block.heard), grounded=block.grounded,
                discovery_attempted=block.discovery_attempted, planning_id=block.planning_id)


def restore_block(data):
    if data is None:
        return None
    if not isinstance(data, dict) or data.get('kind') not in ('favorites', 'recent', 'discovery', 'mix'):
        raise ValueError('Invalid block')
    if any(not isinstance(data.get(k), str) for k in ('title', 'intro', 'direction')):
        raise ValueError('Invalid text')
    if type(data.get('played')) is not int or not 0 <= data['played'] <= 4 or type(data.get('grounded')) is not bool:
        raise ValueError('Invalid block state')
    tracks = data['tracks']
    if not isinstance(tracks, list) or len(tracks) > 200:
        raise ValueError('Invalid tracks')
    for track in tracks:
        if (not isinstance(track, dict) or not isinstance(track.get('name'), str)
                or not isinstance(track.get('uri'), str) or not track['uri'].startswith('spotify:track:')
                or type(track.get('duration_ms')) is not int or track['duration_ms'] <= 0
                or not isinstance(track.get('album'), dict) or not isinstance(track['album'].get('uri'), str)
                or not isinstance(track.get('artists'), list) or not track['artists']
                or any(not isinstance(a, dict) or not isinstance(a.get('name'), str) for a in track['artists'])):
            raise ValueError('Invalid track')
    heard = set()
    if not isinstance(data['heard'], list) or len(data['heard']) > 16:
        raise ValueError('Invalid heard set')
    for kind, value in data['heard']:
        if kind == 'title':
            heard.add((kind, pair(value)))
        elif kind in ('isrc', 'uri') and isinstance(value, str):
            heard.add((kind, value))
        else:
            raise ValueError('Invalid recording')
    block = MusicBlock(data['kind'], data['title'], data['intro'], tracks,
                       data['played'], heard, data['grounded'], data['direction'])
    if isinstance(data.get('block_id'), str) and len(data['block_id']) == 32:
        block.block_id = data['block_id']
    if type(data.get('discovery_attempted', False)) is not bool:
        raise ValueError('Invalid discovery attempt')
    block.discovery_attempted = data.get('discovery_attempted', False)
    planning_id = data.get('planning_id')
    if planning_id is not None and (not isinstance(planning_id, str) or len(planning_id) != 32):
        raise ValueError('Invalid planning ID')
    block.planning_id = planning_id
    return block


class SessionStore:
    def __init__(self, path=PATH):
        self.path = Path(path)

    def save(self, director, pool):
        if director.active is None and not director.history:
            return False  # An idle startup/AI mode must not erase the Standard checkpoint.
        try:
            data = dict(version=1, saved_at=datetime.now(timezone.utc).isoformat(),
                        active=block_data(director.active), queued=block_data(director.queued),
                        history=list(director.history), recent=list(director.recent),
                        preferences=director.preferences, plays=[[list(k), v] for k, v in list(pool.plays.items())[-1000:]],
                        last_track=pool.last_track, last_artist=pool.last_artist,
                        recent_artists=list(pool.recent_artists))
            if len(json.dumps(data, indent=2).encode('utf-8')) > MAX_BYTES:
                raise ValueError('Checkpoint too large')
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.path, data)
            return True
        except (OSError, ValueError, TypeError):
            diagnostics.emit('session_save_failed')
            return False

    def restore(self, director, pool):
        try:
            if self.path.stat().st_size > MAX_BYTES:
                return False
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data['version'] != 1:
                return False
            active, queued = restore_block(data['active']), restore_block(data['queued'])
            history = data['history']
            if not isinstance(history, list) or len(history) > 4 or any(
                    not isinstance(h, dict) or h.get('kind') not in ('favorites', 'recent', 'discovery', 'mix')
                    or not isinstance(h.get('title'), str) or not isinstance(h.get('direction'), str)
                    or type(h.get('discovery_attempted', False)) is not bool for h in history):
                raise ValueError('Invalid block history')
            recent = [pair(v) for v in data['recent']]
            if len(recent) > 24:
                raise ValueError('Invalid recent history')
            preferences = data['preferences']
            if not isinstance(preferences, dict) or len(preferences) > 8 or any(
                    not isinstance(v, dict) or v.get('preference') not in ('more', 'less')
                    or any(not isinstance(v.get(k), str) for k in ('artist', 'title', 'direction'))
                    for v in preferences.values()):
                raise ValueError('Invalid feedback')
            plays = Counter()
            if len(data['plays']) > 1000:
                raise ValueError('Invalid play counts')
            for key, count in data['plays']:
                if type(count) is not int or count < 0:
                    raise ValueError('Invalid play count')
                plays[pair(key)] = count
            last_track = pair(data['last_track']) if data['last_track'] is not None else None
            last_artist = data['last_artist']
            recent_artists = data['recent_artists']
            if (last_artist is not None and not isinstance(last_artist, str)) or not isinstance(recent_artists, list) or len(recent_artists) > 12 or not all(isinstance(a, str) for a in recent_artists):
                raise ValueError('Invalid artist history')
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return False
        # Commit only a fully validated checkpoint; no jobs, devices, proposals or ownership.
        director.reset()
        director.active, director.queued = active, queued
        director.history = deque(history, maxlen=4)
        director.recent = deque(recent, maxlen=24)
        director.preferences = preferences
        pool.plays, pool.last_track, pool.last_artist = plays, last_track, last_artist
        pool.recent_artists = deque(recent_artists, maxlen=12)
        diagnostics.emit('session_restored', queued=queued is not None, recent_tracks=len(recent))
        return True
