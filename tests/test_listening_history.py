import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import listening_history as history
import spotify_dj as dj
import dj_server as server
from personal_director import PersonalDirector
from test_personal_mix import track


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.path = Path(self.folder.name) / 'data/history.json'
        self.stack.enter_context(patch.object(history, 'PATH', self.path))
        self.song = track('a' * 22, 'Artist')

    def test_bounded_history_preserves_replays_and_survives_reload(self):
        self.assertEqual(history.read(), [])
        for _ in range(105):
            history.record(self.song, 'Artist', 'global')
        rows = history.read()
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({r['id'] for r in rows}), 100)
        self.assertEqual(history.find(rows[-1]['id']), rows[-1])
        self.assertEqual(server.app.test_client().get('/history').json['tracks'][0], rows[-1])

    def test_corruption_and_write_failure_do_not_interrupt_playback(self):
        self.path.parent.mkdir()
        self.path.write_text('broken')
        self.assertEqual(history.read(), [])
        with patch.object(history, 'write_json_atomic', side_effect=OSError):
            history.record(self.song, 'Artist', 'global')
        history.record(self.song, 'Artist', 'global')
        self.assertEqual(len(history.read()), 1)

    def test_unconfirmed_start_is_not_recorded(self):
        with patch.object(dj, 'safe_play', return_value=None), patch.object(dj, 'tracker', Mock()), \
             patch.object(dj, '_prepared_next', None):
            self.assertFalse(dj.start_selected('Artist', 'global', self.song, False))
        self.assertEqual(history.read(), [])

    def test_confirmed_ai_replay_keeps_pending_requests(self):
        queue = [('Artist', self.song)]
        with patch.object(dj, 'safe_play', return_value={'item': self.song}), \
             patch.object(dj, 'tracker', Mock()), patch.object(dj, 'ai_session', Mock()), \
             patch.object(dj, 'ai_song_queue', queue), patch.object(dj, 'ai_request_plan', None), \
             patch.object(dj, '_prepared_next', None), patch.object(dj, 'publish_progress'), \
             patch.object(dj, 'status'), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(dj.start_selected('Artist', 'ai', self.song, True, replay=True))
        self.assertEqual(queue, [('Artist', self.song)])
        self.assertEqual(len(history.read()), 1)

    def test_replay_uses_spotify_metadata_preserves_director_and_mode(self):
        history.record(self.song, 'Artist', 'global')
        entry = history.read()[0]
        director = PersonalDirector()
        queued = director.queued = Mock()
        with patch.object(dj, 'sp', Mock(track=Mock(return_value=self.song))), \
             patch.object(dj, 'personal_director', director), patch.object(dj, 'auto_mode', 'ai'), \
             patch.object(dj, '_prepared_next', {'old': True}), patch.object(dj, '_pending_selection', None), \
             patch.object(dj, 'tracker', Mock()), patch.object(dj, 'now_playing', {}), \
             patch.object(dj, 'personal_track_allowed', return_value=True), \
             patch.object(dj, 'start_selected', return_value=True) as start:
            self.assertTrue(dj.replay_history(entry['id']))
            start.assert_called_once_with('Artist', 'ai', self.song, True, replay=True)
            self.assertIs(director.queued, queued)
            self.assertEqual(dj.auto_mode, 'ai')
            self.assertIsNone(dj._prepared_next)
            start.reset_mock()
            dj.personal_track_allowed.return_value = False
            with patch.object(dj, 'status'):
                self.assertFalse(dj.replay_history(entry['id']))
                self.assertFalse(dj.replay_history('expired'))
            start.assert_not_called()

    def test_server_only_accepts_existing_history_ids(self):
        history.record(self.song, 'Artist', 'global')
        entry = history.read()[0]
        with patch.object(server, 'KEEP_DASHBOARD', False), \
             patch.object(server, 'shutdown_requested', Mock(is_set=lambda: False)), \
             patch.object(server, 'send_command') as send:
            server.handle_command({'cmd': 'history-play:' + entry['id']})
            send.assert_called_once_with('history-play:' + entry['id'])
            send.reset_mock()
            for value in ('missing', 'b' * 32, 'evil\nai:request'):
                server.handle_command({'cmd': 'history-play:' + value})
            send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
