"""Offline language triage. Evidence, never a translation or a proof of absence."""
import re
import unicodedata
from collections import Counter, defaultdict
from html.parser import HTMLParser
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from press_documents import _xml


# Require several mutually supporting cues. An accent or even several name-like
# words aren't a passage. Unrecognised languages should stay unclassified.
_EN = set('''a an the and but or if that this these those as of in on at to for from with by
    into out over through under up down beside behind between toward near around before after
    across about against above beneath is are was were am be been being have has had do does did
    not just never no only very too we our us they them their it its she her he him his you your
    i my me who what where when while then there here said would could should will must still
    each another some again than every without until both'''.split())
_EN_WORDS = set('''woman man boy girl child children young old mother father hand hands face eyes hair
    light dark rain sky water house room street city river window door opens opened closes closed stood
    stands sits sitting standing walks walked walking looks looking looked saw sees turned watched held
    holding waited waits ran heard says slowly quietly behind outside inside through toward left right
    away night day morning little wind boat shore letter table shadow long small red blue green black
    white illustration panel close wide shot view lantern whisper whispered smile smiled voice train
    station forest trees waves bridge road sun moon sea bed gate open steps turns rushes kitchen called
    ordered love help stop wait can go stay see come hear enter leave mean move run home please burning
    flame field streets empty alone figure faces past dusk sunrise sunset'''.split())
_VI = set('''tôi ta mình chúng họ cô anh em bà ông bạn nó hắn nàng chị mẹ cha một những các chiếc cái
    con người và là đã đang sẽ vẫn cũng chỉ lại còn rất cùng rồi nhưng mà thì vì nên nếu như khi lúc
    từ với tới đến vào trong trên dưới sau trước qua ngoài giữa bên cạnh nơi về cho để ở của bằng theo
    không chưa phải đừng hãy nhé đâu đây kia ấy đó này gì sao thấy nhìn nghe nói đứng mở bước đi cầm
    ngồi chạy quay khẽ bỗng chợt tựa chẳng biết được vừa nhiều mấy mọi ai bao nhiêu tại lên xuống'''.split())
_VI_WORDS = set('''đêm sáng trời mưa nước trăng nắng đường phố đứng nhà cửa sổ sông biển thuyền gió
    cánh tay bàn chân mắt đầu tóc gái trai bé nhỏ lớn già trẻ cảnh tranh ảnh hình vẽ toàn cận góc rộng
    bóng tối ánh lặng im tiếng gọi hỏi trả lời chờ đợi bến rừng núi chậm xa gần đỏ xanh vàng trắng đen
    bức nhìn thẳng lưng đọc sách cười khẽ yêu xin chào cảm ơn ngọn đèn thổi lá cây rơi mặt đất phụ nữ
    đàn ông áo quần phòng cũ mơ ngày khu ngay phía bình yên tĩnh chiều hoàng hôn'''.split())
_KNOWN_VI = _VI | _VI_WORDS
_VI_MARK = re.compile('[ăđơưạ-ỹ]')
# English glue also used in other languages is weak evidence, especially alone.
_WEAK_EN = set('a an as in on to no me at am or be i'.split())
# Vietnamese names often contain these forms; title case does not make them grammar.
_NAME_VI = set('nguyễn trần lê lý phạm phan đặng huỳnh hoàng vũ võ đỗ bùi ngô dương đinh hồ trịnh cao lâm thạch đoàn tạ anh em cô ông bà minh văn thị thu hà thanh hồng phương ánh hiếu thảo linh nam đức châu chí mỹ như nhi long mai ngọc tú tuấn hải bình hương kiều quyên quốc khánh ngạn cường hưng hạnh nhật bảo duy hoa đào nhân'.split())
_WORD = re.compile(r'(?:[^\W\d_]|[̀-ͯ])+')  # retain decomposed marks and original offsets
_CLAUSE = re.compile('[^.!?…;:,，。！？；：\n\r“”«»"—]+')
_LIMIT = 32  # keep totals, never put a full manuscript or asset in the report


def _token(m):
    raw = m.group(); w = unicodedata.normalize('NFC', raw).casefold()
    if w in _KNOWN_VI or _VI_MARK.search(w):
        lang, grammar = 'vi', w in _VI and (raw.islower() or w not in _NAME_VI)
    elif w in _EN or w in _EN_WORDS:
        lang, grammar = 'en', w in _EN and w not in _WEAK_EN
    else:
        lang, grammar = None, False
    return (m.start(), m.end(), w, lang, grammar, raw.islower())


def _has_local_evidence(hits, lang):
    words = {x[2] for x in hits}
    if lang == 'en':
        return len(words) >= 3 and (any(x[4] for x in hits) or
                                    (bool(words & _EN) and len(words & _EN_WORDS) >= 2))
    lower = sum(x[5] and x[2] not in _NAME_VI for x in hits)
    marked = any(_VI_MARK.search(x[2]) or x[2] in _VI_WORDS for x in hits)
    grammar = sum(x[4] for x in hits)
    return ((grammar and len(words) >= 3 and len(words & _KNOWN_VI) >= 2 and
             marked and (lower >= 2 or grammar >= 2)) or
            (len((words & _VI_WORDS)-_NAME_VI) >= 3 and
             sum(bool(_VI_MARK.search(w)) for w in words-_NAME_VI) >= 2) or
            (words in ({'xin','chào'}, {'cảm','ơn'}) and lower))


def _units(text):
    # A scanned transcript may have no punctuation for megabytes. Bound working
    # memory; prefer a cut within a sustained run, not at a change of language.
    for clause in _CLAUSE.finditer(text):
        buf = []
        for m in _WORD.finditer(text, *clause.span()):
            buf.append(_token(m))
            if len(buf) >= 512 and (len(buf) >= 1024 or
                                    all(x[3] == buf[-1][3] for x in buf[-12:])):
                yield buf[:-4]; buf = buf[-4:]
        if buf:
            yield buf


def _mask_weak_vi_runs(words):
    # A bare name or a loanword should not split the surrounding sentence into
    # two fragments too short to identify. Promote only locally supported runs.
    tagged = [i for i,x in enumerate(words) if x[3]]
    start = 0
    for j in range(1, len(tagged)+1):
        i = tagged[j-1]; lang = words[i][3]
        if j < len(tagged) and words[tagged[j]][3] == lang and tagged[j]-i <= 5:
            continue
        indices = tagged[start:j]
        if lang == 'vi' and not _has_local_evidence([words[k] for k in indices], lang):
            for k in indices:
                a,b,w,_,_,lower = words[k]
                words[k] = (a,b,w,None,False,lower)
        start = j


def _analyse(text):
    """Yield (language, start, end, word weight); offsets are into untouched text."""
    for words in _units(text):
        if any(x[3] == 'vi' for x in words) and any(x[3] == 'en' for x in words):
            _mask_weak_vi_runs(words)
        i = covered = 0
        while i < len(words):
            lang = words[i][3]
            if not lang:
                i += 1
                continue
            first = last = i
            i += 1
            # Don't average a short foreign passage away, even without punctuation.
            while i < len(words) and (words[i][3] == lang or
                                      (not words[i][3] and i-last <= 4)):
                if words[i][3]:
                    last = i
                i += 1
            hits = [x for x in words[first:last+1] if x[3] == lang]
            if not _has_local_evidence(hits, lang):
                continue
            # Include nearby unidentified words at the outer edges of a clause,
            # not arbitrary unknown prose or the neighbouring language.
            if first <= 2 and not any(x[3] for x in words[:first]):
                first = 0
            if len(words)-last <= 3 and not any(x[3] for x in words[last+1:]):
                last = len(words)-1
            count = last-first+1
            covered += count
            yield lang, words[first][0], words[last][1], count
        unknown = len(words)-covered
        # Han/kana and similar unspaced scripts are not one token per paragraph.
        unknown += sum((x[1]-x[0])//3 for x in words if not x[3] and
                       any('　' <= c <= '鿿' for c in x[2]))
        if unknown:
            yield None, 0, 0, unknown


def _language_tag(value):
    if not isinstance(value, str):
        return None
    tag = value.strip().lower()
    tag = {'english':'en', 'vietnamese':'vi'}.get(tag, tag)
    if re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]{1,8})*', tag):
        base = tag.split('-')[0]
        if base not in ('und', 'zxx', 'xx', 'zz'):
            return {'eng':'en', 'vie':'vi'}.get(base, base)
    return None


def declared_languages(path):
    """Optional bounded metadata from a *successfully imported* native file."""
    ext = path.suffix.lower(); values = []
    if ext in ('.html', '.htm', '.xhtml'):
        class RootLanguage(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == 'html' and not values:
                    values.append(dict(attrs).get('lang') or dict(attrs).get('xml:lang'))
        with path.open('rb') as f:
            RootLanguage().feed(f.read(32768).decode('utf-8-sig', errors='ignore'))
    elif ext in ('.epub', '.docx', '.odt'):
        try:
            with ZipFile(path) as z:
                def document(name):
                    if z.getinfo(name).file_size > 256*1024:
                        raise ValueError('Not a small metadata part')
                    with z.open(name) as f:
                        return _xml(f.read(256*1024+1))
                if ext == '.epub':
                    container = document('META-INF/container.xml')
                    rootfile = container.find('.//{*}rootfile')
                    meta = document(rootfile.get('full-path', '')) if rootfile is not None else None
                    nodes = [] if meta is None else meta.findall('./{*}metadata/{*}language')
                else:
                    meta = document('docProps/core.xml' if ext == '.docx' else 'meta.xml')
                    nodes = meta.findall('.//{http://purl.org/dc/elements/1.1/}language')
                values.extend(n.text for n in nodes)
        except (BadZipFile, KeyError, ValueError, NotImplementedError):
            pass  # Missing/unsupported optional metadata is not an import failure.
    return sorted({tag for tag in map(_language_tag, values) if tag})


def _excerpt(text, start, end):
    return text[start:min(end, start+96)] + ('…' if end-start > 96 else '')


def source_profile(book, signature, declared=()):
    declared = sorted({tag for tag in map(_language_tag, list(declared)+[book.get('language')]) if tag})
    counts = Counter(); totals = Counter(); samples = defaultdict(list)
    for ci, chapter in enumerate(book['chapters'], 1):
        for pi, paragraph in enumerate(chapter['paragraphs'], 1):
            text = paragraph['text']
            previous = row = None; end = 0
            for lang, a, b, count in _analyse(text):
                counts[lang] += count
                if not lang:
                    continue
                if lang == previous and not _WORD.search(text, end, a):
                    # Two adjacent quoted sentences are one source passage.
                    if row is not None:
                        row.update(end=b, excerpt=_excerpt(text, row['start'], b))
                else:
                    totals[lang] += 1; row = None
                    if len(samples[lang]) < _LIMIT:
                        row = dict(chapter=ci, paragraph=pi, start=a, end=b,
                                   language=lang, excerpt=_excerpt(text, a, b))
                        samples[lang].append(row)
                previous, end = lang, b
    ranked = sorted(((v,k) for k,v in counts.items() if k), reverse=True)
    total = sum(counts.values()); known = total-counts[None]
    dominant = target = None; status = 'unknown'; confidence = 'low'; basis = 'insufficient_evidence'
    if ranked and known >= 4 and known >= total*.45:
        lead, lang = ranked[0]
        if len(ranked) > 1 and lead < known*.62:
            status = 'multilingual'; basis = 'paragraphs'
        elif lead >= total*.45:
            dominant = target = lang; status = 'dominant'; basis = 'paragraphs'
            confidence = 'high' if lead >= 12 and lead >= total*.6 else 'medium'
    if len(declared) == 1 and declared[0] != 'mul':
        hint = declared[0]
        if status == 'unknown' or hint == dominant:
            dominant = target = hint; status = 'dominant'; basis = 'metadata'
            confidence = 'high' if ranked and ranked[0][1] == hint and ranked[0][0] >= 6 else 'medium'
        elif status == 'dominant':
            basis = 'metadata_conflict'  # Never discard clear contrary prose evidence.
            if confidence != 'high':
                dominant = target = None; status = 'unknown'; confidence = 'low'
    elif declared and status != 'dominant':
        status = 'multilingual'; basis = 'metadata'
    minority = [k for k in sorted(totals) if target and k != target]
    return dict(schema=1, source_sha256=signature, source_scope='all_imported_chapters',
                supported_text_languages=['en','vi'], declared_languages=declared,
                source_status=status, dominant_language=dominant, confidence=confidence, basis=basis,
                target_language=target, evidence_words=dict(sorted((k,v) for k,v in counts.items() if k)),
                unclassified_words=counts[None], source_anomaly_count=sum(totals[k] for k in minority),
                source_anomalies=[row for k in minority for row in samples[k]][:_LIMIT],
                reader_chrome_policy=('target_locale' if target in ('en','vi') else
                                      'neutral_unsupported_target' if target else 'english_no_target'),
                reader_chrome_status='not_checked',
                generated_status='not_checked', generated_mismatch_count=0, generated_mismatches=[],
                directions='Inspect source anomaly locations; preserve every source word, including intentional language changes. Use target_language for new reader-facing text; if unset, follow the local passage and review manually. Fix board.alt in the panel board, svg.* in the local plate, or html.* in the producing label/renderer; then rerun.',
                limits='Offline English/Vietnamese prose cues; other languages, short and ambiguous text can be missed. Chapter/paragraph are 1-based; offsets are 0-based, half-open Unicode code points in imported text. Up to 32 examples per list. No OCR or visual inspection of raster images or outlined glyphs.')


def _mismatch(report, text, a, b, field, language, **location):
    report['generated_status'] = 'needs_language_review'
    report['generated_mismatch_count'] += 1
    if len(report['generated_mismatches']) < _LIMIT:
        report['generated_mismatches'].append(dict(location, field=field, language=language,
                                                    start=a, end=b, excerpt=_excerpt(text, a, b)))


def check_text(report, text, field, **location):
    target = report['target_language']
    if not target:
        if not report['generated_mismatch_count']:
            report['generated_status'] = 'no_target'
        return
    if report['generated_status'] == 'not_checked':
        report['generated_status'] = 'no_flagged_text'
    for lang, a, b, _ in _analyse(text):
        if lang and lang != target:
            _mismatch(report, text, a, b, field, lang, **location)


def check_svg(report, blob, panel, filename, source=''):
    """Input is an accepted inert SVG. Ignore geometry and unused definitions."""
    if not report['target_language']:
        return
    root = ET.fromstring(blob)
    ids = {el.get('id'): el for el in root.iter() if el.get('id')}
    pending = [root]; seen = set()
    while pending:
        node = pending.pop()
        if node in seen or node.get('opacity') == '0':
            continue
        seen.add(node)
        tag = node.tag.rsplit('}', 1)[-1]
        if tag in ('text', 'title', 'desc'):
            literal = ''.join(node.itertext()).strip()
            # Explicitly positioned tspans can be separate words/lines even if
            # there is no XML whitespace between them.
            if tag == 'text' and any(el.get('x') is not None for el in node):
                literal = ' '.join(s.strip() for s in node.itertext() if s.strip())
            if tag != 'text' or literal not in source:
                check_text(report, literal, 'svg.'+tag, panel=panel, file=filename)
        if 'aria-label' in node.attrib:
            check_text(report, node.attrib['aria-label'], 'svg.aria-label', panel=panel, file=filename)
        pending.extend(el for el in reversed(list(node)) if el.tag.rsplit('}',1)[-1] not in
                       ('defs','symbol','pattern','clipPath','linearGradient','radialGradient'))
        for k, v in node.attrib.items():
            ref = v[1:] if k.rsplit('}',1)[-1] == 'href' and v.startswith('#') else None
            if k in ('fill','stroke','clip-path') and v.startswith('url(#') and v.endswith(')'):
                ref = v[5:-1]
            if ref in ids:
                pending.append(ids[ref])


# Closed, short UI vocabulary. A prose classifier cannot verify “Contents” or
# “←”. Compare those slots to their actual contract, never to a list of titles.
# Columns are English, Vietnamese, and neutral navigation for unsupported locales.
_UI = {
    'contents': ('Contents', 'Mục lục', '☰'),
    'back': ('Back to contents', 'Về mục lục', '☰'),
    'prev': ('← Previous', '← Trước', '←'),
    'next_part': ('Next part →', 'Phần tiếp →', '→'),
    'next_chapter': ('Next chapter →', 'Chương tiếp →', '→'),
    'chapter': ('Chapter {ci:02}', 'Chương {ci:02}', '{ci:02}'),
    'part': ('Part {part} of {count}', 'Phần {part}/{count}', '{part}/{count}'),
    'proof_banner': ('Layout proof — not a finished comic', 'Bản nháp bố cục — chưa hoàn thiện', '⚠'),
    'proof_prefix': ('Layout proof — ', 'Bản nháp bố cục — ', '⚠ — '),
    'placeholder': ('Placeholder art', 'Hình minh họa tạm', '▧'),
}


def check_reader(report, files, book_title, chapters, *, proof=False):
    from press_render import chapter_name
    target = report['target_language']
    locale = 1 if target == 'vi' else 0 if target in ('en', None) else 2
    pages = {}
    for ci, chapter in enumerate(chapters, 1):
        count = 1
        while chapter_name(ci, count+1) in files:
            count += 1
        for part in range(1, count+1):
            pages[chapter_name(ci, part)] = (ci, part, count, chapter['title'])
    # Structural completeness and exact source lettering are verified separately.
    report['reader_chrome_status'] = 'not_checked'
    check_text(report, '', 'html')

    class Labels(HTMLParser):
        def __init__(self, filename):
            super().__init__(); self.filename = filename; self.panel = None; self.stack = []
            self.page = pages.get(filename); self.in_letters = False; self.capture = None
            self.ci, self.part, self.count, self.heading = self.page or (0,1,1,book_title)
            self.suffix = [' · '+s.format(part=self.part,count=self.count) if self.count > 1 else ''
                           for s in _UI['part']]
            self.footer_links = 0

        def compare(self, text, field, options):
            text = text.strip(); expected = options[locale].strip()
            if text == expected:
                if report['reader_chrome_status'] == 'not_checked':
                    report['reader_chrome_status'] = 'matches_policy'
                return
            found = next((l for l,v in zip(('en','vi','zxx'),options) if text == v.strip()), None)
            if found is None:
                evidence = text
                if field == 'title':
                    for title in (book_title, self.page[3] if self.page else ''):
                        if title: evidence = evidence.replace(title, ' ')
                recognised = {l for l,_,_,_ in _analyse(evidence) if l}
                found = recognised.pop() if len(recognised) == 1 else None
            # An unexpected fixed label is actionable even when too short to
            # assign a language. Do not turn that uncertainty into a guess.
            report['reader_chrome_status'] = 'needs_language_review'
            _mismatch(report, text, 0, len(text), 'html.'+field, found, file=self.filename,
                      panel=self.panel, reason='unexpected_reader_label', expected=_excerpt(expected,0,len(expected)))

        def labels(self, tag, attrs, parent):
            if tag not in ('title','h1','b','p','strong','a'):
                return None
            # Construct expected document labels with source titles intact. A
            # source named “Contents” remains “Contents”, even in a Vietnamese book.
            if tag == 'title':
                return [(_UI['proof_prefix'][i] if proof else '') +
                        (self.heading+self.suffix[i]+' — '+book_title if self.page else book_title) for i in range(3)]
            if tag == 'h1' or (tag == 'b' and parent == 'header'):
                return [self.heading if tag == 'h1' else book_title]*3
            if tag == 'p' and attrs.get('class') == 'kicker' and parent == 'main':
                return ([_UI['chapter'][i].format(ci=self.ci)+self.suffix[i] for i in range(3)]
                        if self.page else _UI['contents'])
            if tag == 'p' and attrs.get('class') == 'proof-banner':
                return _UI['proof_banner']
            if tag == 'strong' and attrs.get('class') == 'placeholder-label':
                return _UI['placeholder']
            if tag == 'a':
                if parent == 'header':
                    return _UI['contents']
                if parent == 'footer':
                    self.footer_links += 1
                    rel = attrs.get('rel')
                    if rel == 'prev': return _UI['prev']
                    if rel == 'next': return _UI['next_part' if self.part < self.count else 'next_chapter']
                    return _UI['contents' if self.footer_links == 1 else 'back']
                dest = pages.get(attrs.get('href'))
                if not self.page and dest and parent == 'li':
                    _, p, total, heading = dest
                    self.stack[-1]['toc'] = dest
                    return [heading]*3 if p == 1 else [s.format(part=p,count=total) for s in _UI['part']]
            return None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs); parent = self.stack[-1]['tag'] if self.stack else None
            if tag == 'html' and _language_tag(attrs.get('lang')) != target:
                actual = attrs.get('lang','')
                self.compare(actual,'lang',[target or 'und']*3)
            if tag == 'figure': self.panel = attrs.get('id')
            if tag == 'span' and 'data-p' in attrs: self.in_letters = True
            for k in ('alt', 'aria-label', 'title'):
                if not attrs.get(k): continue
                if (proof and k == 'alt' and attrs.get('src','').startswith('proof-art/') and
                        re.fullmatch(r'A (?:coast|forest|city|night|room|hills) illustration\.', attrs[k])):
                    continue
                check_text(report, attrs[k], 'html.'+k, panel=self.panel, file=self.filename)
            if tag not in ('img','link','meta','br','hr','input'):
                options = self.labels(tag,attrs,parent)
                self.stack.append({'tag':tag})
                if options is not None and self.capture is None:
                    self.capture = (len(self.stack),tag,options,[])

        def handle_endtag(self, tag):
            if tag == 'span': self.in_letters = False
            if tag == 'figure': self.panel = None
            if self.capture and self.capture[0] == len(self.stack):
                _,field,options,parts = self.capture
                self.compare(''.join(parts),field,options); self.capture = None
            if self.stack: self.stack.pop()

        def handle_data(self, text):
            if self.in_letters: return
            if self.capture:
                self.capture[3].append(text); return
            text = text.strip()
            if not self.stack or not text: return
            frame = self.stack[-1]; tag = frame['tag']
            if tag == 'li' and frame.get('toc'):
                _,n,total,_ = frame['toc']
                self.compare(text, 'li', ['· '+s.format(part=n,count=total) for s in _UI['part']]); return
            check_text(report, text, 'html.'+tag, panel=self.panel, file=self.filename)

    for name, data in files.items():
        if name.endswith('.html'):
            page = Labels(name); page.feed(data.decode('utf-8')); page.close()
