import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import dj_server as server


class RemoteDashboardTests(unittest.TestCase):
    def test_balance_works_through_one_https_proxy(self):
        with patch('ai_costs.set_balance') as save, patch('ai_costs.dashboard_costs', return_value={}):
            response = server.app.test_client().post('/ai_balance', json={'amount': '12.00'}, headers={
                'Origin': 'https://nuc.example.ts.net', 'X-Forwarded-Proto': 'https',
                'X-Forwarded-Host': 'nuc.example.ts.net'})
        self.assertEqual(response.status_code, 200)
        save.assert_called_once_with('12.00')

    def test_balance_rejects_foreign_origin_behind_proxy(self):
        with patch('ai_costs.set_balance') as save:
            response = server.app.test_client().post('/ai_balance', json={'amount': '12.00'}, headers={
                'Origin': 'https://foreign.example', 'X-Forwarded-Proto': 'https',
                'X-Forwarded-Host': 'nuc.example.ts.net'})
        self.assertEqual(response.status_code, 403)
        save.assert_not_called()

    def test_socketio_allows_tunnel_and_https_origin_but_rejects_foreign_site(self):
        engine = server.socketio.server.eio
        for scheme, host in [('http', '127.0.0.1:5002'), ('https', 'nuc.example.ts.net')]:
            env = {'wsgi.url_scheme': 'http', 'HTTP_HOST': host,
                   'HTTP_X_FORWARDED_PROTO': scheme, 'HTTP_X_FORWARDED_HOST': host}
            allowed = engine._cors_allowed_origins(env)
            self.assertIn(f'{scheme}://{host}', allowed)
            self.assertNotIn('https://foreign.example', allowed)

    def test_foreign_socketio_handshake_is_rejected(self):
        response = server.app.test_client().get('/socket.io/?EIO=4&transport=polling', headers={
            'Origin': 'https://foreign.example', 'X-Forwarded-Proto': 'https',
            'X-Forwarded-Host': 'nuc.example.ts.net'})
        self.assertEqual(response.status_code, 400)
