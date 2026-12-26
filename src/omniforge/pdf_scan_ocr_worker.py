"""Fresh network-denied leaf: render each page of a PDF without a text layer and read it with macOS Vision.

Reads the run's own input copy only. Page images stay in memory and are never written. No nested collector.
"""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))

MAX_PAGES=128
MAX_PIXELS=40_000_000
MIN_DPI=100


def main(work):
    from omniforge import convert as core, vision_text
    from run_omniforge import project_scope
    work=Path(work);path=work/'request.json';pin=core.digest(path)
    request=json.loads(path.read_text())
    if (request['worker_sha256']!=core.digest(Path(__file__))
            or request['recognizer_sha256']!=core.digest(Path(vision_text.__file__))):
        raise ValueError('PDF_SCAN_OCR_WORKER_CHANGED')
    with project_scope(request.get('state_project_root')):
        core.safe_path(work,core.PROJECT)
        source=core.safe_path(Path(request['source']),Path(request['owner']))
        if source.stat().st_size>256*1024**2 or core.digest(source)!=request['source_sha256']:
            raise ValueError('PDF_SCAN_OCR_SOURCE_CHANGED')
        import pymupdf
        pages=[];revision=None
        with pymupdf.open(source) as document:
            if document.needs_pass:raise ValueError('PASSWORD_REQUIRED')
            count=len(document)
            if not 0<count<=MAX_PAGES:raise ValueError('PDF_SCAN_OCR_PAGE_LIMIT')
            for number in range(1,count+1):
                page=document[number-1];started=time.monotonic()
                dpi=request['dpi']
                # A very large sheet is read at a lower resolution rather than refused.
                while dpi>MIN_DPI and page.rect.width*page.rect.height*(dpi/72)**2>MAX_PIXELS:dpi-=25
                matrix=pymupdf.Matrix(dpi/72,dpi/72)
                rect=page.rect*matrix
                if int(rect.width+.9999)*int(rect.height+.9999)>MAX_PIXELS:raise ValueError('PDF_SCAN_OCR_PIXEL_LIMIT')
                pix=page.get_pixmap(matrix=matrix,alpha=False,colorspace=pymupdf.csRGB)
                try:read=vision_text.recognize(pix.tobytes('png'))
                except RuntimeError as exc:raise ValueError(str(exc)) from None
                revision=read['revision']
                pages.append({'page':number,'width':pix.width,'height':pix.height,'dpi':dpi,
                    'page_rotation':page.rotation,'pixel_sha256':hashlib.sha256(pix.samples).hexdigest(),
                    'source_text_characters':len(page.get_text('text').strip()),
                    'seconds':round(time.monotonic()-started,3),'lines':read['lines']})
                del pix,page
                pymupdf.TOOLS.store_shrink(100)
        if core.digest(source)!=request['source_sha256'] or core.digest(path)!=pin:
            raise ValueError('PDF_SCAN_OCR_SOURCE_CHANGED')
        import platform
        core.write_new(work/'result.json',{'status':'completed','request_sha256':pin,
            'source_sha256':request['source_sha256'],'page_count':count,'pages':pages,
            'engine':{'name':'Apple Vision VNRecognizeTextRequest','revision':revision,
                      'languages':list(vision_text.LANGUAGES),'recognition_level':'accurate',
                      'language_correction':False,'macos':platform.mac_ver()[0]},
            'pymupdf_version':pymupdf.VersionBind,'quality_approved':False})


if __name__=='__main__':
    try:
        if len(sys.argv)!=2:raise ValueError('PDF_SCAN_OCR_WORKER_REQUEST_REQUIRED')
        main(sys.argv[1])
    except BaseException as exc:
        import re
        reason=str(exc)
        if not re.fullmatch('[A-Z][A-Z0-9_]*',reason):reason='PDF_SCAN_OCR_FAILED'
        print(json.dumps({'status':'failed','reason':reason}),file=sys.stderr)
        raise SystemExit(2)
