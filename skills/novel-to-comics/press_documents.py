"""Offline, bounded import of reflowable prose; offsets count Unicode code points.

Reads ZIP members in memory, never extracts or follows links. XML DTDs (except
bare HTML5 doctype), entities declared by the document, macros, embedded objects
and encryption aren't supported. Normal OOXML/ODF packages, FB2 bodies, static
UTF-8 HTML, XML-encoded XHTML, and UTF-8 prose Markdown are supported, not their
full layout engines. Limits: 64 MiB package, 4,096 entries, 96 MiB total declared
expansion, 12 MiB per parsed member or standalone text/XML, depth 96.
Headings start flat reading sections; consecutive headings share a section label.
Generated numbering, page furniture, CSS and non-italic typography aren't rendered.
Markdown supports ATX/setext headings, simple lists/quotes, inline links, escapes,
code spans and common emphasis, not arbitrary CommonMark extensions or raw HTML.
NeedsConversion means the text/layout needs another, reviewed import. It is NOT
an assertion that a file is safe to execute or open in an unsandboxed converter.
"""
import io
import posixpath
import re
import stat
import struct
import unicodedata
import zlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import TreeBuilder
from xml.parsers import expat
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


EXTENSIONS = {'.md', '.markdown', '.html', '.htm', '.xhtml', '.docx', '.odt', '.fb2'}
_MIB = 1024 * 1024
_FILE, _PART, _TOTAL = 64 * _MIB, 12 * _MIB, 96 * _MIB
_NODES, _DEPTH = 200000, 96


class NeedsConversion(ValueError):
    """This layout is outside the native prose subset; request a reviewed import."""


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _layout(feature):
    raise NeedsConversion(feature + ' needs a reviewed text conversion.')


def _xml(data):
    # Use Expat's declaration events, not an ASCII byte-pattern check (UTF-16!).
    builder = TreeBuilder()
    parser = expat.ParserCreate(namespace_separator='}')
    nodes = depth = 0

    def name(s):
        _check(len(s) < 1024, 'Overlong XML name.')
        return '{' + s if '}' in s else s

    def start(tag, attrs):
        nonlocal nodes, depth
        nodes += 1
        depth += 1
        _check(nodes <= _NODES and depth <= _DEPTH and len(attrs) <= 128,
               'XML exceeds the safe structure limit.')
        _check(not tag.startswith('http://www.w3.org/2001/XInclude}'), 'XML includes are not supported.')
        builder.start(name(tag), {name(k): v for k, v in attrs.items()})

    def end(tag):
        nonlocal depth
        builder.end(name(tag))
        depth -= 1

    def doctype(tag, system, public, internal):
        _check(tag.lower() == 'html' and not (system or public or internal),
               'Document types and entity declarations are not supported.')

    parser.StartDoctypeDeclHandler = doctype
    parser.ExternalEntityRefHandler = lambda *args: 0
    parser.ProcessingInstructionHandler = lambda target, text: _check(
        target.lower() != 'xml-stylesheet', 'XML stylesheet processing is not supported.')
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(data, True)
        return builder.close()
    except (expat.ExpatError, LookupError, UnicodeError) as e:
        raise ValueError('Invalid or unsupported document XML: ' + str(e)) from e


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _label(el):
    return ' '.join(''.join(el.itertext()).split()) if el is not None else ''


def _blocks(el):
    _check(not (el.text or '').strip() and not any((c.tail or '').strip() for c in el),
           'Invalid unwrapped text between document blocks.')
    return el


def _relative(base, target):
    # OPC part references may begin at the package root. They never name host paths.
    u = urlsplit(target)
    p = unquote(u.path)
    _check(not u.scheme and not u.netloc and not p.startswith('//') and
           '\\' not in p and ':' not in p and '\x00' not in p, 'Unsafe part reference.')
    joined = p[1:] if p.startswith('/') else posixpath.join(posixpath.dirname(base), p)
    member = posixpath.normpath(joined)
    _check(member not in ('.', '..') and not member.startswith('../'), 'Unsafe part reference.')
    return member


class _Package:
    def __init__(self, data):
        # ZipFile constructs an object for every central directory entry up front.
        # Bound the directory itself before allowing that allocation (non-ZIP64).
        eocd = data.rfind(b'PK\x05\x06', max(0, len(data) - 65557))
        _check(eocd >= 0 and eocd + 22 <= len(data), 'Invalid ZIP or encrypted office document.')
        disk, cd_disk, n, total, size, offset, comment = struct.unpack_from('<4H2IH', data, eocd + 4)
        _check(data[eocd-20:eocd-16] != b'PK\x06\x07' and disk == cd_disk == 0 and
               0 < n == total <= 4096 and size <= 2 * _MIB and
               offset + size == eocd and eocd + 22 + comment == len(data),
               'Invalid, multipart or oversized ZIP directory.')
        self.zip = ZipFile(io.BytesIO(data))
        self.members = set()
        budget = 0
        seen = set()
        _check(len(self.zip.infolist()) == total, 'Invalid ZIP member count.')
        for info in self.zip.infolist():
            path = info.orig_filename.rstrip('/')
            folded = path.casefold()
            _check(not ({'.', '..', ''} & set(path.split('/'))) and not any(c in path for c in '\\:\x00')
                   and folded not in seen and not stat.S_ISLNK(info.external_attr >> 16),
                   'Unsafe or duplicate ZIP member.')
            seen.add(folded)
            _check(not info.flag_bits & (1 | 64) and info.compress_type in (ZIP_STORED, ZIP_DEFLATED),
                   'Encrypted or unsupported ZIP member.')
            budget += info.file_size
            _check(budget <= _TOTAL, 'ZIP exceeds the uncompressed size limit.')
            if not info.is_dir():
                self.members.add(path)
            _check(not (folded.startswith(('basic/', 'scripts/')) or
                        any(s in ('activex', 'embeddings') for s in folded.split('/')) or
                        'vbaproject' in folded or folded.endswith(('.exe', '.dll', '.vba')) or
                        folded in ('encryptedpackage', 'encryptioninfo')),
                   'Macro, embedded executable/object or encrypted document is not supported.')

    def data(self, name):
        _check(name in self.members, 'Missing document part: ' + name)
        _check(self.zip.getinfo(name).file_size <= _PART, 'Document part exceeds the safe size limit.')
        # Never call read(-1) on a deflate stream: cap decompressor output per
        # call even when the directory understates the length. ZipExtFile checks CRC.
        with self.zip.open(name) as member:
            return b''.join(iter(lambda: member.read(64 * 1024), b''))

    def xml(self, name):
        return _xml(self.data(name))


class _Text:
    """Accumulate pieces without repeated string copies; merge adjacent italic runs."""
    def __init__(self):
        self.parts = []
        self.spans = []
        self.length = 0
        self.space = None

    def put(self, s, italic=False):
        if not s:
            return
        if self.space is not None:
            pending, self.space = self.space, None
            if self.parts and self.parts[-1][-1] not in '\n\t ' and not s.startswith('\n'):
                self.put(' ', pending)
        end = self.length + len(s)
        _check(end <= _PART and len(self.parts) < _NODES, 'Paragraph exceeds the safe import limit.')
        if italic:
            if self.spans and self.spans[-1][1] == self.length:
                self.spans[-1][1] = end
            else:
                self.spans.append([self.length, end])
        self.parts.append(s)
        self.length = end

    def flow(self, s, italic=False):
        # HTML/ODF collapsible whitespace, including across inline element boundaries.
        if not s:
            return
        italic = bool(italic)
        s = re.sub(r'[ \r\n\t\f]+', ' ', s)
        if s.startswith(' ') and self.space is None:
            self.space = italic
        self.put(s.strip(' '), italic)
        if s.endswith(' ') and self.space is None:
            self.space = italic

    def result(self):
        return {'text': ''.join(self.parts), 'italics': self.spans}


class _Book:
    def __init__(self, fallback):
        self.fallback, self.title = fallback, ''
        self.chapters, self.pending, self.pars, self.warnings = [], [], [], []

    def warn(self, s):
        if s not in self.warnings:
            self.warnings.append(s)

    def flush(self):
        if self.pars:
            self.chapters.append({'title': ' — '.join(s for _, s in self.pending) or self.title or self.fallback,
                                  'paragraphs': self.pars})
            self.pars, self.pending = [], []

    def heading(self, s, level=1):
        s = ' '.join(s.split())
        if not s:
            return
        self.flush()
        if (not self.chapters and len(self.pending) == 1 and self.pending[0][0] < level
                and (not self.title or self.title == self.pending[0][1])):
            self.title = self.pending.pop()[1]
        self.pending.append((level, s))

    def add(self, text):
        p = text.result()
        if p['text'].strip():
            self.pars.append(p)

    def result(self):
        self.flush()
        if self.pending and self.chapters:
            self.warn('Retained trailing headings as text in the last section.')
            self.chapters[-1]['paragraphs'].extend({'text': s, 'italics': []} for _, s in self.pending)
        _check(self.chapters, 'No narrative paragraphs found in the document.')
        return {'title': self.title or self.fallback, 'chapters': self.chapters, 'warnings': self.warnings}


_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_WS = '{http://purl.oclc.org/ooxml/wordprocessingml/main}'
_DC = '{http://purl.org/dc/elements/1.1/}'


def _word(package, book):
    main, styles, core = 'word/document.xml', None, 'docProps/core.xml'
    style_parts = {}
    if '[Content_Types].xml' in package.members:
        for el in package.xml('[Content_Types].xml'):
            ct = el.get('ContentType', '').lower()
            _check(not any(s in ct for s in ('macroenabled', 'vbaproject', 'activex', 'oleobject', 'encrypted')),
                   'Macro-enabled or encrypted Office document is not supported.')
    for path in sorted(package.members):
        if not path.endswith('.rels'):
            continue
        base = path.replace('_rels/', '')[:-5]
        for rel in package.xml(path):
            kind = rel.get('Type', '').rsplit('/', 1)[-1].lower()
            target = rel.get('Target', '')
            if kind == 'hyperlink':
                continue  # displayed runs only; the target is not used
            _check(rel.get('TargetMode', '').lower() != 'external' and
                   kind not in ('attachedtemplate', 'vbaproject', 'oleobject', 'package', 'control', 'afchunk'),
                   'Unsafe external or active Office relationship.')
            part = _relative(base, target)
            if not base and kind == 'officedocument':
                main = part
            if not base and kind == 'core-properties':
                core = part
            if kind == 'styles':
                style_parts[base] = part
    styles = style_parts.get(main, posixpath.join(posixpath.dirname(main), 'styles.xml'))
    if core in package.members:
        book.title = _label(package.xml(core).find(_DC + 'title'))
    root = package.xml(main)
    w = _WS if root.tag == _WS + 'document' else _W
    body = root.find(w + 'body')
    _check(root.tag == w + 'document' and body is not None, 'Invalid Word document body.')
    def val(el, default=None):
        return el.get(w + 'val', default) if el is not None else default

    def flags(props):
        result = {}
        if props is not None:
            for key in ('i', 'vanish'):
                prop = props.find(w + key)
                if prop is not None:
                    result[key] = val(prop, 'true').lower() not in ('0', 'false', 'off')
        return result

    defs, resolved, defaults, base_flags = {}, {}, {}, {}
    if styles in package.members:
        tree = package.xml(styles)
        base_flags = flags(tree.find(w + 'docDefaults/' + w + 'rPrDefault/' + w + 'rPr'))
        for s in tree.findall(w + 'style'):
            key = s.get(w + 'styleId')
            defs[key] = s
            if s.get(w + 'default') in ('true', '1', 'on'):
                defaults[s.get(w + 'type')] = key

    def style(key, trail=()):
        if key not in defs:
            return {}, key or '', None
        if key not in resolved:
            _check(key not in trail and len(trail) < _DEPTH, 'Invalid Word style inheritance.')
            el = defs[key]
            inherited, ancestor, level = style(val(el.find(w + 'basedOn')), trail + (key,))
            toggles = inherited.copy()
            for k, on in flags(el.find(w + 'rPr')).items():
                if on:
                    toggles[k] = not toggles.get(k, False)
            label = val(el.find(w + 'name'), key)
            level = val(el.find(w + 'pPr/' + w + 'outlineLvl'), level)
            if level is None:
                match = re.fullmatch(r'heading\s*([1-9])', label or key, re.I)
                if match:
                    level = str(int(match.group(1)) - 1)
            resolved[key] = toggles, label or ancestor, level
        return resolved[key]

    # DDE, INCLUDETEXT etc. may be split over several field runs. Do not try to
    # interpret field programs (or pass them on as a supposedly safe layout).
    for el in body.iter():
        t = _local(el.tag)
        _check(t not in ('instrText', 'fldSimple', 'object', 'control', 'altChunk', 'subDoc'),
               'Word fields, embedded objects and active content are not supported.')

    def paragraph(p):
        props = p.find(w + 'pPr')
        key = val(p.find(w + 'pPr/' + w + 'pStyle'), defaults.get('paragraph'))
        pflags, label, level = style(key)
        level = val(p.find(w + 'pPr/' + w + 'outlineLvl'), level)
        heading = re.fullmatch(r'heading\s*([1-9])', label, re.I)
        if props is not None and props.find(w + 'numPr') is not None:
            book.warn('Generated Word list numbering is not rendered.')
        out = _Text()
        def walk(el):
            t = _local(el.tag)
            if t in ('pPr', 'bookmarkStart', 'bookmarkEnd', 'proofErr', 'commentRangeStart', 'commentRangeEnd'):
                return
            if el.tag == w + 'hyperlink':
                for child in el:
                    walk(child)
            elif el.tag == w + 'r':
                rpr = el.find(w + 'rPr')
                rflags = style(val(el.find(w + 'rPr/' + w + 'rStyle'), defaults.get('character')))[0]
                active = {k: base_flags.get(k, False) ^ pflags.get(k, False) ^ rflags.get(k, False)
                          for k in ('i', 'vanish')}
                active.update(flags(rpr))
                if active['vanish']:
                    return
                for child in el:
                    tag = _local(child.tag)
                    if child.tag == w + 't':
                        out.put(child.text, active['i'])
                    elif tag in ('tab', 'br', 'cr', 'noBreakHyphen', 'softHyphen'):
                        out.put({'tab': '\t', 'br': '\n', 'cr': '\n', 'noBreakHyphen': '‑', 'softHyphen': '\u00ad'}[tag], active['i'])
                    elif tag not in ('rPr', 'lastRenderedPageBreak', 'commentReference'):
                        _layout('Word run feature ' + tag)
            else:
                _layout('Word paragraph feature ' + t)
        for child in p:
            walk(child)
        if label.lower() == 'title' and not book.pars and not book.chapters and not book.pending:
            title = out.result()['text'].strip()
            if not book.title or book.title == title:
                book.title = title or book.title
                return
        if (level in tuple('012345678')) or (level is None and heading):
            book.heading(out.result()['text'], int(level) + 1 if level is not None else int(heading.group(1)))
        else:
            book.add(out)

    for el in body.iter(w + 'sectPr'):
        cols = el.find(w + 'cols')
        if cols is not None and (cols.get(w + 'num', '1') != '1' or len(cols) > 1):
            _layout('Multi-column Word layout')
        if any(_local(child.tag) in ('headerReference', 'footerReference') for child in el):
            book.warn('Word page headers and footers are not part of the reading text.')
    for child in _blocks(body):
        if child.tag == w + 'p':
            paragraph(child)
        elif child.tag != w + 'sectPr':
            _layout('Word body feature ' + _local(child.tag))


_O = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'
_T = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
_S = '{urn:oasis:names:tc:opendocument:xmlns:style:1.0}'
_FO = '{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}'
_XL = '{http://www.w3.org/1999/xlink}'


def _odt(package, book):
    if 'mimetype' in package.members:
        _check(package.data('mimetype') == b'application/vnd.oasis.opendocument.text', 'Not an OpenDocument text file.')
    if 'META-INF/manifest.xml' in package.members:
        for el in package.xml('META-INF/manifest.xml').iter():
            _check(_local(el.tag) not in ('encryption-data', 'encrypted-key'), 'Encrypted OpenDocument is not supported.')
    if 'meta.xml' in package.members:
        book.title = _label(package.xml('meta.xml').find('.//' + _DC + 'title'))
    root = package.xml('content.xml')
    body = root.find(_O + 'body/' + _O + 'text')
    _check(root.tag == _O + 'document-content' and body is not None, 'Invalid OpenDocument text body.')
    defs, resolved = {}, {}
    trees = ([package.xml('styles.xml')] if 'styles.xml' in package.members else []) + [root]
    for tree in trees:
        for el in tree.iter():
            tag = _local(el.tag)
            _check(tag not in ('script', 'event-listener', 'object', 'object-ole', 'applet', 'plugin', 'dde-connection', 'dde-connection-decl'),
                   'Active OpenDocument content is not supported.')
            if el.get(_XL + 'href') and el.tag != _T + 'a':
                _relative('content.xml', el.get(_XL + 'href'))
            if el.tag in (_S + 'style', _S + 'default-style'):
                family, name = el.get(_S + 'family'), el.get(_S + 'name')
                defs[(family, name)] = el
            if el.tag in (_S + 'header', _S + 'footer'):
                book.warn('OpenDocument page headers and footers are not part of the reading text.')
    for tree in trees:
        for cols in tree.findall('.//' + _S + 'page-layout-properties/' + _S + 'columns'):
            if cols.get(_FO + 'column-count', '1') != '1' or len(cols.findall(_S + 'column')) > 1:
                _layout('Multi-column OpenDocument page layout')

    def style(family, key, trail=()):
        idx = (family, key)
        if idx not in defs:
            return style(family, None) if key is not None else (None, None)
        if idx not in resolved:
            _check(idx not in trail and len(trail) < _DEPTH, 'Invalid OpenDocument style inheritance.')
            el = defs[idx]
            italic, level = (style(family, el.get(_S + 'parent-style-name'), trail + (idx,))
                             if key is not None else (None, None))
            props = el.find(_S + 'text-properties')
            if props is not None and props.get(_FO + 'font-style') is not None:
                italic = props.get(_FO + 'font-style') in ('italic', 'oblique')
            if el.find('.//' + _S + 'columns') is not None:
                _layout('Multi-column OpenDocument layout')
            resolved[idx] = italic, el.get(_S + 'default-outline-level', level)
        return resolved[idx]

    expanded = 0
    def inline(el, out, italic):
        nonlocal expanded
        out.flow(el.text, italic)
        for child in el:
            t = _local(child.tag)
            if child.tag in (_T + 'span', _T + 'a'):
                emphasis = style('text', child.get(_T + 'style-name'))[0]
                inline(child, out, italic if emphasis is None else emphasis)
            elif child.tag == _T + 's':
                count = child.get(_T + 'c', '1')
                _check(re.fullmatch(r'[0-9]{1,5}', count) and 1 <= int(count) <= 10000, 'Invalid OpenDocument space count.')
                expanded += int(count)
                _check(expanded <= _PART, 'OpenDocument expanded text exceeds safe limit.')
                out.put(' ' * int(count), italic)
            elif child.tag in (_T + 'tab', _T + 'line-break'):
                out.put('\t' if t == 'tab' else '\n', italic)
            elif t not in ('bookmark', 'bookmark-start', 'bookmark-end', 'soft-page-break', 'reference-mark', 'reference-mark-start', 'reference-mark-end'):
                _layout('OpenDocument inline feature ' + t)
            out.flow(child.tail, italic)

    def collect(el):
        for child in _blocks(el):
            t = _local(child.tag)
            if child.tag in (_T + 'p', _T + 'h'):
                italic, level = style('paragraph', child.get(_T + 'style-name'))
                level = child.get(_T + 'outline-level', level)
                out = _Text()
                inline(child, out, italic)
                if child.tag == _T + 'h' or level not in (None, '0'):
                    _check(level is None or re.fullmatch(r'[1-9]|10', level), 'Invalid OpenDocument heading level.')
                    book.heading(out.result()['text'], int(level or 1))
                else:
                    book.add(out)
            elif child.tag in (_T + 'list', _T + 'list-item', _T + 'list-header', _T + 'section'):
                if t == 'list':
                    book.warn('Generated OpenDocument list numbering is not rendered.')
                style('section', child.get(_T + 'style-name'))
                collect(child)
            elif t not in ('sequence-decls', 'variable-decls', 'user-field-decls', 'forms', 'soft-page-break'):
                _layout('OpenDocument block feature ' + t)
    collect(body)


def _fb2(data, book):
    root = _xml(data)
    ns = root.tag[:-len('FictionBook')] if root.tag.endswith('FictionBook') else None
    _check(ns in ('', '{http://www.gribuser.ru/xml/fictionbook/2.0}') and _local(root.tag) == 'FictionBook', 'Invalid FictionBook root.')
    book.title = _label(root.find(ns + 'description/' + ns + 'title-info/' + ns + 'book-title'))
    bodies = root.findall(ns + 'body')
    _check(bodies, 'Missing FictionBook body.')

    def inline(el, out, italic=False):
        italic = italic or el.tag == ns + 'emphasis'
        out.flow(el.text, italic)
        for child in el:
            t = _local(child.tag)
            if t in ('emphasis', 'strong', 'a', 'strikethrough', 'sub', 'sup', 'code', 'style'):
                inline(child, out, italic)
            else:
                _layout('FictionBook inline feature ' + t)
            out.flow(child.tail, italic)

    sections = 0
    def collect(el, level):
        nonlocal sections
        for child in _blocks(el):
            t = _local(child.tag)
            if t == 'title':
                labels = []
                for line in child:
                    if _local(line.tag) != 'p':
                        _layout('Non-text FictionBook heading')
                    out = _Text()
                    inline(line, out)
                    labels.append(out.result()['text'])
                book.heading(' '.join(labels) or _label(child), level)
            elif t in ('section', 'poem', 'stanza', 'cite', 'epigraph', 'annotation'):
                if t == 'section':
                    sections += 1
                    if child.find(ns + 'title') is None and book.pars:
                        book.heading('Section ' + str(sections), level + 1)
                collect(child, level + (t == 'section'))
            elif t in ('p', 'subtitle', 'text-author', 'v', 'date'):
                out = _Text()
                inline(child, out)
                book.add(out)
            elif t != 'empty-line':
                _layout('FictionBook feature ' + t)
    for i, body in enumerate(bodies):
        if i and len(body) and _local(body[0].tag) != 'title':
            book.heading(body.get('name') or 'Body ' + str(i + 1))
        collect(body, 1)


_HTML_BLOCKS = set('address article aside blockquote body dd div dl dt fieldset figcaption figure footer header hgroup hr li main nav ol p pre section ul'.split())
_HTML_INLINE = set('a abbr b bdi bdo big cite code data del dfn em font i ins kbd label mark q rp rt ruby s samp small span strike strong sub sup time tt u var wbr'.split())
_HTML_VOID = set('area base br col embed hr img input link meta param source track wbr'.split())


class _HTML(HTMLParser):
    """Stream text, not a DOM or browser. Never request scripts, CSS or resources."""
    def __init__(self, book):
        super().__init__(convert_charrefs=True)
        self.book, self.out, self.level = book, _Text(), 0
        self.stack, self.title_parts, self.nodes = [], [], 0
        self.layout, self.active, self.image = '', False, False

    def flush(self):
        if self.level:
            self.book.heading(self.out.result()['text'], self.level)
        else:
            self.book.add(self.out)
        self.out, self.level = _Text(), 0

    def handle_decl(self, decl):
        _check(re.fullmatch(r'doctype\s+html\s*', decl, re.I), 'Unsupported HTML declaration.')

    def unknown_decl(self, data):
        raise ValueError('Unsupported HTML declaration.')

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        _check(self.nodes <= _NODES and len(self.stack) < _DEPTH and len(attrs) <= 128,
               'HTML exceeds the safe structure limit.')
        # Two common HTML optional end tags; don't accumulate all siblings as ancestors.
        if tag in ('p', 'li') and self.stack and self.stack[-1][0] == tag:
            self.handle_endtag(tag)
        a = dict(attrs)
        _check(tag not in ('iframe', 'frame', 'frameset', 'object', 'embed', 'applet'), 'Embedded active HTML objects are not supported.')
        if tag == 'script' or any(k.startswith('on') or (v or '').lstrip().lower().startswith('javascript:') for k, v in attrs):
            self.active = True  # inert for native import; never suggest conversion of this active layout
        _, hidden, italic, pre = self.stack[-1] if self.stack else ('', False, False, False)
        css = dict((k.strip().lower(), v.strip().lower().split('!')[0].strip())
                   for k, sep, v in (item.partition(':') for item in (a.get('style') or '').split(';')) if sep)
        hidden = (hidden or tag in ('head', 'title', 'script', 'style', 'template') or 'hidden' in a or
                  css.get('display') == 'none' or css.get('visibility') == 'hidden')
        if tag in ('style', 'link') and (tag == 'style' or 'stylesheet' in (a.get('rel') or '').lower().split()):
            self.book.warn('Stylesheets are not rendered; review CSS-dependent text and emphasis.')
        if tag == 'script':
            self.book.warn('Ignored script content; only static HTML text was imported.')
        italic = css.get('font-style') in ('italic', 'oblique') if 'font-style' in css else italic or tag in ('i', 'em', 'cite', 'var', 'dfn')
        pre = pre or tag == 'pre'
        if not hidden:
            if re.fullmatch('h[1-6]', tag):
                self.flush()
                self.level = int(tag[1])
            elif tag in _HTML_BLOCKS:
                self.flush()
                if tag in ('ol', 'ul'):
                    self.book.warn('Generated HTML list markers are not rendered.')
            elif tag == 'br':
                self.out.put('\n', italic)
            elif tag == 'img' and a.get('alt') == '':
                self.image = True
                self.book.warn('Omitted images explicitly marked decorative (empty alt text).')
            elif tag not in _HTML_INLINE and tag not in ('html', 'meta', 'link', 'base'):
                self.layout = self.layout or 'HTML element ' + tag
            if (css.get('position') in ('absolute', 'fixed') or css.get('display') in ('grid', 'flex') or
                    any(k in css for k in ('columns', 'column-count', 'writing-mode'))):
                self.layout = self.layout or 'Positioned or multi-column HTML layout'
        if tag not in _HTML_VOID:
            self.stack.append((tag, hidden, italic, pre))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if tag == 'title':
                    self.book.title = ' '.join(''.join(self.title_parts).split()) or self.book.title
                    self.title_parts.clear()
                if not self.stack[i][1] and (tag in _HTML_BLOCKS or re.fullmatch('h[1-6]', tag)):
                    self.flush()
                del self.stack[i:]
                return

    def handle_data(self, s):
        tag, hidden, italic, pre = self.stack[-1] if self.stack else ('', False, False, False)
        if tag == 'title':
            self.title_parts.append(s)
        elif not hidden:
            if pre:
                self.out.put(s, italic)
            else:
                self.out.flow(s, italic)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _HTML_VOID:
            self.handle_endtag(tag)

    def finish(self):
        self.flush()
        if self.image and not self.book.pars and not self.book.chapters:
            self.layout = self.layout or 'Image-only HTML'
        if self.layout:
            _check(not self.active, 'Active HTML with unsupported layout cannot be imported.')
            _layout(self.layout)
        self.book.title = ' '.join(''.join(self.title_parts).split()) or self.book.title


def _utf8(data):
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError as e:
        raise ValueError('Save HTML or Markdown as UTF-8 and try again.') from e
    _check(not re.search(r'[\x00-\x08\x0b\x0e-\x1f]', text), 'Unexpected binary or control character in text.')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _html(data, book, xhtml):
    parser = _HTML(book)
    if xhtml:
        root = _xml(data)
        _check(root.tag in ('html', '{http://www.w3.org/1999/xhtml}html'), 'Missing XHTML root.')
        def visit(el):
            tag = _local(el.tag)
            parser.handle_starttag(tag, list(el.attrib.items()))
            if el.text:
                parser.handle_data(el.text)
            for child in el:
                visit(child)
                if child.tail:
                    parser.handle_data(child.tail)
            if tag not in _HTML_VOID:
                parser.handle_endtag(tag)
        visit(root)
    else:
        try:
            parser.feed(_utf8(data))
            parser.close()
        except AssertionError as e:  # older HTMLParser on malformed declarations
            raise ValueError('Invalid HTML declaration.') from e
    parser.finish()


_MD_TOKEN = re.compile(r'\\[!"#$%&\'()*+,./:;<=>?@\[\\\]^_`{|}~-]|\*+|_+|`+|!\[|\[|\]|<(?:/?[a-zA-Z!][^<>\s]*|\?)|&(?:#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]{1,31});')


def _md_inline(s):
    """Resolve paired markers before emitting offsets (unmatched stars stay text)."""
    from html import unescape
    pieces, delimiters, brackets = [], [], []
    i = 0
    while i < len(s):
        _check(len(pieces) < _NODES, 'Markdown paragraph exceeds the safe token limit.')
        m = _MD_TOKEN.search(s, i)
        if m is None:
            pieces.append(s[i:])
            break
        if m.start() != i:
            pieces.append(s[i:m.start()])
        token, i = m.group(), m.end()
        if token.startswith('\\'):
            pieces.append(token[1:])
        elif token.startswith('&'):
            pieces.append(unescape(token))
        elif token.startswith('`'):
            # One scan to the matching run; don't reinterpret the literal code.
            end = re.compile(r'`+').search(s, i)
            while end and len(end.group()) != len(token):
                end = re.compile(r'`+').search(s, end.end())
            if not end:
                _layout('Unpaired Markdown code delimiter')
            code = s[i:end.start()].replace('\n', ' ')
            pieces.append(code[1:-1] if code.strip(' ') and code.startswith(' ') and code.endswith(' ') else code)
            i = end.end()
        elif token == '![':
            _layout('Markdown illustration')
        elif token == '[':
            brackets.append(len(pieces))
            pieces.append('[')
        elif token == ']':
            start = brackets.pop() if brackets else None
            if start is not None and s[i:i + 1] == '(':
                # Skip the destination, never dereference it. Keep just the styled label.
                depth, i = 1, i + 1
                while i < len(s) and depth:
                    if s[i] == '\\':
                        i += 2
                        continue
                    depth += (s[i] == '(') - (s[i] == ')')
                    i += 1
                if depth:
                    _layout('Unclosed Markdown link destination')
                pieces[start] = ''
            elif start is not None and s[i:i + 1] == '[':
                _layout('Reference-style Markdown links')
            else:
                pieces.append(']')
        elif token.startswith('<'):
            auto = re.match(r'<((?:https?://|mailto:)[^\s<>]+)>', s[m.start():i + 1], re.I)
            if auto:
                pieces.append(auto.group(1))
                i = m.start() + auto.end()
            else:
                _layout('Raw HTML in Markdown')
        else:
            char, count = token[0], len(token)
            left, right = s[m.start()-1:m.start()] or ' ', s[i:i+1] or ' '
            lp = unicodedata.category(left)[0] in ('P', 'S')
            rp = unicodedata.category(right)[0] in ('P', 'S')
            opens = not right.isspace() and (not rp or lp or left.isspace())
            closes = not left.isspace() and (not lp or rp or right.isspace())
            if char == '_':
                opens, closes = opens and (not closes or lp), closes and (not opens or rp)
            if count > 3:
                pieces.append(token)
                continue
            if closes:
                while delimiters and delimiters[-1][0] == char and delimiters[-1][1] <= count:
                    _, n, pos = delimiters.pop()
                    pieces[pos] = 1 if n == 1 else ''
                    pieces.append(-1 if n == 1 else '')
                    count -= n
            if count and opens:
                for n in ([2, 1] if count == 3 else [count]):
                    delimiters.append((char, n, len(pieces)))
                    pieces.append(char * n)
            elif count:
                pieces.append(char * count)
    out, italic = _Text(), 0
    for item in pieces:
        if isinstance(item, int):
            italic += item
        else:
            out.put(item, italic > 0)
    return out


def _markdown(data, book):
    s = _utf8(data)
    _check(s.count('\n') < _NODES, 'Markdown exceeds the safe line limit.')
    buf = []
    def paragraph():
        text = ''.join(buf).rstrip(' \n')
        buf.clear()
        return _md_inline(text)
    def flush():
        if buf:
            book.add(paragraph())
    quote_depth = 0
    for number, line in enumerate(s.split('\n')):
        _check(len(line) <= 256 * 1024, 'Markdown line exceeds the safe import limit.')
        if not line.strip():
            flush()
            continue
        quote = re.match(r'^ {0,3}(?:> ?)+', line)
        depth = quote.group().count('>') if quote else 0
        if depth != quote_depth:
            flush()
        quote_depth = depth
        if quote:
            line = line[quote.end():]
        if not line.strip():
            flush()
            continue
        if number == 0 and line.strip() in ('---', '+++'):
            _layout('Markdown front matter or opening rule')
        if re.match(r'^(?: {4}|\t| {0,3}(?:`{3,}|~{3,}|\[[^\]]+\]:))', line):
            _layout('Markdown code block, footnote or reference definition')
        line = line.lstrip(' ')
        if re.fullmatch(r'\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?', line):
            _layout('Markdown table')
        if buf and re.fullmatch('=+ *|-+ *', line):
            book.heading(paragraph().result()['text'], 1 if line[0] == '=' else 2)
            continue
        if re.fullmatch(r'(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,}', line):
            flush()
            continue
        h = re.match(r'^(#{1,6})(?:[ \t]+|$)(.*)', line)
        if h:
            flush()
            book.heading(_md_inline(re.sub(r'\s+#+\s*$', '', h[2])).result()['text'], len(h[1]))
            continue
        marker = re.match(r'^(?:[*+-]|\d{1,9}[.)])[ \t]+', line)
        if marker:
            flush()
            line = line[marker.end():]
            book.warn('Markdown list markers are not rendered.')
        hard = line.endswith('  ') or line.endswith('\\') and not line.endswith('\\\\')
        if hard and line.endswith('\\'):
            line = line[:-1]
        buf.extend((line.rstrip(), '\n' if hard else ' '))
    flush()


def read_document(path):
    """Read a supported local file or raise ValueError (NeedsConversion for layout)."""
    path = Path(path)
    ext = path.suffix.lower()
    _check(ext in EXTENSIONS, 'Unsupported document extension: ' + ext)
    limit = _FILE if ext in ('.docx', '.odt') else _PART
    _check(path.is_file() and path.stat().st_size <= limit, 'Not a regular file or document exceeds safe input limit.')
    with path.open('rb') as f:
        data = f.read(limit + 1)
    _check(len(data) <= limit, 'Document exceeds safe input limit.')
    book = _Book(path.stem)
    if ext in ('.docx', '.odt'):
        try:
            package = _Package(data)
            with package.zip:
                (_word if ext == '.docx' else _odt)(package, book)
        except (BadZipFile, NotImplementedError, EOFError, struct.error, zlib.error) as e:
            raise ValueError('Invalid or unsupported office archive.') from e
    elif ext == '.fb2':
        _fb2(data, book)
    elif ext in ('.html', '.htm', '.xhtml'):
        _html(data, book, ext == '.xhtml')
    else:
        _markdown(data, book)
    return book.result()
