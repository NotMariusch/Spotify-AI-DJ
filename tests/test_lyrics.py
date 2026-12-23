import io
import json
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import lyrics
import dj_server as server


def track(**changes):
    return dict(uri='spotify:track:one', track_name='Test Song', artist_name='Test Artist',
                album_name='Test Album', duration_ms=120000, **changes)


def response(**changes):
    return dict(trackName='Test Song', artistName='Test Artist', duration=120,
                syncedLyrics='[00:10.00]First test line\n[00:20.00]Next test line', **changes)


class LyricsTests(unittest.TestCase):
    def test_parser_repeats_fraction_offsets_blank_lines_and_order(self):
        text = '[offset:+500]\n[ar:Test]\n[00:20.5][00:30.050]Repeat\n[00:10]First\n[00:15.00]\n[00:10]Translation'
        self.assertEqual(lyrics.parse_lrc(text, 120000), [
            dict(time_ms=9500, text='First\nTranslation'), dict(time_ms=14500, text=''),
            dict(time_ms=20000, text='Repeat'), dict(time_ms=29550, text='Repeat')])
        self.assertEqual(lyrics.parse_lrc(None, 1000), [])
        self.assertEqual(lyrics.parse_lrc('[99:99]Invalid\n[10:00]Too late', 1000), [])

    def test_parser_limits_untrusted_data(self):
        self.assertEqual(lyrics.parse_lrc('a' * (lyrics.MAX_BYTES + 1), 1000), [])
        self.assertEqual(lyrics.parse_lrc('[00:01]' + 'a' * 2000, 10000)[0]['text'], 'a' * 1000)

    def test_lookup_shared_cache_and_metadata_only_request(self):
        service = lyrics.LyricsService()
        with patch.object(lyrics, 'urlopen', return_value=io.BytesIO(json.dumps(response()).encode())) as fetch:
            first = service.get(track())
            self.assertEqual(first['status'], 'synced')
            self.assertEqual(service.get(track()), first)
        fetch.assert_called_once()
        req = fetch.call_args.args[0]
        self.assertIn('https://lrclib.net/api/get?', req.full_url)
        self.assertIn('duration=120.0', req.full_url)
        self.assertEqual(set(req.headers), {'User-agent', 'Accept'})

    def test_wrong_version_duration_or_artist_is_not_shown(self):
        for field, value in [('trackName', 'Test Song Live'), ('artistName', 'Other'), ('duration', 125)]:
            data = response()
            data[field] = value
            with self.subTest(field=field), patch.object(lyrics, 'urlopen', return_value=io.BytesIO(json.dumps(data).encode())):
                self.assertEqual(lyrics.LyricsService().get(track())['status'], 'not_found')

    def test_instrumental_unsynced_and_404_are_cached(self):
        for expected, data in [('instrumental', dict(response(), instrumental=True)),
                               ('unsynced', dict(response(), syncedLyrics=None, plainLyrics='Test'))]:
            with self.subTest(expected=expected), patch.object(lyrics, 'urlopen', return_value=io.BytesIO(json.dumps(data).encode())):
                self.assertEqual(lyrics.LyricsService().get(track())['status'], expected)
        service = lyrics.LyricsService()
        with patch.object(lyrics, 'urlopen', side_effect=HTTPError('url', 404, 'missing', {}, None)) as fetch:
            self.assertEqual(service.get(track())['status'], 'not_found')
            service.get(track())
            fetch.assert_called_once()

    def test_network_and_rate_limit_backoff_no_retry_storm(self):
        for error in [URLError('offline'), HTTPError('url', 429, 'limit', {'Retry-After': '120'}, None)]:
            service = lyrics.LyricsService()
            with patch.object(lyrics, 'urlopen', side_effect=error) as fetch:
                result = service.get(track())
                self.assertEqual(result['status'], 'error')
                self.assertGreaterEqual(result['retry_after'], 60)
                service.get(track())
                fetch.assert_called_once()

    def test_busy_fetch_does_not_block_second_client(self):
        service = lyrics.LyricsService()
        with service.gate, patch.object(lyrics, 'urlopen') as fetch:
            self.assertEqual(service.get(track())['status'], 'loading')
            fetch.assert_not_called()

    def test_endpoint_only_looks_up_current_track(self):
        with patch.object(server, 'state', dict(playback_progress=track())), \
             patch.object(server.lyrics_service, 'get', return_value=dict(status='synced', lines=[])) as fetch:
            client = server.app.test_client()
            self.assertEqual(client.get('/lyrics?uri=old').status_code, 409)
            fetch.assert_not_called()
            result = client.get('/lyrics?uri=spotify:track:one')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json['uri'], 'spotify:track:one')
            self.assertEqual(result.headers['Cache-Control'], 'no-store')
            fetch.assert_called_once_with(track())


if __name__ == '__main__':
    unittest.main()
