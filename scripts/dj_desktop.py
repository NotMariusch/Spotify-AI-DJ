"""Supervise the SSH tunnel and local input clients; never start a Windows DJ."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / 'src'))
from desktop_client import configuration
from instance_lock import InstanceLock
from shutdown_signal import ShutdownNotice
from urllib.parse import urlsplit

STOP_FILE = BASE_DIR / 'data' / 'desktop_stop.signal'


def tunnel_command(config):
    port = urlsplit(config['url']).port
    target = config['ssh_target']
    if not target or target.startswith('-') or any(c.isspace() for c in target):
        raise ValueError('Invalid SSH target')
    return ['ssh.exe', '-N', '-T', '-i', str(Path(config['ssh_key']).expanduser()),
            '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'ExitOnForwardFailure=yes', '-o', 'ConnectTimeout=10',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
            '-L', f'127.0.0.1:{port}:127.0.0.1:5001', target]


def launch(args):
    return subprocess.Popen(args, cwd=BASE_DIR, stdin=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def main():
    if '--stop' in sys.argv:
        ShutdownNotice.broadcast(STOP_FILE)
        return
    lock = InstanceLock(BASE_DIR / 'data' / 'desktop_client.lock')
    if not lock.acquire():
        print('Desktop client already running.', flush=True)
        return
    children = []
    try:
        config = configuration()
        command = tunnel_command(config)
        notice = ShutdownNotice(STOP_FILE)
        port = urlsplit(config['url']).port
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError('Tunnel port already in use. Close the manual SSH tunnel first.')
        tunnel = launch(command)
        children.append(tunnel)
        voice = launch([sys.executable, '-u', str(BASE_DIR / 'scripts' / 'dj_voice.py')])
        children.append(voice)
        hotkeys = launch([config['autohotkey'], str(BASE_DIR / 'scripts' / 'dj_hotkey.ahk')])
        children.append(hotkeys)
        print('Desktop client started: SSH tunnel, hotkeys and PC microphone.', flush=True)
        retry_at = None
        voice_reported = False
        while not notice.changed():
            if tunnel.poll() is not None:
                if retry_at is None:
                    print('SSH tunnel disconnected; retrying in 15 seconds.', flush=True)
                    retry_at = time.monotonic() + 15
                elif time.monotonic() >= retry_at:
                    children.remove(tunnel)
                    tunnel = launch(command)
                    children.append(tunnel)
                    retry_at = None
            if voice.poll() is not None and not voice_reported:
                print('Voice client exited. Check desktop_client.log and restart the desktop client.', flush=True)
                voice_reported = True
            time.sleep(.5)
    finally:
        # Cooperative voice shutdown first, then only this supervisor's children.
        if children:
            ShutdownNotice.broadcast(STOP_FILE)
            time.sleep(1)
        for process in children:
            if process.poll() is None:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        lock.release()


if __name__ == '__main__':
    main()
