import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / 'skills' / 'novel-to-comics'
sys.path.insert(0, str(ROOT))
import comics
import press_language as lang

EN = 'She stood beside the window and watched the rain fall on the river.'
VI = 'Cô đứng bên cửa sổ và nhìn ra con sông trong mưa.'


def profile(*paragraphs, **opts):
    return lang.source_profile({'chapters': [{'paragraphs': [{'text': t} for t in paragraphs]}]},
                               'fingerprint', **opts)


class ProfileTests(unittest.TestCase):
    def test_midparagraph_unicode_ranges_in_both_directions(self):
        for major, minor, target, foreign in ((EN, VI, 'en','vi'), (VI, EN, 'vi','en')):
            with self.subTest(target=target):
                insert = unicodedata.normalize('NFD', minor[:-1])
                mixed = '🌊 é — '+major+' '+insert+'. '+major
                report = profile(major, mixed, major)
                self.assertEqual((report['dominant_language'],report['confidence']), (target,'high'))
                self.assertEqual(report['source_anomaly_count'], 1)
                anomaly, = report['source_anomalies']
                self.assertEqual((anomaly['chapter'],anomaly['paragraph'],anomaly['language']), (1,2,foreign))
                self.assertEqual(mixed[anomaly['start']:anomaly['end']], insert)
                self.assertEqual(anomaly['excerpt'], insert)
        mixed = 'By the river tôi nhìn thấy một con thuyền and then she walked away.'
        self.assertEqual(profile(EN, mixed, EN)['source_anomalies'][0]['excerpt'], 'tôi nhìn thấy một con thuyền')
        pair = 'Xin chào! Tôi đang chờ bạn'
        one, = profile(EN, EN+' '+pair+'. '+EN)['source_anomalies']
        self.assertEqual(one['excerpt'], pair)

    def test_names_borrowings_unknown_multilingual_and_bounded_report(self):
        report = profile(EN, 'Nguyễn Thị Ánh, Trần Văn Đức and Zoë sat with Sándor at the café.',
                         'She called Anh Nguyễn and ordered phở and bánh mì.', 'Hồ Chí Minh',
                         'nguyễn thị ánh và trần thị minh')
        self.assertEqual(report['dominant_language'], 'en')
        self.assertEqual(report['source_anomalies'], [])
        for s in ('🌊 X Ω', 'Trần Thị Ánh', 'Kyoto', '雪の降る朝にふたりは川を渡った。'):
            self.assertIsNone(profile(s)['target_language'])
        self.assertEqual(profile(VI, EN)['source_status'], 'multilingual')
        self.assertIsNone(profile(VI, EN)['target_language'])
        many = profile(*([EN]*240+[VI]*64))
        self.assertEqual(many['source_anomaly_count'], 64)
        self.assertEqual(len(many['source_anomalies']), 32)
        self.assertNotIn(EN, json.dumps(many, ensure_ascii=False))

    def test_metadata_supported_weak_conflict_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'book.epub'
            with ZipFile(str(p),'w') as z:
                z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="OEBPS/p.opf"/></rootfiles></container>')
                z.writestr('OEBPS/p.opf','<package><metadata><language>vi-VN</language></metadata></package>')
            self.assertEqual(lang.declared_languages(p), ['vi'])
            hints = lang.declared_languages(p)
        report = profile('Linh!', declared=hints)
        self.assertEqual((report['basis'], report['target_language']), ('metadata','vi'))
        report = profile(EN, EN, declared=hints)
        self.assertEqual((report['basis'], report['target_language']), ('metadata_conflict','en'))
        self.assertIsNone(profile('Linh!', declared=['und'])['target_language'])

    def test_svg_text_nodes_and_used_symbols_not_geometry_or_source_quotes(self):
        plate = '''<svg xmlns="http://www.w3.org/2000/svg" aria-label="An old oak tree by the shore.">
        <defs><symbol id="not-used"><text>{0}</text></symbol>
        <symbol id="sign"><text><tspan x="20">Một người</tspan><tspan x="20">đang chờ bạn.</tspan></text></symbol></defs>
        <path id="{0}" d="M0 0h20v10z"/><text>{0}</text><use href="#sign"/></svg>'''.format(VI)
        report = profile(EN, EN)
        lang.check_svg(report, plate.encode(), 'c001-p002', 'plate.svg', source=VI)
        issue, = report['generated_mismatches']
        self.assertEqual((issue['field'],issue['language'],issue['panel']), ('svg.text','vi','c001-p002'))
        self.assertIn('Một người đang chờ bạn', issue['excerpt'])


class BuildLanguageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.home = Path(temp.name); self.book = self.home/'River.txt'
        self.book.write_text('# Under the bridge\n'+EN+' '+VI+' '+EN+'\n\n'+EN, encoding='utf-8')

    def build(self, *extra):
        argv = ['--book', str(self.book), '--scope','whole','--workspace',str(self.home/'work')] + list(extra)
        with contextlib.redirect_stdout(io.StringIO()):
            return comics.run(comics.parser().parse_args(argv))

    def test_source_profile_precedes_boards_and_preserves_mixed_source(self):
        board_maker = comics.make_board
        def inspect(*args, **kwargs):
            early = json.loads(next(self.home.glob('work/*/language-report.json')).read_bytes())
            self.assertEqual((early['target_language'], early['generated_status']), ('en','not_checked'))
            return board_maker(*args, **kwargs)
        with patch.object(comics,'make_board', inspect):
            result = self.build('--proof')
        self.assertEqual(result['status'], 'proof'); self.assertTrue(result['source_text_verified'])
        self.assertIn(VI, Path(result['proof']).read_text(encoding='utf8'))
        report = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual((report['source_anomaly_count'],report['generated_mismatches']), (1,[]))
        for manifest in ('art_queue','next_batch'):
            data = json.loads(Path(result[manifest]).read_bytes())
            self.assertEqual(data['target_language'], 'en')
            self.assertEqual(data['language_report'], result['language_report'])

    def test_injected_alt_and_plate_block_export_then_clear(self):
        initial = self.build(); ws = Path(initial['workspace']); bp = ws/'boards/c001.json'
        board = json.loads(bp.read_bytes()); board['panels'][0]['alt'] = VI
        bp.write_text(json.dumps(board), encoding='utf8')
        art = ws/'art/c001-p001.svg'
        mural = 'Người phụ nữ đang bước trên con phố.'
        art.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>'+mural+'</text></svg>', encoding='utf8')
        result = self.build('--proof')
        self.assertEqual(result['status'], 'needs_language_review')
        self.assertNotIn('proof', result); self.assertNotIn('reader', result)
        self.assertFalse((ws/'proofs').exists()); self.assertFalse((ws/'readers').exists())
        self.assertFalse(result['source_text_verified'])
        blocked = json.loads(Path(result['next_batch']).read_bytes())
        self.assertEqual((blocked['action'],blocked['tasks']), ('fix_generated_language',[]))
        report = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual({(r['field'],r['panel']) for r in report['generated_mismatches']},
                         {('board.alt','c001-p001'), ('svg.text','c001-p001')})
        board['panels'][0]['alt'] = 'The woman holds a red coat under the bridge.'
        bp.write_text(json.dumps(board), encoding='utf8'); art.unlink()
        self.assertEqual(self.build('--proof')['status'], 'proof')

    def test_build_uses_document_language_hint_for_sparse_prose(self):
        self.book = self.home/'sparse.html'
        self.book.write_text('<html lang="vi-VN"><head><title>Mai</title></head>'
                             '<body><h1>Mai</h1><p>Linh!</p></body></html>', encoding='utf8')
        result = self.build('--proof')
        report = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual((report['declared_languages'],report['basis'],result['target_language']),
                         (['vi'],'metadata','vi'))
        self.assertEqual(result['status'], 'proof')

    def test_each_english_navigation_label_is_rejected_in_vietnamese_book(self):
        # The two *source titles* are English UI strings. They must not license
        # the same words in a generated header/footer (or be 'fixed' themselves).
        self.book = self.home/'Contents.txt'
        self.book.write_text('# Next chapter →\n'+'\n\n'.join([VI]*26)+'\n\n# Back to contents\n'+VI,
                             encoding='utf8')
        render = comics.render
        replacements = [('Mục lục', 'Contents'), ('← Trước', '← Previous'),
                        ('Phần tiếp →', 'Next part →'), ('Chương tiếp →', 'Next chapter →'),
                        ('Về mục lục', 'Back to contents'), ('Phần 1/2','Part 1 of 2'),
                        ('Phần 2/2','Part 2 of 2'), ('Chương 01','Chapter 01'), ('Chương 02','Chapter 02'),
                        ('Bản nháp bố cục — chưa hoàn thiện','Layout proof — not a finished comic'),
                        ('Bản nháp bố cục','Layout proof'), ('Hình minh họa tạm','Placeholder art')]
        def regress(*args, **kwargs):
            files = render(*args, **kwargs)
            for name in files:
                if name.endswith('.html'):
                    for vi,en in replacements:
                        files[name] = files[name].replace(vi.encode(), en.encode())
            return files
        valid = self.build('--proof')
        self.assertEqual(valid['status'], 'proof')
        normal = json.loads(Path(valid['language_report']).read_bytes())
        self.assertEqual((normal['reader_chrome_policy'],normal['reader_chrome_status']),
                         ('target_locale','matches_policy'))
        with patch.object(comics,'render',regress):
            result = self.build('--proof')
        self.assertEqual(result['status'], 'needs_language_review'); self.assertNotIn('proof',result)
        blocked = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual(blocked['reader_chrome_status'], 'needs_language_review')
        # Independently regress each role so the bounded issue list cannot mask
        # an untested link beyond the first 32 placeholder warnings.
        for vi,en in replacements:
            def one(*args, **kwargs):
                return {k:(v.replace(vi.encode(),en.encode()) if k.endswith('.html') else v)
                        for k,v in render(*args, **kwargs).items()}
            with self.subTest(label=en), patch.object(comics,'render',one):
                result = self.build('--proof')
                self.assertEqual(result['status'], 'needs_language_review')
                rows = json.loads(Path(result['language_report']).read_bytes())['generated_mismatches']
                self.assertTrue(any(en in r['excerpt'] and 'expected' in r for r in rows))
        # A short nonstandard word must not pass just because it isn't in the
        # English/Vietnamese lexicons.
        def short(*args, **kwargs):
            files = render(*args, **kwargs)
            files['index.html'] = files['index.html'].replace('>Mục lục</a>'.encode(),b'>Yo</a>',1)
            return files
        with patch.object(comics,'render',short):
            self.assertEqual(self.build('--proof')['status'], 'needs_language_review')

    def test_unsupported_document_language_has_neutral_not_verified_french_chrome(self):
        self.book = self.home/'Lyon.html'
        self.book.write_text('<html lang="fr"><head><title>Contents</title></head>'
                             '<body><h1>Next chapter →</h1><p>Lyon!</p></body></html>', encoding='utf8')
        result = self.build('--proof'); report = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual((result['status'],result['target_language']), ('proof','fr'))
        self.assertEqual((report['basis'],report['reader_chrome_policy'],report['reader_chrome_status']),
                         ('metadata','neutral_unsupported_target','matches_policy'))
        self.assertNotIn('fr',report['supported_text_languages'])
        page = Path(result['proof']).read_text(encoding='utf8')
        self.assertIn('>☰</a>',page); self.assertIn('>01</p>',page)
        render = comics.render
        def english(*args, **kwargs):
            files = render(*args, **kwargs)
            files['index.html'] = files['index.html'].replace('>☰</a>'.encode(),b'>Contents</a>',1)
            return files
        with patch.object(comics,'render',english):
            result = self.build('--proof')
        self.assertEqual(result['status'], 'needs_language_review')
        row, = json.loads(Path(result['language_report']).read_bytes())['generated_mismatches']
        self.assertEqual((row['language'],row['expected']), ('en','☰'))

    def test_unknown_target_explicitly_reports_english_ui_fallback(self):
        self.book.write_text('# Mai\nLinh!', encoding='utf8')
        result = self.build('--proof')
        report = json.loads(Path(result['language_report']).read_bytes())
        self.assertEqual((result['target_language'],report['reader_chrome_policy'],
                          report['reader_chrome_status'],report['generated_status']),
                         (None,'english_no_target','matches_policy','no_target'))

    def test_rendered_only_wrong_title_or_shot_label_blocks_demo_delivery(self):
        render = comics.render
        for old, new, field in [(b'<title>',('<title>'+VI+' — ').encode(),'html.title'),
                                (b'</header>',('<p class="kicker">'+VI+'</p></header>').encode(),'html.p')]:
            def inject(*args, **kwargs):
                files = render(*args, **kwargs); files['index.html'] = files['index.html'].replace(old,new,1)
                return files
            args = comics.parser().parse_args(['--demo','--scope','whole','--workspace',str(self.home/'demo')])
            with self.subTest(field=field), patch.object(comics,'render',inject), contextlib.redirect_stdout(io.StringIO()):
                result = comics.run(args)
                self.assertEqual(result['status'], 'needs_language_review'); self.assertNotIn('reader_zip',result)
                mismatch, = json.loads(Path(result['language_report']).read_bytes())['generated_mismatches']
                self.assertEqual((mismatch['file'],mismatch['field']), ('index.html',field))

    def test_vietnamese_chrome_english_source_heading_and_reverse_mismatch(self):
        heading = 'She waited at the old station'
        self.book.write_text('# '+heading+'\n'+VI+' '+VI+'\n\n'+VI, encoding='utf8')
        result = self.build('--proof')
        self.assertEqual((result['status'],result['target_language']), ('proof','vi'))
        page = Path(result['proof']).read_text(encoding='utf8')
        self.assertIn('lang="vi"',page); self.assertIn('Mục lục',page); self.assertIn(heading,page)
        bp = Path(result['workspace'])/'boards/c001.json'; b = json.loads(bp.read_bytes())
        b['panels'][0]['alt'] = 'A woman waited in the street beside the river.'
        bp.write_text(json.dumps(b), encoding='utf8')
        self.assertEqual(self.build('--proof')['status'], 'needs_language_review')


if __name__ == '__main__':
    unittest.main()
