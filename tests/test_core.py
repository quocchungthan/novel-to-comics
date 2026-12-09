import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics';sys.path.insert(0,str(ROOT))
import comics
if __package__:
    from .test_quality import direct_fixture, attest_fixture
else:
    from test_quality import direct_fixture, attest_fixture
from press_style import art_bytes, check_palette, THEMES

class KitTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.r=Path(self.tmp.name).resolve();self.box=self.r/'in box';self.box.mkdir();self.work=self.r/'private work';self.book=self.box/'Odd Name — 雲.TXT';self.book.write_text('\n'.join(f'# Act {i}\n“🌊 & <wave> {i}.”\n\n'+('The open sea. '*44)+'End.' for i in range(4)),encoding='utf-8')
    def runkit(self,*args):
        a=comics.parser().parse_args(['--inbox',str(self.box),'--workspace',str(self.work),*args]);
        with contextlib.redirect_stdout(io.StringIO()):return comics.run(a)
    def draw(self,report,limit=None):
        direct_fixture(report, 'A green round buoy breaks through the white crest of a wave.')
        queue=json.loads(Path(report['art_queue']).read_bytes())
        for task in queue['missing'][:limit]:
            Path(task['suggested_output']).write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#3a7"/></svg>')
        return queue
    def reviewed(self,*args):
        pending=self.runkit(*args);self.assertEqual(pending['status'],'needs_visual_review');attest_fixture(pending)
        return self.runkit(*args)
    def cli(self,cwd,*args):
        return subprocess.run([sys.executable,'-B','-I',str(ROOT/'comics.py'),*args],cwd=cwd,stdin=subprocess.DEVNULL,capture_output=True,text=True)
    def test_noninteractive_must_ask_before_build(self):
        res=self.cli(self.r,'--workspace',str(self.work),'--demo');self.assertEqual(res.returncode,2);self.assertIn('whole book?',res.stderr);self.assertFalse(self.work.exists())
    def test_pilot_continuation_and_original_text(self):
        pilot=self.runkit('--scope','pilot');self.draw(pilot);one=self.reviewed('--scope','pilot')
        self.assertEqual(one['status'],'ready');self.assertEqual(one['chapters_rendered'],3)
        old=Path(one['reader']);home=Path(one['workspace']);before=old.read_bytes();board=home/'boards/c001.json';contents=board.read_bytes()
        review=home/'REVIEW.md';review.write_text('Human notes.');pending=self.runkit('--scope','whole')
        self.assertEqual(pending['status'],'needs_art');self.assertNotIn('reader',pending);self.assertEqual(pending['supplied_illustrations'],one['panels'])
        queue=self.draw(pending);self.assertEqual({t['chapter'] for t in queue['missing']},{4});two=self.reviewed('--scope','whole')
        self.assertEqual(two['chapters_rendered'],4);self.assertEqual(old.read_bytes(),before);self.assertEqual(review.read_text(),'Human notes.')
        self.assertEqual(board.read_bytes(),contents);self.assertTrue((Path(two['reader']).parent/'ch004.html').exists());self.assertIn(b'&lt;wave&gt;',before)
        self.assertTrue(two['source_text_verified']);self.assertEqual(self.runkit('--scope','whole')['reader'],two['reader'])
    def test_art_handoff_proof_and_finished_reader(self):
        args=('--scope','pilot','--pilot-count','1');r=self.runkit(*args);home=Path(r['workspace'])
        self.assertEqual(r,json.loads((home/'last-run.json').read_bytes()));self.assertEqual(r['status'],'needs_art');self.assertNotIn('reader',r);self.assertNotIn('proof',r)
        self.assertEqual(r['chapters_rendered'],0);self.assertFalse(r['source_text_verified']);self.assertEqual(r['local_fallback_panels'],0)
        self.assertFalse((home/'readers').exists());self.assertFalse(list(home.rglob('*.html')))
        queue=self.draw(r,limit=1);first=queue['missing'][0];source=json.loads(Path(queue['source']).read_bytes())
        self.assertEqual(first['id'],'c001-p001');self.assertTrue(Path(first['board']).is_file());self.assertEqual(len(queue['missing']),r['panels'])
        self.assertEqual(first['lettering'][0]['text'],source['chapters'][0]['paragraphs'][0]['text']);self.assertEqual(first['shot'],'splash')
        partial=self.runkit(*args,'--theme','rose');self.assertEqual(partial['status'],'needs_art');self.assertEqual(partial['supplied_illustrations'],1)
        self.assertEqual(partial['missing_illustrations'],r['panels']-1);self.assertFalse(list(home.rglob('*.html')))
        proof=self.runkit(*args,'--proof');self.assertEqual(proof['status'],'proof');self.assertNotIn('reader',proof);self.assertTrue(proof['source_text_verified'])
        self.assertFalse((home/'readers').exists());preview=Path(proof['proof']);self.assertEqual(preview.parents[1],home/'proofs')
        for page in preview.parent.glob('*.html'):self.assertIn('not a finished comic',page.read_text())
        self.assertEqual(preview.read_text().count('Placeholder art'),proof['missing_illustrations']);self.assertGreater(proof['local_fallback_panels'],0)
        self.assertTrue((preview.parent/'art/c001-p001.svg').is_file());self.assertEqual(proof['theme'],'rose');self.assertEqual(proof['external_calls_by_builder'],0)
        self.assertEqual(self.runkit(*args)['status'],'needs_art');todo=self.draw(proof);self.assertNotIn(first['id'],[t['id'] for t in todo['missing']])
        # The handoff is executable argv, not shell text, and finishes the requested scope even from a different directory.
        result=subprocess.run(todo['resume_argv'],cwd=self.r,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
        pending=json.loads((home/'last-run.json').read_bytes());self.assertEqual(pending['status'],'needs_visual_review');attest_fixture(pending)
        result=subprocess.run(todo['resume_argv'],cwd=self.r,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
        ready=json.loads((home/'last-run.json').read_bytes());self.assertEqual(ready['status'],'ready');self.assertNotIn('proof',ready)
        self.assertEqual(ready['missing_illustrations'],0);self.assertEqual(ready['local_fallback_panels'],0)
        self.assertFalse(json.loads(Path(ready['art_queue']).read_bytes())['missing']);self.assertEqual(ready['theme'],'rose')
        html=Path(ready['reader']).read_text();self.assertNotIn('Placeholder art',html);self.assertNotIn('<svg',html);self.assertEqual(html.count('<img '),ready['panels'])
    def test_ambiguous_book(self):
        (self.box/'other.txt').write_text('Another story.');
        with self.assertRaisesRegex(ValueError,'Which book'):self.runkit('--scope','pilot')
        self.assertEqual(self.runkit('--scope','pilot','--book',str(self.book))['book'],self.book.stem)
    def test_cli_discovers_calling_directory_then_inbox(self):
        nested=self.r/'inbox';nested.mkdir();(nested/'Nested.txt').write_text('Seals sing.')
        first=self.r/'Here.txt';first.write_text('A seal sings.');(self.r/'paper.png').touch()
        def build(*args):
            result=self.cli(self.r,'--scope','pilot',*args);self.assertEqual(result.returncode,0,result.stderr)
            self.assertNotIn('.html',result.stdout);return result.stdout
        out=build();reports=list((self.r/'novel-to-comics-work').glob('*/last-run.json'));self.assertEqual(len(reports),1)
        report=json.loads(reports[0].read_bytes());self.assertEqual(report['book'],'Here');self.assertIn(report['workspace'],out)
        self.assertEqual(report['references_detected'],1);self.assertEqual(report['status'],'needs_art');self.assertNotIn('reader',report)
        (self.r/'Another.txt').write_text('Noise.');self.assertEqual(self.cli(self.r,'--scope','pilot').returncode,2)
        build('--inbox',str(self.box),'--workspace',str(self.work));self.assertEqual(json.loads(next(self.work.glob('*/last-run.json')).read_bytes())['book'],self.book.stem)
        (self.r/'Another.txt').unlink();first.unlink();build();reports=[json.loads(f.read_bytes()) for f in (self.r/'novel-to-comics-work').glob('*/last-run.json')]
        self.assertEqual({r['book'] for r in reports},{'Here','Nested'});self.assertEqual(next(r for r in reports if r['book']=='Nested')['references_detected'],0)
        empty=self.r/'empty';empty.mkdir();self.assertEqual(self.cli(self.r,'--scope','pilot','--inbox',str(empty)).returncode,2)
    def test_legacy_ordinal_shift_keeps_old_work_untouched(self):
        r=self.runkit('--scope','pilot');self.draw(r,1);home=Path(r['workspace']);cfg=home/'edition.json';source=home/'source.json'
        config=json.loads(cfg.read_bytes());del config['chapter_fingerprints'];cfg.write_text(json.dumps(config));old=json.loads(source.read_bytes())
        # Simulate an old importer assigning c001 to another equally long passage under the same title.
        old['chapters'][0]['paragraphs'][0]['text']='X'*len(old['chapters'][0]['paragraphs'][0]['text']);source.write_text(json.dumps(old))
        snapshot=lambda:{p.relative_to(home):p.read_bytes() for p in home.rglob('*') if p.is_file()}
        before=snapshot();result=self.cli(self.box,'--scope','pilot','--workspace',str(self.work),'--theme','rose')
        self.assertEqual(result.returncode,2);self.assertIn('--workspace',result.stderr);self.assertEqual(before,snapshot())
        fresh=self.runkit('--scope','pilot','--workspace',str(self.r/'new workspace'));self.assertEqual(fresh['supplied_illustrations'],0)
        self.assertEqual(before,snapshot())
    def test_legacy_partial_source_cannot_adopt_unknown_art(self):
        r=self.runkit('--scope','pilot','--pilot-count','1');home=Path(r['workspace']);cfg=home/'edition.json'
        config=json.loads(cfg.read_bytes());del config['chapter_fingerprints'];cfg.write_text(json.dumps(config));(home/'art/c002-p001.svg').write_text('My old plate')
        with self.assertRaisesRegex(ValueError,'cannot be verified'):self.runkit('--scope','whole')
        (home/'art/c002-p001.svg').unlink();self.draw(r,1);next_run=self.runkit('--scope','whole')
        self.assertEqual(next_run['supplied_illustrations'],1);self.assertEqual(len(json.loads(cfg.read_bytes())['chapter_fingerprints']),4)
    def test_reference_discovery(self):
        (self.box/'a style reference.JPEG').write_bytes(b'not a valid image');r=self.runkit('--scope','pilot');self.assertEqual(r['references_detected'],1);self.assertEqual(json.loads((Path(r['workspace'])/'references.json').read_bytes()),[str(self.box/'a style reference.JPEG')])
    def test_incomplete_board_rejected(self):
        r=self.runkit('--scope','pilot');f=Path(r['workspace'])/'boards/c001.json';b=json.loads(f.read_bytes());b['panels'].pop();f.write_text(json.dumps(b));
        with self.assertRaisesRegex(ValueError,'stops early'):self.runkit('--scope','pilot')
    def test_unmarked_novel_pilot_is_bounded(self):
        self.book.write_text('\n\n'.join(['A word in the river. '*80]*12),encoding='utf-8');r=self.runkit('--scope','pilot');self.assertEqual(r['chapters_selected'],3);self.assertLess(r['chapters_selected'],r['chapters_detected']);self.assertTrue(r['warnings'])
    def test_demo_has_five_finished_local_plates(self):
        r=self.runkit('--demo','--scope','whole');self.assertEqual(r['status'],'ready');self.assertTrue(r['source_text_verified']);self.assertEqual(r['supplied_illustrations'],5);self.assertEqual(r['local_fallback_panels'],0);self.assertEqual(len(list((Path(r['reader']).parent/'art').glob('*.svg'))),5)
    def test_asset_and_palette_validation(self):
        f=self.r/'bad.svg';f.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>not supported</script></svg>');
        with self.assertRaises(ValueError):art_bytes(f)
        f.write_text('<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.invalid/asset"/></svg>');
        with self.assertRaises(ValueError):art_bytes(f)
        with self.assertRaises(ValueError):check_palette(dict(THEMES['ocean'],ink=THEMES['ocean']['paper']))
        for colors in THEMES.values():check_palette(colors)
