"""Offline palette selection and strictly local, replaceable illustration assets."""
import re
from pathlib import Path
import xml.etree.ElementTree as ET

KEYS = ('paper', 'ink', 'accent', 'sky', 'shade')
THEMES = {name: dict(zip(KEYS, colors.split())) for name, colors in {
    'newsprint': '#fff1d3 #16282c #cf5738 #91b2af #455f65',
    'midnight': '#ece8f7 #181930 #e9a745 #929abf #414968',
    'woodland': '#faf1d5 #172d23 #b95136 #abc298 #546e54',
    'ocean': '#f7f3dd #132d41 #e38142 #a6d7d2 #397987',
    'rose': '#fff0eb #36202c #c95769 #dac0ce #876c87',
    'monochrome': '#f3f2ee #191919 #888888 #c9c9c9 #666666',
}.items()}
WORDS = {'coast':('harbor','water','tide','ocean','boat','sea','shore','beach'), 'forest':('forest','tree','trees','woodland','branch','leaves'), 'city':('street','city','bus','train','traffic','building'), 'night':('night','moon','star','dark','lantern'), 'room':('room','window','desk','door','kitchen','house'), 'hills':('hill','mountain','stone','valley','field')}

def scene_for(text):
    words = re.findall(r'\w+', text.casefold()); scores = {s: sum(words.count(w) for w in vocab) for s,vocab in WORDS.items()}
    return max(scores, key=scores.get) if any(scores.values()) else 'hills'

def luminance(color):
    rgb = [int(color[i:i+2],16)/255 for i in (1,3,5)]; linear = [v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4 for v in rgb]; return sum(x*y for x,y in zip(linear,(.2126,.7152,.0722)))

def check_palette(p):
    if not isinstance(p,dict) or set(p)!=set(KEYS) or not all(isinstance(c,str) and re.fullmatch('#[a-fA-F0-9]{6}',c) for c in p.values()):
        raise ValueError('Palette needs paper, ink, accent, sky, shade as six-digit hex colors.')
    a,b=sorted((luminance(p['paper']),luminance(p['ink'])))
    if (b+.05)/(a+.05)<4.5: raise ValueError('Paper and ink are too close in brightness for readable lettering.')
    return p

def choose_theme(text, refs):
    base={'coast':'ocean','forest':'woodland','night':'midnight','room':'newsprint','hills':'newsprint','city':'newsprint'}[scene_for(text)]
    note='Local text cue; the assistant can change the design in edition.json.'
    if refs:
        try:
            from PIL import Image, ImageOps
        except ImportError:
            return base, 'Reference detected. No optional Pillow installed; the assistant may inspect it visually and choose colors. Nothing was uploaded.'
        try:
            with Image.open(refs[0]) as im:
                if im.width*im.height>20_000_000: raise ValueError('reference too large to sample')
                im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((64,64)); values=im.quantize(colors=4).convert('RGB').getcolors(4096); color=max(values,key=lambda p:p[0])[1]
            def distance(theme):
                ref=THEMES[theme]['sky']; return sum((int(ref[i:i+2],16)-v)**2 for i,v in zip((1,3,5),color))
            base=min(THEMES,key=distance);note='Selected the nearest preset sky color to the first reference’s dominant color, locally.'
        except (OSError,ValueError,Image.DecompressionBombError): note='Could not sample the reference; used book cues. The assistant can still choose a palette.'
    return base,note

# A deliberately small SVG interchange subset. Images are embedded only as image resources.
SVG_TAGS=set('svg g defs symbol use path rect circle ellipse line polyline polygon linearGradient radialGradient stop pattern clipPath title desc text tspan'.split())
SVG_ATTRS=set('id viewBox preserveAspectRatio width height x y x1 x2 y1 y2 cx cy rx ry r d points transform fill stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray fill-rule clip-rule opacity fill-opacity stroke-opacity clip-path gradientUnits gradientTransform offset stop-color stop-opacity patternUnits patternTransform color font-family font-size font-style font-weight letter-spacing text-anchor aria-label href'.split())

def art_bytes(path):
    path=Path(path);ext=path.suffix.lower();size=path.stat().st_size
    if size>12*1024*1024:raise ValueError('Illustration exceeds 12 MiB: '+path.name)
    b=path.read_bytes()
    if ext=='.svg':
        if b'<!' in b.upper() or b'<?' in b.replace(b'<?xml ',b'',1):raise ValueError('Only inert, self-contained SVG illustrations are supported (no directives).')
        try: root=ET.fromstring(b)
        except ET.ParseError as e: raise ValueError('Invalid SVG: '+path.name) from e
        if root.tag!='{http://www.w3.org/2000/svg}svg':raise ValueError('SVG needs its standard namespace.')
        for node in root.iter():
            if node.tag.rsplit('}',1)[-1] not in SVG_TAGS:raise ValueError('Unsupported SVG element: '+node.tag)
            for key,v in node.attrib.items():
                if key=='{http://www.w3.org/1999/xlink}href':key='href'
                if key not in SVG_ATTRS or (key=='href' and not re.fullmatch(r'#[\w.-]+',v)) or ('url' in v.lower() and not re.fullmatch(r'url\(#[\w.-]+\)',v)) or any(t in v for t in ('\\','/*','*/')):raise ValueError('Unsupported or external SVG attribute: '+key)
        return ET.tostring(root,encoding='utf-8')
    if (ext=='.png' and b.startswith(b'\x89PNG\r\n\x1a\n')) or (ext in ('.jpg','.jpeg') and b.startswith(b'\xff\xd8\xff')) or (ext=='.webp' and b[:4]==b'RIFF' and b[8:12]==b'WEBP'):return b
    raise ValueError('Unsupported or mislabeled illustration: '+path.name)
