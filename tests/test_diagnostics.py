import concurrent.futures
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import diagnostics
import ai_costs


class DiagnosticTests(unittest.TestCase):
    def tearDown(self):
        diagnostics.close()

    def test_request_failure_keeps_cost_without_logging_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            diagnostics.configure(folder)
            @diagnostics.model_request
            def request(payload, key, **kwargs):
                diagnostics.attempt(2)
                ai_costs.record(dict(model='claude-sonnet-4-6', usage=dict(input_tokens=1000, output_tokens=0)))
                raise ValueError('secret response')
            with self.assertRaises(ValueError):
                request('secret prompt', 'secret key', stage='Test')
            diagnostics.close()
            text = (Path(folder) / 'dj_events.jsonl').read_text(encoding='utf-8')
            self.assertNotIn('secret', text)
            end = json.loads(text.splitlines()[-1])
            self.assertEqual(end['outcome'], 'error')
            self.assertEqual(end['attempts'], 2)
            self.assertAlmostEqual(end['cost_usd'], .003)

    def test_concurrent_requests_have_separate_ids_and_unknown_cost(self):
        with tempfile.TemporaryDirectory() as folder:
            diagnostics.configure(folder)
            @diagnostics.model_request
            def request():
                diagnostics.attempt(1)
                diagnostics.response_cost(None)
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda _: request(), range(16)))
            diagnostics.close()
            events = [json.loads(line) for line in (Path(folder) / 'dj_events.jsonl').read_text().splitlines()]
            ends = [e for e in events if e['event'] == 'ai_finished']
            self.assertEqual(len({e['request_id'] for e in ends}), 16)
            self.assertTrue(all(e['unknown_cost'] for e in ends))

    def test_rotation_and_unwritable_location_do_not_break_playback(self):
        with tempfile.TemporaryDirectory() as folder:
            diagnostics.configure(folder, max_bytes=1024, backups=2)
            for _ in range(100):
                diagnostics.emit('song_started', title='a' * 400)
            diagnostics.close()
            files = list(Path(folder).glob('dj_events.jsonl*'))
            self.assertEqual(len(files), 3)
            self.assertTrue(all(p.stat().st_size <= 1024 for p in files))
            diagnostics.configure(files[0])  # A file cannot be used as a directory.
            diagnostics.emit('song_started', title='still works')


if __name__ == '__main__':
    unittest.main()
