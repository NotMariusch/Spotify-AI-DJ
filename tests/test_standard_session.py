import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from standard_session import SessionStore
from personal_director import PersonalDirector, MusicBlock
from mix_settings import block_kinds
from personal_mix import PersonalMix, identity
from test_personal_mix import track
import spotify_dj as dj


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'data/session.json'
        self.store = SessionStore(self.path)
        self.director, self.pool = PersonalDirector(), PersonalMix()
        self.one, self.two, self.three = track('One', 'A'), track('Two', 'B'), track('Three', 'C')
        self.director.queued = MusicBlock('discovery', 'Rock', 'Rock intro', [self.one, self.two],
                                          direction='Lauter Gitarrenrock')
        chosen = self.director.choose(self.pool, lambda t: t == self.one)
        self.director.confirm(chosen)
        self.pool.record_start(chosen)
        self.director.preferences = {'a': dict(artist='A', title='One', preference='more', direction='Rock')}
        self.director.queued = MusicBlock('discovery', 'Next', 'Next intro', [self.three])

    def test_roundtrip_keeps_blocks_rotation_and_feedback_without_replaying_song(self):
        self.assertTrue(self.store.save(self.director, self.pool))
        restored, pool = PersonalDirector(), PersonalMix()
        self.assertTrue(self.store.restore(restored, pool))
        self.assertEqual(restored.active.direction, 'Lauter Gitarrenrock')
        self.assertEqual(restored.active.block_id, self.director.active.block_id)
        self.assertEqual(restored.queued.block_id, self.director.queued.block_id)
        self.assertEqual(restored.active.played, 1)
        self.assertEqual(restored.preferences, self.director.preferences)
        self.assertEqual(list(restored.history), list(self.director.history))
        self.assertEqual(pool.plays, self.pool.plays)
        self.assertEqual(pool.last_track, identity(self.one))
        self.assertEqual(restored.recent, self.director.recent)
        self.assertIsNone(restored.current_track)
        self.assertIsNone(restored.proposal)
        self.assertIsNone(restored.jobs.thread)
        self.assertEqual(restored.choose(pool, lambda _: True), self.two)
        restored.confirm(self.two)
        self.assertEqual(restored.choose(pool, lambda _: True), self.three)

    def test_current_bans_filter_restored_blocks(self):
        self.store.save(self.director, self.pool)
        restored, pool = PersonalDirector(), PersonalMix()
        self.store.restore(restored, pool)
        self.assertEqual(restored.choose(pool, lambda t: t != self.two), self.three)

    def test_standard_restore_preserves_newer_shared_ai_recording_history(self):
        self.store.save(self.director,self.pool)
        actual=dict(self.two,name='Localized Two',uri='spotify:track:Localized')
        self.pool.record_start(self.two,actual)
        restored=PersonalDirector()
        self.assertTrue(self.store.restore(restored,self.pool))
        self.assertTrue(self.pool.recently_played(actual))
        self.assertTrue(self.pool.recently_played(self.two))
        self.assertEqual(restored.choose(self.pool,lambda _:True),self.three)

    def test_discovery_retry_spacing_survives_queued_block_and_history_restore(self):
        self.director.active.played = self.director.BLOCK_SIZE
        self.director.queued = MusicBlock('favorites', 'Fallback', 'Local', [self.three],
                                          discovery_attempted=True, planning_id='a' * 32)
        self.store.save(self.director, self.pool)
        restored, pool = PersonalDirector(), PersonalMix()
        self.assertTrue(self.store.restore(restored, pool))
        self.assertTrue(restored.queued.discovery_attempted)
        self.assertEqual(restored.queued.planning_id, 'a' * 32)
        chosen = restored.choose(pool, lambda _: True)
        # A proposed/failed start must not consume the discovery cadence.
        self.assertFalse(restored.history[-1].get('discovery_attempted', False))
        self.assertIsNone(restored.confirm(self.one))
        restored.confirm(chosen)
        self.assertTrue(restored.history[-1]['discovery_attempted'])
        self.store.save(restored, pool)
        again = PersonalDirector()
        self.assertTrue(self.store.restore(again, PersonalMix()))
        for i in range(1, 6):
            kinds = block_kinds(['favorites', 'recent', 'discovery'], list(again.history), 0)
            self.assertEqual(kinds == ['discovery'], i == 5)
            again.history.append(dict(kind=kinds[0], title='Test', direction=''))

    def test_invalid_discovery_marker_does_not_replace_valid_state(self):
        self.store.save(self.director, self.pool)
        original = json.loads(self.path.read_text())
        for target in ('history', 'queued'):
            data = copy.deepcopy(original)
            if target == 'history':
                data['history'][0]['discovery_attempted'] = 'true'
            else:
                data['queued']['discovery_attempted'] = 1
            self.path.write_text(json.dumps(data))
            restored, pool = PersonalDirector(), PersonalMix()
            self.assertFalse(self.store.restore(restored, pool))
            self.assertIsNone(restored.active)
            self.assertEqual(pool.plays, {})

    def test_legacy_checkpoint_keeps_played_discovery_exclusions(self):
        self.store.save(self.director, self.pool)
        data = json.loads(self.path.read_text())
        data['active'].pop('block_id')
        data['queued'].pop('block_id')
        for b in (data['active'], data['queued']):
            b.pop('discovery_attempted')
            b.pop('planning_id')
        for h in data['history']:
            h.pop('discovery_attempted', None)
        self.path.write_text(json.dumps(data))
        restored, pool = PersonalDirector(), PersonalMix()
        self.assertTrue(self.store.restore(restored, pool))
        self.assertEqual(len(restored.active.block_id), 32)
        restored.active = None
        restored.queued = MusicBlock('discovery', 'Stale', 'Stale', [self.one, self.three])
        self.assertEqual(restored.choose(pool, lambda _: True), self.three)

    def test_corrupt_checkpoint_never_partially_mutates_state(self):
        self.store.save(self.director, self.pool)
        data = json.loads(self.path.read_text())
        data['last_track'] = 123
        self.path.write_text(json.dumps(data))
        restored, pool = PersonalDirector(), PersonalMix()
        self.assertFalse(self.store.restore(restored, pool))
        self.assertIsNone(restored.active)
        self.assertEqual(pool.plays, {})
        self.path.write_text('broken')
        self.assertFalse(self.store.restore(restored, pool))

    def test_failed_or_idle_save_preserves_previous_checkpoint(self):
        self.store.save(self.director, self.pool)
        previous = self.path.read_bytes()
        self.assertFalse(self.store.save(PersonalDirector(), PersonalMix()))
        with patch('standard_session.write_json_atomic', side_effect=OSError):
            self.assertFalse(self.store.save(self.director, self.pool))
        self.assertEqual(self.path.read_bytes(), previous)

    def test_restore_does_not_take_control_or_start_spotify(self):
        self.store.save(self.director, self.pool)
        with patch.object(dj, '_standard_store', self.store), \
             patch.object(dj, 'personal_director', PersonalDirector()), \
             patch.object(dj, 'personal_mix', PersonalMix()), \
             patch.object(dj, 'sp', Mock()) as spotify, \
             patch.object(dj, 'tracker', Mock(control=False)) as tracker, \
             patch.object(dj, 'now_playing', {}), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(dj.restore_standard_session())
            self.assertFalse(tracker.control)
            self.assertEqual(dj.now_playing, {})
            self.assertEqual(spotify.mock_calls, [])

    def test_ai_mode_does_not_overwrite_standard_checkpoint(self):
        self.store.save(self.director, self.pool)
        previous = self.path.read_bytes()
        with patch.object(dj, '_standard_store', self.store), patch.object(dj, 'auto_mode', 'ai'), \
             patch.object(dj, 'personal_director', PersonalDirector()), patch.object(dj, 'personal_mix', PersonalMix()):
            dj.save_standard_session()
        self.assertEqual(self.path.read_bytes(), previous)


if __name__ == '__main__':
    unittest.main()
