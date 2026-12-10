import base64, importlib.util, io, json, os, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / '.github' / 'scan_secrets.py'
spec = importlib.util.spec_from_file_location('scan_secrets', SCAN)
scan = importlib.util.module_from_spec(spec); spec.loader.exec_module(scan)
FAKE = 'sk-' + 'a1b2c3d4' * 4          # built at runtime so this file holds no secret-looking literal
KNOWN = {'FLUX_KEY': 'Zq9' + 'X' * 20 + '7w'}


class ScanTests(unittest.TestCase):
    def test_pattern_and_clean_text(self):
        self.assertTrue(scan.scan_text('key ' + FAKE, 'f', {}))
        self.assertEqual(scan.scan_text('api_key = os.environ.get("X")\nBearer $TOKEN', 'f', {}), [])
    def test_known_value_raw_encoded_and_inside_nested_zip(self):
        v = KNOWN['FLUX_KEY']
        self.assertTrue(scan.scan_text('x ' + v, 'f', KNOWN))
        self.assertTrue(scan.scan_text(base64.b64encode(v.encode()).decode(), 'f', KNOWN))
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as z: z.writestr('a/b.txt', 'hello ' + v)
        outer = io.BytesIO()
        with zipfile.ZipFile(outer, 'w') as z: z.writestr('inner.zip', inner.getvalue())
        hits = scan.scan_bytes(outer.getvalue(), 'out.zip', KNOWN)
        self.assertTrue(any('inner.zip!a/b.txt' in w for _, w in hits))
    def test_diff_scans_added_lines_only(self):
        diff = f'+++ b/x.py\n-old {FAKE}\n+fine\n+++ b/y.py\n+bad {FAKE}\n'
        self.assertEqual([w for _, w in scan.scan_diff(diff, {})], ['y.py'])
    def test_summary_never_contains_the_secret(self):
        s = scan.summary(scan.scan_text(FAKE, 'f.txt', {}) + scan.scan_text(KNOWN['FLUX_KEY'], 'g', KNOWN))
        self.assertNotIn(FAKE, s); self.assertNotIn(KNOWN['FLUX_KEY'], s)
    def run_cli(self, *args, stdin='', env=None):
        e = dict(os.environ, HOME=tempfile.mkdtemp()); e.update(env or {})
        return subprocess.run([sys.executable, '-I', str(SCAN), *args], input=stdin, text=True, capture_output=True, env=e)
    def test_hook_blocks_with_exit_2_and_writes_flag(self):
        flag = Path(tempfile.mkdtemp()) / 'flag'
        r = self.run_cli('--hook', stdin=json.dumps({'tool_name': 'Write', 'tool_input': {'content': FAKE}}), env={'SCAN_FLAG': str(flag)})
        self.assertEqual(r.returncode, 2); self.assertIn('sk-style-key', flag.read_text()); self.assertNotIn(FAKE, r.stderr)
        ok = self.run_cli('--hook', stdin=json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}))
        self.assertEqual(ok.returncode, 0)
    def test_cli_paths_exit_codes_and_github_output(self):
        d = Path(tempfile.mkdtemp()); (d / 'a.txt').write_text('fine'); out = d / 'out.txt'
        self.assertEqual(self.run_cli(str(d)).returncode, 0)
        (d / 'b.txt').write_text(FAKE)
        r = self.run_cli(str(d), env={'GITHUB_OUTPUT': str(out)})
        self.assertEqual(r.returncode, 1); self.assertTrue(out.read_text().startswith('reason=sk-style-key'))


if __name__ == '__main__': unittest.main()
