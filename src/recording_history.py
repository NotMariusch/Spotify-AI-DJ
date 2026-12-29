"""Bounded confirmed DJ recording history shared by Standard and AI playback."""
from collections import deque
import json
from pathlib import Path
from music_request import artist_key, song_key, recording_isrc
from json_store import write_json_atomic
import diagnostics

LIMIT = 1000
MAX_BYTES = 2 * 1024 * 1024


def identity(track):
    return artist_key((track.get('artists') or [{}])[0].get('name', '')), song_key(track.get('name', ''))


def recording_keys(track):
    pair = identity(track)
    keys = {('title', pair)} if all(pair) and all(len(s) <= 512 for s in pair) else set()
    uri = track.get('uri')
    if isinstance(uri, str) and len(uri) <= 128 and uri.startswith('spotify:track:'):
        keys.add(('uri', uri))
    if recording_isrc(track):
        keys.add(('isrc', recording_isrc(track)))
    return keys


class RecordingHistory:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else None
        self.entries = deque(maxlen=LIMIT)
        self.known, self.recent, self.last, self.labels = set(), set(), set(), {}

    def rebuild(self):
        self.known, self.recent, self.last, self.labels = set(), set(), set(), {}
        parents = {}
        def root(key):
            parents.setdefault(key, key)
            while parents[key] != key:
                parents[key] = parents[parents[key]]
                key = parents[key]
            return key
        for entry in self.entries:
            first = next(iter(entry['keys']))
            for key in entry['keys']:
                parents[root(key)] = root(first)
        groups = {}
        for key in parents:
            groups.setdefault(root(key), set()).add(key)
        def aliases(keys):
            return set().union(*(groups[root(key)] for key in keys))
        for i, entry in enumerate(self.entries):
            self.known.update(entry['keys'])
            if i >= len(self.entries) - 24:
                self.recent.update(aliases(entry['keys']))
            for artist, title in entry['labels']:
                self.labels.pop((artist_key(artist), song_key(title)), None)
                self.labels[artist_key(artist), song_key(title)] = dict(artist=artist, title=title)
                while len(self.labels) > LIMIT:
                    del self.labels[next(iter(self.labels))]
        if self.entries:
            self.last = aliases(self.entries[-1]['keys'])

    def record(self, selected, actual=None, *, save=True, refresh=True):
        tracks = [selected, actual or selected]
        keys, labels = set(), []
        for track in tracks:
            keys.update(recording_keys(track))
            if all(identity(track)):
                label = ((track.get('artists') or [{}])[0]['name'][:120], track['name'][:200])
                if label not in labels:
                    labels.append(label)
        if not keys:
            return
        self.entries.append(dict(keys=keys, labels=labels))
        if refresh:
            self.rebuild()
        if save and self.path is not None:
            try:
                data = self.data()
                pruned = False
                while len(json.dumps(data, indent=2).encode('utf-8')) > MAX_BYTES and len(self.entries) > 1:
                    self.entries.popleft()
                    data = self.data()
                    pruned = True
                if pruned:
                    self.rebuild()
                self.path.parent.mkdir(parents=True, exist_ok=True)
                write_json_atomic(self.path, data)
            except OSError:
                diagnostics.emit('recording_history_save_failed')

    def data(self):
        return dict(version=1, entries=[dict(keys=list(e['keys']), labels=e['labels']) for e in self.entries])

    @classmethod
    def load(cls, path, directory=None):
        history = cls(path)
        if history.path.exists():
            try:
                if history.path.stat().st_size > MAX_BYTES:
                    raise ValueError('History too large')
                data = json.loads(history.path.read_text(encoding='utf-8'))
                if data['version'] != 1 or not isinstance(data['entries'], list) or len(data['entries']) > LIMIT:
                    raise ValueError('Invalid history')
                for entry in data['entries']:
                    if not isinstance(entry['keys'], list) or not 1 <= len(entry['keys']) <= 6:
                        raise ValueError('Invalid recording keys')
                    keys = set()
                    for kind, value in entry['keys']:
                        if kind == 'title' and isinstance(value, list) and len(value) == 2 and all(isinstance(s, str) and len(s) <= 512 for s in value):
                            keys.add((kind, tuple(value)))
                        elif kind in ('uri', 'isrc') and isinstance(value, str) and len(value) <= 128:
                            keys.add((kind, value))
                        else:
                            raise ValueError('Invalid recording key')
                    labels = entry['labels']
                    if not isinstance(labels, list) or len(labels) > 2 or any(
                            not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(s, str) and len(s) <= 200 for s in pair) for pair in labels):
                        raise ValueError('Invalid labels')
                    history.entries.append(dict(keys=keys, labels=labels))
                history.rebuild()
                return history
            except (OSError, ValueError, TypeError, KeyError):
                # Preserve the damaged file for inspection; do not overwrite it.
                diagnostics.emit('recording_history_load_failed')
                history = cls()
        if directory is not None:
            history.seed_events(Path(directory))
        return history

    def seed_events(self, directory):
        """One-time migration from our bounded metadata logs, never Spotify calls."""
        candidates = {}
        for suffix in ('.5', '.4', '.3', '.2', '.1', ''):
            path = directory / ('dj_events.jsonl' + suffix)
            try:
                if path.stat().st_size > MAX_BYTES + 65536:
                    continue
                for line in path.read_text(encoding='utf-8').splitlines():
                    try:
                        event = json.loads(line)
                        if event.get('event') == 'block_prepared':
                            for item in event.get('candidates', [])[:6]:
                                candidates[item['uri']] = item
                            while len(candidates) > 256:
                                del candidates[next(iter(candidates))]
                        if event.get('event') != 'song_started':
                            continue
                        artist, title, uri = (event.get(k) for k in ('artist', 'title', 'uri'))
                        if not all(isinstance(v, str) and 0 < len(v) <= 512 for v in (artist, title, uri)):
                            continue
                        actual = dict(name=title, artists=[dict(name=artist)], uri=uri)
                        requested = event.get('requested_uri') or uri
                        candidate = candidates.get(requested, {})
                        selected = dict(name=candidate.get('title', title), uri=requested,
                                        artists=[dict(name=candidate.get('artist', artist))])
                        self.record(selected, actual, save=False, refresh=False)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue
            except OSError:
                continue
        self.rebuild()
        diagnostics.emit('recording_history_migrated', entries=len(self.entries))
