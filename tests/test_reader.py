"""Offline reader contract, including text and emphasis across real page turns."""
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import unittest
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1] / 'skills' / 'novel-to-comics'
sys.path.insert(0, str(ROOT))
import comics
from press_render import render
from press_style import THEMES


class Page(HTMLParser):
    """Read what is in the captions, independently of data-p/start/end or verify()."""
    def __init__(self, data):
        super().__init__()
        self.figures, self.images, self.links, self.resources, self.text = [], [], [], [], []
        self.in_caption = self.italic = False
        self.feed(data.decode('utf-8'))
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a':
            self.links.append((a.get('rel'), a['href']))
        if tag in ('a', 'link', 'img'):
            self.resources.append(a['src'] if tag == 'img' else a['href'])
        if tag == 'img':
            self.images.append(a)
        if tag == 'figure':
            self.figures.append((a['id'], a['class'].split()))
        if tag == 'figcaption':
            self.in_caption = True
        if tag == 'em':
            self.italic = True

    def handle_data(self, data):
        if self.in_caption:
            self.text.append((data, self.italic))

    def handle_endtag(self, tag):
        if tag == 'figcaption':
            self.in_caption = False
        if tag == 'em':
            self.italic = False


def edition(sizes):
    original, assembled, assets = [], [], {}
    for ci, size in enumerate(sizes, 1):
        beats = [f'{ci}.{i}: “雲, 🌊 & <é>!”\t\r\n' for i in range(1, size+1)]
        text = ''.join(beats)
        edge = sum(map(len, beats[:25]))
        italics = [[0, 4]]
        if size > 25:
            italics.append([edge-11, edge+7])  # One emphasis crosses a file boundary.
        last = ' «끝.» '
        pars = [{'text': text, 'italics': italics}, {'text': last, 'italics': [[2, 3]]}]
        chapter = {'title': 'Repeated <title> 雲', 'paragraphs': pars}
        cuts = []
        end = 0
        for beat in beats:
            end += len(beat)
            cuts.append({'end': [1, end], 'shot': 'wide', 'scene': 'coast', 'alt': 'Local plate & sea.'})
        cuts[0]['shot'] = 'splash'
        cuts[-1]['end'] = [2, len(last)]  # A single panel can also contain multiple paragraphs.
        board = {'speech': [[1, max(1, edge-6), min(len(text), edge+4)]], 'panels': cuts}
        compiled = comics.compile_board(ci, chapter, board)
        original.append(chapter)
        assembled.append(compiled)
        assets.update({p['id']: 'art/' + p['id'] + '.svg' for p in compiled['panels']})
    files = render('Book & sky', assembled, THEMES['ocean'], assets)
    return original, assembled, assets, files


class ReaderTests(unittest.TestCase):
    def test_bounded_segments_navigation_resources_and_fidelity(self):
        source, compiled, assets, files = edition([51, 25, 26])
        self.assertEqual(files, render('Book & sky', compiled, THEMES['ocean'], assets))
        names = ['index.html', 'ch001-part002.html', 'ch001-part003.html',
                 'ch002.html', 'ch003.html', 'ch003-part002.html']
        sizes = [25, 25, 1, 25, 25, 1]
        toc = Page(files['contents.html'])
        self.assertEqual(toc.links, [(None, name) for name in names])
        self.assertFalse(toc.text or toc.figures or toc.images)
        self.assertEqual(set(files), set(names) | {'contents.html', 'press.css', 'folio.svg'})
        # Simulate opening a moved/unzipped edition by file URL, not at a web root.
        folder = 'file:///offline%20books/edition/'
        available = {urljoin(folder, path) for path in set(files) | set(assets.values())}
        by_chapter = [[] for _ in source]
        for idx, (name, size, ci) in enumerate(zip(names, sizes, [0, 0, 0, 1, 2, 2])):
            page = Page(files[name])
            self.assertEqual([u for rel, u in page.links if rel == 'prev'], names[max(0, idx-1):idx])
            self.assertEqual([u for rel, u in page.links if rel == 'next'], names[idx+1:idx+2])
            self.assertIn((None, 'contents.html'), page.links)
            for url in page.resources + toc.resources:
                self.assertFalse(urlsplit(url).scheme or url.startswith('/'))
                self.assertIn(urljoin(urljoin(folder, name), url), available)
            self.assertNotIn(b'<script', files[name])
            self.assertEqual(len(page.figures), size)
            self.assertEqual([img['src'] for img in page.images], [assets[pid] for pid, _ in page.figures])
            self.assertEqual(page.images[0]['loading'], 'eager')
            self.assertEqual(page.images[0]['fetchpriority'], 'high')
            for img in page.images[1:]:
                self.assertEqual(img['loading'], 'lazy')
                self.assertEqual(img['decoding'], 'async')
                self.assertNotEqual(img.get('fetchpriority'), 'high')
            self.assertIn('hero', page.figures[0][1])
            self.assertEqual(sum('opening' in classes for _, classes in page.figures), int(idx in (0, 3, 4)))
            by_chapter[ci].extend(page.text)
        for chapter, lettering in zip(source, by_chapter):
            pars = chapter['paragraphs']
            self.assertEqual(''.join(t for t, _ in lettering), ''.join(p['text'] for p in pars))
            expected = ''.join('1' if any(a <= i < b for a, b in p['italics']) else '0'
                               for p in pars for i in range(len(p['text'])))
            self.assertEqual(''.join(('1' if em else '0') * len(t) for t, em in lettering), expected)
        self.assertIn(b'class="balloon"', files['ch001-part002.html'])
        # Dict/ZIP directory order is not reading order.
        comics.verify(dict(reversed(list(files.items()))), source)

    def test_page_turn_failures_and_text_mutations_are_rejected(self):
        source, _, _, files = edition([51, 26])
        middle = 'ch001-part002.html'
        def substitute(name, old, new):
            self.assertIn(old, files[name])
            return {**files, name: files[name].replace(old, new, 1)}
        no_middle = files.copy()
        del no_middle[middle]
        failures = {
            'missing middle': no_middle,
            'extra copy': {**files, 'ch001-part004.html': files[middle]},
            'swapped chapters': {**files, 'index.html': files['ch002.html'], 'ch002.html': files['index.html']},
            'swapped parts': {**files, middle: files['ch001-part003.html'], 'ch001-part003.html': files[middle]},
            'skipped next': substitute('index.html', b'href="ch001-part002.html"', b'href="ch002.html"'),
            'wrong previous chapter tail': substitute('ch002.html', b'href="ch001-part003.html"', b'href="index.html"'),
            'reordered contents': substitute('contents.html', b'href="index.html"', b'href="ch002.html"'),
            'same length text substitution': substitute(middle, b'1.27', b'2.27'),
            'emphasis lost': {**files, middle: files[middle].replace(b'<em>', b'').replace(b'</em>', b'')},
            'hidden lettering instead of visible': substitute(middle, b'<figcaption>', b'<figcaption hidden>'),
            'shadow transcript': substitute(middle, b'</main>', b'<p hidden>1.27</p></main>'),
            'unmarked duplicate in caption': substitute(middle, b'</figcaption>', b'1.27</figcaption>'),
            'contents masquerades as source': {**files, 'contents.html': files['index.html']},
        }
        duplicate = re.search(rb'<span class="(?:narration|balloon)"[^>]*>.*?</span>', files[middle], re.S)[0]
        failures['duplicated run'] = substitute(middle, duplicate, duplicate * 2)
        for desc, candidate in failures.items():
            with self.subTest(desc=desc), self.assertRaises(ValueError):
                comics.verify(candidate, source)
        changed = [*source[:-1], dict(source[-1], paragraphs=[{'text': 'some other original'}])]
        with self.assertRaises(ValueError):
            comics.verify(files, changed)

    def test_long_proof_and_chapter_number_boundaries(self):
        source, chapters, assets, _ = edition([1] * 9 + [251])
        # Proof plates stay local and labeled. Only the first real panel of each
        # chapter receives the splash, even when a chapter runs to 11 segments.
        del assets['c010-p026']
        files = render('Book & sky', chapters, THEMES['ocean'], assets, proof=True)
        proof = Page(files['ch010-part002.html'])
        plate = proof.images[0]
        self.assertEqual(plate['loading'], 'eager')
        self.assertEqual(plate['fetchpriority'], 'high')
        self.assertIn(b'<svg xmlns=', files[plate['src']])
        self.assertNotIn(b'<svg', files['ch010-part002.html'])
        self.assertIn(b'Placeholder art', files['ch010-part002.html'])
        self.assertNotIn(b'Placeholder art', files['ch010-part003.html'])
        for name, data in files.items():
            if name.endswith('.html'):
                self.assertIn(b'Layout proof', data)
                self.assertLessEqual(data.count(b'<figure '), 25)
        self.assertEqual(Page(files['ch010-part011.html']).figures[0][0], 'c010-p251')
        comics.verify(files, source)


if __name__ == '__main__':
    unittest.main()
