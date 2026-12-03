import io
import sys
import wave
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import browser_voice as voice
import dj_server as server


def wav(seconds=1, rate=16000):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b'\0\0' * int(rate * seconds))
    return out.getvalue()


class BrowserVoiceTests(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()

    def post(self, payload=None, **kwargs):
        return self.client.post('/voice_transcribe?lang=de-DE',
                                data=wav() if payload is None else payload,
                                content_type='audio/wav', **kwargs)

    def test_in_memory_transcript_and_language(self):
        with patch.object(voice.sr.Recognizer, 'recognize_google', return_value='  play Fairy  ') as recognize:
            response = self.post()
        self.assertEqual(response.json, {'text': 'play Fairy'})
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(recognize.call_args.kwargs['language'], 'de-DE')
        self.assertEqual(recognize.call_args.args[0].sample_rate, 16000)

    def test_invalid_uploads_never_reach_google(self):
        with patch.object(voice.sr.Recognizer, 'recognize_google') as recognize:
            for payload in (b'junk', wav(.05), wav(31), wav(1, 8000), wav()[:-10]):
                self.assertEqual(self.post(payload).status_code, 400)
            self.assertEqual(self.post(b'x' * (voice.MAX_BYTES + 1)).status_code, 413)
            self.assertEqual(self.post(headers={'Origin': 'https://other.invalid'}).status_code, 403)
            self.assertEqual(self.client.post('/voice_transcribe', data=b'x', content_type='text/plain').status_code, 415)
            self.assertEqual(self.client.post('/voice_transcribe?lang=bad', data=wav(), content_type='audio/wav').status_code, 400)
            recognize.assert_not_called()

    def test_errors_release_gate_and_are_not_leaked(self):
        for error, status in ((voice.sr.UnknownValueError(), 422), (RuntimeError('secret'), 503)):
            with patch.object(voice.sr.Recognizer, 'recognize_google', side_effect=error):
                response = self.post()
            self.assertEqual(response.status_code, status)
            self.assertNotIn('secret', response.get_data(as_text=True))
            self.assertTrue(voice.gate.acquire(blocking=False))
            voice.gate.release()

    def test_concurrent_requests_rejected(self):
        voice.gate.acquire()
        try:
            self.assertEqual(self.post().status_code, 429)
        finally:
            voice.gate.release()

    def test_script_served(self):
        response = self.client.get('/browser_voice.js')
        self.assertEqual(response.status_code, 200)
        response.close()
