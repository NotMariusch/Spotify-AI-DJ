"""Windows input transport. Remote commands use the existing Socket.IO API."""
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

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


def start_remote_service(config):
    """Explicit start hotkey can revive a stopped DJ; never restart a live DJ."""
    target = config['ssh_target']
    if not target or target.startswith('-') or any(c.isspace() for c in target):
        raise ValueError('Invalid SSH target')
    result = subprocess.run(
        ['ssh.exe' if os.name == 'nt' else 'ssh', '-T', '-i',
         str(Path(config['ssh_key']).expanduser()),
         '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
         '-o', 'ConnectTimeout=5', target,
         'sudo -n /usr/bin/systemctl start spotify-dj.service'],
        capture_output=True, timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if result.returncode:
        raise RuntimeError('NUC service start failed; check SSH and the scoped sudo permission')
    # systemctl Type=exec may return before HTTP is listening. Only retry reads,
    # not a music command, and bound the wait for an unavailable tunnel.
    for attempt in range(6):
        try:
            with urlopen(config['url'], timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        if attempt < 5:
            time.sleep(.5)
    raise TimeoutError('NUC started but dashboard tunnel is not ready')


def send_command(command):
    if not isinstance(command, str) or not command.strip():
        raise ValueError('Empty DJ command')
    config = configuration()
    if command == 'start-dj':
        if not config.get('url'):
            raise ValueError('NUC desktop configuration is required')
        start_remote_service(config)
        # The service may already be up with its DJ child stopped.
        # Also ask the persistent dashboard to start that child (idempotent).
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
