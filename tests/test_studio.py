import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

R=Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics';sys.path.insert(0,str(R))
import comics


def plate(ink):return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60"><path fill="'+ink+'" d="M0 0h100v60H0z"/></svg>'

class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.r=Path(self.temp.name);self.p=self.r/'Signal 書.txt';self.p.write_text('\n\n'.join(f'# Scene {i}\nA lamp flared.\n\n“Here!”' for i in range(10)),encoding='utf-8')
    def build(self):
        args=comics.parser().parse_args(['--scope','whole','--book',str(self.p),'--workspace',str(self.r/'work')]);
        with contextlib.redirect_stdout(io.StringIO()):return comics.run(args)
    def test_whole_book_loop_stops_and_shared_assets_ship_once(self):
        # Intentional repeated test art, not an artistic quality evaluation.
        r=self.build();remaining=[];seen=set()
        while r['status']=='needs_art':
            batch=json.loads(Path(r['next_batch']).read_bytes());remaining.append(batch['remaining']);self.assertTrue(0<len(batch['tasks'])<=6)
            for job in batch['tasks']:
                self.assertNotIn(job['id'],seen);seen.add(job['id']);Path(job['suggested_output']).write_text(plate('#da5' if job['shot']=='splash' else '#283'))
            r=self.build();self.assertLess(r['missing_illustrations'],remaining[-1]);self.assertLessEqual(len(remaining),4)
        self.assertEqual(remaining,[20,14,8,2]);self.assertEqual(r['status'],'ready');self.assertEqual(r['chapters_rendered'],10);self.assertEqual(r['external_calls_by_builder'],0);self.assertEqual(r['unique_illustration_files'],2);self.assertGreater(r['asset_bytes_saved_by_reuse'],0);self.assertTrue(r['source_text_verified']);self.assertEqual(self.build()['reader'],r['reader'])
        with ZipFile(r['reader_zip']) as z:self.assertEqual(len([s for s in z.namelist() if s.startswith('comic/art/')]),2)
    def test_cast_registry_and_stale_plate_guard(self):
        self.p.write_text('# Opening\nA light.');r=self.build();home=Path(r['workspace']);board=home/'boards/c001.json';b=json.loads(board.read_bytes());b['panels'][0]['cast']=['mira'];board.write_text(json.dumps(b));
        with self.assertRaisesRegex(ValueError,'Unknown cast ID'):self.build()
        bible=Path(r['studio']);studio=json.loads(bible.read_bytes());studio['cast']['mira']='A red jacket and round glasses.';bible.write_text(json.dumps(studio));r=self.build();job=json.loads(Path(r['next_batch']).read_bytes())['tasks'][0];self.assertEqual(job['cast'],studio['cast']);Path(job['suggested_output']).write_text(plate('#b34'));done=self.build();self.assertEqual(done['status'],'ready');old=Path(done['reader']);snapshot=old.read_bytes()
        studio['cast']['mira']='Blue overalls, same round glasses.';bible.write_text(json.dumps(studio));r=self.build();self.assertEqual(r['status'],'needs_art');self.assertNotIn('reader',r);self.assertIn('declared cast changed',json.loads(Path(r['next_batch']).read_bytes())['tasks'][0]['reason']);Path(job['suggested_output']).write_text(plate('#349'));self.assertEqual(self.build()['status'],'ready');self.assertEqual(old.read_bytes(),snapshot)
