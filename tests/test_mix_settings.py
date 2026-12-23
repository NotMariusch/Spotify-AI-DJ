import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import mix_settings as settings
import dj_server as server


class MixSettingsTests(unittest.TestCase):
    def test_persistence_validation_and_corrupt_file_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'new' / 'mix.json'
            self.assertEqual(settings.get_level(path), 1)
            settings.set_level(2, path)
            self.assertEqual(settings.get_level(path), 2)
            for value in (True, '2', -1, 3, None, 1.5):
                with self.assertRaises(ValueError):
                    settings.set_level(value, path)
            self.assertEqual(settings.get_level(path), 2)
            for text in ('broken', '[]', '{"discovery_level": true}'):
                path.write_text(text)
                self.assertEqual(settings.get_level(path), 1)

    def test_each_level_reaches_expected_discovery_cadence(self):
        for level, period in enumerate((5, 3, 2)):
            history = [{'kind': 'discovery'}]
            for i in range(1, period + 1):
                kinds = settings.block_kinds(['favorites', 'recent', 'discovery'], history[-4:], level)
                self.assertEqual('discovery' in kinds, i == period)
                history.append({'kind': kinds[0]})

    def test_single_known_source_does_not_force_early_discovery(self):
        self.assertEqual(settings.block_kinds(['favorites', 'discovery'], [{'kind': 'favorites'}], 0), ['favorites'])
        self.assertEqual(settings.block_kinds(['discovery'], [{'kind': 'discovery'}], 0), ['discovery'])

    def test_failed_discovery_marker_spaces_attempts_without_relabeling_music(self):
        for level, period in enumerate((5, 3, 2)):
            history = [{'kind': 'favorites', 'discovery_attempted': True}]
            for i in range(1, period + 1):
                kinds = settings.block_kinds(['favorites', 'recent', 'discovery'], history[-4:], level)
                self.assertEqual(kinds == ['discovery'], i == period)
                if i < period:
                    self.assertNotIn('discovery', kinds)
                history.append({'kind': kinds[0]})

    def test_endpoint_persists_without_playback_commands_or_ai(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(settings, 'PATH', Path(folder) / 'mix.json'), \
             patch.object(server, 'send_command') as send:
            client = server.app.test_client()
            result = client.post('/discovery_level', json={'level': 0})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(settings.get_level(), 0)
            self.assertEqual(server.dashboard_state()['discovery_level'], 0)
            self.assertEqual(client.post('/discovery_level', json={'level': True}).status_code, 400)
            self.assertEqual(client.post('/discovery_level', json={'level': 2}, headers={'Origin': 'https://other.example'}).status_code, 403)
            self.assertEqual(settings.get_level(), 0)
            send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
