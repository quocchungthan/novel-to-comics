import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

R=Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics';sys.path.insert(0,str(R))
import comics
import press_convert as conv


def sample_pdf(words):
    # Minimal original PDF fixture, including a proper cross-reference table.
    stream=b'BT /F1 14 Tf 34 200 Td ('+words+b') Tj ET'
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 260] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
    buf=b'%PDF-1.4\n';positions=[]
    for i,obj in enumerate(objects,1):positions.append(len(buf));buf+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    anchor=len(buf);return buf+b'xref\n0 6\n0000000000 65535 f \n'+b''.join(f'{n:010d} 00000 n \n'.encode() for n in positions)+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+str(anchor).encode()+b'\n%%EOF\n'


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.r=Path(self.tmp.name);self.work=self.r/'editions'
    def build(self,p):
        a=comics.parser().parse_args(['--book',str(p),'--workspace',str(self.work),'--scope','whole']);
        with contextlib.redirect_stdout(io.StringIO()):return comics.run(a)
    def test_real_pdf_text_when_local_extractor_available(self):
        import importlib.util
        if not (sys.platform=='darwin' or importlib.util.find_spec('pypdf') or (shutil.which('pdftotext') and shutil.which('pdfinfo'))):self.skipTest('No local PDF text extractor installed')
        p=self.r/'Letters with spaces.PDF';p.write_bytes(sample_pdf(b'A moth tapped the glass.'));r=self.build(p);self.assertEqual(r['status'],'needs_art',r);src=json.loads((Path(r['workspace'])/'source.json').read_bytes());self.assertIn('A moth tapped the glass.',src['chapters'][0]['paragraphs'][0]['text']);self.assertEqual(r['import_provenance']['fidelity'],'pdf_text_layer')
    def test_unknown_book_handoff_then_reviewed_conversion_resume(self):
        p=self.r/'page.xyzbook';p.write_bytes(b'foreign document data');r=self.build(p);self.assertEqual(r['status'],'needs_conversion');self.assertFalse(list(self.work.rglob('*.html')));req=json.loads(Path(r['conversion_request']).read_bytes());out=Path(req['output']);b={'schema':1,'source_sha256':'wrong','title':'The Bridge','method':'local format reader','review_notes':'Compared chapter order and all three sample lines to the source.','fidelity':'reviewed_extraction','chapters':[{'title':'Departure','paragraphs':[{'text':'Before dawn.','italics':[[0,6]]}]}]};out.write_text(json.dumps(b));
        with self.assertRaisesRegex(ValueError,'mismatch'):self.build(p)
        b['source_sha256']=req['source_sha256'];out.write_text(json.dumps(b));r=self.build(p);self.assertEqual(r['status'],'needs_art');self.assertEqual(r['import_provenance']['method'],'local format reader');self.assertEqual(json.loads(Path(r['art_queue']).read_bytes())['missing'][0]['lettering'][0]['italics'],[[0,6]])
    def test_mixed_scan_stops_and_conversion_not_silently_verified(self):
        p=self.r/'mixed.pdf';p.write_bytes(b'%PDF-x')
        with patch.object(conv,'pdf_pages',return_value=(['First page',''],'fixture')):r=self.build(p)
        self.assertEqual(r['status'],'needs_conversion');self.assertFalse(r['source_text_verified']);self.assertNotIn('reader',r)
    def test_encrypted_pdf_is_not_offered_an_ocr_bypass(self):
        p=self.r/'closed.pdf';p.write_bytes(b'%PDF-x')
        with patch.object(conv,'pdf_pages',side_effect=PermissionError('Encrypted PDF')),self.assertRaisesRegex(PermissionError,'Encrypted'):self.build(p)
        self.assertFalse(list(self.work.rglob('conversion-request.json')))
    def test_epub_and_pdf_dont_compete_with_project_readme(self):
        (self.r/'README.md').write_text('instructions');book=self.r/'strange Name.PDF';book.write_bytes(sample_pdf(b'Dawn.'));args=comics.parser().parse_args(['--inbox',str(self.r),'--scope','pilot']);self.assertEqual(comics.discover(args)[0],book.resolve())
