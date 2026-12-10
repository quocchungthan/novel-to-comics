"""Read book data; never extract archives, evaluate markup, or follow external links."""
import posixpath
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile, BadZipFile

MAX_FILE=64*1024*1024
MAX_ITEM=12*1024*1024
MAX_READ=80*1024*1024

def tag(n):return n.tag.rsplit('}',1)[-1]
def text(n):return ''.join(n.itertext())
def para(s):return {'text':s,'italics':[]}
def check(ok,msg):
    if not ok:raise ValueError(msg)

def plain(path):
    try:s=path.read_bytes().decode('utf-8-sig')
    except UnicodeDecodeError as e:raise ValueError('Save this text file as UTF-8 and try again.') from e
    s=s.replace('\r\n','\n').replace('\r','\n'); check('\0' not in s,'This file is not plain text.');chapters=[];buf=[];title=path.stem;pars=[]
    def flush():
        if buf:pars.append(para('\n'.join(buf)));buf.clear()
    for line in s.split('\n'):
        if line.startswith('# ') and line[2:].strip():
            flush()
            if pars:chapters.append({'title':title,'paragraphs':pars});pars=[]
            title=line[2:].strip()
        elif not line.strip():flush()
        else:buf.append(line)
    flush()
    if pars:chapters.append({'title':title,'paragraphs':pars})
    check(chapters,'No text paragraphs in this book.');return {'title':path.stem,'chapters':chapters,'warnings':(['No chapter divisions found; this text is one section.'] if len(chapters)==1 else [])}

# Only remove a *whole spine document* when its language is consistently promotional.
# A mention in dialogue, a signup link after a story, or an unlisted chapter is not enough.
_SIGNUP=re.compile(r'\b(?:sign[ -]?up|subscrib(?:e|er)|join (?:our|the) (?:mailing list|newsletter|reader[s’\']* (?:club|list)))\b',re.I)
_OFFER=re.compile(r'\b(?:newsletters?|mailing list|new releases?|book (?:news|deals|recommendations)|(?:free|this) e-?books?|publisher updates?|exclusive (?:offers|reads))\b',re.I)
_PROMO_LINE=re.compile(
    r'^(?:sign[ -]?up\b|subscribe\b|join (?:our|the)\b.*\b(?:newsletter|mailing list|book club|readers?)\b|'
    r'(?:click|tap) (?:here|below|the (?:link|button))\b|'
    r'we hope you enjoyed reading\b|(?:thank you|thanks) for (?:reading|downloading|purchasing)\b|(?:already (?:a |an )?subscriber|'
    r'(?:please )?(?:enter|provide|confirm) your (?:e-?mail|address)|you(?: will|’ll|\'ll) (?:continue to |also )?(?:get|receive))\b|'
    r'(?:plus,? )?(?:get|receive|discover|download|claim)\b.*\b(?:updates?|news|deals|books?|e-?books?|offers?|recommendations?)\b|'
    r'(?:or )?(?:visit us (?:online|at)|visit (?:www\.|https?://)|learn more at|terms (?:and|&) conditions|privacy policy|https?://|www\.)|'
    r'(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?[.!]?$|(?:the |our )?(?:newsletter|mailing list)[.!:]?$|'
    r'(?:[\w&’\'-]+ ){0,4}(?:press|publishers?|publishing|books)[.!]?$)',re.I)


def signup_page(heading,blocks):
    lines=[' '.join(v.split()) for v in [heading or '']+[p['text'] for p in blocks] if v.strip()]
    full=' '.join(lines)
    if not (_SIGNUP.search(full) and _OFFER.search(full)):return None
    # Check sentences within paragraphs as well: a pasted CTA does not license dropping prose.
    parts=[s for line in lines for s in re.split(r'(?<=[.!?])\s+',line)]
    if len(full.split())<=250 and all(_PROMO_LINE.match(s) for s in parts):return 'exclude'
    return 'retain'


def epub(path):
    warnings=[];chapters=[];count=0
    with ZipFile(path) as z:
        names=z.namelist();check(len(names)<=12000 and len(names)==len(set(names)),'Too many or duplicate EPUB archive members.');cache={}
        def xml(n):
            nonlocal count
            if n in cache:return cache[n]
            check(n in names,'Missing EPUB document: '+n);info=z.getinfo(n);check(not info.flag_bits&1,'Encrypted EPUBs are not supported.');check(info.file_size<=MAX_ITEM and count+info.file_size<=MAX_READ,'EPUB text exceeds the safe import limit.');count+=info.file_size
            b=z.read(info);check(b'<!ENTITY' not in b.upper() and b'\x00' not in b,'Unsupported XML encoding or entity declaration.');cache[n]=ET.fromstring(b);return cache[n]
        def link(base,href):
            u=urlsplit(href);check(not u.scheme and not u.netloc,'External spine documents are not supported.');p=unquote(u.path);n=posixpath.normpath(posixpath.join(posixpath.dirname(base),p));check(not p.startswith('/') and n not in ('.','..') and not n.startswith('../') and '\\' not in n,'Unsafe EPUB document path.');return n
        rootfile=xml('META-INF/container.xml').find('.//{*}rootfile');check(rootfile is not None,'No EPUB package found.');opf=link('',rootfile.get('full-path',''));pack=xml(opf);title=pack.findtext('./{*}metadata/{*}title') or path.stem
        check(not any(m.get('property')=='rendition:layout' and (m.text or '').strip()=='pre-paginated' for m in pack.findall('./{*}metadata/{*}meta')),'Fixed-layout/image books need a different importer. Use a reflowable book or text export.')
        if 'META-INF/encryption.xml' in names:
            for e in xml('META-INF/encryption.xml').findall('.//{*}EncryptionMethod'):
                check(e.get('Algorithm') in ('http://www.idpf.org/2008/embedding','http://ns.adobe.com/pdf/enc#RC'),'DRM-protected books are not supported. Use an accessible DRM-free copy.')
        items={e.get('id'):e for e in pack.findall('./{*}manifest/{*}item')};outline={};references=pack.findall('./{*}spine/{*}itemref');check(references,'Empty EPUB spine.')
        spine=pack.find('./{*}spine');toc=items.get(spine.get('toc'))
        if toc is not None:
            n=link(opf,toc.attrib['href']);tree=xml(n)
            for nav in tree.findall('.//{*}navPoint'):
                c=nav.find('{*}content');label=nav.findtext('{*}navLabel/{*}text');
                if c is not None and label:outline.setdefault(link(n,c.get('src','')),label)
        for nav_item in items.values():
            if 'nav' not in nav_item.get('properties','').split():continue
            navfile=link(opf,nav_item.attrib['href'])
            for nav in xml(navfile).findall('.//{*}nav'):
                if 'toc' not in nav.get('{http://www.idpf.org/2007/ops}type','').split():continue
                for a in nav.findall('.//{*}a'):
                    href=a.get('href','');label=text(a).strip()
                    if href and label:outline.setdefault(link(navfile,href),label)
        # An outline helps flag uncertain outer material; absence from a TOC is not evidence of an ad.
        spine_names=[link(opf,items[x.attrib['idref']].attrib['href']) for x in references]
        marked=[i for i,n in enumerate(spine_names) if re.match(r'^(?:chapter\s+\S|prologue\b|epilogue\b)',outline.get(n,'').strip(),re.I)]
        for idx,ref in enumerate(references):
            item=items.get(ref.get('idref'));check(item is not None,'Spine refers to an unknown item.');n=link(opf,item.attrib['href']);props=item.get('properties','').split()
            if ref.get('linear','yes')=='no' or 'nav' in props:warnings.append('Skipped non-reading/navigation item: '+n);continue
            label=outline.get(n,'').strip().casefold(); outer=marked and (idx<marked[0] or idx>marked[-1]);
            if label in {'cover','dedication','contents','copyright','title page','about the author','author’s note',"author's note"}:
                warnings.append('Excluded publication matter outside the narrative outline: '+n);continue
            check('rendition:layout-pre-paginated' not in ref.get('properties','').split(),'Fixed layout is not supported.')
            check(item.get('media-type') in ('application/xhtml+xml','text/html'),'Unsupported linear spine item: '+n);doc=xml(n);body=doc.find('.//{*}body');check(body is not None,'Missing XHTML body: '+n)
            def roles(el):return set(el.get('{http://www.idpf.org/2007/ops}type','').split())
            skip={'cover','toc','titlepage','copyright-page','landmarks','page-list'}
            if roles(body)&skip or (len(body)==1 and roles(body[0])&skip):warnings.append('Skipped labeled publication matter: '+n);continue
            # Publisher catalog tables are not narrative tables. Require the actual
            # buy-link container and heading, not merely a book-related word in prose.
            if (len(body)==1 and 'buylink_container' in body[0].get('class','').split()
                    and re.match(r'^\s*(more from the author|also by the author)\b',' '.join(body.itertext()),re.I)):
                warnings.append('Excluded publisher recommendation catalog: '+n);continue
            # An explicitly coded front-matter unit before a numbered narrative spine
            # (unlike an arbitrary unlisted prologue) is not pilot chapter one.
            if (len(marked)>1 and idx<marked[0] and n not in outline and
                    re.fullmatch(r'(?:fm|frontmatter)[_-]?\d+',ref.get('idref',''),re.I)):
                warnings.append('Excluded coded front matter before narrative: '+n);continue
            blocks=[];heading=None
            def read_block(el):
                parts=[];its=[];off=0
                def put(t,i):
                    nonlocal off
                    if not t:return
                    if i:
                        if its and its[-1][1]==off:its[-1][1]+=len(t)
                        else:its.append([off,off+len(t)])
                    parts.append(t);off+=len(t)
                def walk(x,i=False):
                    i=i or tag(x) in ('i','em') or 'txit' in x.get('class','').split();check(tag(x) not in ('script','style','table','math','svg','object','iframe','canvas','audio','video'),'Unsupported book content in '+n)
                    if tag(x)=='br':put('\n',i)
                    elif tag(x)=='img':warnings.append('Embedded source illustration not copied: '+n)
                    else:
                        put(x.text,i)
                        for child in x:walk(child,i);put(child.tail,i)
                walk(el);return {'text':''.join(parts),'italics':its}
            def collect(el):
                nonlocal heading
                t=tag(el)
                if t in ('script','style'):return
                if t in ('h1','h2','h3','h4','h5','h6') and heading is None and not blocks:heading=text(el);return
                if t in ('body','section','article','aside','main','div','blockquote','ul','ol','header','footer','figure') and any(tag(c) in ('p','div','section','article','h1','h2','h3','h4','h5','h6','ul','ol','li','aside','blockquote','header','footer','figure','figcaption') for c in el):
                    if (el.text or '').strip():blocks.append(para(el.text))
                    for c in el:
                        collect(c)
                        if (c.tail or '').strip():blocks.append(para(c.tail))
                else:
                    part=read_block(el)
                    if part['text'].strip():blocks.append(part)
            collect(body)
            if not blocks:
                if heading and heading.strip():
                    warnings.append('Heading-only section divider (not counted as a narrative chapter): '+heading.strip());continue
                else: warnings.append('No readable text (image or blank spine item): '+n);continue
            signup=signup_page(heading,blocks)
            if signup=='exclude' and idx not in marked:
                warnings.append('Excluded standalone publisher signup page: '+n);continue
            if signup:warnings.append('Retained possible narrative containing signup language; review this section: '+n)
            elif outer and n not in outline:warnings.append('Retained unlisted section outside the narrative outline; review: '+n)
            chapters.append({'title':(heading or outline.get(n) or 'Section '+str(len(chapters)+1)).strip(),'paragraphs':blocks})
    check(chapters,'No readable text in this EPUB. Scans require a separate accessible text edition.');return {'title':title,'chapters':chapters,'warnings':list(dict.fromkeys(warnings))}

_ORNAMENT=re.compile(r'^[\s\u00a0*#~_=\u2022\u2042\u2043\u00b7-]+$')
LEGACY_SPLIT=False  # set by the builder for workspaces created before scene-aware splitting
def _is_break(text):
    t=''.join(text.split()).replace('\u00a0','')
    return bool(t) and bool(_ORNAMENT.match(text)) and (len(t)>=3 or any(c in t for c in '*#~\u2022\u2042\u2043'))
_PRAISE=re.compile(r'^(?:praise for|advance praise|reviews? of|what (?:critics|readers) (?:are )?say)\b',re.I)
_DEDICATION=re.compile(r'^(?:for|to|in (?:loving )?memory of|dedicated to)\s+\S',re.I)

def _words(par):return max(len(par['text'].split()),len(par['text'])//6)

def drop_front_matter(book):
    # Review blurbs and a dedication before a much longer narrative are not pilot chapters.
    ch=book['chapters']
    while len(ch)>1:
        first=ch[0]['paragraphs'];size=sum(_words(p) for p in first);rest=sum(_words(p) for c in ch[1:] for p in c['paragraphs'])
        head=first[0]['text'].strip()
        praise=bool(_PRAISE.match(head)) and size<=400
        dedication=(len(first)<=3 and size<=10 and len(head.split())<=6 and ',' not in head and bool(_DEDICATION.match(head))
                    and (re.fullmatch(r'Section \d+|dedication',ch[0]['title'].strip(),re.I) is not None))
        if not ((praise or dedication) and rest>=max(10*size,1000)):break
        book['warnings'].append('Excluded '+('review blurbs' if praise else 'dedication')+' before the narrative ('+repr(head[:40])+'): '+ch[0]['title']);ch.pop(0)
    return book

def _scenes(pars):
    scenes=[[]]
    for par in pars:
        if _is_break(par['text']):
            if scenes[-1]:scenes.append([])
        else:scenes[-1].append(par)
    return [v for v in scenes if v]

def _pack(scenes,target):
    # A single scene far larger than a section is cut at paragraph breaks first.
    flat=[]
    for sc in scenes:
        if sum(_words(p) for p in sc)<=2*target:flat.append(sc);continue
        piece=[];w=0
        for par in sc:
            if piece and w+_words(par)>target:flat.append(piece);piece=[];w=0
            piece.append(par);w+=_words(par)
        if piece:flat.append(piece)
    scenes=flat
    # Whole scenes only; a short tail joins the previous section.
    groups=[];group=[];words=0
    for sc in scenes:
        group+=sc;words+=sum(_words(p) for p in sc)
        if words>=target:groups.append(group);group=[];words=0
    if group:
        if groups and words<target//3:groups[-1]+=group
        else:groups.append(group)
    return groups

def _split_legacy(book):
    # Behavior before scene-aware splitting; kept so existing workspaces keep their chapter identities.
    if len(book['chapters'])!=1:return book
    c=book['chapters'][0];pars=c['paragraphs']
    if sum(_words(p) for p in pars)<=2400:return book
    groups=[];group=[];words=0
    for par in pars:
        if group and words+_words(par)>1000:groups.append(group);group=[];words=0
        group.append(par);words+=_words(par)
    if group:groups.append(group)
    if len(groups)>1:
        book['chapters']=[{'title':c['title']+' · '+str(i),'paragraphs':v} for i,v in enumerate(groups,1)]
        book['warnings'].append('No separate chapter files: divided the manuscript into reading sections at existing paragraph breaks, not literary chapters.')
    return book

def split_unstructured(book):
    # A pilot must not quietly become the entire novel: neither an unchaptered manuscript
    # nor one giant "chapter" (a novella in a single file) counts as a single pilot chapter.
    if LEGACY_SPLIT:return _split_legacy(book)
    book=drop_front_matter(book);chapters=book['chapters']
    if len(chapters)==1:
        c=chapters[0];pars=c['paragraphs']
        if sum(_words(p) for p in pars)<=2400:return book
        scenes=_scenes(pars);by_scene=len(scenes)>=3  # at least two real ornaments, not one stray rule
        if by_scene:groups=_pack(scenes,1000)
        else:
            groups=[];group=[];words=0
            for par in pars:
                if group and words+_words(par)>1000:groups.append(group);group=[];words=0
                group.append(par);words+=_words(par)
            if group:groups.append(group)
        if len(groups)>1:
            book['chapters']=[{'title':c['title']+' · '+str(i),'paragraphs':v} for i,v in enumerate(groups,1)]
            book['warnings'].append('No separate chapter files: divided the manuscript into reading sections at '+('its scene breaks (the break ornaments themselves are not lettered)' if by_scene else 'existing paragraph breaks')+', not literary chapters.')
        return book
    out=[];split=False
    for c in chapters:
        scenes=_scenes(c['paragraphs']) if sum(_words(p) for p in c['paragraphs'])>6000 else []
        groups=_pack(scenes,2000) if len(scenes)>=3 else []
        if len(groups)>1:
            out+=[{'title':c['title']+' · '+str(i),'paragraphs':v} for i,v in enumerate(groups,1)];split=True
        else:out.append(c)
    if split:
        book['chapters']=out;book['warnings'].append('A very long chapter was divided into reading sections at its scene breaks (the break ornaments themselves are not lettered).')
    return book

def read_book(path):
    path=Path(path);check(path.stat().st_size<=MAX_FILE,'Book exceeds the 64 MiB input limit.');ext=path.suffix.lower()
    if ext=='.txt':return split_unstructured(plain(path))
    if ext=='.epub':
        try:return split_unstructured(epub(path))
        except (BadZipFile,ET.ParseError,KeyError,RecursionError,NotImplementedError) as e:raise ValueError('Cannot import this EPUB as reflowable XHTML: '+str(e)) from e
    raise ValueError('Choose a DRM-free EPUB or a UTF-8 TXT file.')
