"""Fresh network-denied PDF render / pixel proof leaf. No nested collector."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))

MAX_PIXELS=40_000_000
MAX_PNG_BYTES=32*1024**2


def main(work):
    from omniforge import convert as core
    from run_omniforge import project_scope
    work=Path(work);path=work/'request.json';pin=core.digest(path)
    request=json.loads(path.read_text())
    if request['worker_sha256']!=core.digest(Path(__file__)):
        raise ValueError('PDF_OCR_WORKER_CHANGED')
    with project_scope(request.get('state_project_root')):
        core.safe_path(work,core.PROJECT)
        source=core.safe_path(Path(request['source']),Path(request['owner']))
        if source.stat().st_size>256*1024**2 or core.digest(source)!=request['source_sha256']:
            raise ValueError('PDF_OCR_SOURCE_CHANGED')
        import pymupdf
        pages=[]
        output=core.safe_path(Path(request['output']),Path(request['owner']))
        with pymupdf.open(source) as document:
            if document.needs_pass:raise ValueError('PASSWORD_REQUIRED')
            count=len(document)
            selected=request['selected_pages']
            if not 0<count<=8192 or not selected or len(selected)>12:
                raise ValueError('PDF_OCR_PAGE_LIMIT')
            if sorted(set(selected))!=selected or any(type(n) is not int or not 1<=n<=count for n in selected):
                raise ValueError('PDF_OCR_SELECTION_INVALID')
            for number in selected:
                page=document[number-1];matrix=pymupdf.Matrix(request['dpi']/72,request['dpi']/72)
                rect=page.rect*matrix
                width,height=int(rect.width+.9999),int(rect.height+.9999)
                if width<=0 or height<=0 or width*height>MAX_PIXELS:
                    raise ValueError('PDF_OCR_PIXEL_LIMIT')
                pix=page.get_pixmap(matrix=matrix,alpha=False,colorspace=pymupdf.csRGB)
                if pix.width*pix.height>MAX_PIXELS:raise ValueError('PDF_OCR_PIXEL_LIMIT')
                name='pages/page-%06d.png'%number;png=output/name
                pixels_sha=hashlib.sha256(pix.samples).hexdigest()
                if request['operation']=='render':
                    data=pix.tobytes('png')
                    if len(data)>MAX_PNG_BYTES:raise ValueError('PDF_OCR_PNG_LIMIT')
                    png.parent.mkdir(parents=True,exist_ok=True,mode=0o700);core.write_new(png,data)
                elif request['operation']=='verify':
                    if not png.is_file() or png.stat().st_size>MAX_PNG_BYTES:raise ValueError('PDF_OCR_PNG_CHANGED')
                    rendered=pymupdf.Pixmap(png)
                    if (rendered.width,rendered.height,rendered.n,rendered.samples)!=(pix.width,pix.height,pix.n,pix.samples):
                        raise ValueError('PDF_OCR_PIXEL_PROOF_CHANGED')
                    del rendered
                else:raise ValueError('PDF_OCR_OPERATION_INVALID')
                pages.append({'page':number,'path':name,'width':pix.width,'height':pix.height,
                    'bytes':png.stat().st_size,'sha256':core.digest(png),'pixel_sha256':pixels_sha,
                    'dpi':request['dpi'],'source_page_number':number,'page_rotation':page.rotation,
                    'source_rectangle':list(page.rect),'source_text_characters':len(page.get_text('text').strip())})
                del pix,page
                pymupdf.TOOLS.store_shrink(100)
        if core.digest(source)!=request['source_sha256'] or core.digest(path)!=pin:
            raise ValueError('PDF_OCR_SOURCE_CHANGED')
        core.write_new(work/'result.json',{'status':'completed','request_sha256':pin,
            'source_sha256':request['source_sha256'],'original_page_count':count,'pages':pages,
            'pymupdf_version':pymupdf.VersionBind,'quality_approved':False,'scope':'selected_pages_only'})


if __name__=='__main__':
    try:
        if len(sys.argv)!=2:raise ValueError('PDF_OCR_WORKER_REQUEST_REQUIRED')
        main(sys.argv[1])
    except BaseException as exc:
        import re
        reason=str(exc)
        if not re.fullmatch('[A-Z][A-Z0-9_]*',reason):reason='PDF_OCR_RENDER_FAILED'
        print(json.dumps({'status':'failed','reason':reason}),file=sys.stderr)
        raise SystemExit(2)
