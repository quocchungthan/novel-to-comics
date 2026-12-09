"""Bounded local raster validation before a file can count as an illustration."""
import binascii
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

LIMIT=16_000_000

def png_dimensions(b):
    def require(ok):
        if not ok:raise ValueError('Invalid, incomplete or oversized PNG illustration.')
    require(b.startswith(b'\x89PNG\r\n\x1a\n'));pos=8;hdr=None;packed=bytearray();palette=False;idat=False;ended=False
    while pos+12<=len(b):
        n,t=struct.unpack_from('>I4s',b,pos);end=pos+12+n;require(end<=len(b));d=b[pos+8:end-4];require(binascii.crc32(t+d)&0xffffffff==int.from_bytes(b[end-4:end],'big'))
        if hdr is None:
            require(t==b'IHDR' and n==13);w,h,depth,col,comp,filt,inter=struct.unpack('>IIBBBBB',d);require(0<w and 0<h and w*h<=LIMIT and not comp and not filt and inter in (0,1));channels={0:1,2:3,3:1,4:2,6:4};require(col in channels and depth in {0:(1,2,4,8,16),2:(8,16),3:(1,2,4,8),4:(8,16),6:(8,16)}[col]);hdr=(w,h)
        elif t==b'PLTE':require(not idat and not palette and 0<n<=768 and n%3==0);palette=True
        elif t==b'IDAT':require(not ended and (col!=3 or palette));packed.extend(d);idat=True
        elif t==b'IEND':
            require(n==0 and end==len(b) and idat);passes=((0,0,1,1),) if not inter else ((0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2));rows=[]
            for x,y,dx,dy in passes:
                if w>x and h>y:rows.append((1+(((w-x+dx-1)//dx)*channels[col]*depth+7)//8,(h-y+dy-1)//dy))
            expected=sum(stride*count for stride,count in rows);require(expected<=128*1024**2);dec=zlib.decompressobj()
            try:raw=dec.decompress(packed,expected+1)
            except zlib.error as exc:raise ValueError('Invalid PNG compressed pixel stream.') from exc
            require(len(raw)==expected and dec.eof and not dec.unused_data);i=0
            for stride,count in rows:
                require(max(raw[i:i+stride*count:stride])<=4);i+=stride*count
            return hdr
        else:
            require(t not in (b'IHDR',b'acTL',b'fcTL',b'fdAT') and t[0]&32)
            if idat:ended=True
        pos=end
    raise ValueError('Incomplete PNG illustration.')


def validate_raster(b,ext):
    if ext=='.png':png_dimensions(b);return
    if ext in ('.jpg','.jpeg'):
        if not (b.startswith(b'\xff\xd8\xff') and b.endswith(b'\xff\xd9') and len(b)>32):raise ValueError('Invalid JPEG illustration.')
        fmt='JPEG'
    elif ext=='.webp':
        if not (len(b)>24 and b[:4]==b'RIFF' and b[8:12]==b'WEBP' and int.from_bytes(b[4:8],'little')+8==len(b)):raise ValueError('Invalid WebP illustration.')
        fmt='WEBP'
    else:raise ValueError('Unsupported image format.')
    try:from PIL import Image
    except ImportError:Image=None
    if Image is not None:
        try:
            with Image.open(io.BytesIO(b)) as im:
                if im.format!=fmt or im.width*im.height>LIMIT:raise ValueError('Image format or dimensions outside supported limits.')
                im.load()
        except (OSError,Image.DecompressionBombError) as exc:raise ValueError('Cannot decode '+fmt+' illustration.') from exc
        return
    if sys.platform=='darwin' and Path('/usr/bin/sips').is_file():
        with tempfile.TemporaryDirectory(prefix='check-plate-') as td:
            source=Path(td)/('input'+ext);out=Path(td)/'decoded.png';source.write_bytes(b)
            def sips(*args):
                try:return subprocess.run(['/usr/bin/sips',*map(str,args)],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,cwd=td,timeout=25)
                except subprocess.TimeoutExpired as exc:raise ValueError('Image decode timed out.') from exc
            info=sips('-g','pixelWidth','-g','pixelHeight',source);props=dict(line.strip().split(': ',1) for line in info.stdout.splitlines() if ': ' in line)
            if info.returncode or not all(props.get(k,'').isdigit() for k in ('pixelWidth','pixelHeight')) or not 0<int(props['pixelWidth'])*int(props['pixelHeight'])<=LIMIT:raise ValueError('Invalid raster dimensions.')
            result=sips('-s','format','png',source,'--out',out)
            if result.returncode or not out.is_file() or out.stat().st_size>128*1024**2:raise ValueError('Cannot decode '+fmt+' illustration.')
            png_dimensions(out.read_bytes());return
    raise ValueError('No local JPEG/WebP decoder available. Ask the artist for PNG or SVG, or approve a local Pillow install.')
