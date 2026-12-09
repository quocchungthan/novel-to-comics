import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from press_sources import read_book


def fixture(path,version='3',source='<p>Hello, <em>quiet 🌊</em>.<br/>Second line.</p>',extra='',href='folio%20X.xhtml',fixed=False):
    nav=('<item id="idx" properties="nav" href="toc.xhtml" media-type="application/xhtml+xml"/>' if version=='3' else '<item id="idx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    meta='<meta property="rendition:layout">pre-paginated</meta>' if fixed else ''
    package=f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Été</dc:title>{meta}</metadata><manifest>{nav}<item id="arbitrary-id" href="{href}" media-type="application/xhtml+xml"/></manifest><spine toc="'+('idx' if version=='2' else '')+'"><itemref idref="arbitrary-id"/></spine></package>'
    with ZipFile(path,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="Pub/My.opf"/></rootfiles></container>');z.writestr('Pub/My.opf',package);z.writestr('Pub/folio X.xhtml',f'<html xmlns="http://www.w3.org/1999/xhtml"><body><section>{source}</section></body></html>');z.writestr('Pub/toc.xhtml','<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><a href="folio%20X.xhtml#p">A first light</a></nav></body></html>');z.writestr('Pub/toc.ncx','<ncx><navMap><navPoint><navLabel><text>A first light</text></navLabel><content src="folio%20X.xhtml#p"/></navPoint></navMap></ncx>');
        if extra:z.writestr('META-INF/encryption.xml',extra)

class SourceTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'not a standard name — 海.EPUB'
    def test_epub_versions(self):
        for v in ('2','3'):
            fixture(self.path,v);b=read_book(self.path);self.assertEqual(b['title'],'Été');self.assertEqual(b['chapters'],[{'title':'A first light','paragraphs':[{'text':'Hello, quiet 🌊.\nSecond line.','italics':[[7,14]]}]}])
    def test_text_chapters_unicode_and_breaks(self):
        p=self.path.with_suffix('.TXT');p.write_bytes(b'\xef\xbb\xbf'+ '# ✨\r\nLine one\r\nline two\r\n\r\nMore.\r\n# 終\r\n“好。”'.encode());c=read_book(p)['chapters'];self.assertEqual([x['title'] for x in c],['✨','終']);self.assertEqual(c[0]['paragraphs'][0]['text'],'Line one\nline two')
    def test_reject_drm_fixed_and_unsafe_paths(self):
        for opts in ({'extra':'<encryption><EncryptionMethod Algorithm="secret"/></encryption>'},{'fixed':True},{'href':'../../skip.xhtml'}):
            fixture(self.path,**opts)
            with self.assertRaises(ValueError):read_book(self.path)
    def test_empty_book(self):
        fixture(self.path,source='<img src="scan.png"/>');
        with self.assertRaises(ValueError):read_book(self.path)
    def test_broken_zip_and_unsupported_content(self):
        self.path.write_bytes(b'not a book');
        with self.assertRaises(ValueError):read_book(self.path)
        fixture(self.path,source='<table><tr><td>not narrative</td></tr></table>');
        with self.assertRaises(ValueError):read_book(self.path)
