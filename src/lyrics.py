"""Read-only LRCLIB lookup with bounded, shared caching. No Spotify/API secrets."""
from collections import OrderedDict
import json
import math
import re
import threading
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MAX_BYTES = 256 * 1024
MAX_LINES = 1000
USER_AGENT = 'Spotify-AI-DJ/1.0 (https://github.com/NotMariusch/Spotify-AI-DJ)'


def parse_lrc(text, duration_ms):
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        return []
    offset = re.search(r'^\[offset:([+-]?\d{1,7})\]\s*$', text, re.M | re.I)
    offset = int(offset[1]) if offset else 0
    timestamps = re.compile(r'\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]')
    lines = {}
    for row in text.splitlines():
        tags = list(timestamps.finditer(row))
        if not tags or tags[0].start() != 0:
            continue
        content = row[tags[-1].end():].strip()[:1000]
        for tag in tags:
            at = int(tag[1]) * 60000 + int(tag[2]) * 1000 + int((tag[3] or '').ljust(3, '0') or 0) - offset
            if at > duration_ms + 2000:
                continue
            at = max(0, at)
            values = lines.setdefault(at, [])
            if content and content not in values:
                values.append(content)
            if len(lines) > MAX_LINES:
                return []
    result = [dict(time_ms=at, text='\n'.join(values)) for at, values in sorted(lines.items())]
    return result if sum(len(line['text']) for line in result) <= 64 * 1024 else []


def text_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold()) if c.isalnum())


class LyricsService:
    def __init__(self):
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.gate = threading.Lock()
        self.cooldown = 0

    def get(self, track):
        fields = ('uri', 'track_name', 'artist_name', 'album_name', 'duration_ms')
        key = tuple(track.get(k) for k in fields)
        if (not all(isinstance(track.get(k), str) and 0 < len(track[k]) <= 512
                    for k in ('uri', 'track_name', 'artist_name'))
                or not isinstance(track.get('album_name'), str)
                or len(track['album_name']) > 512
                or type(track.get('duration_ms')) not in (int, float)
                or not math.isfinite(track['duration_ms'])
                or not 1000 <= track['duration_ms'] <= 3600000):
            return dict(status='unavailable', lines=[])
        now = time.monotonic()
        with self.lock:
            cached = self.cache.get(key)
            if cached and cached[0] > now:
                self.cache.move_to_end(key)
                return cached[1]
            if now < self.cooldown:
                return dict(status='error', lines=[], retry_after=math.ceil(self.cooldown - now))
        if not self.gate.acquire(blocking=False):
            return dict(status='loading', lines=[], retry_after=2)
        try:
            # Recheck after acquiring the single-flight gate.
            with self.lock:
                cached = self.cache.get(key)
                if cached and cached[0] > time.monotonic():
                    return cached[1]
            result = self._fetch(track)
            ttl = 21600 if result['status'] in ('synced', 'instrumental', 'unsynced') else 1800
            if result['status'] == 'error':
                ttl = result.get('retry_after', 60)
            with self.lock:
                self.cooldown = time.monotonic() + (ttl if result['status'] == 'error' else .5)
                self.cache[key] = (time.monotonic() + ttl, result)
                self.cache.move_to_end(key)
                while len(self.cache) > 128:
                    self.cache.popitem(last=False)
            return result
        finally:
            self.gate.release()

    def _fetch(self, track):
        params = dict(track_name=track['track_name'], artist_name=track['artist_name'],
                      album_name=track['album_name'], duration=track['duration_ms'] / 1000)
        request = Request('https://lrclib.net/api/get?' + urlencode(params),
                          headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        try:
            with urlopen(request, timeout=8) as response:
                payload = response.read(MAX_BYTES + 1)
            if len(payload) > MAX_BYTES:
                raise ValueError('Response too large')
            data = json.loads(payload)
            if (not isinstance(data, dict)
                    or not isinstance(data.get('duration'), (float, int))
                    or not math.isfinite(data['duration'])
                    or abs(data['duration'] * 1000 - track['duration_ms']) > 2000
                    or any(not isinstance(data.get(remote), str)
                           or text_key(data[remote]) != text_key(track[local])
                           for remote, local in [('trackName', 'track_name'), ('artistName', 'artist_name')])):
                return dict(status='not_found', lines=[])
            if data.get('instrumental') is True:
                return dict(status='instrumental', lines=[])
            lines = parse_lrc(data.get('syncedLyrics'), track['duration_ms'])
            if any(line['text'] for line in lines):
                return dict(status='synced', lines=lines)
            return dict(status='unsynced' if data.get('plainLyrics') else 'not_found', lines=[])
        except HTTPError as error:
            try:
                if error.code == 404:
                    return dict(status='not_found', lines=[])
                retry = error.headers.get('Retry-After', '60') if error.headers else '60'
                return dict(status='error', lines=[], retry_after=max(60, min(300, int(retry))) if retry.isdigit() else 60)
            finally:
                error.close()
        except (OSError, ValueError, TypeError):
            return dict(status='error', lines=[], retry_after=60)
