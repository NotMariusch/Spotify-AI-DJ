import contextlib
import io
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import personal_director as director
import spotify_dj as dj
from personal_mix import PersonalMix, identity
from test_personal_mix import track


def pool():
    value = PersonalMix()
    value.tracks = [track('Top', 'A'), track('Recent', 'B')]
    value.sources = {'short_term': {identity(value.tracks[0])}, 'recent': {identity(value.tracks[1])}}
    return value


def response(kind='recent', artist='B', title='Recent'):
    return dict(kind=kind, title='Ein neuer Abschnitt', intro='Weiter mit deiner Musik.',
                songs=[dict(artist=artist, title=title, based_on=0, reason='Ähnliche Energie.')])


class PersonalDirectorTests(unittest.TestCase):
    def setUp(self):
        # Planning expectations must not depend on the machine's saved Mix setting.
        self.enterContext(patch.object(director, 'get_level', return_value=1))

    def test_prepared_block_rechecks_tracks_played_since_planning(self):
        p, d = pool(), director.PersonalDirector()
        one, two = p.tracks
        d.queued = director.MusicBlock('favorites', 'Prepared', 'Prepared', [one, two])
        # The current block played this song after the next block was prepared.
        d.recent.append(identity(one))
        p.record_start(one)
        self.assertEqual(d.choose(p, lambda _: True), two)

    def test_stale_single_song_block_uses_fresh_pool_instead_of_repeating(self):
        p, d = pool(), director.PersonalDirector()
        one, two = p.tracks
        d.recent.append(identity(one))
        p.record_start(one)
        d.queued = director.MusicBlock('favorites', 'Stale', 'Stale', [one])
        self.assertEqual(d.choose(p, lambda _: True), two)
        self.assertIsNone(d.queued)

    def test_small_pool_relaxes_to_oldest_and_keeps_bans(self):
        p, d = pool(), director.PersonalDirector()
        third = track('Third', 'C')
        p.tracks.append(third)
        for t in p.tracks:
            d.recent.append(identity(t))
            p.record_start(t)
        self.assertEqual(d.choose(p, lambda _: True), p.tracks[0])
        self.assertEqual(d.choose(p, lambda t: t != p.tracks[0]), p.tracks[1])
        # A truly single-song allowed pool can still continue.
        self.assertEqual(d.choose(p, lambda t: t == third), third)

    def test_source_sample_does_not_hide_unplayed_songs_after_first_twelve(self):
        p = pool()
        p.tracks = [track(str(i), 'A') for i in range(20)]
        p.sources = {'short_term': {identity(t) for t in p.tracks}}
        recent = [identity(t) for t in p.tracks[:12]]
        evidence = director.history_snapshot(p, recent)
        eligible = [t['title'] for t in evidence if (t['artist'].lower(), t['title']) not in recent]
        self.assertEqual(eligible, [str(i) for i in range(12, 20)])

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_discovery_excludes_previously_played_song_outside_pool_and_recent(self):
        p = pool()
        old = track('Old discovery', 'C')
        p.record_start(old)
        for i in range(25):
            p.record_start(track(f'Later {i}', 'Other'))
        with patch.object(director, '_request_model', return_value=response('discovery', 'C', 'Old discovery')) as model, \
             patch.object(director, 'resolve_artists_to_ids', return_value=[('C', 'id')]), \
             patch.object(director, 'resolve_song_wishes', return_value=([('C', old)], [])):
            block = director.plan_personal_block(p, [], [], Mock(), lambda ts: ts, threading.Event())
        self.assertNotIn(old, block.tracks)
        self.assertEqual(block.kind, 'favorites')
        self.assertFalse(block.grounded)
        self.assertEqual(block.direction, '')
        model.assert_called_once()
        payload = json.loads(model.call_args.args[0])
        context = json.loads(payload['messages'][0]['content'])
        self.assertIn(list(identity(old)), context['played_song_keys'])

    def test_restored_discovery_block_cannot_replay_older_discovery(self):
        p, d = pool(), director.PersonalDirector()
        old = track('Old', 'C')
        p.record_start(old)
        p.record_start(p.tracks[0])
        d.queued = director.MusicBlock('discovery', 'Old', 'Old', [old])
        self.assertNotEqual(d.choose(p, lambda _: True), old)

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_empty_discovery_falls_back_without_retry_and_deduplicates_recordings(self):
        p = pool()
        p.tracks = [dict(track(str(i), 'A'), external_ids={'isrc': f'USABC{i // 2:07d}'}) for i in range(10)]
        p.sources = {'short_term': {identity(t) for t in p.tracks}}
        with patch.object(director, '_request_model', return_value=response('discovery', 'C', 'New')) as model, \
             patch.object(director, 'resolve_artists_to_ids', return_value=[('C', 'id')]), \
             patch.object(director, 'resolve_song_wishes', return_value=([], [])):
            block = director.plan_personal_block(p, [], [], Mock(), lambda ts: ts, threading.Event())
            self.assertEqual(len(block.tracks), 4)
            self.assertEqual(len({t['external_ids']['isrc'] for t in block.tracks}), 4)
            self.assertFalse(block.grounded)
            self.assertTrue(block.discovery_attempted)
            model.assert_called_once()
            # With all local identities excluded, preserve backoff/error handling.
            with self.assertRaises(director.RequestValidationError):
                director.plan_personal_block(p, [], [identity(t) for t in p.tracks],
                                            Mock(), lambda ts: ts, threading.Event())

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_repeated_discovery_misses_do_not_create_a_discovery_only_loop(self):
        from mix_settings import block_kinds
        for level, period in enumerate((5, 3, 2)):
            p, d = pool(), director.PersonalDirector()
            p.tracks = [track(f'Song {i}', f'Artist {i % 4}') for i in range(40)]
            keys = {identity(t) for t in p.tracks}
            p.sources = dict(short_term=keys, recent=keys)
            d.history.extend(dict(kind='favorites', title='Old', direction='') for _ in range(4))
            attempted_at = []
            def answer(raw, *args, **kwargs):
                context = json.loads(json.loads(raw)['messages'][0]['content'])
                kinds = context['allowed_kinds']
                if kinds == ['discovery']:
                    return response('discovery', 'Unresolved artist', 'Unresolved song')
                kind = next(k for k in kinds if k != 'discovery')
                item = context['evidence'][context['eligible_source_indices'][kind][0]]
                return response(kind, item['artist'], item['title'])
            with patch.object(director, 'get_level', return_value=level), \
                 patch.object(director, '_request_model', side_effect=answer) as model, \
                 patch.object(director, 'resolve_artists_to_ids', return_value=[]):
                for step in range(2 * period + 1):
                    block = director.plan_personal_block(p, list(d.history), list(d.recent),
                                                        Mock(), lambda ts: ts, threading.Event())
                    if block.discovery_attempted:
                        attempted_at.append(step)
                        self.assertNotEqual(block.kind, 'discovery')
                    d.queued = block
                    if d.active:
                        d.active.played = d.BLOCK_SIZE
                    chosen = d.choose(p, lambda _: True)
                    self.assertIsNotNone(chosen)
                    d.confirm(chosen)
                    p.record_start(chosen)
                self.assertEqual(attempted_at, [0, period, period * 2])
                self.assertEqual(model.call_count, 2 * period + 1)

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_discovery_diagnostics_correlate_rejections_outcome_and_fallback(self):
        p = pool()
        old = track('Played before', 'C')
        p.record_start(old)
        data = response('discovery', 'C', 'Played before')
        data['songs'].append(dict(artist='Unknown', title='Missing song', based_on=0, reason='Test'))
        with patch.object(director, '_request_model', return_value=data), \
             patch.object(director, 'resolve_artists_to_ids', return_value=[]), \
             patch.object(director.diagnostics, 'emit') as emit:
            block = director.plan_personal_block(p, [], [], Mock(), lambda ts: ts, threading.Event())
        rejected = [c.kwargs for c in emit.call_args_list if c.args[0] == 'block_candidate_rejected']
        self.assertEqual({r['reason'] for r in rejected}, {'recently_played', 'spotify_artist_unresolved'})
        self.assertEqual({r['title'] for r in rejected}, {'Played before', 'Missing song'})
        self.assertTrue(all(r['planning_id'] == block.planning_id for r in rejected))
        finished = next(c.kwargs for c in emit.call_args_list if c.args[0] == 'discovery_finished')
        self.assertEqual((finished['proposed'], finished['accepted'], finished['outcome']), (2, 0, 'no_usable_tracks'))
        self.assertEqual(finished['planning_id'], block.planning_id)
        self.assertTrue(block.discovery_attempted)

    def test_validation_rejections_explain_recent_duplicate_and_anchor_limit(self):
        evidence = [dict(artist=f'A{i}', title=f'T{i}', sources=['recent']) for i in range(3)]
        data = response('discovery', 'New', 'One')
        data['songs'] += [dict(data['songs'][0]),
                          dict(artist='New', title='Two', based_on=1, reason='Test'),
                          dict(artist='New', title='Three', based_on=2, reason='Test')]
        rejected = []
        director.validate_block(data, evidence, ['discovery'], [], rejections=rejected)
        self.assertEqual([r['reason'] for r in rejected], ['duplicate_proposal', 'anchor_limit'])
        rejected = []
        with self.assertRaises(director.RequestValidationError):
            director.validate_block(response(), director.history_snapshot(pool()), ['recent'],
                                    [identity(pool().tracks[1])], rejections=rejected)
        self.assertEqual(rejected[0]['reason'], 'recently_played')

    def test_discovery_history_is_filtered_before_anchor_and_artist_slots(self):
        evidence = [dict(artist=f'A{i}', title=f'T{i}', sources=['recent']) for i in range(3)]
        data=response('discovery','Old0','Heard0')
        data['songs'] += [dict(artist='Old1',title='Heard1',based_on=1,reason='Test'),
                          dict(artist='New',title='Fresh',based_on=2,reason='Test')]
        rejected=[]
        result=director.validate_block(data,evidence,['discovery'],[],rejections=rejected,
                                       historical={('old0','heard0'),('old1','heard1')})
        self.assertEqual([s.title for s in result[3]],['Fresh'])
        self.assertEqual([r['reason'] for r in rejected],['previously_played','previously_played'])

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_model_gets_readable_history_and_exact_valid_reference_enum(self):
        p=pool()
        p.record_start(track('Readable old discovery','Past Artist'))
        with patch.object(director,'_request_model',return_value=response()) as model:
            director.plan_personal_block(p,[],[],Mock(),lambda ts:ts,threading.Event())
        payload=json.loads(model.call_args.args[0])
        context=json.loads(payload['messages'][0]['content'])
        self.assertIn(dict(artist='Past Artist',title='Readable old discovery'),context['discovery_exclusions'])
        reference=payload['output_config']['format']['schema']['properties']['songs']['items']['properties']['based_on']
        self.assertEqual(reference['enum'],list(range(len(context['evidence']))))
        self.assertNotIn('maximum',reference)
        self.assertNotIn('enum',director.BLOCK_SCHEMA['properties']['songs']['items']['properties']['based_on'])

    def test_localized_recording_cannot_reappear_in_queued_or_local_block(self):
        p,d=pool(),director.PersonalDirector()
        selected=dict(track('私は最強','Ado'),uri='spotify:track:Japanese',external_ids={'isrc':'JPABC2200001'})
        actual=dict(track('I’m invincible','Ado'),uri='spotify:track:English',external_ids={'isrc':'JPABC2200001'})
        p.record_start(selected,actual)
        d.queued=director.MusicBlock('favorites','Alias','Alias',[actual])
        self.assertNotEqual(d.choose(p,lambda _:True),actual)
        d.queued=director.MusicBlock('discovery','Alias','Alias',[dict(actual,name='Other title',uri='spotify:track:OtherAlbum')])
        self.assertNotEqual(d.choose(p,lambda _:True)['artists'][0]['name'],'Ado')

    def test_more_gets_local_block_slot_despite_rotation_counts(self):
        p, d = pool(), director.PersonalDirector()
        d.preferences = {'a': dict(preference='more')}
        p.sources['short_term'].add(identity(p.tracks[1]))
        p.plays[identity(p.tracks[0])] = 5
        self.assertEqual(d.choose(p, lambda _: True), p.tracks[0])
        # A vote cannot bypass a ban or force the exact last track again.
        p.last_track = identity(p.tracks[0])
        self.assertEqual(d.choose(p, lambda _: True), p.tracks[1])
        p.last_track = None
        self.assertEqual(d.choose(p, lambda t: t != p.tracks[0]), p.tracks[1])

    def test_more_does_not_replace_prepared_ai_block_with_local_artist(self):
        p, d = pool(), director.PersonalDirector()
        d.preferences = {'a': dict(preference='more')}
        d.queued = director.MusicBlock('discovery', 'New', 'New', [track('Different rap', 'C')], grounded=True)
        self.assertEqual(d.choose(p, lambda _: True)['artists'][0]['name'], 'C')

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_failed_discovery_can_recover_with_known_source_without_extra_call(self):
        history = [dict(kind='favorites'), dict(kind='recent')]
        with patch.object(director, '_request_model', return_value=response()) as model:
            block = director.plan_personal_block(pool(), history, [], Mock(), lambda ts: ts,
                threading.Event(), validation_feedback='Kein passender Titel nach Spotify-Prüfung')
        context = json.loads(json.loads(model.call_args.args[0])['messages'][0]['content'])
        self.assertIn('recent', context['allowed_kinds'])
        self.assertIn('favorites', context['allowed_kinds'])
        self.assertEqual(len(context['discovery_exclusions']), len(pool().tracks))
        self.assertEqual(block.kind, 'recent')
        model.assert_called_once()
        payload = json.loads(model.call_args.args[0])
        schema = payload['output_config']['format']['schema']
        self.assertEqual(payload['output_config']['format']['type'], 'json_schema')
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['required']), {'kind', 'title', 'intro', 'direction', 'songs'})
        self.assertEqual(schema['properties']['songs']['items']['properties']['based_on']['type'], 'integer')

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_long_direction_does_not_discard_verified_songs_or_retry_model(self):
        data = response('discovery', 'C', 'New')
        data['direction'] = 'Druckvoller introspektiver Rap mit emotionalem Gewicht und melodischen Refrains ' * 3
        with patch.object(director, '_request_model', return_value=data) as model, \
             patch.object(director, 'resolve_artists_to_ids', return_value=[('C', 'id')]), \
             patch.object(director, 'resolve_song_wishes', return_value=([('C', track('New', 'C'))], [])) as resolve:
            block = director.plan_personal_block(pool(), [], [], Mock(), lambda ts: ts, threading.Event())
        self.assertEqual(len(block.direction), 80)
        self.assertTrue(block.direction.endswith('…'))
        self.assertEqual(block.tracks[0]['name'], 'New')
        model.assert_called_once()
        resolve.assert_called_once()

    def test_invalid_direction_types_still_rejected(self):
        for value in (None, [], {}, 123, '  '):
            data = response()
            data['direction'] = value
            with self.assertRaises(director.RequestValidationError):
                director.validate_block(data, director.history_snapshot(pool()), ['recent'], [])

    def test_validation_diagnostic_records_specific_reason(self):
        d = director.PersonalDirector()
        d.jobs.attempts = 1
        d.jobs.results.put((d.jobs.generation, None, director.RequestValidationError('Block ungültig: Testgrund')))
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'global'), \
             patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}), patch.object(dj.diagnostics, 'emit') as emit:
            dj.service_personal_director()
        self.assertEqual(emit.call_args.kwargs['detail'], 'Block ungültig: Testgrund')

    def test_next_block_preserves_queue_paid_job_and_feedback(self):
        p, d = pool(), director.PersonalDirector()
        first = d.choose(p, lambda _: True)
        d.confirm(first)
        next_track = track('Discovery', 'C')
        d.queued = director.MusicBlock('discovery', 'New', 'New', [next_track])
        d.preferences = {'a': {'preference': 'more'}}
        generation = d.jobs.generation
        cancelled = d.jobs.cancelled
        with patch.object(director.time, 'monotonic', return_value=100):
            self.assertTrue(d.next_block())
            self.assertFalse(d.next_block())
        self.assertEqual(d.jobs.generation, generation)
        self.assertFalse(cancelled.is_set())
        self.assertEqual(d.preferences, {'a': {'preference': 'more'}})
        self.assertEqual(d.choose(p, lambda _: True), next_track)
        d.confirm(next_track)
        self.assertEqual(d.active.kind, 'discovery')

    def test_next_block_without_queue_uses_other_local_source(self):
        p, d = pool(), director.PersonalDirector()
        first = d.choose(p, lambda _: True)
        d.confirm(first)
        self.assertEqual(d.active.kind, 'favorites')
        self.assertTrue(d.next_block())
        second = d.choose(p, lambda _: True)
        d.confirm(second)
        self.assertEqual(d.active.kind, 'recent')
        self.assertNotEqual(first, second)

    def test_next_block_command_requires_owned_standard_playback(self):
        d = director.PersonalDirector()
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'ai'), \
             patch.object(dj, 'now_playing', {'confirmed': True}), \
             patch.object(dj.tracker, 'control', True), patch.object(dj, 'play_global_mix') as play:
            self.assertFalse(dj.standard_next_block())
            play.assert_not_called()

    def test_next_block_clears_prepared_old_song_before_start(self):
        p, d = pool(), director.PersonalDirector()
        d.confirm(d.choose(p, lambda _: True))
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'global'), \
             patch.object(dj, 'now_playing', {'confirmed': True, 'preparation_attempted': True}), \
             patch.object(dj, '_prepared_next', {'old': True}), \
             patch.object(dj.tracker, 'control', True), patch.object(dj, 'play_global_mix', return_value=True) as play:
            self.assertTrue(dj.standard_next_block())
            self.assertIsNone(dj._prepared_next)
            self.assertFalse(dj.now_playing['preparation_attempted'])
            play.assert_called_once_with(interrupted=True)

    def test_feedback_is_temporary_invalidates_queue_and_is_idempotent(self):
        p, d = pool(), director.PersonalDirector()
        chosen = d.choose(p, lambda _: True)
        d.confirm(chosen)
        d.queued = director.MusicBlock('discovery', 'Old', 'Old', [track('Old')])
        generation = d.jobs.generation
        self.assertTrue(d.feedback(False, chosen))
        self.assertIsNone(d.queued)
        self.assertIsNone(d.proposal)
        self.assertEqual(d.active.played, d.BLOCK_SIZE)
        self.assertGreater(d.jobs.generation, generation)
        generation = d.jobs.generation
        self.assertFalse(d.feedback(False, chosen))
        self.assertEqual(d.jobs.generation, generation)
        self.assertTrue(d.feedback(True, chosen))
        self.assertEqual(d.preferences[identity(chosen)[0]]['preference'], 'more')
        d.reset()
        self.assertEqual(d.preferences, {})

    def test_less_prefers_other_artist_but_small_pool_does_not_stall(self):
        p, d = pool(), director.PersonalDirector()
        d.preferences = {'a': dict(preference='less')}
        self.assertEqual(d.select(p, lambda _: True, p.tracks)['artists'][0]['name'], 'B')
        self.assertEqual(d.select(p, lambda _: True, p.tracks[:1])['artists'][0]['name'], 'A')

    def test_standard_feedback_does_not_start_music_or_touch_ai(self):
        d = director.PersonalDirector()
        p = pool()
        chosen = d.choose(p, lambda _: True)
        d.confirm(chosen)
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'ai'), \
             patch.object(dj, 'status'), patch.object(dj, 'now_playing', {'confirmed': True}), \
             patch.object(dj, '_prepared_next', {'old': True}), patch.object(dj, 'sp') as sp, \
             patch.object(dj.tracker, 'control', True):
            self.assertFalse(dj.standard_feedback(False))
            self.assertEqual(d.preferences, {})
            with patch.object(dj, 'auto_mode', 'global'):
                self.assertTrue(dj.standard_feedback(False))
            self.assertIsNone(dj._prepared_next)
            self.assertTrue(dj.now_playing['confirmed'])
            sp.start_playback.assert_not_called()

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_planning_cadence_and_session_feedback_without_extra_calls(self):
        for history, kind in [([{'kind': 'favorites'}, {'kind': 'recent'}], 'discovery'),
                              ([{'kind': 'discovery'}, {'kind': 'favorites'}], 'recent')]:
            data = response(kind, 'C', 'New') if kind == 'discovery' else response()
            data['direction'] = 'Treibende Gitarren mit großen Refrains'
            preferences = [dict(artist='A', title='Top', preference='less', direction='Ruhiger Pop')]
            with patch.object(director, '_request_model', return_value=data) as model, \
                 patch.object(director, 'resolve_artists_to_ids', return_value=[('C', 'id')]), \
                 patch.object(director, 'resolve_song_wishes', return_value=([('C', track('New', 'C'))], [])):
                block = director.plan_personal_block(pool(), history, [], Mock(), lambda ts: ts,
                    threading.Event(), preferences=preferences)
            model.assert_called_once()
            context = json.loads(json.loads(model.call_args.args[0])['messages'][0]['content'])
            self.assertEqual(context['allowed_kinds'], [kind])
            self.assertEqual(context['session_feedback'], preferences)
            self.assertIn('KI-Richtung:', block.intro)
            self.assertEqual(block.direction, data['direction'])

    def test_discovery_uses_no_more_than_two_anchors(self):
        data = response('discovery')
        data['songs'] = [dict(artist=f'New{i}', title=f'New{i}', based_on=i, reason='Treibt mit verzerrten Gitarren') for i in range(3)]
        evidence = [dict(artist=f'A{i}', title=f'T{i}', sources=['recent']) for i in range(3)]
        result = director.validate_block(data, evidence, ['discovery'], [])
        self.assertEqual(len(result[3]), 2)

    def test_artist_rotation_downweights_recent_artists_without_changing_scores(self):
        p = pool()
        p.recent_artists.extend(['a', 'a'])
        with patch('personal_mix.random.choices', return_value=[p.tracks[1]]) as choose:
            p.choose(lambda _: True)
        self.assertEqual(choose.call_args.kwargs['weights'], [.2, 1])
        self.assertEqual(p.scores, {})

    def test_feedback_chat_aliases_are_standard_only(self):
        import dj_server
        with patch.dict(dj_server.state, mode='Standard'), patch.object(dj_server, 'send_command') as send:
            dj_server.handle_command({'cmd': 'Weniger davon!'})
            send.assert_called_once_with('feedback-less')
        with patch.dict(dj_server.state, mode='AI'), patch.object(dj_server, 'send_command') as send:
            dj_server.handle_command({'cmd': 'mehr davon'})
            send.assert_called_once_with('ai:mehr davon')

    def test_two_song_block_moves_on_without_filling_four_starts(self):
        p, d = pool(), director.PersonalDirector()
        d.queued = director.MusicBlock('discovery', 'Short', 'Short', [track('Bones', 'A'), track('Patrick', 'B')])
        first = d.choose(p, lambda _: True)
        d.confirm(first)
        d.queued = director.MusicBlock('recent', 'Next', 'Next', [track('Next', 'C')])
        second = d.choose(p, lambda _: True)
        self.assertNotEqual(identity(first), identity(second))
        d.confirm(second)
        self.assertEqual(d.choose(p, lambda _: True)['name'], 'Next')

    def test_artist_rotation_cannot_repeat_song_before_unplayed_alternatives(self):
        p, d = pool(), director.PersonalDirector()
        songs = [track('Phoenix', 'Fall Out Boy')] + [track(str(i), 'Ado') for i in range(4)]
        d.queued = director.MusicBlock('recent', 'Mix', 'Mix', songs)
        played = []
        for _ in range(4):
            chosen = d.choose(p, lambda _: True)
            played.append(identity(chosen))
            d.confirm(chosen)
            p.record_start(chosen)
        self.assertEqual(len(set(played)), 4)

    def test_same_recording_on_other_album_is_not_repeated(self):
        p, d = pool(), director.PersonalDirector()
        songs = [dict(track('One'), external_ids={'isrc': 'USABC0000001'}),
                 dict(track('Another title'), external_ids={'isrc': 'USABC0000001'})]
        d.queued = director.MusicBlock('discovery', 'Copies', 'Copies', songs)
        d.confirm(d.choose(p, lambda _: True))
        d.queued = director.MusicBlock('recent', 'Next', 'Next', [track('Next')])
        self.assertEqual(d.choose(p, lambda _: True)['name'], 'Next')

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_wrong_source_song_is_removed_without_new_model_call_or_false_intro(self):
        data = response()
        data['title'], data['intro'] = 'Nur A', 'Jetzt ausschließlich A.'
        data['songs'].append(dict(artist='A', title='Top', based_on=0, reason='Fits'))
        with patch.object(director, '_request_model', return_value=data) as model:
            block = director.plan_personal_block(pool(), [], [], Mock(), lambda ts: ts, threading.Event())
        model.assert_called_once()
        self.assertEqual([t['name'] for t in block.tracks], ['Recent'])
        self.assertEqual(block.title, 'Zuletzt bei dir: B')
        self.assertNotIn('ausschließlich', block.intro)
        payload = json.loads(model.call_args.args[0])
        self.assertEqual(json.loads(payload['messages'][0]['content'])['eligible_source_indices']['recent'], [1])

    def test_grounded_announcement_refreshes_after_ban_and_waits_for_confirmation(self):
        p, d = pool(), director.PersonalDirector()
        d.queued = director.MusicBlock('discovery', 'Stale', 'Stale',
                                      [track('One', 'A'), track('Two', 'B')], grounded=True)
        chosen = d.choose(p, lambda t: t['artists'][0]['name'] == 'B')
        self.assertIsNone(d.active)
        self.assertEqual(d.queued.heard, set())
        title, intro = d.confirm(chosen)
        self.assertEqual(title, 'Entdeckungen: B')
        self.assertIn('mit B.', intro)

    def test_long_presentation_text_is_shortened_without_losing_music(self):
        data = response()
        data['title'], data['intro'] = 'T' * 90, 'I' * 300
        data['songs'][0]['reason'] = 'R' * 200
        _, title, intro, songs = director.validate_block(data, director.history_snapshot(pool()), ['recent'], [])
        self.assertEqual((len(title), len(intro), len(songs)), (70, 220, 1))

    def test_validation_explains_source_and_index_errors(self):
        evidence = director.history_snapshot(pool())
        with self.assertRaisesRegex(director.RequestValidationError, 'gewählten Quelle'):
            director.validate_block(response('favorites'), evidence, ['favorites'], [])
        data = response()
        data['songs'][0]['based_on'] = True
        with self.assertRaisesRegex(director.RequestValidationError, 'Index von 0 bis 1'):
            director.validate_block(data, evidence, ['recent'], [])

    def test_excess_artists_are_limited_without_discarding_valid_songs(self):
        data = response('discovery')
        data['songs'] = [dict(artist=f'New{i}', title=f'Song{i}', based_on=0, reason='Ähnliche Energie') for i in range(6)]
        result = director.validate_block(data, director.history_snapshot(pool()), ['discovery'], [])
        self.assertEqual(len(result[3]), 4)

    def test_snapshot_retains_sources_beyond_source_sampling_cutoff(self):
        p = pool()
        extra = [track(str(i), 'C') for i in range(15)]
        p.tracks = extra + p.tracks
        p.sources['recent'] = {identity(t) for t in p.tracks}
        snapshot = director.history_snapshot(p)
        top = next(t for t in snapshot if t['title'] == 'Top')
        self.assertIn('recent', top['sources'])

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_next_attempt_receives_feedback_without_an_extra_model_call(self):
        with patch.object(director, '_request_model', return_value=response()) as model:
            director.plan_personal_block(pool(), [], [], Mock(), lambda ts: ts,
                                        threading.Event(), 'Song 1: Quelle falsch.')
        model.assert_called_once()
        payload = json.loads(model.call_args.args[0])
        context = json.loads(payload['messages'][0]['content'])
        self.assertEqual(context['previous_validation_error'], 'Song 1: Quelle falsch.')

    def test_exhaustion_reports_no_further_automatic_attempt(self):
        d = director.PersonalDirector()
        d.jobs.attempts = d.jobs.MAX_ATTEMPTS
        d.jobs.results.put((d.jobs.generation, None, director.RequestValidationError('Song 1: Quelle falsch.')))
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'global'), \
                patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}), contextlib.redirect_stdout(io.StringIO()) as output:
            dj.service_personal_director()
        self.assertIn('Song 1: Quelle falsch.', output.getvalue())
        self.assertIn('Automatische Planung beendet', output.getvalue())
        self.assertNotIn('Frühestens', output.getvalue())
        self.assertFalse(d.jobs.can_start(0, now=float('inf')))

    def test_start_failure_reports_expected_and_actual_without_extra_requests(self):
        sp = Mock()
        sp.current_playback.return_value = dict(item=track('Wrong', 'Other'), is_playing=True,
                                               device=dict(id='pc'), context=dict(uri='spotify:album:Album'), progress_ms=0)
        with patch.object(dj, 'sp', sp), patch.object(dj, 'DEBUG_MODE', False), \
                patch.object(dj.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()) as output:
            result = dj.safe_play(_device_id='pc', _expected_title='Artist — Wanted',
                                 context_uri='spotify:album:Album', offset={'uri': 'spotify:track:Wanted'}, position_ms=0)
        self.assertIsNone(result)
        self.assertIn('Artist — Wanted', output.getvalue())
        self.assertIn('Other — Wrong', output.getvalue())
        self.assertEqual(sp.current_playback.call_count, 4)
        sp.start_playback.assert_called_once_with(device_id='pc', context_uri='spotify:album:Album',
                                                offset={'uri': 'spotify:track:Wanted'}, position_ms=0)

    def test_blocks_change_only_after_confirmed_starts(self):
        p, d = pool(), director.PersonalDirector()
        p.tracks = [track(str(i), 'A') for i in range(4)]
        p.sources = {'short_term': {identity(t) for t in p.tracks}}
        first = d.choose(p, lambda _: True)
        self.assertIsNone(d.active)  # Request/failure is not playback.
        self.assertIsNone(d.confirm(track('Wrong')))
        self.assertEqual(d.confirm(first)[0], 'Deine Favoriten')
        self.assertIsNone(d.confirm(first))  # No duplicate counting/announcement.
        self.assertEqual(d.active.played, 1)
        d.queued = director.MusicBlock('discovery', 'Neues', 'Entdecken wir Musik.', [track('New', 'C')])
        for _ in range(3):
            chosen = d.choose(p, lambda _: True)
            self.assertFalse(director.recording_keys(chosen) & d.active.heard)
            self.assertIsNone(d.confirm(chosen))
        chosen = d.choose(p, lambda _: True)
        self.assertEqual(chosen['name'], 'New')
        self.assertEqual(d.confirm(chosen)[0], 'Neues')
        self.assertIsNone(d.queued)

    def test_banned_queued_block_falls_back_and_reset_discards_proposal(self):
        p, d = pool(), director.PersonalDirector()
        d.queued = director.MusicBlock('discovery', 'X', 'X', [track('Blocked')])
        chosen = d.choose(p, lambda t: t['name'] != 'Blocked')
        self.assertNotEqual(chosen['name'], 'Blocked')
        self.assertIsNone(d.queued)
        d.reset()
        self.assertIsNone(d.confirm(chosen))

    def test_snapshot_is_bounded_text_with_source_membership(self):
        p = pool()
        p.tracks += [track(str(i), str(i)) for i in range(100)]
        p.sources['long_term'] = {identity(t) for t in p.tracks}
        evidence = director.history_snapshot(p)
        self.assertLessEqual(len(evidence), 48)
        self.assertEqual(set(evidence[0]), {'artist', 'title', 'sources'})
        self.assertIn('short_term', evidence[0]['sources'])
        self.assertNotIn('spotify:', json.dumps(evidence))

    def test_validation_rejects_wrong_source_invalid_anchor_and_known_discovery(self):
        evidence = director.history_snapshot(pool())
        cases = [response('favorites'), response('discovery'), response()]
        cases[2]['songs'][0]['based_on'] = 99
        for data in cases:
            with self.subTest(data=data), self.assertRaises(director.RequestValidationError):
                director.validate_block(data, evidence, ['favorites', 'recent', 'discovery'], [])
        with self.assertRaises(director.RequestValidationError):
            director.validate_block(response(), evidence, ['recent'], [identity(track('Recent', 'B'))])

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_recent_block_uses_actual_history_without_spotify_search(self):
        connect = Mock()
        with patch.object(director, '_request_model', return_value=response()) as model:
            block = director.plan_personal_block(pool(), [], [], connect, lambda ts: ts, threading.Event())
        self.assertEqual([t['name'] for t in block.tracks], ['Recent'])
        connect.assert_not_called()
        payload = json.loads(model.call_args.args[0])
        self.assertIn('based_on', payload['system'])

    @patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'})
    def test_discoveries_require_spotify_resolution_and_exclude_history(self):
        with patch.object(director, '_request_model', return_value=response('discovery', 'C', 'New')), \
                patch.object(director, 'resolve_artists_to_ids', return_value=[('C', 'id')]), \
                patch.object(director, 'resolve_song_wishes', return_value=(
                    [('C', track('New', 'C')), ('A', track('Top', 'A'))], [])) as resolve:
            block = director.plan_personal_block(pool(), [], [], Mock(), lambda ts: ts, threading.Event())
        self.assertEqual([t['name'] for t in block.tracks], ['New'])
        resolve.assert_called_once()

    def test_late_worker_result_is_discarded_after_mode_reset(self):
        d = director.PersonalDirector()
        old = d.jobs.generation
        d.reset()
        d.jobs.results.put((old, director.MusicBlock('recent', 'Old', 'Old', []), None))
        self.assertIsNone(d.jobs.poll())

    def test_background_failure_keeps_active_pool_and_applies_backoff(self):
        d = director.PersonalDirector()
        d.active = director.MusicBlock('favorites', 'Keep', 'Keep', pool().tracks)
        d.jobs.attempts = 1
        d.jobs.results.put((d.jobs.generation, None, dj.RateLimitError(120)))
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'auto_mode', 'global'), \
                patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}), contextlib.redirect_stdout(io.StringIO()) as output:
            dj.service_personal_director()
        self.assertIn('Rate-Limit', output.getvalue())
        self.assertEqual(d.active.title, 'Keep')
        self.assertFalse(d.jobs.can_start(0))

    def test_worker_is_nonblocking_and_bans_checked_when_result_arrives(self):
        d = director.PersonalDirector()
        entered, release = threading.Event(), threading.Event()
        def plan(*args):
            entered.set()
            release.wait(2)
            return director.MusicBlock('discovery', 'Ready', 'Ready', [track('New', 'C')])
        with patch.object(dj, 'personal_director', d), patch.object(dj, 'personal_mix', pool()), \
                patch.object(dj, 'auto_mode', 'global'), patch.object(dj, 'tracker', Mock(control=True)), \
                patch.object(dj, 'now_playing', dict(confirmed=True, playing=True)), \
                patch.object(dj, '_rate_limit_until', 0), patch.object(dj, 'plan_personal_block', side_effect=plan), \
                patch.object(dj, 'personal_track_allowed', return_value=True) as allowed, \
                patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-only'}), contextlib.redirect_stdout(io.StringIO()):
            try:
                dj.service_personal_director()
                self.assertTrue(entered.wait(1))
                self.assertIsNone(d.queued)
                release.set()
                d.jobs.thread.join(2)
                allowed.return_value = False
                dj.service_personal_director()
                self.assertIsNone(d.queued)
            finally:
                release.set()
                d.jobs.thread.join(2)
