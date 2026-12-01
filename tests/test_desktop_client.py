import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import desktop_client as client
from dj_desktop import tunnel_command


class DesktopClientTests(unittest.TestCase):
    def test_standard_never_starts_service_even_with_legacy_flag(self):
        connection = Mock(connected=True)
        with patch.object(client, 'configuration', return_value={
                'url': 'http://127.0.0.1:5002', 'start_service_on_standard': True}), \
                patch.object(client, 'start_remote_service') as start, \
                patch('socketio.Client', return_value=connection):
            client.send_command('5')
        start.assert_not_called()
        connection.call.assert_called_once_with('command', {'cmd': '5'}, timeout=5)

    def test_failed_service_start_never_sends_music_command(self):
        with patch.object(client, 'configuration', return_value={
                'url': 'http://127.0.0.1:5002', 'start_service_on_standard': True}), \
                patch.object(client, 'start_remote_service', side_effect=RuntimeError), \
                patch('socketio.Client') as socket_client:
            with self.assertRaises(RuntimeError):
                client.send_command('start-dj')
        socket_client.assert_not_called()

    def test_start_hotkey_does_not_select_music(self):
        with patch.object(client, 'configuration', return_value={'url': 'http://127.0.0.1:5002'}), \
                patch.object(client, 'start_remote_service') as start, \
                patch('socketio.Client') as socket_client:
            client.send_command('start-dj')
        start.assert_called_once()
        socket_client.return_value.call.assert_called_once_with('command', {'cmd': 'start-dj'}, timeout=5)

    def test_start_is_scoped_and_waits_for_http_without_repeating_start(self):
        response = Mock(status=200)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.object(client.subprocess, 'run', return_value=Mock(returncode=0)) as run, \
                patch.object(client, 'urlopen', side_effect=[OSError, response]), \
                patch.object(client.time, 'sleep'):
            client.start_remote_service(dict(url='http://127.0.0.1:5002',
                                             ssh_target='user@host', ssh_key='key'))
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-1], 'sudo -n /usr/bin/systemctl start spotify-dj.service')

    def test_local_mode_keeps_file_transport(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(client, 'BASE_DIR', Path(folder)), \
                patch.object(client, 'configuration', return_value={}):
            client.send_command('skip')
            self.assertEqual((Path(folder) / 'data/dj_input.txt').read_text(), 'skip')

    def test_remote_command_uses_ack_and_disconnect(self):
        connection = Mock(connected=True)
        with patch.object(client, 'configuration', return_value={'url': 'http://127.0.0.1:5002'}), \
                patch('socketio.Client', return_value=connection):
            client.send_command('ai:Spiel Fairy')
        connection.call.assert_called_once_with('command', {'cmd': 'ai:Spiel Fairy'}, timeout=5)
        connection.disconnect.assert_called_once()

    def test_timeout_is_not_retried_or_written_locally(self):
        connection = Mock(connected=True)
        connection.call.side_effect = TimeoutError
        with tempfile.TemporaryDirectory() as folder, patch.object(client, 'BASE_DIR', Path(folder)), \
                patch.object(client, 'configuration', return_value={'url': 'http://127.0.0.1:5002'}), \
                patch('socketio.Client', return_value=connection):
            with self.assertRaises(TimeoutError):
                client.send_command('skip')
            self.assertFalse((Path(folder) / 'data/dj_input.txt').exists())
        connection.call.assert_called_once()
        connection.disconnect.assert_called_once()

    def test_remote_url_restricted_to_local_tunnel(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'client.json'
            with patch.object(client, 'CONFIG_PATH', config):
                for url in ('http://example.com:5001', 'http://127.0.0.1:5002/x',
                            'http://user@127.0.0.1:5002'):
                    config.write_text(json.dumps({'url': url}))
                    with self.assertRaises(ValueError):
                        client.configuration()

    def test_tunnel_checks_host_key_and_binds_only_loopback(self):
        args = tunnel_command(dict(url='http://127.0.0.1:5002', ssh_target='user@host', ssh_key='key'))
        self.assertIn('StrictHostKeyChecking=yes', args)
        self.assertIn('BatchMode=yes', args)
        self.assertIn('127.0.0.1:5002:127.0.0.1:5001', args)
        self.assertIn('ExitOnForwardFailure=yes', args)
