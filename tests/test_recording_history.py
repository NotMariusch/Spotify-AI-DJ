import json
import sys
import tempfile
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from recording_history import RecordingHistory, recording_keys
from test_personal_mix import track


class RecordingHistoryTests(unittest.TestCase):
    def test_selected_actual_and_isrc_aliases_survive_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'recordings.json'
            selected = dict(track('私は最強', 'Ado'), uri='spotify:track:Japanese', external_ids={'isrc': 'JPABC2200001'})
            actual = dict(track('I’m invincible', 'Ado'), uri='spotify:track:English', external_ids={'isrc': 'JPABC2200001'})
            history = RecordingHistory(path)
            history.record(selected, actual)
            restored = RecordingHistory.load(path)
            for candidate in (selected, actual, dict(actual, uri='spotify:track:AnotherAlbum', name='Another localized title')):
                self.assertTrue(recording_keys(candidate) & restored.recent)
            self.assertEqual(len(restored.entries), 1)
            self.assertIn(dict(artist='Ado', title='私は最強'), list(restored.labels.values()))

    def test_recent_window_is_per_start_not_per_alias(self):
        history = RecordingHistory()
        one = track('One')
        history.record(one, track('Alias'))
        for i in range(23):
            history.record(track(f'Other{i}'))
        self.assertTrue(recording_keys(one) & history.recent)
        history.record(track('Other24'))
        self.assertFalse(recording_keys(one) & history.recent)
        self.assertTrue(recording_keys(one) & history.known)

    def test_learned_alias_is_recent_when_a_linked_recording_is_played_again(self):
        history=RecordingHistory()
        japanese=dict(track('Japanese'),uri='spotify:track:Japanese')
        english=dict(track('English'),uri='spotify:track:English')
        another=dict(track('Another language'),uri='spotify:track:Another')
        history.record(japanese,english)
        for i in range(25):
            history.record(track(f'Other{i}'))
        history.record(english,another)
        self.assertTrue(recording_keys(japanese) & history.recent)
        self.assertTrue(recording_keys(japanese) & history.last)

    def test_migration_uses_confirmed_starts_and_prepared_alias_metadata_only(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            events = [dict(event='block_prepared', candidates=[dict(artist='Ado',title='私は最強',uri='spotify:track:Japanese')]),
                      dict(event='song_started', mode='ai', artist='Ado', title='I’m invincible',
                           uri='spotify:track:English', requested_uri='spotify:track:Japanese')]
            (directory/'dj_events.jsonl').write_text('\n'.join(json.dumps(e) for e in events)+'\nbad json',encoding='utf-8')
            history = RecordingHistory.load(directory/'recordings.json',directory)
            self.assertEqual(len(history.entries), 1)
            self.assertIn(('uri','spotify:track:Japanese'), history.known)
            self.assertIn(('uri','spotify:track:English'), history.known)
            self.assertIn(dict(artist='Ado',title='私は最強'), list(history.labels.values()))
            self.assertFalse((directory/'recordings.json').exists())
            history.record(track('New'))
            self.assertEqual(len(RecordingHistory.load(directory/'recordings.json').entries), 2)

    def test_invalid_file_is_preserved_and_recent_data_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'recordings.json'
            path.write_text('broken')
            history=RecordingHistory.load(path)
            history.record(track())
            self.assertEqual(path.read_text(),'broken')
            self.assertEqual(len(history.entries),1)

    def test_file_bound_keeps_latest_confirmations(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'recordings.json'
            history=RecordingHistory(path)
            from collections import deque
            history.entries=deque(maxlen=3)
            for i in range(5):
                history.record(track(str(i)))
            restored=RecordingHistory.load(path)
            self.assertEqual(len(restored.entries),3)
            self.assertIn(('uri','spotify:track:4'),restored.last)
            self.assertNotIn(('uri','spotify:track:0'),restored.known)
