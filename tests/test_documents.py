"""Synthetic, local-only fixtures. Run: python3 -B tests/test_documents.py"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'novel-to-comics'))
import press_documents as docs


W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
O = 'urn:oasis:names:tc:opendocument:xmlns:'
OD = ' '.join('xmlns:%s="%s%s:1.0"' % (p, O, name) for p, name in
              [('office', 'office'), ('text', 'text'), ('style', 'style'), ('fo', 'xsl-fo-compatible')])
DC = 'http://purl.org/dc/elements/1.1/'


def word(body):
    return '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body)


def odt(body, auto=''):
    return ('<office:document-content %s><office:automatic-styles>%s</office:automatic-styles>'
            '<office:body><office:text>%s</office:text></office:body></office:document-content>') % (OD, auto, body)


def rels(kind, target, external=False):
    return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/%s" '
            'Target="%s" %s/></Relationships>') % (kind, target, 'TargetMode="External"' if external else '')


class DocumentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / 'manuscript'

    def file(self, ext, data):
        path = self.base.with_suffix(ext)
        path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
        return path

    def package(self, ext, members):
        path = self.base.with_suffix(ext)
        with ZipFile(path, 'w', compression=ZIP_DEFLATED) as z:
            for name, data in members.items():
                z.writestr(name, data)
        return path

    def read(self, path):
        b = docs.read_document(path)
        self.assertEqual(set(b), {'title', 'chapters', 'warnings'})
        self.assertTrue(all(isinstance(x, str) for x in b['warnings']))
        return b

    def invalid(self, path):
        with self.assertRaises(ValueError) as cm:
            docs.read_document(path)
        self.assertNotIsInstance(cm.exception, docs.NeedsConversion)

    def test_extensions_and_non_document(self):
        self.assertEqual(docs.EXTENSIONS, {'.docx', '.odt', '.fb2', '.html', '.htm', '.xhtml', '.md', '.markdown'})
        self.invalid(self.file('.pdf', b''))

    def test_word_named_main_part_styles_hyperlinks_unicode_and_order(self):
        para = ('<w:p><w:r><w:t xml:space="preserve">At </w:t></w:r><w:hyperlink>'
                '<w:r><w:rPr><w:rStyle w:val="Voice"/></w:rPr><w:t>🌙海</w:t></w:r>'
                '<w:r><w:rPr><w:i/></w:rPr><w:t>!</w:t></w:r></w:hyperlink><w:r><w:br/><w:t>Again</w:t><w:tab/><w:t>now.</w:t></w:r>'
                '<w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r></w:p>')
        h = '<w:p><w:pPr><w:pStyle w:val="LocalHead"/></w:pPr><w:r><w:t>%s</w:t></w:r></w:p>'
        styles = ('<w:styles xmlns:w="%s"><w:style w:styleId="base"><w:name w:val="Local"/>'
                  '<w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style><w:style w:styleId="LocalHead">'
                  '<w:basedOn w:val="base"/></w:style><w:style w:styleId="Voice"><w:rPr><w:i/></w:rPr></w:style></w:styles>') % W
        path = self.package('.DOCX', {
            '_rels/.rels': rels('officeDocument', '/Book/prose.xml'),
            'Book/prose.xml': word(h % 'Night' + para + h % 'Morning' + '<w:p><w:r><w:t>Dawn.</w:t></w:r></w:p>'),
            'Book/_rels/prose.xml.rels': rels('hyperlink', 'https://example.invalid/', True),
            'Book/styles.xml': styles,
            'docProps/core.xml': '<props xmlns:dc="%s"><dc:title>Tides</dc:title></props>' % DC,
        })
        b = self.read(path)
        self.assertEqual(b['title'], 'Tides')
        self.assertEqual(b['chapters'], [
            {'title': 'Night', 'paragraphs': [{'text': 'At 🌙海!\nAgain\tnow.', 'italics': [[3, 6]]}]},
            {'title': 'Morning', 'paragraphs': [{'text': 'Dawn.', 'italics': []}]},
        ])

    def test_word_title_fallback_and_italic_off(self):
        p = self.package('.docx', {'word/styles.xml': '<w:styles xmlns:w="%s"><w:style w:styleId="Voice"><w:rPr><w:i/></w:rPr></w:style></w:styles>' % W,
             'word/document.xml': word('<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Book</w:t></w:r></w:p>'
             '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Tide</w:t></w:r></w:p>'
             '<w:p><w:pPr><w:pStyle w:val="Voice"/></w:pPr><w:r><w:t>I</w:t></w:r>'
             '<w:r><w:rPr><w:i w:val="0"/></w:rPr><w:t> saw.</w:t></w:r></w:p>')})
        b = self.read(p)
        self.assertEqual((b['title'], b['chapters'][0]['title']), ('Book', 'Tide'))
        self.assertEqual(b['chapters'][0]['paragraphs'], [{'text': 'I saw.', 'italics': [[0, 1]]}])

    def test_odt_named_and_automatic_styles_text_controls(self):
        styles = ('<office:document-styles %s><office:styles><style:style style:family="text" style:name="Inner voice">'
                  '<style:text-properties fo:font-style="italic"/></style:style></office:styles></office:document-styles>') % OD
        p = self.package('.odt', {'mimetype': 'application/vnd.oasis.opendocument.text', 'styles.xml': styles,
            'meta.xml': '<meta xmlns:dc="%s"><dc:title>Marée</dc:title></meta>' % DC,
            'content.xml': odt('<text:h text:outline-level="1">On deck</text:h><text:p>We '
                '<text:span text:style-name="T1">sailed <text:a>北</text:a></text:span>.<text:line-break/>'
                'Past<text:s text:c="3"/>home.<text:tab/>Yes.</text:p><text:list><text:list-item><text:p>Land.</text:p>'
                '</text:list-item></text:list>', '<style:style style:name="T1" style:family="text" style:parent-style-name="Inner voice"/>')})
        b = self.read(p)
        self.assertEqual(b['title'], 'Marée')
        self.assertEqual(b['chapters'], [{'title': 'On deck', 'paragraphs': [
            {'text': 'We sailed 北.\nPast   home.\tYes.', 'italics': [[3, 11]]},
            {'text': 'Land.', 'italics': []}]}])
        self.assertTrue(b['warnings'])

    def test_fb2_nested_sections_poetry_and_second_body(self):
        p = self.file('.fb2', ('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>'
            '<book-title>Streams</book-title></title-info></description><body><section><title><p>North</p></title>'
            '<p>We <strong><emphasis>🌊run</emphasis></strong>.</p><section><title><p>South</p><p>at last</p></title>'
            '<poem><stanza><v>One.</v><v>Two.</v></stanza></poem></section></section></body>'
            '<body name="Notes"><section><p>After.</p></section></body><binary id="ignored">YWJj</binary></FictionBook>').encode('utf-16'))
        b = self.read(p)
        self.assertEqual(b['title'], 'Streams')
        self.assertEqual([c['title'] for c in b['chapters']], ['North', 'South at last', 'Notes'])
        self.assertEqual(b['chapters'][0]['paragraphs'], [{'text': 'We 🌊run.', 'italics': [[3, 7]]}])
        self.assertEqual([p['text'] for c in b['chapters'][1:] for p in c['paragraphs']], ['One.', 'Two.', 'After.'])

    def test_html_and_xhtml_static_visible_text(self):
        markup = ('<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Wind</title><style>p{color:red}</style></head>'
                  '<body><script>not book text</script><h1>Part I</h1><h2>Watch</h2><div>First\n breath.</div>'
                  '<p><span hidden="hidden">hidden</span><span style="font-style:italic">We  <em>go</em></span>'
                  ' &amp; <a href="https://example.invalid">return</a>.<br/>End.</p><h2>Next</h2><p>Again.</p></body></html>')
        for ext in ('.xhtml', '.HtM', '.html'):
            with self.subTest(ext=ext):
                b = self.read(self.file(ext, markup))
                self.assertEqual(b['title'], 'Wind')
                self.assertEqual(b['chapters'], [
                    {'title': 'Part I — Watch', 'paragraphs': [{'text': 'First breath.', 'italics': []},
                         {'text': 'We go & return.\nEnd.', 'italics': [[0, 5]]}]},
                    {'title': 'Next', 'paragraphs': [{'text': 'Again.', 'italics': []}]},
                ])
                self.assertTrue(b['warnings'])

    def test_html_fragments_optional_p_and_whitespace(self):
        p = self.file('.html', '<h1>Dawn</h1><p>A &ldquo;sign&rdquo;.<p> A\n <i> real </i> sign. <p>Third')
        self.assertEqual(self.read(p)['chapters'][0]['paragraphs'], [
            {'text': 'A “sign”.', 'italics': []}, {'text': 'A real sign.', 'italics': [[2, 7]]},
            {'text': 'Third', 'italics': []}])

    def test_markdown_prose_headings_wrapping_emphasis_and_inert_links(self):
        p = self.file('.MARKDOWN', '﻿# River\r\n## Incoming ##\r\nWe *watched 🌙* and **waited**.\r\n'
                      'Then [__she__ _left_](https://example.invalid/a(b)).  \r\nAlone.\r\n\r\n'
                      '> Literal \\*star\\*, `*code*`, tide_line and ***wind***.\n\nOutgoing\n--------\nGone.')
        b = self.read(p)
        self.assertEqual(b['title'], 'River')
        self.assertEqual([c['title'] for c in b['chapters']], ['Incoming', 'Outgoing'])
        first, second = b['chapters'][0]['paragraphs']
        self.assertEqual(first['text'], 'We watched 🌙 and waited. Then she left.\nAlone.')
        self.assertEqual([first['text'][lo:hi] for lo, hi in first['italics']], ['watched 🌙', 'left'])
        self.assertEqual(second['text'], 'Literal *star*, *code*, tide_line and wind.')
        self.assertEqual([second['text'][lo:hi] for lo, hi in second['italics']], ['wind'])

    def test_markdown_unmatched_delimiters_lists_autolinks(self):
        p = self.file('.md', 'A *star, 2 * 4 and (*both **words***).\n\n1. See <https://example.invalid/a>.\n2. End.')
        ps = self.read(p)['chapters'][0]['paragraphs']
        self.assertEqual(ps[0], {'text': 'A *star, 2 * 4 and (both words).', 'italics': [[20, 30]]})
        self.assertEqual([p['text'] for p in ps[1:]], ['See https://example.invalid/a.', 'End.'])

    def test_layouts_require_review_without_returning_partial_text(self):
        for ext, payload in [('.html', '<p>Valid prose</p><table><tr><td>1</td></tr></table>'),
                             ('.xhtml', '<html><body><p style="position:absolute">X</p></body></html>'),
                             ('.fb2', '<FictionBook><body><section><p>X</p><image/></section></body></FictionBook>'),
                             ('.md', '# One\nStory.\n\n|a|b|\n|---|---|\n|x|y|'),
                             ('.md', 'Prose\n\n```text\ncode\n```')]:
            with self.subTest(ext=ext, payload=payload), self.assertRaises(docs.NeedsConversion):
                docs.read_document(self.file(ext, payload))
        for ext, items in [('.docx', {'word/document.xml': word('<w:tbl/>')}),
                           ('.docx', {'word/document.xml': word('<w:p><w:r><w:drawing/></w:r></w:p>')}),
                           ('.odt', {'content.xml': odt('<text:p>Prose<text:note/></text:p>')})]:
            with self.subTest(ext=ext), self.assertRaises(docs.NeedsConversion):
                docs.read_document(self.package(ext, items))

    def test_reject_encrypted_active_and_unsafe_packages(self):
        for path in [self.file('.docx', bytes.fromhex('d0cf11e0a1b11ae1')),
                     self.package('.odt', {'content.xml': odt('<text:p>X</text:p>'),
                         'META-INF/manifest.xml': '<manifest><encryption-data/></manifest>'})]:
            self.invalid(path)
        for extra in [{'word/vbaProject.bin': b'marker'}, {'../absent': b''}, {'/absent': b''},
                      {'WORD/DOCUMENT.XML': b''}, {'_rels/.rels': rels('officeDocument', '../../elsewhere')},
                      {'word/_rels/document.xml.rels': rels('image', 'https://example.invalid/art', True)},
                      {'[Content_Types].xml': '<Types><Override ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/></Types>'}]:
            self.invalid(self.package('.docx', dict({'word/document.xml': word('<w:tbl/>')}, **extra)))
        self.invalid(self.package('.docx', {'word/document.xml': word('<w:tbl/><w:p><w:fldSimple/></w:p>')}))
        self.invalid(self.package('.odt', {'content.xml': odt('<text:p>X</text:p>'), 'Scripts/foo': 'inert'}))

    def test_active_html_is_never_a_layout_conversion_candidate(self):
        for text in ['<p>Prose</p><iframe src="extra.html"></iframe>',
                     '<table></table><script>not narrative</script>',
                     '<a href="javascript:void(0)">Stay.</a><img src="scan.png"/>']:
            self.invalid(self.file('.html', text))
        with self.assertRaises(docs.NeedsConversion):
            docs.read_document(self.file('.html', '<img src="scan.png" alt=""/>'))

    def test_untitled_fb2_sections_and_markdown_quote_boundaries(self):
        p = self.file('.fb2', '<FictionBook><body><section><p>One</p></section><section><p>Two</p></section></body></FictionBook>')
        self.assertEqual([c['paragraphs'][0]['text'] for c in self.read(p)['chapters']], ['One', 'Two'])
        p = self.file('.md', 'An inscription:\n> The first\n> light.\nAfterward.')
        self.assertEqual([p['text'] for p in self.read(p)['chapters'][0]['paragraphs']],
                         ['An inscription:', 'The first light.', 'Afterward.'])

    def test_reject_undeclared_prose_and_xml_includes(self):
        self.invalid(self.file('.fb2', '<FictionBook><body><section><p>One.</p>Not wrapped.</section></body></FictionBook>'))
        self.invalid(self.file('.xhtml', '<html xmlns:xi="http://www.w3.org/2001/XInclude"><body><p>One</p><xi:include href="other.xml"/></body></html>'))

    def test_invalid_xml_documents_and_safe_limits(self):
        for payload in ['<bad>', '<FictionBook><body/></FictionBook>',
                        '<!DOCTYPE FictionBook [<!ENTITY greeting "Hi">]><FictionBook/>',
                        '<FictionBook><body>' + '<section>' * 100 + '</section>' * 100 + '</body></FictionBook>']:
            self.invalid(self.file('.fb2', payload.encode('utf-16')))
        self.invalid(self.file('.xhtml', '<html><p>Missing end</html>'))
        self.invalid(self.file('.docx', 'not a ZIP'))
        self.invalid(self.file('.md', b'\xff'))
        self.invalid(self.file('.md', b'binary\x00data'))
        self.invalid(self.package('.odt', {'content.xml': odt('<text:p><text:s text:c="999999"/></text:p>')}))
        with patch.object(docs, '_PART', 32):
            self.invalid(self.package('.docx', {'word/document.xml': word('<w:p/>')}))
            self.invalid(self.file('.md', 'x' * 33))

    def test_inconsistent_archive_count_symlink_and_encryption_flag(self):
        path = self.package('.docx', {'word/document.xml': word('<w:p/>')})
        data = bytearray(path.read_bytes())
        eocd = data.rfind(b'PK\x05\x06')
        struct.pack_into('<HH', data, eocd + 8, 5000, 5000)
        self.invalid(self.file('.docx', data))
        sym = ZipInfo('link')
        sym.create_system = 3
        sym.external_attr = 0o120777 << 16
        self.invalid(self.package('.docx', {sym: 'target', 'word/document.xml': word('<w:p/>')}))
        path = self.package('.docx', {'word/document.xml': word('<w:tbl/>')})
        data = bytearray(path.read_bytes())
        data[6] |= 1
        data[data.index(b'PK\x01\x02') + 8] |= 1
        self.invalid(self.file('.docx', data))


if __name__ == '__main__':
    unittest.main()
