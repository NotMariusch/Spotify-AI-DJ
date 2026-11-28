"""Windows input transport. Remote commands use the existing Socket.IO API."""
import json
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = BASE_DIR / 'data' / 'desktop_client.json'


def configuration():
    if not CONFIG_PATH.exists():
        return {}
    config = json.loads(CONFIG_PATH.read_text(encoding='utf-8-sig'))
    if not isinstance(config, dict):
        raise ValueError('Invalid desktop client configuration')
    url = config.get('url', '')
    if url:
        parsed = urlsplit(url)
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1'
                or not parsed.port or parsed.username or parsed.password
                or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
            raise ValueError('Desktop client URL must use the local SSH tunnel')
    return config


def server_url():
    return configuration().get('url', '').rstrip('/') or 'http://127.0.0.1:5001'


def send_command(command):
    if not isinstance(command, str) or not command.strip():
        raise ValueError('Empty DJ command')
    config = configuration()
    if not config.get('url'):
        (BASE_DIR / 'data').mkdir(exist_ok=True)
        (BASE_DIR / 'data' / 'dj_input.txt').write_text(command, encoding='utf-8')
        return
    import socketio
    client = socketio.Client(reconnection=False, request_timeout=5)
    try:
        client.connect(config['url'], transports=['polling'], wait_timeout=5)
        # Wait for acknowledgement; never retry a possibly delivered skip/AI call.
        client.call('command', {'cmd': command}, timeout=5)
    finally:
        if client.connected:
            client.disconnect()
