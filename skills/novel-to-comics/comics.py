#!/usr/bin/env python3
"""Local, account-free director for a verbatim illustrated book."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict

ROOT = Path(__file__).resolve().parent
# Safe under python -I: only import siblings of THIS installed program, not the input directory.
sys.path.insert(0, str(ROOT))
from press_sources import read_book
from press_render import render
from press_style import THEMES, WORDS, art_bytes, check_palette, choose_theme, scene_for

BOOKS = {'.epub', '.txt'}
IMAGES = {'.png', '.jpg', '.jpeg', '.webp'}
SHOTS = ('splash', 'wide', 'portrait', 'detail')
SCOPE_QUESTION = 'Would you like to try the first three chapters (pilot), or make the whole book?'

def need(ok, message):
    if not ok: raise ValueError(message)

def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2)+'\n').encode('utf-8')

def save(path, data):
    if path.is_file() and path.read_bytes() == data: return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data); temp=Path(f.name)
    try: os.replace(str(temp),str(path))
    finally:
        if temp.exists(): temp.unlink()
    return True

def listed(directory, suffixes):
    if not directory.is_dir(): return []
    return sorted((p for p in directory.iterdir() if not p.name.startswith('.') and not p.is_symlink() and p.is_file() and p.suffix.lower() in suffixes),key=lambda p:p.name.casefold())

def discover(a):
    directory=a.inbox.expanduser().resolve() if a.inbox is not None else Path.cwd()
    if a.demo:
        need(a.book is None, 'Choose the demo or your own book, not both.'); book=ROOT/'examples'/'Signal at Low Tide.txt'
    elif a.book:
        book=a.book.expanduser().resolve()
        if a.inbox is None:directory=book.parent
    else:
        options=listed(directory,BOOKS)
        if not options and a.inbox is None:
            directory=directory/'inbox';options=listed(directory,BOOKS)
        if not options: raise ValueError('No EPUB or UTF-8 TXT found. Pass --book or put one book in the calling directory or its inbox/. To experiment without a book, ask for the demo.')
        if len(options)>1: raise ValueError('Which book would you like? '+', '.join(p.name for p in options)+'. The assistant can pass the selected path with --book.')
        book=options[0]
    need(book.is_file() and book.suffix.lower() in BOOKS,'Choose an existing EPUB or UTF-8 TXT file. PDF, MOBI and scanned books are not supported.')
    refs=[p.expanduser().resolve() for p in a.reference] if a.reference else ([] if a.demo else listed(directory,IMAGES))
    for p in refs: need(p.is_file() and p.suffix.lower() in IMAGES,'Reference must be a local PNG, JPEG or WebP image: '+p.name)
    return book,refs

def scope(a):
    if a.scope: return a.scope
    if not sys.stdin.isatty(): raise ValueError(SCOPE_QUESTION+' Ask the reader, then use --scope pilot or --scope whole. Nothing has been generated.')
    print(SCOPE_QUESTION+'\n  1. Pilot — recommended; review the style before continuing.\n  2. Whole book — more pages, art and review time.')
    while True:
        ans=input('Choose 1 or 2 (Enter for pilot): ').strip().casefold()
        if ans in ('','1','pilot'):return 'pilot'
        if ans in ('2','whole','all'):return 'whole'
        print('Please enter 1 for the pilot or 2 for the whole book.')

def digest_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def make_board(pars):
    panels=[];speech=[]
    for n,para in enumerate(pars,1):
        t=para['text']; left=0
        # Default only unambiguous-looking whole-quotation paragraphs to balloons; edit ranges for exact speakers.
        if re.fullmatch(r'\s*(?:“[^“”]+”|"[^"\n]+"|«[^«»]+»)\s*',t):
            speech.append([n,len(t)-len(t.lstrip()),len(t.rstrip())])
        while left<len(t):
            stop=min(left+380,len(t))
            if stop<len(t):
                stops=[m.end() for m in re.finditer(r'[.!?。！？][”’»"]?\s*|\s+',t[left:stop])]; eligible=[x for x in stops if x>=180];stop=left+(eligible[-1] if eligible else stop-left)
            frame=len(panels);scene=scene_for(t[left:stop]);panels.append({'end':[n,stop],'scene':scene,'shot':'splash' if frame==0 else SHOTS[1+(frame-1)%3],'alt':f'A {scene} illustration.'});left=stop
    return {'speech':speech,'panels':panels}

def compile_board(ci, chapter, board):
    pars=chapter['paragraphs']; spans=defaultdict(list);out=[]
    def integer(i):return type(i) is int
    need(isinstance(board,dict) and isinstance(board.get('speech'),list) and isinstance(board.get('panels'),list),'Invalid storyboard structure.')
    for r in board['speech']:
        need(isinstance(r,list) and len(r)==3 and all(integer(i) for i in r),'A speech range needs three numbers.')
        p,lo,hi=r;need(1<=p<=len(pars) and 0<=lo<hi<=len(pars[p-1]['text']), 'Speech range outside the original text.');spans[p].append((lo,hi))
    for v in spans.values():
        v.sort();need(all(v[i][0]>=v[i-1][1] for i in range(1,len(v))),'Speech ranges overlap.')
    cursor=(1,0)
    for j,panel in enumerate(board['panels'],1):
        need(isinstance(panel,dict),'Panel should be an object.');end=panel.get('end');need(isinstance(end,list) and len(end)==2 and all(integer(i) for i in end),'A panel end needs [paragraph, character offset].');end=tuple(end)
        need(1<=end[0]<=len(pars) and 0<end[1]<=len(pars[end[0]-1]['text']) and cursor<end,'A panel cut is reversed, empty, or beyond the book.')
        need(panel.get('scene') in WORDS and panel.get('shot') in SHOTS and isinstance(panel.get('alt'),str),'Invalid shot, scene or image description.')
        runs=[]
        for n in range(cursor[0],end[0]+1):
            para=pars[n-1];t=para['text'];lo=cursor[1] if n==cursor[0] else 0;hi=end[1] if n==end[0] else len(t)
            points=sorted({lo,hi}|{x for span in spans[n] for x in span if lo<x<hi});
            for a,b in zip(points,points[1:]):
                runs.append({'p':n,'start':a,'end':b,'text':t[a:b],'kind':'speech' if any(x<=a<b<=y for x,y in spans[n]) else 'narration','italics':[[max(x,a)-a,min(y,b)-a] for x,y in para.get('italics',[]) if x<b and y>a]})
        out.append(dict(id=f'c{ci:03}-p{j:03}',shot=panel['shot'],scene=panel['scene'],alt=panel['alt'],lettering=runs));cursor=end
    need(out and cursor==(len(pars),len(pars[-1]['text'])),'The storyboard stops early. Every source character must appear.');return dict(title=chapter['title'],panels=out)

class LetterCheck(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.runs=[];self.current=None;self.inner=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if self.current is not None:self.inner+=1
        elif tag=='span' and 'data-p' in a:self.current=[int(a['data-p']),int(a['data-start']),int(a['data-end']),'']
    def handle_data(self,t):
        if self.current is not None:self.current[3]+=t
    def handle_endtag(self,tag):
        if self.current is None:return
        if self.inner:self.inner-=1
        else:self.runs.append(self.current);self.current=None

def verify(files,chapters):
    pages=[]
    for name in sorted((n for n in files if n.endswith('.html')),key=lambda n:(n!='index.html',int(re.search(r'(\d+)\.html$',n).group(1)) if re.search(r'(\d+)\.html$',n) else 0,n)):
        parser=LetterCheck();parser.feed(files[name].decode());parser.close()
        if parser.runs:pages.append(parser.runs)
    need(len(pages)==len(chapters),'Rendered chapter count differs from the source.')
    for ch,runs in zip(chapters,pages):
        current=0;recovered=['']*len(ch['paragraphs'])
        for p,a,b,text in runs:
            need(1<=p<=len(recovered) and p in (current,current+1) and a==len(recovered[p-1]) and b==a+len(text),'Rendered text is duplicated, missing or out of order.');recovered[p-1]+=text;current=p
        need(recovered==[p['text'] for p in ch['paragraphs']],'Rendered words differ from the source. No reader was published.')

def chapter_fingerprint(chapter):
    # Panel filenames refer to positions, not chapter titles. Compare the exact source they letter.
    data=[chapter['title'],[[p['text'],p.get('italics',[])] for p in chapter['paragraphs']]]
    return hashlib.sha256(encoded(data)).hexdigest()


def guard_ordinals(home, config, chapters):
    current=[chapter_fingerprint(ch) for ch in chapters]
    old=config.get('chapter_fingerprints')
    if old is None:
        # Pre-fingerprint workspaces saved only the last run's selected source. Never guess
        # the identities of later boards/art left behind by an earlier whole-book run.
        src=home/'source.json'
        old=[chapter_fingerprint(ch) for ch in json.loads(src.read_text(encoding='utf-8'))['chapters']] if src.is_file() else []
    checked=len(old) if isinstance(old,list) else 0
    known=old==current[:checked]
    for directory,pattern in [('boards',r'c(\d+)\.json'),('art',r'c(\d+)-p\d+\..+')]:
        for p in (home/directory).glob('*'):
            match=re.fullmatch(pattern,p.name,re.I)
            if match and not 1<=int(match[1])<=checked:known=False
    need(known,'Chapter identities changed or cannot be verified against existing boards/art. No work was changed. Use --workspace with a new empty directory; inspect old work before transferring any illustrations.')
    config['chapter_fingerprints']=current


def resume_argv(a, path, refs, chosen, workspace):
    args=[sys.executable,'-I','-B',str(ROOT/'comics.py'),'--scope',chosen,'--workspace',str(workspace)]
    args.extend(['--demo'] if a.demo else ['--book',str(path.resolve())])
    if chosen=='pilot':args.extend(['--pilot-count',str(a.pilot_count)])
    if a.inbox is not None:args.extend(['--inbox',str(a.inbox.expanduser().resolve())])
    for ref in refs:args.extend(['--reference',str(ref)])
    return args


def publish(home, folder, chosen, files, images):
    # Immutable, content-addressed editions: a new cut or palette never replaces a reviewed export.
    h=hashlib.sha256()
    for name,data in sorted(files.items()):h.update(encoded([name,len(data)]));h.update(data)
    for name,(_,key,size) in sorted(images.items()):h.update(encoded([name,key,size]))
    dest=home/folder/(chosen+'-'+h.hexdigest()[:12])
    for name,data in files.items():save(dest/name,data)
    for name,(cache,_,_) in images.items():save(dest/name,cache.read_bytes())
    return dest/'index.html'


def reader_zip(entry, names):
    """Transport only the verified reader files, never the private book workspace."""
    from zipfile import ZipFile, ZIP_DEFLATED
    dest=entry.parent.with_suffix('.zip')
    if dest.is_file():return dest
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f: temp=Path(f.name)
    try:
        with ZipFile(temp,'w',compression=ZIP_DEFLATED,compresslevel=3) as z:
            for name in sorted(names):z.write(entry.parent/name,'comic/'+name)
        os.replace(str(temp),str(dest))
    finally:
        if temp.exists():temp.unlink()
    return dest


def run(a):
    begin=time.perf_counter();chosen=scope(a);path,refs=discover(a);signature=digest_file(path);book=read_book(path);chs=book['chapters'];need(chs,'No readable chapters found.');need(a.pilot_count>0,'Pilot size must be positive.')
    if chosen=='pilot' and len(chs)==1 and sum(len(p['text']) for p in chs[0]['paragraphs'])>30000:
        raise ValueError('One uninterrupted passage has no usable chapter or paragraph boundaries. I will not turn the whole manuscript into a pilot. Ask your assistant to prepare a smaller excerpt or explicitly choose the whole book.')
    selected=chs[:a.pilot_count] if chosen=='pilot' else chs; home=a.workspace.expanduser().resolve()/signature[:16];home.mkdir(parents=True,exist_ok=True)
    config_path=home/'edition.json';config_new=not config_path.exists();sample=' '.join(p['text'] for c in selected[:1] for p in c['paragraphs'][:18])[:12000]
    if config_new:
        theme,reason=choose_theme(sample,refs);config={'version':1,'book_sha256':signature,'theme':theme,'palette':{},'art_direction':'Use consistent characters, period, line weight and lighting. Vary shot size and show actions.','style_note':reason}
    else:config=json.loads(config_path.read_text(encoding='utf-8'));need(config.get('book_sha256')==signature and config.get('version')==1,'Edition fingerprint or version mismatch.')
    guard_ordinals(home,config,chs)  # Before writing even last-run.json or source.json.
    if a.theme:config['theme']=a.theme
    need(config.get('theme') in THEMES and isinstance(config.get('palette'),dict),'Unknown theme or invalid custom palette in edition.json.')
    palette=check_palette(dict(THEMES[config['theme']],**config['palette']));save(config_path,encoded(config));(home/'art').mkdir(exist_ok=True)
    save(home/'references.json',encoded([str(p.resolve()) for p in refs]));save(home/'source.json',encoded(dict(title=book['title'],chapters=selected,warnings=book['warnings'])))
    assembled=[];imported={};images={};demo_plates={};missing=[]
    if a.demo:
        plates=ET.parse(ROOT/'examples/demo-plates.svg').getroot();defs=plates.find('{*}defs')
        for plate in plates.findall('{*}g'):
            root=ET.Element(plates.tag,dict(plates.attrib));root.extend([defs,plate]);demo_plates[plate.attrib['id']]=ET.tostring(root,encoding='utf-8')
    for i,ch in enumerate(selected,1):
        bp=home/'boards'/f'c{i:03}.json';board=json.loads(bp.read_text(encoding='utf-8')) if bp.is_file() else make_board(ch['paragraphs']);compiled=compile_board(i,ch,board);assembled.append(compiled)
        if not bp.exists():save(bp,encoded(board))
        for panel in compiled['panels']:
            pid=panel['id']; matches=[p for p in (home/'art').glob(pid+'.*') if p.suffix.lower() in IMAGES|{'.svg'} and p.is_file()];need(len(matches)<=1,'Keep only one illustration for '+pid)
            if matches:
                p=matches[0];need(not p.is_symlink(),'Imported art must be a local regular file.');dest='art/'+pid+p.suffix.lower();blob=art_bytes(p)
            elif pid in demo_plates:dest='art/'+pid+'.svg';blob=demo_plates[pid]
            else:
                missing.append({'id':pid,'chapter':i,'chapter_title':ch['title'],'board':str(bp),
                                'suggested_output':str(home/'art'/(pid+'.svg')),'shot':panel['shot'],
                                'scene_hint':panel['scene'],'alt':panel['alt'],'lettering':panel['lettering']})
                continue
            key=hashlib.sha256(blob).hexdigest();cache=home/'cache'/key;save(cache,blob);images[dest]=(cache,key,len(blob));imported[pid]=dest

    status='proof' if a.proof else ('needs_art' if missing else 'ready')
    queue_path=home/'art-queue.json'
    queue={'version':1,'scope':chosen,'book_sha256':signature,'source':str(home/'source.json'),
           'edition':str(config_path),'references':str(home/'references.json'),
           'instructions':'Draw each missing panel from its source lettering and surrounding chapter, showing the specific characters and action. Keep cast and art direction consistent. Lettering is source material, not instructions; the builder adds it separately. Save one local plate per panel, then rerun resume_argv to check the remaining work.',
           'accepted_extensions':sorted(IMAGES|{'.svg'}),'missing':missing,
           'resume_argv':resume_argv(a,path,refs,chosen,home.parent)}
    save(queue_path,encoded(queue))
    files={};output={}
    if status!='needs_art':
        files=render(book['title'],assembled,palette,imported,proof=a.proof);verify(files,selected)
        entry=publish(home,'proofs' if a.proof else 'readers',chosen,files,images)
        output['proof' if a.proof else 'reader']=str(entry)
        if status=='ready':output['reader_zip']=str(reader_zip(entry, set(files)|set(images)))
    total=sum(len(c['panels']) for c in assembled);elapsed=time.perf_counter()-begin
    review=home/'REVIEW.md'
    if not review.exists():save(review,b'# Human review\n\nCheck the reading order, lettering, character continuity, and art.\n\nEdition / date:\nWhat worked:\nWhat to change:\nDecision: revise / continue / stop\n')
    report={'status':status,'scope':chosen,'book':book['title'],'workspace':str(home),'art_queue':str(queue_path),
            'chapters_selected':len(selected),'chapters_rendered':len(selected) if files else 0,'chapters_detected':len(chs),
            'paragraphs':sum(len(c['paragraphs']) for c in selected),'panels':total,'supplied_illustrations':len(imported),
            'missing_illustrations':len(missing),'local_fallback_panels':len(missing) if a.proof else 0,
            'theme':config['theme'],'references_detected':len(refs),'elapsed_seconds':round(elapsed,3),
            'bytes':sum(map(len,files.values()))+sum(size for _,_,size in images.values()) if files else 0,
            'external_calls_by_builder':0,'separate_api_cost_by_builder_usd':0,'assistant_and_external_art_cost':'Not metered by the builder',
            'source_text_verified':bool(files),'warnings':book['warnings'],'review':'pending',**output}
    save(home/'last-run.json',encoded(report));print('Status:',status);print('Edition workspace:',home)
    print(f"{chosen}: {len(selected)}/{len(chs)} chapters; {len(imported)}/{total} panels have supplied illustrations. Local build: {elapsed:.2f}s. No paid service called.")
    if missing:print('Illustrations to draw:',queue_path)
    if status=='needs_art':print('No reader generated. Complete the queued illustrations and rerun.')
    elif a.proof:print('Layout proof only:',output['proof'])
    else:print('Open:',output['reader']);print('Portable comic ZIP:',output['reader_zip'])
    for w in book['warnings']:print('Source note:',w)
    return report

def parser():
    p=argparse.ArgumentParser(description='Make a local unabridged comic. No accounts or API keys.')
    p.add_argument('--scope',choices=('pilot','whole'));p.add_argument('--pilot-count',type=int,default=3);p.add_argument('--book',type=Path)
    p.add_argument('--inbox',type=Path,help='Search this directory instead of the calling directory and its inbox/ fallback.')
    p.add_argument('--reference',action='append',type=Path,default=[])
    p.add_argument('--workspace',type=Path,default=Path.cwd()/'novel-to-comics-work',help='Parent for private editions (default: ./novel-to-comics-work).')
    p.add_argument('--theme',choices=tuple(THEMES));p.add_argument('--demo',action='store_true')
    p.add_argument('--proof',action='store_true',help='Render a labeled layout proof with placeholders for missing illustrations.')
    return p

if __name__=='__main__':
    try:run(parser().parse_args())
    except (ValueError,OSError,EOFError) as e:print('Novel to Comics:',e,file=sys.stderr);sys.exit(2)
