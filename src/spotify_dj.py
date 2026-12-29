import os
import sys
import time
import json
import random
import re
import math
import copy
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from dotenv import load_dotenv
from collections import deque
from dataclasses import replace
from playback_state import PlaybackTracker
from recording_match import compatible as compatible_recording, match_reason, isrc as confirmed_isrc
from instance_lock import InstanceLock
import diagnostics
import listening_history
from standard_session import SessionStore
from json_store import write_json_atomic
from ai_request import ask_claude, resolve_artists_to_ids, ModelRateLimitError, ModelTimeoutError
from ai_session import AISession, is_session_reset
from music_request import RequestValidationError, SongWish, ReferenceSong, constrain_tracks, resolve_song_wishes, resolve_reference_contexts, release_year, artist_key, song_key
from similarity_selection import select_similar_songs
from ai_request import _repeat_rule_only
from background_pool import BackgroundPool, CancellableSpotify, Cancelled
from personal_mix import PersonalMix, HistoryPermissionRequired, require_history_permissions, identity as personal_identity
from personal_director import PersonalDirector, plan_personal_block

# =====================
# SPOTIFY CONFIG
# =====================

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, ".env"))

CLIENT_ID     = os.getenv("SPOTIFY_CLIENT_ID")
CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")
REDIRECT_URI  = os.getenv("SPOTIFY_REDIRECT_URI")

SCOPE = "user-modify-playback-state user-read-playback-state"

# =====================
# SETTINGS
# =====================

# AUTO_INTERVAL and SMOOTH_THRESHOLD removed -- smooth transition replaced
# by track_finished() which resumes immediately when a track ends naturally.

INPUT_FILE         = os.path.join(BASE_DIR, "data", "dj_input.txt")
CACHE_FILE         = os.path.join(BASE_DIR, "data", "track_cache.json")
DISCOVERED_FILE    = os.path.join(BASE_DIR, "data", "discovered_artists.json")
LOCK_FILE          = os.path.join(BASE_DIR, "data", "dj.lock")
BANNED_FILE        = os.path.join(BASE_DIR, "data", "banned_tracks.json")
BANNED_ARTISTS_FILE = os.path.join(BASE_DIR, "data", "banned_artists.json")
CACHE_TTL_DAYS     = 7


current_pool = None
auto_mode    = None
ai_pool      = []  # list of (name, artist_id) tuples — set by AI requests
ai_artists   = {}  # temporary artist ID lookup for AI-only artists — never added to permanent pools
ai_session_catalogs = {}  # Request-local catalog readiness; not taste preferences.
ai_artist_plays = {}  # Session rotation counters, never saved or learned from.
ai_last_artist = None
ai_request_plan = None
ai_request_tracks_ready = False
ai_refill = BackgroundPool()
ai_refill_seen = set()
personal_mix = PersonalMix()
personal_director = PersonalDirector()
_standard_store = None
ai_history_exclusions = set()
ai_song_queue = []  # Explicit wishes only; consume after confirmed playback.
ai_song_cycle = ()  # Validated ordered requests; repeats never add other songs.
ai_album_tracks = []  # Request-local, Spotify-resolved ordered album tracks.
ai_song_resolutions = {}  # Resume bounded lookups after a cooldown; request-local only.
ai_session = AISession()  # Conversation, exclusions and listening history; never saved.

tracker = PlaybackTracker()
now_playing = tracker.track
_pending_selection = None
_prepared_next = None
TRANSITION_LEAD_MS = 1500
PREPARE_LEAD_MS = 20000
_next_device_check = 0.0
_next_external_poll = 0.0
_last_status = None


def status(value):
    global _last_status
    if value != _last_status:
        print(f"DJ_STATUS:{value}")
        _last_status = value


def log_section(title):
    print(f"\n--- {title} ---")


track_disk_cache = {}

# Raised by fetch_artist_tracks_by_id when Spotify returns 429, so callers
# can react immediately instead of sleeping the full Retry-After inline.
class RateLimitError(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after

# Tracks when a rate limit ban expires so track_finished() can skip
# API calls while banned rather than hammering the endpoint.
_rate_limit_until = 0.0

# =====================
# DISK CACHE
# =====================

def load_track_cache():
    global track_disk_cache
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                track_disk_cache = json.load(f)
        except Exception:
            track_disk_cache = {}

def save_track_cache():
    write_json_atomic(CACHE_FILE, track_disk_cache)

# Startup loading is performed in main(), never on import.

# =====================
# FILTER SETTINGS
# =====================

TRACK_KEYWORDS_WORD = [
    "remix", "live", "edit", "clean", "demo", "acoustic",
    "instrumental", "karaoke", "nightcore", "extended",
    "censored", "remaster", "remastered", "reverb",
    "interlude", "skit", "intro", "outro",
]

TRACK_KEYWORDS_SUBSTR = [
    "sped up", "sped-up", "speed up", "spedup",
    "slowed reverb", "slowed",
    "radio edit",
]

ALBUM_KEYWORDS_WORD = [
    "live", "tour", "concert", "arena", "stadium", "festival", "anniversary", "soundtrack", "vocaloid",
]

LANGUAGE_VERSION_PATTERN = re.compile(
    r"(japanese|english|chinese|mandarin|spanish|french|german|thai|vietnamese)"
    r"\s*(ver\.?|version|edit)",
    re.IGNORECASE
)

ALBUM_KEYWORDS_SUBSTR = [
    "tokyo dome",
    "world tour",
    "original soundtrack",
    "サウンドトラック",
    "sound track",
]

BLOCKED_ARTIST_IDS = {
    "6pNgnvzBa6Bthsv8SrZJYl",  # Hatsune Miku (main)
    "3hZDdhpZycP7DbqHV58RD6",  # Hatsune Miku (alternate profile)
    "2XEx6N3gknSmtshM0PVuxu",  # GUMI
    "7wZ6E8iVwjGYRGwSfkIAjP",  # Kagamine Rin
    "2GXfF7OsKmE87OBfZ69cFY",  # Kagamine Len
    "2rh169c2dYzbplqrEwDqsk",  # Kagamine Rin & Kagamine Len (combined profile)
    "7CWdEBRTF2C44GfX1GmSc2",  # KAITO
    "2IkmuwBBKvBWsJjzyUsvhp",  # MEIKO
    "1oz1HYOyJhjshPi5Nvs3MX",  # IA
    "7HwMt9qpoww4yfE3D8886I",  # Megurine Luka
    "4JX0GdKx8EduY2Ck7qac4H",  # Kasane Teto
    "7Al85ZdCo2ZoQiBghDSj7o",  # 重音テト (Kasane Teto Japanese profile)
}

recent_titles  = deque(maxlen=30)
recent_artists = deque(maxlen=10)
# Spontaneous AI listening stays in process-local session history.
ai_recent_titles = deque(maxlen=30)

# =====================
# BAN SYSTEM
# =====================

banned_track_ids = set()

def load_banned():
    """Load banned track IDs from disk into the in-memory set."""
    global banned_track_ids
    if os.path.exists(BANNED_FILE):
        try:
            with open(BANNED_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            banned_track_ids = set(data.get("track_ids", []))
            print(f"  Loaded {len(banned_track_ids)} banned track(s).")
        except Exception:
            banned_track_ids = set()

def save_banned():
    write_json_atomic(BANNED_FILE, {"track_ids": list(banned_track_ids)})

def ban_current_track():
    """
    Ban whatever is currently playing:
    1. Look up the current track via Spotify API
    2. Add its ID to banned_track_ids and save
    3. Skip to the next track immediately
    """
    try:
        pb = sp.current_playback()
        if not pb or not pb.get("item"):
            print("  Ban: nothing is currently playing.")
            return

        track    = pb["item"]
        track_id = track["id"]
        name     = track["name"]

        if track_id in banned_track_ids:
            print(f"  Ban: '{name}' is already banned.")
        else:
            banned_track_ids.add(track_id)
            save_banned()
            print(f"  Banned: '{name}' (ID: {track_id})")

        # Skip immediately — play next track in current mode.
        if ai_pool:
            play_artist(random.choice(ai_pool)[0], "ai", no_judge=True, interrupted=False, banned=True)
        elif auto_mode == "global":
            play_global_mix(interrupted=False, banned=True)
        elif current_pool:
            play_from_pool(current_pool, auto_mode, interrupted=False, banned=True)

    except Exception as e:
        print(f"  Ban failed: {e}")


# =====================
# BAN ARTIST SYSTEM
# =====================

banned_artist_names = set()

def load_banned_artists():
    """Load banned artist names from disk."""
    global banned_artist_names
    if os.path.exists(BANNED_ARTISTS_FILE):
        try:
            with open(BANNED_ARTISTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            banned_artist_names = set(data.get("artist_names", []))
            if banned_artist_names:
                print(f"  Loaded {len(banned_artist_names)} banned artist(s).")
        except Exception:
            banned_artist_names = set()

def save_banned_artists():
    write_json_atomic(BANNED_ARTISTS_FILE, {"artist_names": list(banned_artist_names)})

def ban_current_artist():
    """Persist only the explicit ban; retain all catalog and legacy data."""
    artist = now_playing.get("artist")
    if not artist:
        print("  Künstler sperren: kein aktueller DJ-Künstler.")
        return
    banned_artist_names.add(artist)
    save_banned_artists()
    print(f"  Künstler dauerhaft gesperrt: {artist}")
    if ai_pool:
        play_artist(random.choice(ai_pool)[0], "ai", no_judge=True, interrupted=False, banned=True)
    elif auto_mode == "global":
        play_global_mix(interrupted=False, banned=True)


# =====================
# INSTANCE LOCK
# =====================

_instance_lock = InstanceLock(LOCK_FILE)


def acquire_lock():
    if not _instance_lock.acquire():
        print("DJ is already running. Exiting.")
        sys.exit(0)


def release_lock():
    _instance_lock.release()


# =====================
# ARTISTS
# =====================

ARTISTS = {
    "Juice WRLD":    "4MCBfE4596Uoi2O4DtmEMz",
    "XXXTENTACION":  "15UsOTVnJzReFVN1VCnxy4",
    "Ski Mask":      "2rhFzFmezpnW82MNqEKVry",
    "A Boogie":      "31W5EY0aAly4Qieq6OFu6I",
    "tj_beastboy":   "7l8dcABCTyZKrkskt53Z2u",
    "Sierra Kidd":   "0U7ti3mwGrBNlKNE4YlbfT",
    "LE SSERAFIM":   "4SpbR6yFEvexJuaBpgAU5p",
    "BLACKPINK":     "41MozSoPIsD1dJM0CLPjZF",
    "NewJeans":      "6HvZYsbFfjnjFrWF950C9d",
    "K/DA":          "4gOc8TsQed9eqnqJct2c5v",
    "aespa":         "6YVMFz59CuY7ngCxTxjpxE",
    "Ado":           "6mEQK9m2krja6X1cfsAjfl",
    "YOASOBI":       "64tJ2EAv1R6UaZqc4iOCyj",
    "Eve":           "58oPVy7oihAEXE0Ott6JOf",
    "BABYMETAL":     "630wzNP2OL7fl4Xl0GnMWq",
    "Aimer":         "0bAsR2unSRpn6BQPEnNlZm",
    "Joji":          "3MZsBdqDrRTJihTHQrO6Dq",
}

def judge_last_track(interrupted=False, mode_switch=False, banned=False):
    """Close playback bookkeeping without inferring permanent preferences."""
    tracker.verdict(interrupted=interrupted, neutral=True)


def load_discovered():
    """
    Load discovered_artists.json.
    Structure:
    {
      "artist_name": {
        "id":          "spotify_artist_id",
        "mode":        "kpop",
        "trial_plays": 3,
        "graduated":   false
      },
      ...
    }
    """
    if not os.path.exists(DISCOVERED_FILE):
        return {}
    try:
        with open(DISCOVERED_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

discovered_artists = {}  # Read-only legacy artist identities, never learning input.

# =====================
# SPOTIFY CONNECT
# =====================

def retry_seconds(error):
    headers = getattr(error, "headers", None) or {}
    try:
        value = float(headers.get("Retry-After", 30))
        return max(1, value) if math.isfinite(value) and value > 0 else 30
    except (ValueError, TypeError):
        return 30


def refresh_rate_limit_status():
    """One expiry notice, without making a request or restarting playback."""
    global _rate_limit_until
    if _rate_limit_until > 0 and time.time() >= _rate_limit_until:
        _rate_limit_until = 0
        status("Spotify Rate-Limit: lokale Wartezeit abgelaufen; ob Spotify wieder freigibt, zeigt erst die nächste Anfrage")


class SpotifyGateway:
    """Share one cooldown across all Spotify endpoints; no SDK retry sleeps."""
    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        method = getattr(self.client, name)
        def call(*args, **kwargs):
            global _rate_limit_until
            refresh_rate_limit_status()
            if time.time() < _rate_limit_until:
                raise RateLimitError(_rate_limit_until - time.time())
            try:
                return method(*args, **kwargs)
            except spotipy.exceptions.SpotifyException as error:
                if error.http_status == 429:
                    wait = retry_seconds(error)
                    _rate_limit_until = time.time() + wait
                    deadline = time.strftime('%H:%M:%S', time.localtime(_rate_limit_until))
                    status(f"Spotify Rate-Limit (HTTP 429): {math.ceil(wait)}s warten, bis {deadline}; Spotify-Anfragen ausgesetzt")
                    raise RateLimitError(wait) from None
                raise
        return call


def connect():
    from spotipy.cache_handler import CacheFileHandler
    cache = CacheFileHandler(cache_path=os.path.join(BASE_DIR, '.cache-dj'))
    saved = cache.get_cached_token() or {}
    # Spotipy stamps its configured scopes onto refreshed tokens. Retain
    # already granted scopes so a normal playback refresh cannot erase history access.
    scopes = ' '.join(sorted(set(SCOPE.split()) | set((saved.get('scope') or '').split())))
    auth_manager = SpotifyOAuth(
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT_URI, scope=scopes, open_browser=False,
        cache_handler=cache,
    )
    return SpotifyGateway(spotipy.Spotify(
        auth_manager=auth_manager, retries=0, status_retries=0,
        backoff_factor=0, requests_timeout=8,
    ))


class DeviceUnavailable(Exception):
    pass


def get_active_device_id():
    devices = sp.devices().get("devices", [])
    preferred = os.getenv("SPOTIFY_DEVICE_NAME", "").strip()
    active = [d for d in devices if d.get('is_active')]
    if active:
        chosen = next((d for d in active if d.get('id') and not d.get('is_restricted')), None)
    elif preferred and not now_playing.get('device_id'):
        chosen = next((d for d in devices if d.get("name", "").casefold() == preferred.casefold()
                       and not d.get("is_restricted")), None)
    else:
        chosen = next((d for d in devices if d.get("is_active") and not d.get("is_restricted")), None)
    if not chosen or not chosen.get("id"):
        raise DeviceUnavailable("Spotify-Gerät nicht bereit; Spotify öffnen oder Gerät aktivieren.")
    return chosen["id"]


sp = None
DEBUG_MODE = os.getenv("DJ_DEBUG", "0") == "1"


def safe_play(_device_id=None, _expected_title=None, _expected_track=None, **kwargs):
    """Request once, confirm URI or proven recording substitution in four polls."""
    if DEBUG_MODE:
        status("Debug: kein Playback angefordert")
        return None
    # Automatic transitions already have a just-confirmed owned device.
    device_id = _device_id if _device_id is not None else get_active_device_id()
    expected_uri = kwargs["offset"]["uri"]
    requested_position = kwargs.get('position_ms', 0)
    status("Start angefordert; warte auf Spotify-Bestätigung")
    print("IS_PLAYING:false")
    publish_progress(None)
    sp.start_playback(device_id=device_id, **kwargs)
    confirmation_problem = 'keine Playback-Daten'
    last_pb = None
    evidence = copy.deepcopy(_expected_track or {'uri': expected_uri})
    metadata = {}  # At most two extra reads per start, only for plausible substitutions.
    for delay in (1, 2, 2, 3):
        time.sleep(delay)
        try:
            pb = sp.current_playback()
            last_pb = pb
        except RateLimitError:
            raise
        except Exception as error:
            confirmation_problem = f'Playback-Abfrage fehlgeschlagen ({type(error).__name__})'
            continue
        position = (pb or {}).get('progress_ms')
        actual = (pb or {}).get('item') or {}
        ready = (pb and pb.get("is_playing")
                and (pb.get("device") or {}).get("id") == device_id
                and (pb.get("context") or {}).get("uri") == kwargs["context_uri"]
                and isinstance(position, (int, float)) and math.isfinite(position)
                and requested_position <= position <= requested_position + 10000)
        if ready and actual.get('uri') == expected_uri:
            return pb
        if ready and compatible_recording(evidence, actual) and actual.get('id') not in banned_track_ids:
            verified = dict(actual)
            reason = match_reason(evidence, verified)
            if not reason:
                for candidate in (evidence, verified):
                    uri = candidate.get('uri')
                    if confirmed_isrc(candidate) or not uri or uri in metadata or len(metadata) >= 2:
                        continue
                    metadata[uri] = None
                    try:
                        detail = sp.track(uri)
                        if isinstance(detail, dict) and detail.get('uri') == uri and compatible_recording(candidate, detail):
                            metadata[uri] = detail.get('external_ids')
                    except RateLimitError:
                        raise
                    except Exception:
                        pass  # Missing evidence never authorizes a substitution.
                for candidate in (evidence, verified):
                    if not confirmed_isrc(candidate) and metadata.get(candidate.get('uri')):
                        candidate['external_ids'] = metadata[candidate['uri']]
                reason = match_reason(evidence, verified)
            if reason:
                print(f'  Spotify-Katalogfassung bestätigt ({reason}); tatsächliche Track-URI wird verfolgt.')
                return pb
        if not pb or not pb.get('item'):
            confirmation_problem = 'Spotify meldet keinen Track'
        elif (pb.get('device') or {}).get('id') != device_id:
            confirmation_problem = 'Spotify meldet ein anderes Gerät'
        elif (pb.get('item') or {}).get('uri') != expected_uri:
            confirmation_problem = 'Spotify meldet einen anderen Track'
        elif not pb.get('is_playing'):
            confirmation_problem = 'gewünschter Track wird nicht abgespielt'
        elif (pb.get('context') or {}).get('uri') != kwargs['context_uri']:
            confirmation_problem = 'Album-Kontext nicht bestätigt'
        else:
            confirmation_problem = 'Startposition nicht bestätigt'
    def readable(value):
        return ' '.join(str(value or '—').split())[:240]
    item = (last_pb or {}).get('item') or {}
    actual = ', '.join(a.get('name', '') for a in item.get('artists', []))
    print('  Startdiagnose: angefordert=' + readable(_expected_title or expected_uri)
          + ' [' + readable(expected_uri) + ']; Spotify=' + readable(actual + ' — ' + item.get('name', 'kein Titel'))
          + ' [' + readable(item.get('uri')) + ']; linked_from=' + readable((item.get('linked_from') or {}).get('uri'))
          + '; Album Soll/Ist=' + readable(kwargs['context_uri']) + ' / ' + readable(((last_pb or {}).get('context') or {}).get('uri'))
          + '; Gerät Soll/Ist=' + readable(device_id) + ' / ' + readable(((last_pb or {}).get('device') or {}).get('id')))
    status(f"Start nicht bestätigt nach 4 Prüfungen: {confirmation_problem}; neuer DJ-Befehl erforderlich")
    return None


# =====================
# FILTER FUNCTIONS
# =====================

def is_alternate_version(track):
    track_text = track["name"].lower()
    track_text = track_text.replace("–", "-").replace("_", " ").replace(".", " ")
    track_text = " ".join(track_text.split())
    # Spoken commentary is not a music version. Check the track, not an entire
    # mixed commentary edition which can also contain ordinary studio songs.
    if re.search(r'\bcommentary\b', track_text):
        return True

    album_text = (track.get("album") or {}).get("name", "").lower()
    album_text = album_text.replace("–", "-").replace("_", " ").replace(".", " ")
    album_text = " ".join(album_text.split())

    if LANGUAGE_VERSION_PATTERN.search(track["name"]):
        return True
    for kw in TRACK_KEYWORDS_WORD:
        if re.search(rf"\b{re.escape(kw)}\b", track_text):
            return True
    for kw in TRACK_KEYWORDS_SUBSTR:
        if kw in track_text:
            return True
    for kw in ALBUM_KEYWORDS_WORD:
        if re.search(rf"\b{re.escape(kw)}\b", album_text):
            return True
    for kw in ALBUM_KEYWORDS_SUBSTR:
        if kw in album_text:
            return True
    for kw in ALBUM_KEYWORDS_WORD:
        if re.search(rf"\b{re.escape(kw)}\b", track_text):
            return True
    return False

def normalize_title(title):
    title = title.lower()
    title = re.sub(r"\(.*?\)", "", title)
    title = re.sub(r"\[.*?\]", "", title)
    title = title.split("-")[0]
    return title.strip()

# =====================
# SELECTION LOGIC
# =====================

artist_cache = {}


def fetch_artist_tracks_by_id(artist_name, artist_id):
    entry = track_disk_cache.get(artist_name)
    if entry and (time.time() - entry.get("fetched_at", 0)) / 86400 < CACHE_TTL_DAYS:
        if entry.get("catalog_version") == 2 or select_best_tracks(entry.get("tracks", [])):
            return entry["tracks"]
        print(f"  {artist_name}: legacy cache has no eligible tracks; refreshing catalog.")
    if artist_name in artist_cache:
        return artist_cache[artist_name]

    tracks, seen = [], set()
    # Installed Spotipy's public method still sends 'country' and defaults to
    # 20. Spotify now documents 'market' and a maximum of 10 albums per page.
    # Pass flat kwargs: _get(params={...}) sends the wrong nested query key.
    response = sp._get(f"artists/{artist_id}/albums",
                       include_groups="album,single", market="DE", limit=10)
    for page in range(20):
        for album in response.get("items", []):
            if album.get("id") in seen:
                continue
            seen.add(album.get("id"))
            # Avoid spending one request per live album when none of its tracks
            # can pass our existing album filters.
            if is_alternate_version({"name": "", "album": album}):
                continue
            track_page = sp.album_tracks(album["id"], limit=50, market="DE")
            for track_page_number in range(20):
                for item in track_page.get("items", []):
                    if artist_id not in {a.get("id") for a in item.get("artists", [])}:
                        continue
                    t = dict(item, album=album)
                    t.setdefault("popularity", 0)
                    tracks.append(t)
                if not track_page.get("next"):
                    break
                if track_page_number == 19:
                    raise ValueError("Track pagination limit reached; cache preserved")
                track_page = sp.next(track_page)
        if not response.get("next"):
            break
        if page == 19:
            raise ValueError("Album pagination limit reached; cache preserved")
        response = sp.next(response)
    # Publish only a complete fetch. Failures leave the old cache intact.
    artist_cache[artist_name] = tracks
    track_disk_cache[artist_name] = {
        "fetched_at": time.time(), "tracks": tracks, "catalog_version": 2,
    }
    save_track_cache()
    return tracks


def get_artist_tracks(artist_name):
    """Fetch tracks for a permanent artist (looks up ID from ARTISTS dict)."""
    artist_id = ARTISTS.get(artist_name) or ai_artists.get(artist_name)
    if not artist_id:
        # Artist is in a pool but not in ARTISTS — stale cache entry from a
        # discovery that was later removed. Skip it cleanly instead of crashing.
        print(f"  {artist_name} not found in ARTISTS dict, skipping.")
        return []
    return fetch_artist_tracks_by_id(artist_name, artist_id)

# =====================
# TRACK SELECTION
# =====================

def select_best_tracks(tracks, min_duration_ms=90000, allow_compilations=False):
    grouped = {}
    for t in tracks:
        if not isinstance(t, dict):
            continue
        album = t.get("album") or {}
        if not isinstance(album, dict):
            continue
        album_uri, track_uri = album.get("uri"), t.get("uri")
        if not (isinstance(album_uri, str) and isinstance(track_uri, str)
                and re.fullmatch(r"spotify:album:[A-Za-z0-9]+", album_uri)
                and re.fullmatch(r"spotify:track:[A-Za-z0-9]+", track_uri)
                and isinstance(t.get("name"), str) and isinstance(album.get("name"), str)):
            continue
        if album.get("album_type") in ["compilation", "appears_on"] and not allow_compilations:
            continue
        # Word boundaries are handled by is_alternate_version. Substring
        # matching the word 'live' would also reject a studio album 'Believe'.
        if is_alternate_version(t):
            continue

        track_artist_ids = {a.get("id") for a in t.get("artists", [])}
        if track_artist_ids & BLOCKED_ARTIST_IDS:
            continue

        # Skip tracks shorter than 90 seconds (intros, skits, talking tracks)
        if (t.get("is_playable") is False or not isinstance(t.get("duration_ms"), (int, float))
                or t["duration_ms"] < min_duration_ms):
            continue

        title     = normalize_title(t["name"])
        score_new = (1 if t.get("explicit", False) else 0) * 3 \
                  + (1 if t["album"].get("album_type") == "single" else 0) * 2 \
                  + t.get("popularity", 0)

        if title not in grouped:
            grouped[title] = (t, score_new)
            continue

        _, score_old = grouped[title]
        if score_new > score_old:
            grouped[title] = (t, score_new)

    return [t for t, _ in grouped.values()]

# =====================
# PLAY FUNCTIONS
# =====================

def start_selected(name, mode, chosen, no_judge, device_id=None, replay=False):
    global _prepared_next, ai_last_artist
    _prepared_next = None
    pb = safe_play(
        _device_id=device_id,
        _expected_title=f"{name} — {chosen['name']}",
        _expected_track=chosen,
        context_uri=chosen["album"]["uri"],
        offset={"uri": chosen["uri"]}, position_ms=0,
    )
    if not pb:
        tracker.control = False
        return False
    ai_session.record_play(name, chosen, count_start=True)
    actual = pb.get('item') or {}
    tracked = dict(chosen)
    if actual.get('uri') and actual['uri'] != chosen['uri']:
        tracked.update(uri=actual['uri'], duration_ms=actual['duration_ms'], name=actual['name'])
        ai_session.record_play(name, actual)
    tracker.start(name, mode, tracked, pb, time.monotonic(), ai=no_judge,
                  trial=False)
    personal_mix.record_start(chosen, dict(chosen, **actual))
    if no_judge and not replay:
        if len(ai_history_exclusions) < 2000:
            ai_history_exclusions.add(personal_identity(chosen))
        ai_recent_titles.append(normalize_title(chosen["name"]))
        ai_artist_plays[name] = ai_artist_plays.get(name, 0) + 1
        ai_last_artist = name
        if not ai_song_queue and song_cycle_repeats() and ai_song_cycle[0][1]['uri'] == chosen['uri']:
            ai_song_queue.extend(ai_song_cycle)
        if ai_song_queue and ai_song_queue[0][1]["uri"] == chosen["uri"]:
            ai_song_queue.pop(0)
    elif mode == 'global':
        announcement = personal_director.confirm(chosen)
        if announcement:
            diagnostics.emit('block_started', kind=personal_director.active.kind,
                             block_id=personal_director.active.block_id,
                             planning_id=personal_director.active.planning_id,
                             discovery_attempted=personal_director.active.discovery_attempted,
                             title=announcement[0], direction=personal_director.active.direction)
            log_section('Standard: ' + announcement[0])
            print(announcement[1])
    diagnostics.emit('song_started', mode=mode, artist=name, title=tracked['name'],
                     block_id=personal_director.active.block_id if mode == 'global' and personal_director.active else None,
                     uri=tracked.get('uri'), requested_uri=chosen.get('uri'))
    listening_history.record(tracked, name, mode)
    if replay and mode == 'global':
        personal_director.current_track = tracked
        personal_director.recent.append(personal_identity(tracked))
    if mode == 'global':
        save_standard_session()
    log_section("Neuer Song")
    print(f"{'Standard DJ' if mode == 'global' else 'DJ'} -> {name}")
    print(f"  {name} — {tracked['name']}")
    if no_judge and not replay and ai_request_plan is not None and ai_request_plan.year_start is not None:
        year = chosen.get("_dj_source_year", release_year(chosen))
        print(f"  AI year evidence: {year} ({chosen.get('_dj_era_basis', 'Spotify-Katalogdatum')})")
    print(f"CURRENT_ARTIST:{name}")
    print(f"NOW_PLAYING:{tracked['name']}")
    print("IS_PLAYING:true")
    publish_progress(pb)
    status("DJ aktiv")
    return True


def ai_repeat_policy():
    if ai_request_plan is not None:
        if ai_request_plan.repeat_policy != 'inherit':
            return ai_request_plan.repeat_policy
        if ai_request_plan.avoid_session_repeats:
            return 'session'
    return ai_session.repeat_policy


def track_available(name, track, ai, explicit=False):
    if track.get('id') in banned_track_ids or name in banned_artist_names:
        return False
    if ai:
        if not ai_session.allows(ai_request_plan, name, track, explicit=explicit):
            return False
        if explicit or ai_repeat_policy() == 'allow':
            return True
    return (normalize_title(track['name']) not in recent_titles
            and normalize_title(track['name']) not in ai_recent_titles)


def available_tracks(name, tracks, ai):
    available = [t for t in tracks if track_available(name, t, ai)]
    if ai and available and (ai_repeat_policy() == 'allow' or (ai_request_plan and ai_request_plan.less_songs)):
        ranks = [(ai_session.song_preference_rank(ai_request_plan, name, t), t) for t in available]
        best = min(rank for rank, _ in ranks)
        available = [t for rank, t in ranks if rank == best]
    if ai and ai_repeat_policy() == 'allow':
        last = ai_session.last_song
        if last:
            last_key = (artist_key(last['artist']), song_key(last['title']))
            different = [t for t in available if last_key not in ai_session.track_keys(name, t)]
            # Prefer a different song, but a one-song pool can repeat deliberately.
            return different or available
    return available


def play_artist(name, mode, pool=None, interrupted=True, mode_switch=False, banned=False, no_judge=False):
    global _pending_selection, _next_device_check, _prepared_next
    _pending_selection = None
    _prepared_next = None
    if mode_switch and not no_judge:
        label = "Standard" if mode == "global" else mode
        log_section(f"Modus: {label}")
    print(f"MODE:{'AI' if no_judge else mode}")
    # Refresh before explicit skips, so a manual switch/device change cannot
    # accidentally penalize the formerly owned artist.
    if interrupted and not mode_switch and tracker.control:
        track_finished()
    judge_last_track(interrupted=interrupted,
                     mode_switch=mode_switch or no_judge or not tracker.control, banned=banned)
    tracker.control = False
    publish_progress(None)
    if now_playing:
        now_playing["confirmed"] = False
    # An AI fallback is always restricted to the active request, irrespective
    # of a caller passing the global pool. Each artist is tried at most once.
    allowed = [n for n, _ in ai_pool] if no_judge else list(pool or [name])
    if no_judge and not ensure_ai_catalogs():
        return False
    if no_judge and explicit_songs_pending():
        wish = next_song_wish()
        if wish:
            name, chosen = wish
            if chosen.get("id") in banned_track_ids or name in banned_artist_names:
                status("Der nächste Songwunsch ist gesperrt; Anfrage bitte anpassen")
                return False
            if not ai_session.allows(ai_request_plan, name, chosen, explicit=True):
                status("Der Songwunsch widerspricht deinen Session-Ausschlüssen")
                return False
            try:
                return start_selected(name, "ai", chosen, True)
            except DeviceUnavailable:
                _pending_selection = (name, "ai", chosen, True)
                _next_device_check = time.monotonic() + 15
                status("Warte auf Spotify-Gerät für den Songwunsch")
                return False
            except Exception as error:
                status(f"Songwunsch nicht gestartet ({type(error).__name__}); erneut versuchen")
                return False
        status("Songwünsche abgeschlossen; neuer DJ-Befehl erforderlich")
        return False
    candidates = (ai_artist_order(allowed, preferred=name) if no_judge else
                  ([name] if name in allowed else []) + [n for n in allowed if n != name])
    candidates = list(dict.fromkeys(candidates))
    for candidate in candidates:
        try:
            tracks = ai_session_catalogs[candidate] if no_judge else get_artist_tracks(candidate)
            filtered = ai_track_versions(tracks) if no_judge else select_best_tracks(tracks)
            print(f"  {candidate}: fetched={len(tracks)}, eligible={len(filtered)}")
            available = available_tracks(candidate, filtered, no_judge)
            if not available:
                print(f"  {candidate}: keine passenden Tracks unter den aktiven Filtern und Wiederholungsregeln.")
                continue
            chosen = random.choice(available)
            try:
                return start_selected(candidate, mode, chosen, no_judge)
            except DeviceUnavailable:
                _pending_selection = (candidate, mode, chosen, no_judge)
                _next_device_check = time.monotonic() + 15
                status("Warte auf Spotify-Gerät; erneute Prüfung in 15s")
                print("IS_PLAYING:false")
                return False
        except RateLimitError:
            status("Spotify Rate-Limit; nach Wartezeit mit DJ-Befehl fortsetzen")
            return False
        except Exception as error:
            # A playback failure must not silently start a different artist.
            status(f"Spotify-Fehler ({type(error).__name__}); neuer DJ-Befehl erforderlich")
            print("IS_PLAYING:false")
            return False
    status("Keine passenden Tracks im angefragten Pool; neuer DJ-Befehl erforderlich")
    print("IS_PLAYING:false")
    return False


def service_pending_start():
    global _pending_selection, _next_device_check
    if not _pending_selection or time.monotonic() < _next_device_check or time.time() < _rate_limit_until:
        return
    args = _pending_selection
    _next_device_check = time.monotonic() + 15
    try:
        start_selected(*args)
        _pending_selection = None
    except DeviceUnavailable:
        pass  # A waiting state, not repeated start_playback requests.
    except RateLimitError:
        _pending_selection = None
        status("Rate-Limit beim Start; nach Wartezeit neuen DJ-Befehl senden")
    except Exception as error:
        _pending_selection = None
        status(f"Startfehler ({type(error).__name__}); neuer DJ-Befehl erforderlich")


def publish_progress(pb):
    """Display-only telemetry from an existing API response; never learning input."""
    item = (pb or {}).get("item") or {}
    position, duration = (pb or {}).get("progress_ms"), item.get("duration_ms")
    sample = None
    if (item.get("uri") and isinstance(position, (int, float)) and math.isfinite(position)
            and position >= 0 and isinstance(duration, (int, float))
            and math.isfinite(duration) and duration > 0):
        sample = dict(uri=item["uri"], progress_ms=min(position, duration),
                      track_name=item.get('name', ''),
                      artist_name=((item.get('artists') or [{}])[0]).get('name', ''),
                      album_name=(item.get('album') or {}).get('name', ''),
                      duration_ms=duration, is_playing=bool(pb.get("is_playing")))
    print("PLAYBACK_PROGRESS:" + json.dumps(sample, ensure_ascii=False))


def publish_playback(pb):
    if pb and pb.get("item"):
        if pb.get("is_playing"):
            names = ', '.join(a.get('name', '') for a in pb['item'].get('artists', []))
            ai_session.record_play(names, pb['item'])
        print(f"NOW_PLAYING:{pb['item'].get('name', '—')}")
        print(f"CURRENT_ARTIST:{', '.join(a.get('name', '') for a in pb['item'].get('artists', []))}")
    else:
        print("NOW_PLAYING:—")
        print("CURRENT_ARTIST:—")
    print(f"IS_PLAYING:{str(bool(pb and pb.get('is_playing') and pb.get('item'))).lower()}")
    publish_progress(pb)


def observe_external_playback():
    """Keep the dashboard current after release, without reclaiming control."""
    global _next_external_poll
    if (tracker.control or _pending_selection or not auto_mode
            or time.monotonic() < _next_external_poll or time.time() < _rate_limit_until):
        return
    _next_external_poll = time.monotonic() + 15
    try:
        publish_playback(sp.current_playback())
    except Exception:
        publish_playback(None)


def play_from_pool(pool, mode, interrupted=True, mode_switch=False, banned=False):
    play_artist(random.choice(pool), mode, pool, interrupted=interrupted, mode_switch=mode_switch, banned=banned)

def play_global_mix(interrupted=True, mode_switch=False, banned=False):
    global _prepared_next, _pending_selection, _next_device_check
    _prepared_next = None
    _pending_selection = None
    if interrupted and not mode_switch and tracker.control:
        track_finished()
    judge_last_track(interrupted=interrupted, mode_switch=mode_switch, banned=banned)
    tracker.control = False
    if now_playing:
        now_playing['confirmed'] = False
    if mode_switch:
        log_section('Modus: Standard')
    print('MODE:global')
    try:
        require_history_permissions(sp.client)
        try:
            if personal_mix.load(sp, lambda ts: select_best_tracks(ts, allow_compilations=True), ai_history_exclusions):
                print(f'  Standard: {len(personal_mix.tracks)} Titel aus Hörverlauf und Spotify-Top-Songs geladen.')
        except Exception as error:
            if not personal_mix.tracks:
                raise
            personal_mix.refresh_after = time.monotonic() + max(60, getattr(error, 'retry_after', 0) or 0)
            print('  Standard: Aktualisierung fehlgeschlagen; vorhandene Session-Auswahl bleibt erhalten.')
        chosen = personal_director.choose(personal_mix, personal_track_allowed)
        if chosen is None:
            status('Standard: keine passenden Titel in deinen Spotify-Hördaten; bitte einen Musikwunsch eingeben')
            return False
        name = chosen['artists'][0]['name']
        try:
            return start_selected(name, 'global', chosen, False)
        except DeviceUnavailable:
            _pending_selection = (name, 'global', chosen, False)
            _next_device_check = time.monotonic() + 15
            status('Standard: warte auf ein aktives Spotify-Gerät')
    except HistoryPermissionRequired:
        status('Standard braucht Spotify-Leserechte. Einmal scripts/authorize_history.py mit der Projekt-Python-Umgebung starten; Musikwünsche bleiben verfügbar.')
    except RateLimitError as error:
        status(f'Standard: Spotify Rate-Limit; {math.ceil(error.retry_after)}s warten und Modus erneut wählen')
    except Exception as error:
        if getattr(error, 'http_status', None) == 403:
            status('Standard: Spotify verweigert den Zugriff; Leserechte und App-Zugriff prüfen')
        else:
            status(f'Standard konnte nicht starten ({type(error).__name__}); erneut versuchen')
    return False


def personal_track_allowed(track):
    return (track.get('id') not in banned_track_ids
            and not ({a.get('name') for a in track.get('artists', [])} & banned_artist_names))


def active_request():
    if auto_mode == "ai":
        return "ai", tuple(n for n, _ in ai_pool), True
    if auto_mode == "global":
        return "global", ('personal',), False
    return auto_mode, tuple(current_pool or ()), False


def ai_artist_order(pool, preferred=None):
    """Random ties, less-played artists first, current artist as last fallback."""
    names = list(dict.fromkeys(n for n in pool if n not in banned_artist_names))
    random.shuffle(names)
    if any(ai_session.artist_reduced(ai_request_plan, n) for n in names):
        names.sort(key=lambda n: (ai_artist_plays.get(n, 0) * 4 + 3
                                 if ai_session.artist_reduced(ai_request_plan, n) else ai_artist_plays.get(n, 0),
                                 n == ai_last_artist))
    else:
        names.sort(key=lambda n: (n == ai_last_artist, ai_artist_plays.get(n, 0),
                                  n != preferred if preferred is not None else False))
    return names


def ai_track_versions(tracks):
    targeted = ai_request_plan is not None and (ai_request_plan.kind in ('songs', 'album') or ai_request_plan.selection == "hits")
    return select_best_tracks(tracks, min_duration_ms=1000 if targeted else 90000,
                              allow_compilations=targeted)


def ensure_ai_catalogs():
    """Load the requested pool before playing, avoiding cache-biased transitions.

    Calls are sequential and reuse valid caches. A technical failure stops this
    request instead of silently reducing it to whichever artist was cached first.
    """
    if ai_request_plan is not None:
        return ensure_structured_request()
    for name, _ in ai_pool:
        if name in ai_session_catalogs or name in banned_artist_names:
            continue
        print(f"  AI: preparing catalog for {name}...")
        try:
            tracks = get_artist_tracks(name)
        except RateLimitError:
            status("AI-Katalogvorbereitung durch Rate-Limit pausiert; nach Wartezeit erneut starten")
            return False
        except Exception as error:
            status(f"AI-Katalog für {name} nicht ladbar ({type(error).__name__}); erneut versuchen")
            return False
        ai_session_catalogs[name] = tracks
        print(f"  AI: {name}: {len(select_best_tracks(tracks))} passende Titel")
    return True


def explicit_songs_pending():
    return (auto_mode == "ai" and ai_request_plan is not None
            and (bool(ai_song_queue) or (ai_request_plan.kind in ('songs', 'album') and not ai_request_plan.continue_similar)))


def song_cycle_repeats():
    return bool(auto_mode == 'ai' and ai_request_plan is not None and ai_request_plan.kind in ('songs', 'album')
                and not ai_request_plan.continue_similar and ai_repeat_policy() == 'allow' and ai_song_cycle)


def next_song_wish():
    if ai_song_queue:
        return ai_song_queue[0]
    return ai_song_cycle[0] if song_cycle_repeats() else None


def prepare_reference_selection(interpreted, user_request):
    """Verify every anchor BEFORE asking the model for a song-level comparison."""
    if not interpreted.reference_songs:
        return interpreted, {}
    if _repeat_rule_only(user_request) and ai_session.plan is not None:
        # A repeat toggle must not regenerate an already accepted music pool.
        return interpreted, {}
    qualify = lambda ts: select_best_tracks(ts, min_duration_ms=1000, allow_compilations=True)
    interpreted, evidence = resolve_reference_contexts(sp, interpreted, qualify)
    known = dict(ARTISTS)
    known.update(ai_session.verified_artists)
    known.update({n: entry['id'] for n, entry in discovered_artists.items()})
    for name, tracks in evidence.items():
        known[name] = next(a['id'] for a in tracks[0]['artists'] if a['name'] == name)
    cached = {n: entry.get('tracks', []) for n, entry in track_disk_cache.items()}
    cached.update(artist_cache)
    cached.update(evidence)
    references = interpreted.reference_songs
    artists = resolve_artists_to_ids(sp, [r.artist for r in references], known,
                                     song_hints=interpreted.artist_hints + references, catalog_evidence=cached,
                                     explicit_songs=references)
    anchor_plan = replace(interpreted, kind='songs', songs=references)
    found, missing = resolve_song_wishes(sp, anchor_plan, artists, cached, qualify)
    if missing:
        raise RequestValidationError('Referenzsong nicht vollständig auflösbar: ' + '; '.join(missing))
    verified = tuple(ReferenceSong(name, track['name'], getattr(ref, 'context', ''))
                     for ref, (name, track) in zip(references, found))
    for name, track in found:
        evidence.setdefault(name, []).append(track)
    names = {artist_key(ref.artist): name for ref, (name, _) in zip(references, found)}
    interpreted = replace(interpreted, reference_songs=verified,
                          artists=tuple(dict.fromkeys(names.get(artist_key(n), n) for n in interpreted.artists)),
                          songs=tuple(SongWish(r.artist, r.title) for r in verified))
    # Reconcile restrictions before recommending; temporary anchor wishes keep
    # this intermediate plan valid, but are never used as a fallback pool.
    interpreted = ai_session.reconcile(interpreted, user_request)
    print(f'  AI: {len(verified)} Referenzsongs auf Spotify bestätigt; musikalischer Vergleich folgt.')
    selected = select_similar_songs(replace(interpreted, songs=()), user_request, ai_session.context())
    return selected, evidence


def service_personal_director():
    """Prepare one next block without blocking playback or changing learning."""
    jobs = personal_director.jobs
    result = jobs.poll()
    if result is not None and auto_mode == 'global':
        block, error = result
        if error is not None:
            if not isinstance(error, Cancelled):
                wait = max(0, math.ceil(jobs.due - time.monotonic()))
                detail = 'Rate-Limit' if hasattr(error, 'retry_after') else type(error).__name__
                if isinstance(error, RequestValidationError):
                    detail = str(error)
                    personal_director.validation_feedback = detail
                exhausted = jobs.attempts >= jobs.MAX_ATTEMPTS
                diagnostics.emit('block_failed', error=type(error).__name__,
                                 detail=str(error) if isinstance(error, RequestValidationError) else None,
                                 attempt=jobs.attempts, retry_seconds=wait, exhausted=exhausted)
                next_step = ('Automatische Planung beendet; Standard erneut wählen für neue Versuche.' if exhausted
                             else f'Frühestens in {wait}s erneut.')
                print(f'  Standard: Blockplanung {detail}; vorhandener Mix läuft weiter. '
                      f'{next_step} (Versuch {jobs.attempts}/{jobs.MAX_ATTEMPTS}).')
        else:
            block.tracks = [t for t in block.tracks if personal_track_allowed(t)]
            if block.tracks:
                personal_director.queued = block
                save_standard_session()
                diagnostics.emit('block_prepared', kind=block.kind, title=block.title,
                                 block_id=block.block_id,
                                 planning_id=block.planning_id, discovery_attempted=block.discovery_attempted,
                                 grounded=block.grounded,
                                 candidates=[dict(artist=t['artists'][0]['name'], title=t['name'], uri=t['uri']) for t in block.tracks],
                                 direction=block.direction, tracks=len(block.tracks))
                jobs.attempts = 0
                personal_director.validation_feedback = None
                print(f'  Standard: nächster Abschnitt vorbereitet — {block.title} ({len(block.tracks)} Titel).')
    if (auto_mode != 'global' or not tracker.control or not now_playing.get('confirmed')
            or not now_playing.get('playing') or personal_director.queued is not None
            or not os.environ.get('ANTHROPIC_API_KEY') or time.time() < _rate_limit_until
            or not jobs.can_start(0)):
        return
    snapshot = copy.deepcopy(personal_mix)
    snapshot.tracks = [t for t in snapshot.tracks if personal_track_allowed(t)]
    history, recent = list(personal_director.history), list(personal_director.recent)
    feedback = personal_director.validation_feedback
    preferences = copy.deepcopy(list(personal_director.preferences.values()))
    def job(cancelled):
        print('  Standard: KI plant den nächsten Musikabschnitt im Hintergrund.', flush=True)
        return plan_personal_block(snapshot, history, recent, connect,
            lambda ts: select_best_tracks(ts, allow_compilations=True), cancelled, feedback, preferences)
    jobs.start(job, 0)


def service_ai_refill():
    """Only the DJ thread merges results. Network/model work runs in a daemon."""
    global ai_request_plan
    result = ai_refill.poll()
    if result is not None:
        value, error = result
        if error is not None:
            if not isinstance(error, Cancelled):
                wait = max(0, math.ceil(ai_refill.due - time.monotonic()))
                detail = f'Rate-Limit, {wait}s Wartezeit' if hasattr(error, 'retry_after') else type(error).__name__
                if isinstance(error, (RequestValidationError, ModelTimeoutError)):
                    detail = str(error)
                print(f'  AI-Nachladen: {detail}; vorhandener Pool bleibt erhalten '
                      f'(Versuch {ai_refill.attempts}/{ai_refill.MAX_ATTEMPTS}).')
        elif auto_mode == 'ai' and ai_request_plan and ai_request_plan.reference_songs:
            found, proposed = value
            ai_refill_seen.update((s.artist, s.title) for s in proposed)
            seen = {(artist_key(n), song_key(t['name'])) for n, tracks in ai_session_catalogs.items() for t in tracks}
            uris = {t['uri'] for tracks in ai_session_catalogs.values() for t in tracks}
            added = []
            for name, track in found:
                key = artist_key(name), song_key(track['name'])
                if (len(seen) >= ai_refill.TARGET or key in seen or track['uri'] in uris
                        or name not in dict(ai_pool) or name in banned_artist_names
                        or track.get('id') in banned_track_ids
                        or not ai_session.allows(ai_request_plan, name, track)):
                    continue
                ai_session_catalogs.setdefault(name, []).append(track)
                seen.add(key)
                uris.add(track['uri'])
                added.append(SongWish(name, track['name']))
            if added:
                wishes = {(artist_key(s.artist), song_key(s.title)): s for s in ai_request_plan.songs + tuple(added)}
                ai_request_plan = replace(ai_request_plan, songs=tuple(wishes.values())[:40])
                ai_session.plan = ai_request_plan
            print(f'  AI-Nachladen: {len(added)} neue Spotify-geprüfte Titel; Pool enthält {len(seen)} Titel.')
    plan = ai_request_plan
    if (auto_mode != 'ai' or not plan or not plan.reference_songs or not ai_request_tracks_ready
            or not tracker.control or not now_playing.get('confirmed') or not now_playing.get('playing')
            or time.time() < _rate_limit_until):
        return
    count = len({(artist_key(n), song_key(t['name'])) for n, tracks in ai_session_catalogs.items() for t in tracks})
    if not ai_refill.can_start(count):
        return
    catalogs = copy.deepcopy(ai_session_catalogs)
    artists = list(ai_pool)
    # Expand only within the verified artist pool; no new artist discovery or persistent cache writes.
    snapshot = replace(plan, artists=tuple(n for n, _ in artists), artist_scope='fixed')
    excluded = tuple(SongWish(n, t['name']) for n, tracks in catalogs.items() for t in tracks)
    excluded += plan.songs + tuple(SongWish(n, title) for n, title in ai_refill_seen)
    context = copy.deepcopy(ai_session.context())
    user_text = ai_session.turns[-1] if ai_session.turns else 'Weitere ähnliche Songs'
    def job(cancelled):
        if cancelled.is_set():
            raise Cancelled()
        batch = select_similar_songs(snapshot, user_text, context, continuation=True, excluded=excluded,
                                    cancel_event=cancelled)
        if cancelled.is_set():
            raise Cancelled()
        client = CancellableSpotify(connect(), cancelled)
        found, _ = resolve_song_wishes(client, batch, artists, catalogs,
            lambda ts: select_best_tracks(ts, min_duration_ms=1000, allow_compilations=True))
        return found, batch.songs
    if ai_refill.start(job, count):
        print(f'  AI-Nachladen: erweitere den Pool im Hintergrund (Ziel {ai_refill.TARGET} Titel).')


def ensure_structured_request():
    global ai_request_tracks_ready, ai_song_cycle
    if ai_request_tracks_ready:
        return True
    plan = ai_request_plan
    if plan.kind == 'album':
        if not ai_album_tracks or not ai_pool:
            status('Album noch nicht auf Spotify aufgelöst; Anfrage erneut senden')
            return False
        name = ai_pool[0][0]
        tracks = [t for t in ai_album_tracks if t.get('id') not in banned_track_ids
                  and not ({a.get('name') for a in t.get('artists', [])} & banned_artist_names)
                  and ai_session.allows(plan, name, t, explicit=not plan.avoid_session_repeats)]
        if not tracks:
            status('Keine passenden Albumtitel nach den Session-Ausschlüssen')
            return False
        ai_song_queue.extend((name, t) for t in tracks)
        ai_song_cycle = tuple(ai_song_queue)
        ai_session_catalogs[name] = tracks
        ai_request_tracks_ready = True
        return True
    raw = {}
    reference_found = []
    try:
        for name, _ in ai_pool:
            if name in banned_artist_names:
                raw[name] = []
            elif ((plan.kind == "songs" and not plan.continue_similar)
                  or (plan.kind == "discovery" and plan.selection == "hits")):
                # Resolve concrete wishes/hit hints directly instead of downloading
                # every selected artist's complete catalog before the first song.
                raw[name] = (ai_session_catalogs.get(name, [])
                             + artist_cache.get(name, track_disk_cache.get(name, {}).get("tracks", [])))
            else:
                print(f"  AI: preparing constrained catalog for {name}...")
                raw[name] = get_artist_tracks(name)
        catalogs = {name: [t for t in select_best_tracks(constrain_tracks(tracks, plan, tracks))
                           if ai_session.allows(plan, name, t)] for name, tracks in raw.items()}
        if plan.reference_songs:
            reference_plan = replace(plan, kind='songs', songs=plan.reference_songs)
            def qualify_reference(ts):
                return [t for t in select_best_tracks(ts, min_duration_ms=1000, allow_compilations=True)
                        if t.get('id') not in banned_track_ids
                        and not ({a.get('name') for a in t.get('artists', [])} & banned_artist_names)
                        and ai_session.allows(plan, '', t, explicit=True)]
            # Separate memo: an optional suggestion must not hide reference ambiguity.
            reference_found, missing = resolve_song_wishes(sp, reference_plan, ai_pool, raw, qualify_reference)
            if missing:
                status('Referenzsong nicht eindeutig/passend auflösbar: ' + '; '.join(missing) + '. Bitte konkretisieren.')
                return False
        if plan.songs:
            status(f"AI: Prüfe {len(plan.songs)} Songwünsche/-vorschläge auf Spotify")
            qualify = lambda ts: [t for t in select_best_tracks(ts, min_duration_ms=1000, allow_compilations=True)
                                  if t.get("id") not in banned_track_ids
                                  and not ({a.get('name') for a in t.get('artists', [])} & banned_artist_names)
                                  and ai_session.allows(plan, '', t, explicit=plan.kind == 'songs')]
            found, missing = resolve_song_wishes(sp, plan, ai_pool, raw, qualify, ai_song_resolutions)
            for title in missing:
                reason = ("Hit-Vorschlag ausgelassen (kein passender Treffer oder durch Filter/Session ausgeschlossen)"
                          if plan.kind == "discovery" else "Songwunsch nicht eindeutig/passend auf Spotify aufgeloest")
                print(f"  AI: {reason}: {title}")
            if plan.kind == "songs" and missing:
                status("Songwunsch nicht vollständig auflösbar: " + "; ".join(missing) + ". Bitte konkretisieren.")
                return False
            if plan.kind == "songs":
                ai_song_queue.extend(found)
                ai_song_cycle = tuple(found)
            elif plan.selection == "hits":
                catalogs = {name: [] for name, _ in ai_pool}
                for name, chosen in found:
                    if chosen["uri"] not in {t["uri"] for t in catalogs[name]}:
                        catalogs[name].append(chosen)
            if plan.selection == "hits" and not found:
                status("Keine passenden, auf Spotify geprüften Hits gefunden; Anfrage bitte anpassen")
                return False
        for name, chosen in reference_found:
            if chosen['uri'] not in {t['uri'] for t in catalogs[name]}:
                catalogs[name].append(chosen)
        if reference_found and plan.context_action != 'refine':
            ai_song_queue.extend(reference_found)
        ai_session_catalogs.update(catalogs)
        ai_request_tracks_ready = True
        print(f"  AI: {sum(len(ts) for ts in catalogs.values())} Spotify-geprüfte Titel; {len(ai_song_queue)} konkrete Songwünsche")
        return True
    except RequestValidationError as error:
        ai_session.note_problem(ai_session.turns[-1] if ai_session.turns else "", str(error))
        status(f"AI wartet auf deine Antwort: {error}")
        return False
    except RateLimitError as error:
        status(f"AI-Auflösung durch Spotify Rate-Limit angehalten ({math.ceil(error.retry_after)}s); danach Skip zum Fortsetzen")
        return False
    except Exception as error:
        status(f"AI-Auflösung fehlgeschlagen ({type(error).__name__}); erneut versuchen")
        return False


def finish_song_request(device_id, reason="Songwünsche abgeschlossen"):
    """Do not let an explicit finite list spill into unrelated album tracks."""
    tracker.control = False
    now_playing["confirmed"] = False
    try:
        sp.pause_playback(device_id=device_id)
        for _ in range(2):
            time.sleep(.5)
            pb = sp.current_playback()
            if pb and (pb.get("device") or {}).get("id") == device_id and not pb.get("is_playing"):
                publish_playback(pb)
                status(reason + "; Wiedergabe pausiert")
                return
        status(reason + "; Pause nicht bestätigt, bitte Spotify prüfen")
    except Exception:
        publish_playback(None)
        status(reason + "; Spotify bitte manuell pausieren")


def prepared_next_is_current():
    return bool(_prepared_next and _prepared_next["owner"] == now_playing.get("generation")
                and _prepared_next["request"] == active_request())


def prepare_next_track():
    """Select once from available caches; never perform I/O in the end window."""
    global _prepared_next
    t = now_playing
    if (not tracker.control or not t.get("confirmed") or not t.get("playing")
            or t.get("preparation_attempted")
            or not 0 <= t["duration"] - t["progress_ms"] <= PREPARE_LEAD_MS):
        return
    t["preparation_attempted"] = True
    request = active_request()
    mode, pool, ai = request
    if not pool or mode != t["mode"] or ai != t["is_ai_play"]:
        return
    if mode == 'global':
        chosen = personal_director.choose(personal_mix, personal_track_allowed)
        if chosen:
            _prepared_next = dict(owner=t['generation'], request=request,
                                  selection=(chosen['artists'][0]['name'], 'global', chosen, False), personal=True)
        else:
            _prepared_next = dict(owner=t['generation'], request=request, stop=True,
                                  reason='Standard: keine ungesperrten Titel verfügbar')
        return
    if ai and explicit_songs_pending():
        wish = next_song_wish()
        if wish:
            name, chosen = wish
            _prepared_next = dict(owner=t["generation"], request=request, selection=(name, "ai", chosen, True), explicit=True)
        else:
            _prepared_next = dict(owner=t["generation"], request=request, stop=True)
        return
    if ai:
        candidates = ai_artist_order(pool)
    else:
        first = random.choice(pool)
        candidates = list(dict.fromkeys((first,) + pool))
    for name in candidates:
        if name in banned_artist_names:
            continue
        tracks = ai_session_catalogs.get(name) if ai else None
        if tracks is None:
            tracks = artist_cache.get(name)
        if tracks is None:
            entry = track_disk_cache.get(name, {})
            tracks = (entry.get("tracks", []) if
                      (time.time() - entry.get("fetched_at", 0)) / 86400 < CACHE_TTL_DAYS else [])
        versions = ai_track_versions(tracks) if ai else select_best_tracks(tracks)
        available = available_tracks(name, versions, ai)
        if available:
            _prepared_next = dict(owner=now_playing["generation"], request=request,
                                  selection=(name, mode, random.choice(available), ai))
            return
    if ai and ai_request_plan is not None and ai_request_tracks_ready:
        _prepared_next = dict(owner=t["generation"], request=request, stop=True,
                              reason="Passende AI-Titel für diese Anfrage ausgeschöpft")


def advance_to_next_track():
    global _prepared_next
    if prepared_next_is_current():
        if _prepared_next.get("stop"):
            reason = _prepared_next.get("reason", "Songwünsche abgeschlossen")
            _prepared_next = None
            finish_song_request(now_playing["device_id"], reason)
            return
        explicit = _prepared_next.get("explicit", False)
        personal = _prepared_next.get('personal', False)
        selection = _prepared_next["selection"]
        _prepared_next = None
        tracker.control = False
        chosen = selection[2]
        if not (personal_track_allowed(chosen) if personal else track_available(selection[0], chosen, selection[3], explicit=explicit)):
            status("Vorbereiteter Titel nicht mehr gültig; neuer DJ-Befehl erforderlich")
            return
        try:
            start_selected(*selection, device_id=now_playing["device_id"])
        except RateLimitError:
            status("Rate-Limit beim Übergang; nach Wartezeit neuen DJ-Befehl senden")
        except Exception as error:
            status(f"Übergang fehlgeschlagen ({type(error).__name__}); neuer DJ-Befehl erforderlich")
            publish_playback(None)
        return  # A failed start must never trigger a second fallback start.
    _prepared_next = None
    if explicit_songs_pending() and not next_song_wish():
        finish_song_request(now_playing["device_id"])
        return
    if ai_pool:
        play_artist(random.choice(ai_pool)[0], "ai", no_judge=True, interrupted=False)
    elif auto_mode == "global":
        play_global_mix(interrupted=False)
    elif current_pool:
        play_from_pool(current_pool, auto_mode, interrupted=False)


def playback_poll_interval():
    t = now_playing
    if (prepared_next_is_current() and tracker.control and t.get("confirmed") and t.get("playing")
            and t.get("sampled_at") is not None and t.get("stable_since") is not None
            and time.monotonic() - t["stable_since"] >= 3):
        age = max(0, time.monotonic() - t["sampled_at"])
        remaining = (t["duration"] - t["progress_ms"] - TRANSITION_LEAD_MS) / 1000 - age
        return max(.25, min(5, remaining))
    return 5

# =====================
# TRANSITION CHECK
# =====================

def track_finished(allow_early=False):
    global _prepared_next
    if not tracker.control or not now_playing.get("confirmed"):
        return False
    if time.time() < _rate_limit_until:
        tracker.gap()
        publish_progress(None)
        return False
    try:
        pb = sp.current_playback()
    except Exception as error:
        tracker.gap()
        status("Rate-Limit; Playback unbekannt" if isinstance(error, RateLimitError)
               else "Playback-Daten vorübergehend unbekannt")
        print("IS_PLAYING:false")
        publish_progress(None)
        return False
    event = tracker.observe(pb, time.monotonic())
    early = False
    if event == "playing" and allow_early:
        prepare_next_track()
        early = (prepared_next_is_current()
                 and (pb.get("context") or {}).get("uri") == now_playing["album_uri"]
                 and tracker.can_finish_early(time.monotonic(), TRANSITION_LEAD_MS))
    if event == "finished" or early:
        if early:
            print("Track near end -- prepared DJ transition")
        judge_last_track()
        now_playing["confirmed"] = False
        publish_progress(None)
        return True
    if event == 'transferred':
        _prepared_next = None
        now_playing['preparation_attempted'] = False
        status('Spotify-Gerätewechsel erkannt; DJ folgt dem aktiven Gerät')
    elif event == "manual":
        _prepared_next = None
        judge_last_track(mode_switch=True)
        now_playing["confirmed"] = False
        status("Manueller oder unklarer Wechsel; DJ freigegeben bis zum nächsten DJ-Befehl")
    elif event == "paused":
        status("Pausiert; auf Fortsetzen in Spotify warten")
    elif event == "unknown":
        status("Playback-Daten fehlen; keine Bewertung und kein Neustart")
    elif event == "playing":
        status("DJ aktiv")
    publish_playback(pb)
    return False


# =====================
# MAIN DJ LOOP
# =====================

def save_standard_session():
    if _standard_store is not None and auto_mode == 'global':
        _standard_store.save(personal_director, personal_mix)


def restore_standard_session():
    if _standard_store is not None and _standard_store.restore(personal_director, personal_mix):
        title = personal_director.active.title if personal_director.active else 'Dein Mix'
        print(f'  Standard: Gespeicherte Session geladen — {title}.')
        return True
    return False


def replay_history(entry_id):
    global auto_mode, _prepared_next, _pending_selection
    entry = listening_history.find(entry_id)
    if entry is None:
        status('Verlauf: Eintrag nicht mehr verfügbar')
        return False
    try:
        chosen = sp.track(entry['track_id'])
        if not chosen or not personal_track_allowed(chosen):
            status('Verlauf: Song nicht verfügbar oder gesperrt')
            return False
        if not chosen.get('album', {}).get('uri') or not chosen.get('artists'):
            status('Verlauf: Songdaten unvollständig')
            return False
        _prepared_next = _pending_selection = None
        personal_director.proposal = None
        judge_last_track(mode_switch=True)
        tracker.control = False
        if now_playing:
            now_playing['confirmed'] = False
        if auto_mode not in ('global', 'ai'):
            auto_mode = 'global'
            print('MODE:global')
        diagnostics.emit('history_replay_requested', track_id=entry['track_id'])
        return start_selected(chosen['artists'][0]['name'], auto_mode, chosen,
                              auto_mode == 'ai', replay=True)
    except Exception as error:
        status(f'Verlauf: Wiederabspielen fehlgeschlagen ({type(error).__name__}); bitte erneut versuchen')
        return False


def standard_next_block():
    global _prepared_next
    if auto_mode != 'global' or not tracker.control or not now_playing.get('confirmed'):
        return False
    if not personal_director.next_block():
        return False
    save_standard_session()
    _prepared_next = None
    now_playing['preparation_attempted'] = False
    diagnostics.emit('block_switch_requested', prepared=personal_director.queued is not None)
    print('  Standard: Musikblock wechseln; nächster vorbereiteter Abschnitt oder lokaler Ersatzmix.')
    return play_global_mix(interrupted=True)


def standard_feedback(positive):
    global _prepared_next
    if auto_mode != 'global' or not tracker.control or not now_playing.get('confirmed'):
        status('Feedback ist nur für einen bestätigten Song im Standard-Mix verfügbar')
        return False
    if not personal_director.feedback(positive, personal_director.current_track):
        return False
    track = personal_director.current_track
    diagnostics.emit('session_feedback', preference='more' if positive else 'less',
                     artist=track['artists'][0]['name'], title=track['name'],
                     direction=personal_director.active.direction)
    save_standard_session()
    _prepared_next = None
    now_playing['preparation_attempted'] = False
    print('  Standard: ' + ('Mehr davon' if positive else 'Weniger davon') +
          ' für diese Session vorgemerkt; der aktuelle Song läuft weiter.')
    return True


def run_dj():
    global current_pool, auto_mode, _pending_selection, _prepared_next, ai_last_artist
    global ai_request_plan, ai_request_tracks_ready, ai_song_cycle

    while True:
        if os.path.exists(INPUT_FILE):
            try:
                with open(INPUT_FILE, encoding="utf-8-sig") as f:
                    choice = f.read().strip()
                os.remove(INPUT_FILE)
            except Exception:
                time.sleep(1)
                continue

            if choice == "5":
                ai_session.leave_ai()

            if choice in ('quit', '5') or choice.startswith('ai:'):
                ai_refill.reset()
                save_standard_session()
                personal_director.reset()
                if choice == '5':
                    restore_standard_session()
                ai_refill_seen.clear()

            if choice == "quit":
                print("DJ shutting down via hotkey.")
                sys.exit(0)

            elif choice in ('feedback-more', 'feedback-less'):
                standard_feedback(choice == 'feedback-more')

            elif choice == 'next-block':
                standard_next_block()

            elif choice.startswith('history-play:'):
                replay_history(choice.partition(':')[2])

            elif choice == "skip":
                log_section("Skip")
                print("Skip hotkey -- playing next track.")
                if ai_pool:
                    name, artist_id = random.choice(ai_pool)
                    play_artist(name, "ai", [n for n, _ in ai_pool], interrupted=True, no_judge=True)
                elif auto_mode == "global":
                    play_global_mix(interrupted=True)
                elif current_pool:
                    play_from_pool(current_pool, auto_mode, interrupted=True)

            elif choice == "ban":
                log_section("Song sperren")
                ban_current_track()

            elif choice == "ban-artist":
                log_section("Künstler sperren")
                ban_current_artist()

            elif choice in ("1", "2", "3", "4"):
                status("Genre-Modi entfernt; Standard wählen oder einen Musikwunsch eingeben")

            elif choice == "5":
                auto_mode = "global"
                current_pool = None
                ai_pool.clear()
                ai_artists.clear()
                play_global_mix(mode_switch=True)

            elif choice.startswith("ai:"):
                log_section("AI-Anfrage")
                _pending_selection = None
                _prepared_next = None
                auto_mode = "ai"
                current_pool = None
                judge_last_track(mode_switch=True)
                tracker.control = False
                if now_playing:
                    now_playing["confirmed"] = False
                ai_pool.clear()
                ai_artists.clear()
                ai_session_catalogs.clear()
                ai_artist_plays.clear()
                ai_last_artist = None
                ai_request_plan = None
                ai_request_tracks_ready = False
                ai_song_queue.clear()
                ai_song_cycle = ()
                ai_album_tracks.clear()
                ai_song_resolutions.clear()
                user_request = choice[3:].strip()
                if is_session_reset(user_request):
                    ai_session.clear()
                    ai_recent_titles.clear()
                    publish_progress(None)
                    status("AI-Session zurückgesetzt; Steuerung freigegeben, neue Musikanfrage eingeben")
                    continue
                if not user_request:
                    print("  AI: empty request, ignoring.")
                else:
                    print(f"  AI request: '{user_request}'")
                    status('AI-Anfrage wird bearbeitet; warte auf Interpretation und Spotify-Prüfung')
                    try:
                        interpreted = ask_claude(user_request, ai_session.context())
                        interpreted, reference_evidence = prepare_reference_selection(interpreted, user_request)
                        ai_request_plan = ai_session.reconcile(interpreted, user_request)
                        ai_session.accept(ai_request_plan, user_request)
                        ai_session_catalogs.update(reference_evidence)
                        artist_names = ai_request_plan.artists
                        print("  AI interpretation: " + ai_request_plan.summary())
                        print("  AI session: " + ("Folgeanfrage" if ai_request_plan.context_action == 'refine' else "Neue Musikauswahl")
                              + f"; {len(ai_request_plan.excluded_artists)} Künstler-/{len(ai_request_plan.excluded_songs)} Song-Ausschlüsse"
                              + {'session': '; keine Session-Wiederholungen',
                                 'allow': '; Wiederholungen erlaubt; AI-Pool läuft weiter',
                                 'recent': '; kürzlich gespielte Songs vermeiden'}[ai_request_plan.repeat_policy])
                        if ai_request_plan.less_artists or ai_request_plan.less_songs:
                            print(f"  AI session: Seltener spielen: {len(ai_request_plan.less_artists)} Künstler / {len(ai_request_plan.less_songs)} Songs (nur diese Session)")
                        print(f"  AI suggested: {artist_names}")

                        # Build artist dict for ID resolution only
                        all_artists = dict(ARTISTS)
                        all_artists.update(ai_session.verified_artists)
                        for name, entry in discovered_artists.items():
                            if name not in all_artists:
                                all_artists[name] = entry["id"]
                        for name, tracks in reference_evidence.items():
                            all_artists[name] = next(a['id'] for a in tracks[0]['artists'] if a['name'] == name)

                        catalog_evidence = {n: entry.get('tracks', []) for n, entry in track_disk_cache.items()}
                        catalog_evidence.update(artist_cache)
                        if ai_request_plan.kind == 'album':
                            from album_request import resolve_album
                            def qualify_album(ts):
                                return [t for t in select_best_tracks(ts, min_duration_ms=1000, allow_compilations=True)
                                        if t.get('id') not in banned_track_ids
                                        and not ({a.get('name') for a in t.get('artists', [])} & banned_artist_names)
                                        and ai_session.allows(ai_request_plan, '', t, explicit=not ai_request_plan.avoid_session_repeats)]
                            name, artist_id, tracks = resolve_album(sp, ai_request_plan, all_artists, qualify_album)
                            ai_album_tracks.extend(tracks)
                            resolved = [(name, artist_id)]
                        else:
                            resolved = resolve_artists_to_ids(
                                sp, artist_names, all_artists,
                                song_hints=ai_request_plan.artist_hints + ai_request_plan.reference_songs + ai_request_plan.songs,
                                catalog_evidence=catalog_evidence,
                                explicit_songs=ai_request_plan.songs if ai_request_plan.kind == 'songs' else ())
                        if not resolved:
                            status("AI: keine angefragten Künstler gefunden; neuer DJ-Befehl erforderlich")
                        else:
                            # Store as the active AI pool and start playing
                            ai_pool.clear()
                            ai_artists.clear()
                            ai_pool.extend(resolved)

                            # Temporary lookup only; no preference/pool changes.
                            for name, artist_id in resolved:
                                if name not in ARTISTS and name not in discovered_artists:
                                    ai_artists[name] = artist_id
                                    print(f"  AI: registered temporary artist '{name}'")
                            
                            name, artist_id = random.choice(ai_pool)
                            auto_mode    = "ai"
                            current_pool = None
                            play_artist(name, "ai", [n for n, _ in ai_pool], interrupted=False, mode_switch=True, no_judge=True)

                    except RequestValidationError as error:
                        ai_session.note_problem(user_request, str(error))
                        status(f"AI wartet auf deine Antwort: {error}")
                    except ModelRateLimitError as error:
                        status(f"Claude Rate-Limit (HTTP 429): {math.ceil(error.retry_after)}s warten; AI-Anfrage danach erneut senden")
                    except ModelTimeoutError as error:
                        status(f"AI-Zeitüberschreitung: {error}")
                    except RateLimitError as error:
                        status(f"AI-Künstlersuche durch Spotify Rate-Limit angehalten ({math.ceil(error.retry_after)}s); AI-Anfrage danach erneut senden")
                    except Exception as e:
                        status(f"AI-Anfrage fehlgeschlagen ({type(e).__name__}); neuer DJ-Befehl erforderlich")

            # Clear ai_pool when any mode hotkey is pressed (1-5)

        # A fresh owned sample permits the agreed 1.5s early transition.
        refresh_rate_limit_status()
        service_pending_start()
        observe_external_playback()
        if track_finished(allow_early=True):
            advance_to_next_track()

        service_ai_refill()
        service_personal_director()

        time.sleep(playback_poll_interval())

def main():
    global sp, discovered_artists, _standard_store
    import atexit
    acquire_lock()
    diagnostics.configure()
    atexit.register(diagnostics.close)
    _standard_store = SessionStore()
    restore_standard_session()
    from recording_history import RecordingHistory
    personal_mix.recordings = RecordingHistory.load(os.path.join(BASE_DIR, 'data', 'recording_history.json'),
                                                  os.path.join(BASE_DIR, 'data'))
    atexit.register(save_standard_session)
    from ai_costs import configure as configure_costs
    configure_costs()
    atexit.register(release_lock)
    load_track_cache()
    load_banned()
    load_banned_artists()
    discovered_artists = load_discovered()
    sp = connect()
    status("Bereit; Standard starten oder Musikwunsch eingeben. Spotify darf beim Autostart noch geschlossen sein.")
    # Fetch catalogs on demand rather than flooding Spotify at Windows startup.
    while True:
        try:
            run_dj()
        except Exception as error:
            tracker.gap()
            tracker.control = False
            status(f"DJ-Fehler ({type(error).__name__}); auf neuen DJ-Befehl warten")
            time.sleep(5)


if __name__ == "__main__":
    main()
