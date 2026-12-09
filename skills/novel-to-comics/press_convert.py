"""Offline conversion paths and a checked interchange format for agent-authored importers."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from press_documents import EXTENSIONS, NeedsConversion, read_document
from press_sources import read_book, split_unstructured

ASSISTED = {'.doc', '.rtf', '.mobi', '.azw', '.azw3', '.prc', '.lit', '.lrf', '.pages', '.djvu', '.djv', '.cbz', '.cbr', '.chm', '.tif', '.tiff'}
BOOK_FORMATS = set(EXTENSIONS) | ASSISTED | {'.epub', '.txt', '.pdf'}
MAX_TEXT = 64 * 1024 * 1024
MAX_INPUT = 256 * 1024 * 1024


def installed_tool(name, source):
    # Older Windows Python versions implicitly search the current directory via
    # shutil.which. Look for a native executable in absolute PATH entries only.
    filename=name+'.exe' if os.name=='nt' else name
    excluded={Path.cwd().resolve(), Path(source).resolve().parent}
    for item in os.get_exec_path():
        folder=Path(item)
        if not folder.is_absolute() or folder.resolve() in excluded:continue
        exe=folder/filename
        if exe.is_file() and os.access(str(exe),os.X_OK) and exe.resolve().parent not in excluded:return str(exe.resolve())
    return None


def run_local(argv, cwd, timeout=120, env=None):
    """Never shell-expand a filename, run a book, or expose full converter logs in chat."""
    try:
        return subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, shell=False, timeout=timeout, env=env).returncode
    except subprocess.TimeoutExpired as e:
        raise NeedsConversion('The local converter timed out. Convert a bounded range and check it before continuing.') from e


def pdf_pages(path):
    # Use an already installed extractor, not pip, a hosted OCR service, or the book as code.
    try: from pypdf import PdfReader
    except ImportError: PdfReader = None
    if PdfReader is not None:
        try:
            pdf=PdfReader(str(path))
            if pdf.is_encrypted: raise PermissionError('Password-protected or encrypted PDFs are not supported. Use an accessible copy.')
            if len(pdf.pages)>5000:raise ValueError('PDF exceeds the 5,000-page import limit.')
            pages=[];size=0
            for page in pdf.pages:
                s=page.extract_text() or '';size+=len(s)
                if size>MAX_TEXT:raise ValueError('Extracted PDF text exceeds the import limit.')
                pages.append(s)
            return pages,'pypdf'
        except (PermissionError,ValueError):raise
        except Exception as e:raise NeedsConversion('Local PDF text extraction failed; inspect the layout or use a reviewed accessible text export.') from e
    with tempfile.TemporaryDirectory(prefix='comic-pdf-') as td:
        dest=Path(td)/'pages.txt';pdftotext=installed_tool('pdftotext',path);info=installed_tool('pdfinfo',path)
        if pdftotext and info:
            env=dict(os.environ, LC_ALL='C', LANG='C')
            try:meta=subprocess.run([info,str(path)],cwd=td,env=env,capture_output=True,stdin=subprocess.DEVNULL,timeout=30)
            except subprocess.TimeoutExpired as e:raise NeedsConversion('PDF metadata could not be checked within the time limit.') from e
            if b'password' in meta.stderr.lower() or re.search(rb'^Encrypted:\s+yes\b',meta.stdout,re.M|re.I):raise PermissionError('Encrypted PDFs are not supported. Use an accessible copy.')
            if meta.returncode or not re.search(rb'^Encrypted:\s+no\b',meta.stdout,re.M|re.I):raise NeedsConversion('PDF metadata is unreadable. Inspect the file before conversion.')
            page_count=re.search(rb'^Pages:\s+(\d+)',meta.stdout,re.M)
            if not page_count or int(page_count[1])>5000:raise NeedsConversion('PDF needs bounded page-range extraction.')
            if run_local([pdftotext,'-enc','UTF-8',str(path),str(dest)],td) or not dest.is_file():raise NeedsConversion('Poppler could not extract this PDF. Inspect it for scans or unusual typesetting.')
            if dest.stat().st_size>MAX_TEXT:raise ValueError('Extracted PDF text exceeds the import limit.')
            pages=dest.read_text(encoding='utf-8').split('\f')
            if pages and not pages[-1].strip():pages.pop()
            return pages,'Poppler'
        if sys.platform=='darwin' and Path('/usr/bin/osascript').is_file():
            # Fixed local script: input/output paths are arguments, never injected into JavaScript.
            code='''ObjC.import('Foundation'); ObjC.import('PDFKit'); function run(args){
              let doc=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath($(args[0]))); if(!doc) throw Error('bad pdf');
              if(doc.isEncrypted || doc.isLocked) return 'LOCKED'; if(doc.pageCount>5000) return 'TOO_LARGE';
              let pages=[], total=0; for(let i=0;i<doc.pageCount;i++){let text=ObjC.unwrap(doc.pageAtIndex(i).string)||''; total+=text.length; if(total>67108864)return 'TOO_LARGE'; pages.push(text);}
              if(!$(JSON.stringify(pages)).writeToFileAtomicallyEncodingError($(args[1]),true,$.NSUTF8StringEncoding,null))throw Error('write');return 'OK';}'''
            try:res=subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',code,str(path),str(dest)],cwd=td,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=120)
            except subprocess.TimeoutExpired as e:raise NeedsConversion('PDFKit timed out; use a bounded local conversion.') from e
            if res.stdout.strip()=='LOCKED':raise PermissionError('Encrypted PDFs are not supported. Use an accessible copy.')
            if res.stdout.strip()=='TOO_LARGE':raise ValueError('PDF exceeds local import limits.')
            if res.returncode==0 and dest.exists():return json.loads(dest.read_bytes()),'macOS PDFKit'
    raise NeedsConversion('No usable local PDF text extractor. Use an installed PDF library or Poppler; inspect image pages for OCR.')


def pdf_book(path):
    pages,method=pdf_pages(path)
    if not pages or any(not p.strip() for p in pages):raise NeedsConversion('One or more PDF pages have no extracted text. Check for scans or intentionally blank pages; use local OCR when needed. Do not silently drop pages.')
    chapters=[];pars=[];heading=path.stem
    for page in pages:
        for block in re.split(r'\n[\t ]*\n+',page.strip()):
            lines=block.strip().splitlines()
            if not lines:continue
            if re.fullmatch(r'\s*(?:chapter|part)\s+(?:\d+|[IVXLCDM]+|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*[:—-].{1,90})?\s*',lines[0],re.I):
                if pars:chapters.append({'title':heading,'paragraphs':pars});pars=[]
                heading=lines.pop(0).strip()
            if lines:pars.append({'text':'\n'.join(lines),'italics':[]})
    if pars:chapters.append({'title':heading,'paragraphs':pars})
    if not chapters:raise NeedsConversion('PDF did not yield readable narrative paragraphs.')
    return split_unstructured({'title':path.stem,'chapters':chapters,'warnings':['Extracted PDF text layer with '+method+'. Compare the reading order with the visual pages; columns, headers and italics are not reconstructed reliably.']}),method


def normalized_book(path, fingerprint):
    """Validate the data a local conversion script produced. Never import/execute the script here."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_TEXT:raise ValueError('Converted book must be a local JSON file within 64 MiB.')
    try:b=json.loads(path.read_bytes())
    except (UnicodeError,json.JSONDecodeError,RecursionError) as e:raise ValueError('Converted book must be valid UTF-8 JSON data.') from e
    def text(s):return isinstance(s,str) and bool(s.strip()) and '\x00' not in s and not re.search('[\ud800-\udfff]',s)
    if not isinstance(b,dict) or b.get('schema')!=1 or b.get('source_sha256')!=fingerprint:raise ValueError('Converted book does not identify this exact input (schema/source_sha256 mismatch).')
    if not all(text(b.get(k)) for k in ('title','method','review_notes')) or b.get('fidelity') not in ('reviewed_extraction','reviewed_ocr'):raise ValueError('Record the conversion method, review notes and reviewed fidelity level before drawing.')
    if not isinstance(b.get('chapters'),list) or not b['chapters']:raise ValueError('Converted book needs ordered reading chapters.')
    cs=[]
    for c in b['chapters']:
        if not isinstance(c,dict) or not text(c.get('title')) or not isinstance(c.get('paragraphs'),list) or not c['paragraphs']:raise ValueError('Converted chapter has no title or paragraphs.')
        ps=[]
        for p in c['paragraphs']:
            if not isinstance(p,dict) or not text(p.get('text')) or not isinstance(p.get('italics',[]),list):raise ValueError('Invalid converted paragraph.')
            last=0
            for pair in p.get('italics',[]):
                if not isinstance(pair,list) or len(pair)!=2 or not all(type(i) is int for i in pair) or not last<=pair[0]<pair[1]<=len(p['text']):raise ValueError('Invalid converted emphasis offsets.')
                last=pair[1]
            ps.append({'text':p['text'],'italics':p.get('italics',[])})
        cs.append({'title':c['title'],'paragraphs':ps})
    warning='OCR reviewed; lettering matches the reviewed transcript, not verified against every original glyph.' if b['fidelity']=='reviewed_ocr' else 'Lettering is checked against the reviewed local extraction.'
    return split_unstructured({'title':b['title'],'chapters':cs,'warnings':[warning]}),{'method':b['method'],'fidelity':b['fidelity'],'review_notes':b['review_notes']}


def import_book(path):
    ext=path.suffix.casefold();size=path.stat().st_size
    if size>MAX_INPUT:raise NeedsConversion('Large input: convert in bounded page/chapter ranges into the reviewed JSON format.')
    if ext in ('.epub','.txt'):
        try:b=read_book(path)
        except ValueError as e:
            if any(msg in str(e).lower() for msg in ('fixed layout','fixed-layout','scans require','unsupported book content','unsupported linear spine item','save this text file as utf-8','exceeds the 64 mib')):raise NeedsConversion(str(e)) from e
            raise
        return b,{'method':'native '+ext[1:],'fidelity':'imported_text'}
    if ext in EXTENSIONS:
        return split_unstructured(read_document(path)),{'method':'native '+ext[1:],'fidelity':'imported_text'}
    if ext=='.pdf':
        b,method=pdf_book(path);return b,{'method':method,'fidelity':'pdf_text_layer'}
    # Calibre runs only for formats it natively understands, never for arbitrary files.
    calibre=installed_tool('ebook-convert',path) if ext in {'.rtf','.mobi','.azw','.azw3','.prc','.lit','.lrf'} else None
    if calibre:
        with tempfile.TemporaryDirectory(prefix='comic-book-') as td:
            env=dict(os.environ,CALIBRE_CONFIG_DIRECTORY=str(Path(td)/'clean-config'));env.pop('CALIBRE_DEVELOP_FROM',None)
            target=Path(td)/'converted.epub';rc=run_local([calibre,str(path),str(target)],td,env=env)
            if rc or not target.is_file():raise NeedsConversion('Calibre could not convert this file. Check that it is accessible and DRM-free; never remove protection.')
            try:b=read_book(target)
            except ValueError as e:raise NeedsConversion('The generated EPUB is not a usable narrative extraction. Review the conversion locally.') from e
            b['warnings'].append('Converted with installed Calibre; check chapter order and typography against the original.')
            return b,{'method':'Calibre to EPUB','fidelity':'converted_epub'}
    raise NeedsConversion('No built-in reader for this format on this machine. Inspect its actual structure and write or use a local, read-only converter. Never guess the text.')
