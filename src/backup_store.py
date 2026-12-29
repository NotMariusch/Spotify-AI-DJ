"""Authenticated encrypted archives, DPAPI-wrapped key, and safe restoration."""
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile
from cryptography.fernet import Fernet

ALLOWED = {'.env', '.cache-dj', 'config/spotify-dj.service'} | {
    'data/' + name for name in ('ai_balance.json', 'ai_costs.json', 'banned_artists.json',
        'banned_tracks.json', 'discovered_artists.json', 'dj_memory.json',
        'recent_tracks.json', 'track_cache.json', 'mix_settings.json', 'listening_history.json', 'standard_session.json', 'recording_history.json')}
MAX_BYTES = 256 * 1024 * 1024


def dpapi(value, decrypt=False):
    if os.name != 'nt':
        raise RuntimeError('Use a recovery key outside Windows')
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_char))]
    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


def load_key(folder):
    path = folder / 'key.dpapi'
    if path.exists():
        return dpapi(path.read_bytes(), decrypt=True)
    if any(folder.glob('dj-*.fernet')):
        raise RuntimeError('Key missing; existing backups require recovery key')
    key = Fernet.generate_key()
    with path.open('xb') as output:
        output.write(dpapi(key))
    return key


def validate_archive(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('Archive too large')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        if (len(names) != len(set(names)) or set(names) - (ALLOWED | {'manifest.json'})
                or sum(info.file_size for info in archive.infolist()) > MAX_BYTES):
            raise ValueError('Unexpected archive entries')
        manifest = json.loads(archive.read('manifest.json'))
        if (manifest.get('version') != 1 or set(manifest['files']) != set(names) - {'manifest.json'}
                or not {'.env', '.cache-dj', 'config/spotify-dj.service'} <= set(names)):
            raise ValueError('Incomplete archive')
        contents = {}
        for name, digest in manifest['files'].items():
            value = archive.read(name)
            if hashlib.sha256(value).hexdigest() != digest:
                raise ValueError('Checksum mismatch')
            if name.endswith('.json') or name == '.cache-dj':
                json.loads(value)
            contents[name] = value
        return contents, manifest


def save_backup(folder, raw, key, name, keep=30):
    validate_archive(raw)
    token = Fernet(key).encrypt(raw)
    path = folder / name
    temporary = folder / (name + '.partial')
    try:
        with temporary.open('xb') as output:
            output.write(token)
            output.flush()
            os.fsync(output.fileno())
        # Verify actual stored bytes before publishing or removing old backups.
        validate_archive(Fernet(key).decrypt(temporary.read_bytes()))
        if path.exists():
            raise FileExistsError(path)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    for old in sorted(folder.glob('dj-*.fernet'), reverse=True)[keep:]:
        old.unlink()
    return path


def restore(archive, destination, key):
    contents, manifest = validate_archive(Fernet(key).decrypt(archive.read_bytes()))
    destination = Path(destination)
    # Never overwrite a running installation or merge with existing files.
    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name, value in contents.items():
        path = destination / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(value)
        path.chmod(0o600)
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return manifest
