import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import comics
from press_style import art_bytes, check_palette, THEMES

class KitTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.r=Path(self.tmp.name);self.box=self.r/'in box';self.box.mkdir();self.work=self.r/'private work';self.book=self.box/'Odd Name — 雲.TXT';self.book.write_text('\n'.join(f'# Act {i}\n“🌊 & <wave> {i}.”\n\n'+('The open sea. '*44)+'End.' for i in range(4)),encoding='utf-8')
    def runkit(self,*args):
        a=comics.parser().parse_args(['--inbox',str(self.box),'--workspace',str(self.work),*args]);
        with contextlib.redirect_stdout(io.StringIO()):return comics.run(a)
    def test_noninteractive_must_ask_before_build(self):
        res=subprocess.run([sys.executable,'-I',str(ROOT/'comics.py'),'--workspace',str(self.work),'--demo'],stdin=subprocess.DEVNULL,capture_output=True,text=True);self.assertNotEqual(res.returncode,0);self.assertIn('whole book?',res.stderr);self.assertFalse(self.work.exists())
    def test_pilot_continuation_and_original_text(self):
        one=self.runkit('--scope','pilot');self.assertEqual(one['chapters_rendered'],3);old=Path(one['reader']);home=old.parents[2];before=old.read_bytes();board=home/'boards/c001.json';contents=board.read_bytes();review=home/'REVIEW.md';review.write_text('Human notes.');two=self.runkit('--scope','whole');self.assertEqual(two['chapters_rendered'],4);self.assertEqual(old.read_bytes(),before);self.assertEqual(review.read_text(),'Human notes.');self.assertEqual(board.read_bytes(),contents);self.assertTrue((Path(two['reader']).parent/'ch004.html').exists());self.assertNotIn(b'<wave>',before);self.assertTrue(two['source_text_verified']);self.assertEqual(self.runkit('--scope','whole')['reader'],two['reader'])
    def test_theme_assets_provider_and_key_free_rebuild(self):
        r=self.runkit('--scope','pilot','--pilot-count','1');home=Path(r['reader']).parents[2];original='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#3a7"/></svg>'; (home/'art/c001-p001.svg').write_text(original);r2=self.runkit('--scope','pilot','--pilot-count','1','--theme','rose');self.assertEqual(r2['supplied_illustrations'],1);self.assertEqual(r2['theme'],'rose');self.assertNotEqual(r2['reader'],r['reader']);self.assertTrue((Path(r2['reader']).parent/'art/c001-p001.svg').is_file());self.assertEqual(r2['external_calls_by_builder'],0)
    def test_ambiguous_book(self):
        (self.box/'other.txt').write_text('Another story.');
        with self.assertRaisesRegex(ValueError,'Which book'):self.runkit('--scope','pilot')
        self.assertTrue(self.runkit('--scope','pilot','--book',str(self.book))['source_text_verified'])
    def test_reference_discovery(self):
        (self.box/'a style reference.JPEG').write_bytes(b'not a valid image');r=self.runkit('--scope','pilot');self.assertEqual(r['references_detected'],1);self.assertTrue(r['source_text_verified'])
    def test_incomplete_board_rejected(self):
        r=self.runkit('--scope','pilot');f=Path(r['reader']).parents[2]/'boards/c001.json';b=json.loads(f.read_bytes());b['panels'].pop();f.write_text(json.dumps(b));
        with self.assertRaisesRegex(ValueError,'stops early'):self.runkit('--scope','pilot')
    def test_unmarked_novel_pilot_is_bounded(self):
        self.book.write_text('\n\n'.join(['A word in the river. '*80]*12),encoding='utf-8');r=self.runkit('--scope','pilot');self.assertLess(r['chapters_rendered'],r['chapters_detected']);self.assertTrue(r['warnings'])
    def test_demo_has_five_finished_local_plates(self):
        r=self.runkit('--demo','--scope','whole');self.assertEqual(r['supplied_illustrations'],5);self.assertEqual(r['local_fallback_panels'],0);self.assertEqual(len(list((Path(r['reader']).parent/'art').glob('*.svg'))),5)
    def test_asset_and_palette_validation(self):
        f=self.r/'bad.svg';f.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>not supported</script></svg>');
        with self.assertRaises(ValueError):art_bytes(f)
        f.write_text('<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.invalid/asset"/></svg>');
        with self.assertRaises(ValueError):art_bytes(f)
        with self.assertRaises(ValueError):check_palette(dict(THEMES['ocean'],ink=THEMES['ocean']['paper']))
        for colors in THEMES.values():check_palette(colors)
