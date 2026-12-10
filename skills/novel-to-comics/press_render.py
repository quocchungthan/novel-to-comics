"""Offline HTML plates and lettering. No script, HTTP server or external fonts."""
import hashlib
from html import escape


def h(v):return escape(str(v),quote=True).replace('\r', '&#13;')  # Literal CR normalizes to LF in HTML.

def illustrated(panel,palette):
    scene=panel['scene'];shot=panel['shot'];k=palette['ink'];s=palette['shade'];a=palette['accent'];sky=palette['sky'];p=palette['paper'];seed=int.from_bytes(hashlib.sha256(panel['id'].encode()).digest()[:4],'big');off=seed%38
    if scene=='coast':
        setting=f'<path fill="{s}" d="M0 119q140-20 245 2t255-10v149H0z"/><path d="M0 200 308 152l79 5L0 232zM78 216v44h9v-47m143-19v61h7v-64" fill="{k}"/><path d="m352 136 92-4-15 13-62 2z" fill="{k}"/><path d="m406 128-3-54-44 53z" fill="{p}"/><path d="m408 85 24 41-24 1z" fill="{a}"/>'
    elif scene=='city':
        setting=''.join(f'<g><path fill="{s if i%2 else k}" d="M{x} 208v-{y}h45v{y}z"/>'+''.join(f'<path fill="{p}" d="M{x+u} {220-y+v}h7v7h-7z"/>' for u in (7,24) for v in range(0,y-18,18))+'</g>' for i,(x,y) in enumerate(((-5,83),(39,116),(96,60),(151,135),(209,102),(267,150),(332,83),(388,125),(447,95))))
    elif scene=='forest':
        setting=''.join(f'<path fill="{s if i%2 else k}" d="m{x} {y} 29 64-13-5 22 38-32-8 3 67h-9l3-68-31 10 21-40-13 7z"/>' for i,(x,y) in enumerate(((9,72),(65,24),(112,57),(181,95),(250,30),(308,69),(381,21),(459,54))))
    elif scene=='room':
        setting=f'<path fill="{s}" d="M0 0h500v260H0z"/><path fill="{sky}" stroke="{k}" stroke-width="8" d="m225 20 207 8-4 129-203-8z"/><path stroke="{k}" stroke-width="5" d="m322 25-1 128m-96-71 205 8"/><path fill="{p}" opacity=".5" d="m234 150 85 5-123 105H51z"/><path fill="{k}" d="m0 189 255-22 5 12-20 4v67h-8v-69L27 207v53H16v-51L0 211z"/>'
    elif scene=='night':
        setting=f'<path fill="{k}" d="M0 0h500v260H0z"/><circle cx="{364-off}" cy="62" r="31" fill="{p}"/><path d="M0 156q71-68 145-7 91-77 205-14 73-55 150-28v153H0z" fill="{s}"/>'+''.join(f'<circle cx="{(i*89+off)%500}" cy="{(i*31)%108}" r="1.4" fill="{p}"/>' for i in range(26))
    else:
        setting=f'<path d="m0 149 97-50 41 15 85-67 67 72 82-44 128 54v131H0z" fill="{s}"/><path d="m153 113 70-66-14 38-18 7-9 18z" fill="{p}"/><path d="M0 196q108-83 240-34t260-28v126H0z" fill="{k}"/><path fill="{a}" d="M280 161q-64 17-27 39t-26 60h-56q85-40 59-55-45-32 50-44"/>'
    # A visual rhythm for the no-provider draft. Specific characters and action come from supplied plates.
    rid=h(panel['id']);motion=''.join(f'<path d="m{x} {159+(x*3)%65} 23-3m-7 7 12-1"/>' for x in range(8,480,42));cx=54+off if shot=='detail' else 355+off
    crop={'wide':'0 0 500 240','splash':'0 0 500 240','portrait':f'{70+off} 20 350 190','detail':f'{105+off} 70 250 135'}[shot]
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{crop}" preserveAspectRatio="xMidYMid slice" role="img" aria-label="{h(panel["alt"])}"><defs><pattern id="d{rid}" width="5" height="5" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r=".8" fill="{k}"/></pattern></defs><rect width="500" height="260" fill="{sky}"/><circle cx="{cx}" cy="65" r="36" fill="{p}"/><path d="M0 125 102 91l62 25 69-36 80 28 109-33 78 26v159H0z" fill="{p}" opacity=".65"/>{setting}<g fill="none" stroke="{p}" stroke-width="1.8" opacity=".4">{motion}</g><rect width="500" height="260" fill="url(#d{rid})" opacity=".25"/></svg>'

def letters(run):
    parts=[];cursor=0;t=run['text'];
    for lo,hi in run['italics']:
        parts.extend((h(t[cursor:lo]),'<em>'+h(t[lo:hi])+'</em>'));cursor=hi
    parts.append(h(t[cursor:]));return '<span class="%s" data-p="%s" data-start="%s" data-end="%s" dir="auto">%s</span>'%('balloon' if run['kind']=='speech' else 'narration',run['p'],run['start'],run['end'],''.join(parts))

# Five complete five-panel grids per document. Keep existing chapter entry URLs.
PANELS_PER_SEGMENT = 25


def chapter_name(i, segment=1):
    if segment == 1:
        return 'index.html' if i == 1 else f'ch{i:03}.html'
    return f'ch{i:03}-part{segment:03}.html'


def _panel(panel, j, title, src, placeholder, first_on_page):
    runs = panel['lettering']
    pid = panel['id']
    classes = ['panel']
    if j==0 or ('page' not in panel and j%5==0 and panel.get('layout','auto')=='auto'):
        classes.append('hero')
    elif panel.get('letter')!='below' and sum(len(r['text']) for r in runs) < 155:
        classes.append('short')
    layout=panel.get('layout','auto');placement=panel.get('letter','auto')
    if placement in ('left','right','bottom') and sum(len(x['text']) for x in runs)>240:placement='below'  # prose never covers the picture, at any width
    if layout in ('wide','half','broad','narrow'):classes.append('layout-'+layout)
    if placement in ('left','right','bottom'):classes.append('letter-'+placement)
    if sum(len(r['text']) for r in runs)>240:classes.append('prose-heavy')
    if all(r['kind'] == 'speech' for r in runs):
        classes.append('spoken')
    if panel.get('speaker') in ('left','center','right') and any(x['kind']=='speech' for x in runs):classes.append('tail-'+panel['speaker'])
    priority = 'loading="eager" fetchpriority="high"' if first_on_page else 'loading="lazy"'
    art = f'<img {priority} decoding="async" src="{h(src)}" alt="{h(panel["alt"])}">'
    if placeholder:
        art += '<strong class="placeholder-label">Placeholder art</strong>'
    heading=''
    if j == 0:
        classes.append('opening');heading='<h1 dir="auto">'+h(title)+'</h1>'
        if len(title)>44 or len(title.split())>9:
            classes.append('long-title')  # Never cover the illustration with a paragraph-sized title.
        else:art+=heading;heading=''
    parts = [f'<figure id="{h(pid)}" class="{" ".join(classes)}">{heading}<div class="art">{art}'
             f'<i aria-hidden="true">{j+1:02d}</i></div><figcaption>']
    prev = None
    for run in runs:
        if run['p'] != prev:
            if prev is not None:
                parts.append('</p>')
            parts.append('<p class="line" dir="auto">')
            prev = run['p']
        parts.append(letters(run))
    parts.append('</p></figcaption></figure>')
    return ''.join(parts)

def render(book_title, chapters, palette, assets, *, proof=False, lang='und'):
    colors=';'.join('--'+key+':'+val for key,val in palette.items());css=':root{'+colors+'}'+'''
*{box-sizing:border-box}body{margin:0;background:var(--ink);color:var(--ink);font:17px/1.42 Georgia,serif}.paper{background:var(--paper);width:min(100%,880px);margin:auto;padding:clamp(12px,4vw,36px)}a{color:inherit;text-underline-offset:.25em}a:focus-visible{outline:3px double currentColor}.running,footer{display:flex;gap:12px;align-items:center;justify-content:space-between;font:italic 15px/1.5 Georgia,serif;border-block:2px solid;padding:6px 0}.running b{font-style:normal}h1{font:900 italic clamp(35px,8vw,80px)/.94 Impact,Haettenschweiler,'Arial Narrow',sans-serif;letter-spacing:-.035em;margin:11px 0 20px;overflow-wrap:anywhere}.kicker,.folio{font:700 11px/1.4 ui-monospace,monospace;letter-spacing:.1em;text-transform:uppercase}.kicker{margin:23px 0 0}.grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:7px}figure{margin:0;grid-column:span 6;position:relative;min-width:0;border:3px solid var(--ink);overflow:hidden;display:flex;flex-direction:column;background:var(--paper)}figure:nth-child(3),figure:nth-child(4){grid-column:span 7}figure:nth-child(2),figure:nth-child(5){grid-column:span 5}figure.hero,figure:last-child:nth-child(even){grid-column:1/-1}.art{position:relative;min-height:145px;height:clamp(160px,22vw,220px);background:var(--sky)}.hero .art{height:clamp(175px,30vw,290px)}.art svg,.art img{display:block;width:100%;height:100%;object-fit:cover}.art i{position:absolute;bottom:6px;right:8px;background:var(--paper);border:1px solid var(--ink);font:700 11px/1.4 ui-monospace,monospace;padding:0 5px}figcaption{padding:10px 12px;overflow-wrap:anywhere;border-top:2px solid var(--ink)}.panel.short .art{height:auto;min-height:195px;position:absolute;inset:0}.panel.short{min-height:195px;justify-content:flex-end}.panel.short figcaption{position:relative;background:var(--paper);border:2px solid var(--ink);margin:10px;max-width:80%;align-self:flex-start;padding:4px 8px}.panel.short.spoken figcaption{border:0;background:none;padding:0;align-self:flex-start;margin:auto 8px 10px}.line{margin:0;white-space:pre-wrap}.line+.line{margin-top:.6em}.balloon{display:inline-block;padding:5px 11px;margin:3px 2px 6px;border:2px solid var(--ink);background:var(--paper);border-radius:30px;position:relative;font:600 16px/1.32 'Chalkboard SE','Trebuchet MS',sans-serif}.balloon:after{display:none;content:'';position:absolute;bottom:-6px;left:22%;width:8px;height:8px;background:var(--paper);border:solid var(--ink);border-width:0 2px 2px 0;transform:rotate(45deg)}.tail-left .balloon:after,.tail-right .balloon:after,.tail-center .balloon:after{display:block}.tail-right .balloon:after{left:auto;right:22%}.tail-center .balloon:after{left:calc(50% - 4px)}.panel:not([class*=letter-]) .balloon:after{bottom:auto;top:-6px;transform:rotate(225deg)}.folio{text-align:center;margin:12px 0 26px}footer{margin-top:10px}ol{padding-left:1.8em}li{margin:9px 0}@media(max-width:600px){.grid{grid-template-columns:minmax(0,1fr)}figure,figure:nth-child(n){grid-column:1}.paper{padding:12px 9px}.art{height:180px}}@media print{.running,footer{display:none}.paper{width:100%}figure{break-inside:avoid}}
'''
    css+='''
.kicker{margin:12px 0 6px}.opening .art{height:auto;min-height:clamp(235px,38vw,345px);display:grid;align-content:start;padding:clamp(12px,3vw,25px)}.opening .art>img,.opening .art>svg{position:absolute;inset:0}.opening h1{z-index:1;width:fit-content;max-width:75%;margin:5px 0 23px;color:var(--paper);text-transform:uppercase;transform:skewX(-6deg) rotate(-3deg);font-size:clamp(34px,7vw,78px);paint-order:stroke fill;-webkit-text-stroke:2px var(--ink);text-shadow:2px 3px var(--ink),4px 5px var(--accent),6px 7px var(--ink)}.opening figcaption{background:var(--paper);position:relative;max-width:88%;margin:-22px 10px 9px auto;border:2px solid var(--ink);box-shadow:2px 2px var(--ink);padding:6px 10px}.opening .art i{bottom:auto;top:7px}.opening .placeholder-label{top:auto;bottom:28px}
'''
    css+='''
.grid .layout-wide{grid-column:1/-1}.grid .layout-wide:not(.opening):not([class*=letter-]) .art{height:clamp(185px,31vw,300px)}.grid [class*=letter-] figcaption:not(:has(.balloon)){background:var(--paper);border:2px solid var(--ink);padding:6px 8px;box-shadow:2px 2px var(--ink)}.grid .layout-broad{grid-column:span 7}.grid .layout-narrow{grid-column:span 5}.grid .layout-half{grid-column:span 6}.grid .long-title h1{margin:0;padding:12px 16px 10px;max-width:100%;font-size:clamp(21px,3.3vw,34px);line-height:1.08;letter-spacing:-.01em;color:var(--ink);transform:none;text-shadow:none;-webkit-text-stroke:0}.grid .long-title .art{min-height:215px}.grid .letter-left,.grid .letter-right,.grid .letter-bottom{display:grid;align-items:start;min-height:clamp(205px,24vw,280px)}.grid .letter-left .art,.grid .letter-right .art,.grid .letter-bottom .art{position:absolute;inset:0;height:100%}.grid .letter-left figcaption,.grid .letter-right figcaption,.grid .letter-bottom figcaption{z-index:1;position:relative;align-self:start;justify-self:start;max-width:52%;background:transparent;margin:8px;padding:3px;border:0}.grid .letter-right figcaption{justify-self:end}.grid .letter-bottom figcaption{align-self:end;max-width:86%}.grid [class*=letter-] .narration{color:var(--ink);background:var(--paper);padding:.035em .18em;box-decoration-break:clone;-webkit-box-decoration-break:clone}.grid [class*=letter-] .balloon{margin-bottom:8px}.grid .letter-bottom .balloon:after{bottom:auto;top:-6px;transform:rotate(225deg)}.opening .art i{display:none}.opening:not(.long-title) h1{letter-spacing:-.035em;line-height:.91}.opening figcaption{font-style:italic;max-width:80%}.prose-heavy figcaption{font-size:clamp(15px,1.8vw,17px)}@media(max-width:600px){.grid .panel{grid-column:1/-1}.grid .prose-heavy[class*=letter-]{display:flex;min-height:0}.grid .prose-heavy[class*=letter-] .art{position:relative;height:180px}.grid .prose-heavy[class*=letter-] figcaption{width:100%;max-width:none;margin:0;padding:8px 10px;border-top:2px solid}.opening figcaption{max-width:94%}}
'''
    if proof:css+='\n.proof-banner,.placeholder-label{background:var(--ink);color:var(--paper);font:700 15px/1.4 sans-serif;padding:6px 10px}.placeholder-label{position:absolute;top:5px;left:5px}'
    out={'press.css':css.encode(), 'folio.svg':b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="4" fill="#172e33"/><path fill="#ead9ac" d="M5 5h22v10H5zm0 13h8v9H5zm11 0h11v9H16z"/></svg>'}
    locale=str(lang or 'und').lower().split('-')[0]
    vi=locale=='vi';neutral=locale not in ('en','vi','und');contents_label='☰' if neutral else ('Mục lục' if vi else 'Contents');chapter_label='' if neutral else ('Chương ' if vi else 'Chapter ')
    def part_text(n,count):return f'{n}/{count}' if neutral else (f'Phần {n}/{count}' if vi else f'Part {n} of {count}')
    def document(label,body):
        if proof:
            name='⚠' if neutral else ('Bản nháp bố cục' if vi else 'Layout proof');label=name+' — '+label
            body='<p class="proof-banner">'+('⚠' if neutral else ('Bản nháp bố cục — chưa hoàn thiện' if vi else 'Layout proof — not a finished comic'))+'</p>'+body
            if vi or neutral:body=body.replace('>Placeholder art</strong>',('>▧' if neutral else '>Hình minh họa tạm')+'</strong>')
        return ('<!doctype html><html lang="'+h(locale)+'"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'self\' file:; img-src \'self\' file:; base-uri \'none\'; form-action \'none\'"><title>'+h(label)+'</title><link rel="icon" href="folio.svg" type="image/svg+xml"><link rel="stylesheet" href="press.css"></head><body><main class="paper">'+body+'</main></body></html>').encode('utf-8')
    toc = [f'<p class="kicker">{contents_label}</p><h1 dir="auto">', h(book_title), '</h1><ol>']
    previous = None
    for i, chapter in enumerate(chapters, 1):
        title, panels = chapter['title'], chapter['panels']
        count = (len(panels) + PANELS_PER_SEGMENT - 1) // PANELS_PER_SEGMENT
        if not count:
            raise ValueError('Cannot render a chapter without panels.')
        toc.append(f'<li><a href="{chapter_name(i)}" dir="auto">{h(title)}</a>')
        if count > 1:
            toc.append(f' · {part_text(1,count)}<ol start="2">')
            toc.extend(f'<li><a href="{chapter_name(i, n)}">{part_text(n,count)}</a></li>'
                       for n in range(2, count + 1))
            toc.append('</ol>')
        toc.append('</li>')
        for part in range(1, count + 1):
            start = (part - 1) * PANELS_PER_SEGMENT
            stop = min(start + PANELS_PER_SEGMENT, len(panels))
            label = ' · '+part_text(part,count) if count > 1 else ''
            lines = [f'<header class="running"><b dir="auto">{h(book_title)}</b>'
                     f'<a href="contents.html">{contents_label}</a></header>',
                     f'<p class="kicker">{chapter_label}{i:02d}{label}</p>']
            if part > 1:
                lines.append(f'<h1 dir="auto">{h(title)}</h1>')
            for j in range(start, stop):
                panel = panels[j];folio=panel.get('page',j//5+1)
                if j==start or panels[j-1].get('page',(j-1)//5+1)!=folio:
                    lines.append('<div class="grid">')
                src = assets.get(panel['id'])
                placeholder = not src
                if placeholder:
                    if not proof:
                        raise ValueError('Cannot render a finished reader without an illustration for ' + panel['id'])
                    src = f'proof-art/c{i:03}-p{j+1:03}.svg'
                    out[src] = illustrated(panel, palette).encode('utf-8')
                lines.append(_panel(panel, j, title, src, placeholder, j == start))
                if j+1==stop or panels[j+1].get('page',(j+1)//5+1)!=folio:
                    lines.append(f'</div><p class="folio">{i:02d} &nbsp; / &nbsp; {folio:02d}</p>')
            previous_label='' if neutral else ('Trước' if vi else 'Previous')
            back = (f'<a rel="prev" href="{previous}">← {previous_label}</a>' if previous else
                    f'<a href="contents.html">{contents_label}</a>')
            if part < count:
                next_label='' if neutral else ('Phần tiếp' if vi else 'Next part');forward = f'<a rel="next" href="{chapter_name(i, part+1)}">{next_label} →</a>'
            elif i < len(chapters):
                next_label='' if neutral else ('Chương tiếp' if vi else 'Next chapter');forward = f'<a rel="next" href="{chapter_name(i+1)}">{next_label} →</a>'
            else:
                next_label='☰' if neutral else ('Về mục lục' if vi else 'Back to contents');forward = f'<a href="contents.html">{next_label}</a>'
            lines.append('<footer>' + back + forward + '</footer>')
            previous = chapter_name(i, part)
            out[previous] = document(title + label + ' — ' + book_title, ''.join(lines))
    out['contents.html'] = document(book_title, ''.join(toc) + '</ol>')
    return out
