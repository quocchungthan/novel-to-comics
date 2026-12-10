import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics'))
from press_sources import read_book


def fixture(path,version='3',source='<p>Hello, <em>quiet 🌊</em>.<br/>Second line.</p>',extra='',href='folio%20X.xhtml',fixed=False):
    nav=('<item id="idx" properties="nav" href="toc.xhtml" media-type="application/xhtml+xml"/>' if version=='3' else '<item id="idx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    meta='<meta property="rendition:layout">pre-paginated</meta>' if fixed else ''
    package=f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Été</dc:title>{meta}</metadata><manifest>{nav}<item id="arbitrary-id" href="{href}" media-type="application/xhtml+xml"/></manifest><spine toc="'+('idx' if version=='2' else '')+'"><itemref idref="arbitrary-id"/></spine></package>'
    with ZipFile(path,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="Pub/My.opf"/></rootfiles></container>');z.writestr('Pub/My.opf',package);z.writestr('Pub/folio X.xhtml',f'<html xmlns="http://www.w3.org/1999/xhtml"><body><section>{source}</section></body></html>');z.writestr('Pub/toc.xhtml','<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><a href="folio%20X.xhtml#p">A first light</a></nav></body></html>');z.writestr('Pub/toc.ncx','<ncx><navMap><navPoint><navLabel><text>A first light</text></navLabel><content src="folio%20X.xhtml#p"/></navPoint></navMap></ncx>');
        if extra:z.writestr('META-INF/encryption.xml',extra)

def anthology(path, sections):
    """Synthetic titles/markup in spine order; None labels are deliberately not in the TOC."""
    items=[];refs=[];links=[]
    with ZipFile(path,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        for i,(label,body) in enumerate(sections):
            name=f'leaf{i}.xhtml';items.append(f'<item id="s{i}" href="{name}" media-type="application/xhtml+xml"/>');refs.append(f'<itemref idref="s{i}"/>')
            if label:links.append(f'<li><a href="{name}">{label}</a></li>')
            z.writestr(name,f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>')
        z.writestr('toc.xhtml','<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol>'+''.join(links)+'</ol></nav></body></html>')
        z.writestr('book.opf','<package><manifest><item id="nav" properties="nav" href="toc.xhtml" media-type="application/xhtml+xml"/>'+''.join(items)+'</manifest><spine>'+''.join(refs)+'</spine></package>')


class SourceTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'not a standard name — 海.EPUB'
    def test_epub_versions(self):
        for v in ('2','3'):
            fixture(self.path,v);b=read_book(self.path);self.assertEqual(b['title'],'Été');self.assertEqual(b['chapters'],[{'title':'A first light','paragraphs':[{'text':'Hello, quiet 🌊.\nSecond line.','italics':[[7,14]]}]}])
    def test_anthology_skips_standalone_signup_not_story(self):
        signup=('<p>Thank you for downloading this ebook.</p><p>Get a free ebook when you join our mailing list. '
                'Plus, receive book news and new releases.</p><p><a href="https://example.invalid/list">Click here to sign up</a></p>'
                '<p>or visit us online to sign up at</p><p>books.example.invalid/list</p><p>Already a subscriber? Confirm your email.</p>')
        mixed='Sign up for our newsletter. I folded the note into a paper boat.'
        dialogue='“Subscribe to the newsletter,” the stranger whispered.'
        anthology(self.path,[(None,signup),('The Paper Boat',f'<p>{mixed}</p>'),('The Bell',f'<p>{dialogue}</p>'),('Night Watch','<p>It rang once.</p>')])
        book=read_book(self.path);self.assertEqual([ch['title'] for ch in book['chapters']],['The Paper Boat','The Bell','Night Watch'])
        self.assertEqual([ch['paragraphs'][0]['text'] for ch in book['chapters']],[mixed,dialogue,'It rang once.'])
        self.assertTrue(any('Excluded standalone publisher signup page: leaf0' in w for w in book['warnings']))
        self.assertTrue(any('Retained' in w and 'leaf1' in w for w in book['warnings']))
    def test_publisher_shop_table_does_not_break_narrative_import(self):
        catalog='<div class="buylink_container"><p>More from the Author</p><table><tr><td>Other books</td></tr></table></div>'
        anthology(self.path,[('The Landing','<p>One bird landed.</p>'),(None,catalog)])
        b=read_book(self.path);self.assertEqual([c['title'] for c in b['chapters']],['The Landing']);self.assertTrue(any('recommendation catalog' in w for w in b['warnings']))
    def test_unlisted_prose_outside_numbered_outline_is_retained(self):
        anthology(self.path,[(None,'<p>Before the bell, the sea was still.</p>'),('Chapter One','<p>It rang.</p>'),('Chapter Two','<p>It stopped.</p>'),(None,'<p>Subscribe to our newsletter for book news!</p>')])
        book=read_book(self.path);self.assertEqual(len(book['chapters']),3);self.assertEqual(book['chapters'][0]['paragraphs'][0]['text'],'Before the bell, the sea was still.')
        self.assertTrue(any('Retained unlisted' in w for w in book['warnings']));self.assertTrue(any('Excluded standalone publisher signup' in w for w in book['warnings']))
    def test_text_chapters_unicode_and_breaks(self):
        p=self.path.with_suffix('.TXT');p.write_bytes(b'\xef\xbb\xbf'+ '# ✨\r\nLine one\r\nline two\r\n\r\nMore.\r\n# 終\r\n“好。”'.encode());c=read_book(p)['chapters'];self.assertEqual([x['title'] for x in c],['✨','終']);self.assertEqual(c[0]['paragraphs'][0]['text'],'Line one\nline two')
    def test_reject_drm_fixed_and_unsafe_paths(self):
        for opts in ({'extra':'<encryption><EncryptionMethod Algorithm="secret"/></encryption>'},{'fixed':True},{'href':'../../skip.xhtml'}):
            fixture(self.path,**opts)
            with self.assertRaises(ValueError):read_book(self.path)
    def test_praise_and_dedication_are_not_pilot_chapters_and_scene_breaks_split(self):
        scene=lambda n:'<p>'+' '.join(['word%d'%n]*700)+'</p>'
        story=scene(1)+'<p>*&#160;&#160;*&#160;&#160;*</p>'+scene(2)+'<p>*&#160;&#160;*&#160;&#160;*</p>'+scene(3)+'<p>*&#160;&#160;*&#160;&#160;*</p>'+scene(4)
        anthology(self.path,[('Praise',"<p><i>Praise for Tide</i></p><p>“Thrilling.”</p><p>—The Paper</p>"),(None,'<p>For Tabby</p><p>Still.</p>'),('Tide',story)])
        b=read_book(self.path);self.assertEqual(len(b['chapters']),2)  # 4 scenes of 700 words -> 2 sections of >=1000 words
        self.assertTrue(all('word' in p['text'] for c in b['chapters'] for p in c['paragraphs']))
        self.assertFalse(any(p['text'].strip().startswith('*') for c in b['chapters'] for p in c['paragraphs']))
        self.assertTrue(any('review blurbs' in w for w in b['warnings']));self.assertTrue(any('dedication' in w for w in b['warnings']));self.assertTrue(any('scene breaks' in w for w in b['warnings']))
    def test_short_leading_section_is_kept_when_not_front_matter(self):
        anthology(self.path,[('Prologue','<p>It began at dusk.</p>'),('Chapter One','<p>'+' '.join(['go']*40)+'</p>')])
        self.assertEqual(len(read_book(self.path)['chapters']),2)
    def test_prologue_starting_with_for_is_kept(self):
        anthology(self.path,[('Prologue','<p>For a long time I went to bed early.</p>'),('Chapter One','<p>'+' '.join(['go']*1500)+'</p>')])
        b=read_book(self.path);self.assertEqual(b['chapters'][0]['paragraphs'][0]['text'],'For a long time I went to bed early.')
    def test_giant_scenes_and_lone_asterism(self):
        import press_sources as ps
        big=lambda n:'<p>'+' '.join(['w%d'%n]*5000)+'</p>'
        anthology(self.path,[('Tale',big(1)+'<p>\u2042</p>'+big(2)+'<p>\u2042</p>'+big(3))])
        b=read_book(self.path);self.assertTrue(len(b['chapters'])>=3);self.assertFalse(any('\u2042' in p['text'] for c in b['chapters'] for p in c['paragraphs']))
        self.assertFalse(ps.LEGACY_SPLIT)
    def test_legacy_split_keeps_old_workspaces(self):
        import press_sources as ps
        anthology(self.path,[('Tale','<p>'+' '.join(['a']*3000)+'</p><p>*</p><p>'+' '.join(['b']*3000)+'</p><p>*</p><p>'+' '.join(['c']*3000)+'</p>')])
        ps.LEGACY_SPLIT=True
        try:legacy=read_book(self.path)
        finally:ps.LEGACY_SPLIT=False
        self.assertTrue(any('*' == p['text'] for c in legacy['chapters'] for p in c['paragraphs']))
    def test_empty_book(self):
        fixture(self.path,source='<img src="scan.png"/>');
        with self.assertRaises(ValueError):read_book(self.path)
    def test_broken_zip_and_unsupported_content(self):
        self.path.write_bytes(b'not a book');
        with self.assertRaises(ValueError):read_book(self.path)
        fixture(self.path,source='<table><tr><td>not narrative</td></tr></table>');
        with self.assertRaises(ValueError):read_book(self.path)
