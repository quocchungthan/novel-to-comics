#!/usr/bin/env python3
"""Local storyboard and visual review checkpoint. A file check is not an art review."""
import argparse
import base64
import binascii
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zlib

BATCH_SIZE = 6
LAYOUT_VERSION = 'contact-sheet-v2-trusted-capture'
# Fixed release specimens, not a general approval of anything run with --demo.
DEMO_BOARD = {
    1: '2ce0f6fdd7a543444d7b19e50b47ccd19e3a47a1799c0d9981355d9091befb5a',
    2: '63c8cbd462fc6db2b57c04e69799d83c26cd47bf5085fbb70fee4bb6715422d5',
}
DEMO_PLATES = {
    'c001-p001': '0d65960ae50224e17e6d6084655f0d06ba795df510729e53c3ed983cab277c5e',
    'c001-p002': '5d335806c4c8cecd21ea9072204e1f3979710e6a5e6a181f69217ffec705c9a1',
    'c001-p003': 'c8196cbad93c203d793ad8b96a93089a52531dc4b06778d9d4851eb0d327a710',
    'c002-p001': '2322cfc256ba3ccb2cbfe5027dcfa47a8768505673b2e1f9e68c797e9432e77a',
    'c002-p002': '87c25a262dff565be8ec67b43555ed68f34224a57ea1796b3dbbbff3a0381728',
}


def _bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _save(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        name = Path(tmp.name)
    try:
        os.replace(str(name), str(path))
    finally:
        if name.exists():
            name.unlink()


def needs_direction(alt):
    # Reject known scaffolding, not a linguistic test for what makes good visual direction.
    alt = ' '.join(alt.casefold().split()).rstrip('.!?')
    return not alt or bool(re.fullmatch(r'(?:an? )?(?:(?:coast|forest|city|night|room|hills) )?(?:illustration|panel|scene)', alt))


# Only this fixed script can run on the private sheet. It reports geometry and image decode,
# never quality or approval. All book, alt and lettering strings remain escaped inert text.
_PROBE = '''(async()=>{try{const imgs=[...document.images];await Promise.all(imgs.map(i=>i.decode()));
if(imgs.length!==2*Number(document.body.dataset.count)||!imgs.every(i=>i.naturalWidth&&i.naturalHeight&&i.getBoundingClientRect().width&&i.getBoundingClientRect().height))return;
await document.fonts.ready;const end=Math.ceil(document.getElementById('sheet-end').getBoundingClientRect().bottom+scrollY);
document.body.dataset.measured=[document.body.dataset.sheet,imgs.length,document.documentElement.scrollWidth,end,innerWidth,innerHeight].join(':');}catch(e){}})();'''


def _folio(panels, j):
    from press_render import PANELS_PER_SEGMENT
    return (j//PANELS_PER_SEGMENT, panels[j].get('page',j//5+1))


def _context(panels, start, stop):
    # Include the whole intersecting reader grids, including sizing/lettering context on
    # either side of a review boundary. Those neighboring slots don't request more art.
    lo, hi = start, stop
    while lo and _folio(panels,lo-1)==_folio(panels,lo): lo-=1
    while hi<len(panels) and _folio(panels,hi-1)==_folio(panels,hi): hi+=1
    return lo,hi


def _sheet(group, fingerprint, title, all_panels, start, plates, bounds, reader_css):
    from press_render import _panel
    stop=start+len(plates); lo,hi=bounds
    layout=[]
    for j in range(lo,hi):
        p=all_panels[j]
        if j==lo or _folio(all_panels,j-1)!=_folio(all_panels,j):layout.append('<div class="grid">')
        active=start<=j<stop
        src='../../cache/'+plates[j-start] if active else 'unused'
        figure=_panel(p,j,title,src,False,True)
        if not active:
            # Retain actual neighboring caption size / row spans, not unrelated imagery.
            figure=re.sub(r'<img [^>]+>', '',figure, count=1).replace('class="panel','aria-hidden="true" class="review-context panel',1)
        layout.append(figure)
        if j+1==hi or _folio(all_panels,j+1)!=_folio(all_panels,j):layout.append('</div>')
    rows=[]
    for p,name in zip(all_panels[start:stop],plates):
        text=''.join(r['text'] if i==0 or p['lettering'][i-1]['p']==r['p'] else '\n'+r['text'] for i,r in enumerate(p['lettering']))
        rows.append(f'<article><img src="../../cache/{name}" alt="{escape(p["alt"])}"><b>{p["id"]} · {escape(p["shot"])}</b>'
                    f'<p dir="auto">{escape(p["alt"])}</p><blockquote dir="auto">{escape(text)}</blockquote></article>')
    script_hash=base64.b64encode(hashlib.sha256(_PROBE.encode()).digest()).decode()
    csp=f"default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'; base-uri 'none'; form-action 'none'"
    extra='''.review-head,.raw{background:#faf9f4;color:#222;padding:1rem;margin:auto;max-width:880px;font:16px/1.4 system-ui}.review-context{visibility:hidden}.raw-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));gap:1rem}.raw article{overflow-wrap:anywhere}.raw img{display:block;width:100%;height:12rem;object-fit:contain;background:#eee}.raw blockquote{margin:0;white-space:pre-wrap}'''
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            +f'<meta http-equiv="Content-Security-Policy" content="{csp}"><title>Plate contact sheet</title><style>{reader_css}\n{extra}</style></head>'
            +f'<body data-sheet="{fingerprint}" data-count="{len(plates)}"><header class="review-head"><b>{group} · Contact sheet · {fingerprint[:12]}</b>'
            +'<p>Reader layout: inspect crops, captions and title placement. Blank neighboring slots preserve the real page geometry. Compare with each uncropped plate below.</p></header>'
            +'<main class="paper">'+''.join(layout)+'</main><section class="raw"><h2>Uncropped plates and source beats</h2><div class="raw-grid">'+''.join(rows)
            +'</div></section><div id="sheet-end"></div><script>'+_PROBE+'</script></body></html>').encode('utf-8')


def _concrete(notes, panels):
    # Presence of a panel reference and observations is an audit aid, not a merit score.
    return isinstance(notes, str) and 24 <= len(notes.strip()) <= 8000 and any(p in notes for p in panels)


def _png(data):
    """Require a real, decodable screenshot (ordinary 8-bit noninterlaced PNG). No Pillow dependency."""
    error = ValueError('Evidence must be a rendered PNG screenshot (8-bit RGB/RGBA, 64 px or larger), not HTML or an image filename.')
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) > 32 * 1024**2:
        raise error
    pos, limit, stride, compressed = 8, 0, 0, bytearray()
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from('>I4s', data, pos)
        end = pos + size + 12
        if end > len(data) or binascii.crc32(data[pos+4:end-4]) & 0xffffffff != struct.unpack_from('>I', data, end-4)[0]:
            raise error
        chunk = data[pos+8:end-4]
        if not limit:
            if tag != b'IHDR' or size != 13:
                raise error
            w, h, depth, color, coding, filt, interlace = struct.unpack('>IIBBBBB', chunk)
            if min(w,h) < 64 or w*h > 16_000_000 or depth != 8 or color not in (2,6) or coding or filt or interlace:
                raise error
            stride = 1 + w * (3 if color == 2 else 4)
            limit = stride * h
        elif tag == b'IDAT':
            compressed.extend(chunk)
        elif tag == b'IEND':
            if size or end != len(data):
                raise error
            try:
                stream = zlib.decompressobj()
                raw = stream.decompress(compressed, limit + 1)
            except zlib.error as exc:
                raise error from exc
            if len(raw) != limit or not stream.eof or stream.unused_data or max(raw[::stride]) > 4:
                raise error
            # A flat-color frame has the same filtered residual for every pixel after
            # the first on each row, for every standard PNG filter. Rendered lettering doesn't.
            pixel=3 if color==2 else 4
            if not any(raw[k+1+pixel:k+stride] != raw[k+1+pixel:k+1+2*pixel]*(w-1) for k in range(0,limit,stride)):
                raise ValueError('Screenshot is blank; the rendered sheet was not captured.')
            return w,h
        pos = end
    raise error


def _binding(group):
    return {k:group[k] for k in ('group','fingerprint','sheet_sha256')}


def _capture_binding(g,key):
    return dict(_binding(g), capture='local-chromium-v1', image_sha256=key, decoded_views=2*len(g['panels']))


def _receipt(root, group):
    return root/'receipts'/(group['group'] + '-' + group['fingerprint'] + '.json')


def _approved(root, group):
    path = _receipt(root, group)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or not all(data.get(k) == group[k] for k in ('group','fingerprint','sheet_sha256')) or not _concrete(data.get('notes'), group['panels']):
            return False
        if data.get('method') == 'human-reviewed':
            return True
        key = data.get('evidence_sha256')
        if data.get('method') != 'inspected-screenshot' or not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
            return False
        path = root/'evidence'/(key + '.png')
        if json.loads(path.with_suffix('.json').read_bytes()) != _capture_binding(group,key):
            return False
        if not path.is_file() or path.stat().st_size > 32*1024**2:
            return False
        image = path.read_bytes()
        if _sha(image) != key:
            return False
        _png(image)
        return True
    except (ValueError, OSError):
        return False


def quality_gate(home, assembled, boards, imported, images, receipts, missing, signature, palette, *, demo=False):
    root = home/'visual-review'
    order = root/'work-order.json'
    layout = _sha(_bytes([LAYOUT_VERSION, _sha(Path(__file__).with_name('press_render.py').read_bytes()), palette]))
    from press_render import render
    reader_css=render('',[],palette,{})['press.css'].decode('utf-8')
    groups, options = [], []
    jobs = {j['id']: j for j in missing}
    for ci, (ch, board) in enumerate(zip(assembled, boards), 1):
        fixed_board = demo and _sha(_bytes([ch, board])) == DEMO_BOARD.get(ci)
        for start in range(0, len(ch['panels']), BATCH_SIZE):
            panels = ch['panels'][start:start+BATCH_SIZE]
            ids = [p['id'] for p in panels]
            name = f'c{ci:03}-b{start//BATCH_SIZE+1:03}'
            plates = [images[imported[pid]][0].name if pid in imported else None for pid in ids]
            anchors = [receipts[pid]['anchor'] if pid in imported else None for pid in ids]
            directions = board['panels'][start:start+BATCH_SIZE]
            stop=start+len(panels);bounds=_context(ch['panels'],start,stop)
            neighbors=[]
            for j in (*range(bounds[0],start),*range(stop,bounds[1])):
                p=ch['panels'][j];neighbors.append([j,p.get('page'),p.get('layout'),p.get('letter'),p['lettering']])
            fp = _sha(_bytes([signature, layout, name, ch['title'], panels, directions, plates, anchors, neighbors]))
            g = {'group':name, 'chapter':ci, 'panels':ids, 'plates':plates, 'fingerprint':fp, 'sheet':None}
            incomplete = [p for p in panels if needs_direction(p['alt'])]
            if all(plates):
                sheet = root/'sheets'/(name + '-' + fp + '.html')
                data = _sheet(name, fp, ch['title'], ch['panels'], start, plates, bounds, reader_css)
                _save(sheet, data)
                g.update(sheet=str(sheet), sheet_sha256=_sha(data))
            if fixed_board and all(plates) and all(plate == DEMO_PLATES.get(pid, '') + '.svg' for pid,plate in zip(ids,plates)):
                g['status'] = 'bundled_demo'
            elif incomplete:
                g['status'] = 'storyboard'
                tasks = [{'id':p['id'], 'chapter':ci, 'board':str(home/'boards'/f'c{ci:03}.json'),
                          'shot':p['shot'], 'alt':p['alt'], 'lettering':p['lettering']} for p in incomplete]
            elif not all(plates):
                g['status'] = 'draw'
                tasks = [jobs[pid] for pid in ids if pid in jobs]
            elif _approved(root, g):
                g['status'] = 'approved'
            else:
                g['status'] = 'visual_review'
                argv=[sys.executable,'-IB',str(Path(__file__).resolve()),'--workspace',str(home),'--group',name,'--fingerprint',fp]
                tasks = [dict(g, record_argv=argv, capture_argv=argv+['--capture'])]
            groups.append(g)
            if g['status'] not in ('approved','bundled_demo'):
                # A finished batch must be seen before another drawing assignment is issued.
                options.append((0 if all(plates) else 1, len(groups), g, tasks))
    _save(order, _bytes({'version':1, 'layout':layout, 'groups':groups}))
    if not options:
        return dict(status='ready', action='complete', tasks=[], work_order=str(order), instructions='All visual checkpoints complete.')
    _, _, group, tasks = min(options, key=lambda o:o[:2])
    action = group['status']
    status = {'storyboard':'needs_art' if missing else 'needs_storyboard', 'draw':'needs_art', 'visual_review':'needs_visual_review'}[action]
    instructions = {
        'storyboard':'Do not draw this batch yet. Replace template alts in the indicated board with panel-specific visual direction: who does what, where, and how it is framed. Rerun.',
        'draw':'Draw only the listed panels, from the directed board and source. Rerun before starting more art.',
        'visual_review':'Run capture_argv. Open the resulting PNG and visually inspect each panel both in the reader layout (crops/overlays) and uncropped against its source beat. Revise if needed. Capture alone approves nothing. Only after inspection run record_argv with --notes and --evidence pointing to that capture. Alternatively, a human can open the HTML sheet, inspect every plate in both views, and explicitly attest with --human-reviewed. If unable to see the art, stop here. Rerun.'}
    return dict(status=status, action=action, tasks=tasks, work_order=str(order), instructions=instructions[action])


def _current(home,group,fingerprint):
    root = Path(home).resolve()/'visual-review'
    if not re.fullmatch(r'c[0-9]+-b[0-9]+', group) or not re.fullmatch('[0-9a-f]{64}', fingerprint):
        raise ValueError('Invalid group or fingerprint; rerun the builder.')
    groups = json.loads((root/'work-order.json').read_bytes())['groups']
    g = next((g for g in groups if g['group'] == group and g['fingerprint'] == fingerprint), None)
    if not g or g['status'] not in ('visual_review','approved'):
        raise ValueError('No matching directed, completed review group; rerun and inspect the current contact sheet.')
    sheet = root/'sheets'/(group + '-' + fingerprint + '.html')
    if _sha(sheet.read_bytes()) != g['sheet_sha256']:
        raise ValueError('Contact sheet changed; rerun and inspect the current sheet.')
    for plate in g['plates']:
        if not isinstance(plate, str) or not re.fullmatch(r'[0-9a-f]{64}\.(?:svg|png|jpe?g|webp)', plate) or _sha((root.parent/'cache'/plate).read_bytes()) != plate.split('.')[0]:
            raise ValueError('Contact sheet plate changed; rerun and inspect the current sheet.')
    return root,g,sheet


def _browser():
    override=os.environ.get('NOVEL_TO_COMICS_BROWSER')
    if override and Path(override).is_file() and os.access(override,os.X_OK):return Path(override)  # explicit local Chrome/Chromium/Edge binary
    if sys.platform=='darwin':
        choices=[Path('/Applications')/f'{app}.app'/'Contents'/'MacOS'/app for app in ('Google Chrome','Chromium','Microsoft Edge')]
    elif os.name=='nt':
        choices=[Path(os.environ[var])/subpath for var in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if var in os.environ
                 for subpath in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe')]
    else:
        if hasattr(os,'geteuid') and os.geteuid()==0:
            return None  # Do not disable Chromium's sandbox to make a root-only capture work.
        choices=[Path(p) for p in ('/usr/bin/chromium','/usr/bin/chromium-browser','/usr/bin/google-chrome','/opt/google/chrome/chrome','/usr/bin/microsoft-edge','/snap/bin/chromium')]
    return next((p for p in choices if p.is_file() and os.access(str(p),os.X_OK)),None)


def capture_review(home,group,fingerprint):
    """Capture this exact validated sheet locally. This never creates an approval."""
    root,g,sheet=_current(home,group,fingerprint)
    browser=_browser()
    if browser is None:
        raise ValueError('No supported local Chrome, Chromium or Edge. Use actual human inspection or leave the review pending.')
    with tempfile.TemporaryDirectory(prefix='comic-capture-') as tmp:
        tmp=Path(tmp); png=tmp/'capture.png'; width=1000
        # Clean private profile, no extensions, no remote debugging listener, no network access to content.
        args=[str(browser),'--headless','--no-first-run','--no-default-browser-check','--disable-extensions',
              '--disable-background-networking','--disable-component-update','--disable-sync','--disable-crash-reporter',
              '--host-resolver-rules=MAP * ~NOTFOUND','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>',
              '--hide-scrollbars','--force-device-scale-factor=1','--force-color-profile=srgb','--virtual-time-budget=5000',
              '--user-data-dir='+str(tmp/'profile'),'--dump-dom']
        def measure(height,capture=False):
            cmd=args+[f'--window-size={width},{height}']+(['--screenshot='+str(png)] if capture else [])+[sheet.as_uri()]
            try:
                run=subprocess.run(cmd,cwd=str(tmp),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=45)
            except (subprocess.TimeoutExpired,OSError) as exc:
                raise ValueError('Local capture failed. Inspect the sheet with a human or leave the review pending.') from exc
            # Check only the trusted body attribute, not arbitrary words in the book/alt.
            body=re.search(br'<body\b[^>]*>',run.stdout)
            measured=re.search(br' data-measured="([0-9a-f]{64}):(\d+):(\d+):(\d+):(\d+):(\d+)"',body[0]) if body else None
            if run.returncode or not measured or measured[1].decode()!=fingerprint or int(measured[2])!=2*len(g['panels']):
                raise ValueError('Browser did not decode every plate in both views. Review remains pending.')
            scroll_width,end,view_width,view_height=map(int,measured.groups()[2:])
            if end<64 or scroll_width>view_width or (capture and end>view_height):
                raise ValueError('Sheet did not fit the capture. Use actual human review instead of a clipped screenshot.')
            return end+max(0,height-view_height)+16  # Some headless builds reserve browser chrome.
        height=max(800,measure(800))
        if width*height>16_000_000:
            raise ValueError('Sheet exceeds the local capture limit. Open it for human review; no receipt created.')
        measure(height,True)
        if not png.is_file() or png.stat().st_size>32*1024**2:
            raise ValueError('Browser produced no usable screenshot; review remains pending.')
        image=png.read_bytes(); w,h=_png(image)
        if w!=width or h!=height:
            raise ValueError('Browser returned an incomplete screenshot; review remains pending.')
    _current(home,group,fingerprint)  # Assets and sheet must still match after both browser passes.
    key=_sha(image); dest=root/'evidence'/(key+'.png')
    _save(dest,image);_save(dest.with_suffix('.json'),_bytes(_capture_binding(g,key)))
    return dest


def record_review(home, group, fingerprint, *, notes, evidence=None, human_reviewed=False):
    """Record the caller's completed inspection, never perform or infer one. Returns receipt path."""
    root,g,_=_current(home,group,fingerprint)
    if not _concrete(notes, g['panels']):
        raise ValueError('Include a panel ID and concrete visual observations about this batch in --notes.')
    if bool(evidence) == bool(human_reviewed):
        raise ValueError('Supply a rendered screenshot you inspected, or explicitly attest to a completed human review.')
    data = _binding(g)
    data.update(notes=notes.strip(), method='human-reviewed' if human_reviewed else 'inspected-screenshot')
    if evidence:
        path = Path(evidence)
        if path.stat().st_size > 32*1024**2:
            raise ValueError('Screenshot exceeds 32 MiB.')
        image = path.read_bytes()
        _png(image)
        key = _sha(image)
        stored=root/'evidence'/(key+'.png');binding=stored.with_suffix('.json')
        if not binding.is_file() or not stored.is_file() or _sha(stored.read_bytes())!=key:
            raise ValueError('Unrecognized evidence. Run --capture on this group, inspect its returned PNG, then record.')
        if json.loads(binding.read_bytes())!=_capture_binding(g,key):
            raise ValueError('This screenshot belongs to a different sheet; capture and inspect the current group.')
        data['evidence_sha256'] = key
    receipt = _receipt(root, g)
    _save(receipt, _bytes(data))
    return receipt


def main():
    parser = argparse.ArgumentParser(description='Record an actual visual inspection of one directed chapter batch. Do not use unseen art or invent review notes.')
    parser.add_argument('--workspace', type=Path, required=True, help='Edition directory containing last-run.json')
    parser.add_argument('--group', required=True)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--notes', help='Concrete observations naming at least one panel ID, after inspection')
    method = parser.add_mutually_exclusive_group(required=True)
    method.add_argument('--capture', action='store_true', help='Capture this exact sheet in a local browser; does not approve anything')
    method.add_argument('--evidence', type=Path, help='PNG returned by --capture for this group that you actually inspected')
    method.add_argument('--human-reviewed', action='store_true', help='A human actually inspected all plates on this contact sheet')
    a = parser.parse_args()
    try:
        if a.capture:
            if a.notes:parser.error('--capture does not record a review; inspect the PNG before submitting notes.')
            print('Captured for inspection (not approved):',capture_review(a.workspace,a.group,a.fingerprint));return
        print('Recorded inspection:', record_review(a.workspace, a.group, a.fingerprint, notes=a.notes, evidence=a.evidence, human_reviewed=a.human_reviewed))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f'Visual review: {exc}\n')


if __name__ == '__main__':
    main()
