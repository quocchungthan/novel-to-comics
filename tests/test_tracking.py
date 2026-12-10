import importlib.util, json, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
TRACK = Path(__file__).resolve().parents[1] / '.github' / 'tracking'
spec = importlib.util.spec_from_file_location('track_callback', TRACK / 'track_callback.py')
cb = importlib.util.module_from_spec(spec); spec.loader.exec_module(cb)
RUN = '11111111-1111-4111-8111-111111111111'
MAP = {'opus-slot': 'gpt-6.2-astra'}
T0 = datetime.now(timezone.utc)
class U:   # response usage, OpenAI shape
    prompt_tokens = 1000; completion_tokens = 200
    class prompt_tokens_details: cached_tokens = 400
class R: usage = U


class CallbackTests(unittest.TestCase):
    def kw(self, **extra):
        return {'model': 'SECRET-DEPLOYMENT', 'litellm_params': {'metadata': {'model_group': 'opus-slot'}}, **extra}
    def test_slot_is_mapped_and_deployment_name_never_recorded(self):
        ev = cb.build_event(self.kw(), R, T0, T0 + timedelta(milliseconds=50), True, RUN, MAP)
        self.assertEqual((ev['model'], ev['purpose'], ev['status']), ('gpt-6.2-astra', 'opus-slot', 'ok'))
        self.assertNotIn('SECRET', json.dumps(ev))
        self.assertEqual(ev['latency_ms'], 50)
    def test_cached_tokens_are_split_from_input(self):
        ev = cb.build_event(self.kw(), R, T0, T0, True, RUN, MAP)
        self.assertEqual((ev['input_tokens'], ev['output_tokens'], ev['cache_read_tokens']), (600, 200, 400))
    def test_unmapped_or_missing_slot_stays_a_slot_name(self):
        ev = cb.build_event(self.kw(), R, T0, T0, True, RUN, {})
        self.assertEqual(ev['model'], 'opus-slot')
        ev = cb.build_event({'model': 'SECRET-DEPLOYMENT'}, None, T0, T0, False, RUN, {})
        self.assertEqual((ev['model'], ev['status']), ('unknown-slot', 'error'))
        self.assertNotIn('SECRET', json.dumps(ev))
    def test_gateway_cost_only_when_positive(self):
        self.assertNotIn('gateway_cost_usd', cb.build_event(self.kw(response_cost=0.0), R, T0, T0, True, RUN, MAP))
        self.assertEqual(cb.build_event(self.kw(response_cost=0.01), R, T0, T0, True, RUN, MAP)['gateway_cost_usd'], 0.01)
    def test_writes_nothing_without_spool_and_never_raises(self):
        os.environ.pop('TRACK_SPOOL', None)
        cb.TrackCallback()._write(self.kw(), R, T0, T0, True)
        with tempfile.TemporaryDirectory() as d:
            os.environ.update(TRACK_SPOOL=str(Path(d) / 'nope' / 's.jsonl'), TRACK_RUN_ID=RUN)
            try: cb.TrackCallback()._write(self.kw(), R, T0, T0, True)   # unwritable path: must not raise
            finally: os.environ.pop('TRACK_SPOOL'); os.environ.pop('TRACK_RUN_ID')


class RunEventTests(unittest.TestCase):
    def test_start_then_finish_without_tracker_keeps_events_in_spool(self):
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('COMIC_TRACKER', 'TRACK_'))}
            env.update(RUNNER_TEMP=d, GITHUB_ENV=str(Path(d) / 'env'), ISSUE='3', GITHUB_SHA='abc123def456789', JOB_STATUS='failure')
            run = lambda a: subprocess.run([sys.executable, '-I', str(TRACK / 'run_event.py'), a], env=env, cwd=d, capture_output=True, text=True)
            self.assertEqual(run('start').returncode, 0)
            self.assertIn('TRACK_RUN_ID=', (Path(d) / 'env').read_text())
            env.update(dict(l.split('=', 1) for l in (Path(d) / 'env').read_text().split('\n') if '=' in l))
            self.assertEqual(run('finish').returncode, 0)
            evs = [json.loads(l) for l in (Path(d) / 'track-events.jsonl').read_text().splitlines()]
            runs = [e for e in evs if e['type'] == 'run']
            self.assertEqual([r['status'] for r in runs], ['running', 'error'])
            self.assertEqual(runs[0]['id'], runs[1]['id'])
if __name__ == '__main__':
    unittest.main()
