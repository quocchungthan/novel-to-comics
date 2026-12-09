import sys
import tempfile
import unittest
from pathlib import Path
R=Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics';sys.path.insert(0,str(R))
import comics
from press_render import render
from press_media import preferred_media
from press_style import THEMES

class DirectionTests(unittest.TestCase):
    def test_finish_sentence_before_using_word_limit(self):
        first='The ferry tied up at the quay. '*9;last='That afternoon the captain unfolded a letter from her sister. '*4;t=first+last
        cut=comics.prose_cut(t,0);self.assertTrue(t[:cut].rstrip().endswith('.'));self.assertNotEqual(t[:cut].split()[-1],'That');self.assertGreater(cut,180)
        board=comics.make_board([{'text':t}]);p=comics.compile_board(1,{'title':'At the quay','paragraphs':[{'text':t}]},board);self.assertEqual(''.join(x['text'] for f in p['panels'] for x in f['lettering']),t)
    def test_balloons_for_spoken_quotes_not_song_titles(self):
        t='“Hold on,” I said, “we are nearly there.”';self.assertEqual([t[a:b] for a,b in comics.suggested_speech(t)],['“Hold on,”','“we are nearly there.”']);t='The band played “Letter” that night.';self.assertEqual(list(comics.suggested_speech(t)),[])
    def test_directed_composition_and_long_title(self):
        title='A rather long chapter title that ought not to hide the picture beneath a wall of lettering';ch={'title':title,'paragraphs':[{'text':s} for s in ('Clouds gathered.','No wind.','The glass fogged.')]};b=comics.make_board(ch['paragraphs']);
        for p,(page,layout) in zip(b['panels'],[(1,'wide'),(2,'broad'),(2,'narrow')]):p.update(page=page,layout=layout,letter='left',alt='Rain streaks the glass at the station.')
        c=comics.compile_board(1,ch,b);paths={p['id']:'art/plate.png' for p in c['panels']};files=render('Rain',[c],THEMES['ocean'],paths);html=files['index.html'].decode();self.assertIn('long-title',html);self.assertIn('layout-narrow',html);self.assertIn('letter-left',html);self.assertEqual(html.count('class="folio"'),2);self.assertLess(html.index('<h1 dir="auto">'),html.index('<div class="art">'));comics.verify(files,[ch]);b['panels'][1]['page']=4
        with self.assertRaisesRegex(ValueError,'page numbers'):comics.compile_board(1,ch,b)
    def test_header_only_rasters_never_count_as_art(self):
        from press_style import art_bytes
        with tempfile.TemporaryDirectory() as td:
            for ext,prefix in [('png',b'\x89PNG\r\n\x1a\n'),('jpeg',b'\xff\xd8\xff'),('webp',b'RIFF\0\0\0\0WEBP')]:
                f=Path(td)/('bad.'+ext);f.write_bytes(prefix)
                with self.assertRaises(ValueError):art_bytes(f)
    def test_style_brief_and_same_filename_new_reference_reopen_review(self):
        import io,json,contextlib
        from test_quality import attest_fixture,png_fixture
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);pic=d/'ref.png';pic.write_bytes(png_fixture());args=comics.parser().parse_args(['--scope','pilot','--demo','--workspace',str(d/'w'),'--reference',str(pic),'--theme','ocean'])
            def run():
                with contextlib.redirect_stdout(io.StringIO()):return comics.run(args)
            r=run();self.assertEqual(r['status'],'needs_visual_review');attest_fixture(r);self.assertEqual(run()['status'],'ready')
            # Replacing the reference under the original filename changes the contract.
            pic.write_bytes(pic.read_bytes()+b'reference revision');r=run();self.assertEqual(r['status'],'needs_visual_review');attest_fixture(r);self.assertEqual(run()['status'],'ready')
            cfg=Path(r['workspace'])/'edition.json';v=json.loads(cfg.read_bytes());v['art_direction']='Line cuts on white paper';cfg.write_text(json.dumps(v));self.assertEqual(run()['status'],'needs_visual_review')
    def test_zip_repaired_on_unchanged_rebuild(self):
        import io,contextlib
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            args=comics.parser().parse_args(['--scope','whole','--demo','--workspace',td]);r=comics.run(args);p=Path(r['reader_zip']);p.write_bytes(b'bad archive');r=comics.run(args)
            with ZipFile(r['reader_zip']) as z:self.assertIsNone(z.testzip());self.assertIn('comic/index.html',z.namelist())
    def test_zip_repaired_when_deflate_member_is_damaged(self):
        import struct
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)/'edition';folder.mkdir();entry=folder/'index.html';raw=b'A valid panel. '*300;entry.write_bytes(raw);dest=comics.reader_zip(entry,{'index.html'})
            with ZipFile(dest) as z:offset=z.getinfo('comic/index.html').header_offset
            b=bytearray(dest.read_bytes());name,extra=struct.unpack_from('<HH',b,offset+26);b[offset+30+name+extra]=7;dest.write_bytes(b)
            with ZipFile(comics.reader_zip(entry,{'index.html'})) as z:self.assertEqual(z.read('comic/index.html'),raw)
    def test_prefer_installed_foundry_but_do_not_bill(self):
        with tempfile.TemporaryDirectory() as td:
            home=Path(td);self.assertEqual(preferred_media(home=home,env={})['tool'],'local-svg');skill=home/'.claude/skills/foundry-media';skill.mkdir(parents=True);(skill/'SKILL.md').write_text('not executed')
            p=preferred_media(home=home,env={});self.assertEqual(p['tool'],'foundry-media');self.assertTrue(p['approval_required']);self.assertTrue(preferred_media('foundry-media',True,home=home,env={})['approval_required']);self.assertTrue(preferred_media(' /Foundry_Media  ',True,home=home,env={})['approval_required']);self.assertTrue(preferred_media('unknown-remote',True,home=home,env={})['approval_required']);self.assertFalse(preferred_media('comfyui-local',True,home=home,env={})['approval_required']);self.assertTrue(preferred_media('hosted-image',home=home,env={})['approval_required']);self.assertEqual(preferred_media('local-svg',home=home,env={})['tool'],'local-svg')
