"""Installed kor+eng OCR for explicitly selected original PDF pages.

This is a preserved OCR candidate, never a whole-PDF or semantic approval.
The coordinator does not import PyMuPDF; render/pixel verification is a leaf.
"""
from contextlib import nullcontext
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import time

VERSION='local-pdf-page-ocr-v1'
SCHEMA='omniforge.pdf-ocr-candidate.v1'
PREVIEW_SCHEMA='omniforge.pdf-page-preview.v1'
MAX_OUTPUT_BYTES=64*1024**2
MAX_TEXT_BYTES=2*1024**2
MAX_TSV_BYTES=4*1024**2
DPI=200


def validate_pages(pages):
    if (not isinstance(pages,list) or not 1<=len(pages)<=12
            or any(type(p) is not int or not 1<=p<=8192 for p in pages) or len(set(pages))!=len(pages)):
        raise ValueError('PDF_OCR_SELECTION_INVALID')
    return sorted(pages)


def _read(path,limit=16*1024**2):
    path=Path(path)
    if path.stat().st_size>limit:raise ValueError('PDF_OCR_METADATA_LIMIT')
    return json.loads(path.read_text())


def _inventory(root):
    from . import convert as core
    result={};total=0
    for path in sorted(Path(root).rglob('*')):
        core.safe_path(path,Path(root))
        if path.is_file():
            total+=path.stat().st_size
            if total>MAX_OUTPUT_BYTES:raise ValueError('PDF_OCR_OUTPUT_LIMIT')
            result[path.relative_to(root).as_posix()]={'bytes':path.stat().st_size,'sha256':core.digest(path)}
    return result


def _environment(work,tessdata=None):
    value={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','HOME':str(work),'TMPDIR':str(work),'OMP_THREAD_LIMIT':'2'}
    if tessdata:value['TESSDATA_PREFIX']=str(tessdata)
    return value


def _probe(work,deadline,cancelled,lock_fd):
    from . import convert as core,tools
    from .process import run_process
    pin=tools.PORTABLE_OCR
    executable=Path(pin['executable']) if pin else Path(shutil.which('tesseract',path='/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin') or '')
    if not executable.is_absolute() or not executable.is_file() or not os.access(executable,os.X_OK):
        raise ValueError('LOCAL_OCR_EXECUTABLE_MISSING')
    executable=executable.resolve();binary_hash=core.digest(executable)
    if pin and binary_hash!=pin['sha256']:raise ValueError('LOCAL_OCR_EXECUTABLE_INVALID')
    output=[]
    for index,flag in enumerate(('--version','--list-langs')):
        stdout=work/('probe-%d.txt'%index);stderr=work/('probe-%d.stderr'%index)
        with stdout.open('xb') as out,stderr.open('xb') as err:
            code=run_process([str(executable),flag],cwd=work,env=_environment(work,pin['tessdata'] if pin else None),
                stdout=out,stderr=err,timeout=max(.01,min(10,deadline-time.monotonic())),cancelled=cancelled,lock_fd=lock_fd)
        if code or stdout.stat().st_size>65536:raise ValueError('LOCAL_OCR_PROBE_FAILED')
        output.append(stdout.read_text())
    match=re.fullmatch(r'tesseract ([\w.+-]+)',output[0].splitlines()[0])
    languages=[line.strip() for line in output[1].splitlines() if re.fullmatch('[A-Za-z_]+',line.strip())]
    if not match or not {'kor','eng'}<=set(languages):raise ValueError('LOCAL_OCR_KOREAN_ENGLISH_DATA_MISSING')
    directory=Path(pin['tessdata']) if pin else Path(re.search(r'in "([^"]+)"',output[1]).group(1)) if re.search(r'in "([^"]+)"',output[1]) else None
    if directory is None or not directory.is_absolute():raise ValueError('LOCAL_OCR_DATA_UNVERIFIED')
    models={}
    for language in ('kor','eng'):
        model=directory/(language+'.traineddata')
        if not model.is_file():raise ValueError('LOCAL_OCR_KOREAN_ENGLISH_DATA_MISSING')
        models[language]={'path':str(model.resolve()),'sha256':core.digest(model)}
    return {'name':'Tesseract','version':match.group(1),'executable':str(executable),
            'executable_sha256':binary_hash,'tessdata':str(directory),'models':models,
            'languages':['kor','eng'],'download':False,'hosted_ocr':False}


def _engine_unchanged(engine):
    from . import convert as core
    if core.digest(Path(engine['executable']))!=engine['executable_sha256']:
        raise ValueError('PDF_OCR_ENGINE_CHANGED')
    for model in engine['models'].values():
        if core.digest(Path(model['path']))!=model['sha256']:raise ValueError('PDF_OCR_ENGINE_CHANGED')


def _render(source,output,owner,work_root,selected,deadline,cancelled,lock_fd,operation='render'):
    from . import convert as core
    from .process import run_process
    work=core.allocate_run(work_root);worker=Path(__file__).with_name('pdf_ocr_worker.py')
    request={'operation':operation,'source':str(source),'source_sha256':core.digest(source),'output':str(output),
             'owner':str(owner),'selected_pages':selected,'dpi':DPI,'worker_sha256':core.digest(worker),
             'state_project_root':str(core.STATE_PROJECT_ROOT) if getattr(core,'STATE_PROJECT_ROOT',None) else None}
    core.write_new(work/'request.json',request);pin=core.digest(work/'request.json')
    with (work/'stdout.txt').open('xb') as out,(work/'stderr.txt').open('xb') as err:
        # No HOME for this worker: it enters project_scope, which in the assembled app checks the data folder
        # against the account's home. The Tesseract executable below keeps its scratch HOME.
        code=run_process([sys.executable,'-I','-B',str(worker),str(work)],cwd=work,
            env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','TMPDIR':str(work)},
            stdout=out,stderr=err,timeout=max(.01,deadline-time.monotonic()),cancelled=cancelled,lock_fd=lock_fd)
    if core.digest(work/'request.json')!=pin or core.digest(worker)!=request['worker_sha256']:
        raise ValueError('PDF_OCR_WORKER_CHANGED')
    if code or not (work/'result.json').is_file():raise ValueError('PDF_OCR_RENDER_FAILED')
    result=_read(work/'result.json')
    if result.get('request_sha256')!=pin or result.get('source_sha256')!=request['source_sha256']:
        raise ValueError('PDF_OCR_RENDER_PROOF_CHANGED')
    return result


def parse_tsv(raw,width,height):
    if len(raw)>MAX_TSV_BYTES:raise ValueError('PDF_OCR_TEXT_LIMIT')
    lines=raw.decode('utf-8',errors='strict').splitlines()
    if not lines or lines[0]!='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext':
        raise ValueError('PDF_OCR_TSV_INVALID')
    words=[]
    for line in lines[1:]:
        values=line.split('\t',11)
        if len(values)!=12:raise ValueError('PDF_OCR_TSV_INVALID')
        try:
            level,page,block,paragraph,row,word,left,top,w,h=map(int,values[:10]);confidence=float(values[10])
        except ValueError:raise ValueError('PDF_OCR_TSV_INVALID') from None
        if (not 1<=level<=5 or page!=1 or min(block,paragraph,row,word,left,top,w,h)<0
                or left+w>width or top+h>height or not math.isfinite(confidence) or not -1<=confidence<=100):
            raise ValueError('PDF_OCR_TSV_INVALID')
        if level==5 and values[11].strip():
            if not w or not h:raise ValueError('PDF_OCR_TSV_INVALID')
            words.append({'text':values[11],'bbox_pixels':[left,top,left+w,top+h],
                'confidence':confidence,'block':block,'paragraph':paragraph,'line':row,'word':word,
                'confidence_is_engine_observation':True,'meaning_verified':False})
    return words


def _literal(text):
    text=text.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+.!|~\-])',r'\\\1',text)


def _note(pages,observations,root):
    pieces=['# 선택한 PDF 페이지의 OCR 후보\n\n원본 대조 필요 · 선택한 %s쪽만 OCR 처리했습니다. 전체 PDF 변환 완료를 뜻하지 않습니다.\n\n[보존한 원본 PDF](original.pdf)\n'%(', '.join(map(str,pages)))]
    for page in observations:
        text=(Path(root)/page['text_path']).read_bytes().decode('utf-8',errors='strict')
        number=page['page']
        pieces.append('<!-- page: %d -->\n\n## 원본 %d쪽\n\n![원본 %d쪽](%s)\n\n%s\n'%(number,number,number,page['path'],_literal(text) if text.strip() else 'OCR 본문이 없습니다. 원본 페이지를 확인해 주세요.'))
    return '\n\n'.join(pieces)


def create_candidate(source,destination,*,source_root,selected_pages,timeout=360,cancelled=None,lock_fd=None):
    from . import convert as core,library_limits as limits
    from . import batch
    from .process import offline_orchestration,run_process,Cancelled
    pages=validate_pages(selected_pages)
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=360:
        raise ValueError('PDF_OCR_TIMEOUT_INVALID')
    source=core.safe_path(Path(source),Path(source_root));destination=core.safe_path(Path(destination),core.PROJECT)
    if source.suffix.lower()!='.pdf' or source.stat().st_size>limits.MAX_SOURCE_BYTES:
        raise ValueError('PDF_OCR_SOURCE_LIMIT')
    deadline=time.monotonic()+timeout
    fingerprint=core.digest(source);run=core.allocate_run(destination)
    for name in ('input','staging','logs','tmp'):(run/name).mkdir(mode=0o700)
    core.copy_source(source,run/'input/source.pdf')
    if core.digest(run/'input/source.pdf')!=fingerprint:raise ValueError('PDF_OCR_SOURCE_CHANGED')
    output=run/'staging/output';output.mkdir(mode=0o700)
    def check():
        if cancelled and cancelled():raise Cancelled('CONVERSION_CANCELLED')
        if time.monotonic()>=deadline:raise TimeoutError('PDF_OCR_TIMEOUT')
        if core.digest(source)!=fingerprint or core.digest(run/'input/source.pdf')!=fingerprint:
            raise ValueError('PDF_OCR_SOURCE_CHANGED')
        return False
    active=getattr(limits,'_ACTIVE_MONITOR',None)
    if active and (active['record']['scope']!='document' or active['record']['rss_stop_threshold_bytes']>limits.DOCUMENT_RSS_BUDGET_BYTES):
        raise ValueError('PDF_OCR_DOCUMENT_SCOPE_REQUIRED')
    budget=nullcontext() if active else limits.memory_budget(run/'supervision',threshold=limits.DOCUMENT_RSS_BUDGET_BYTES,sample_seconds=.1,scope='document')
    timer=signal.getitimer(signal.ITIMER_REAL)[0]
    if timer and not active:raise ValueError('PDF_OCR_DOCUMENT_SCOPE_REQUIRED')
    deadline_scope=nullcontext() if timer else limits.file_deadline(max(.01,deadline-time.monotonic()),cancelled)
    lease=batch.worker_lock(run) if lock_fd is None else nullcontext(lock_fd)
    try:
        with lease as owned_lock,budget,deadline_scope,offline_orchestration():
            lock_fd=owned_lock
            check();engine=_probe(run/'logs',deadline,check,lock_fd)
            rendered=_render(run/'input/source.pdf',output,run,run/'render-workers',pages,deadline,check,lock_fd)
            _inventory(output)
            if source.stat().st_size+sum(v['bytes'] for v in _inventory(output).values())>MAX_OUTPUT_BYTES:
                raise ValueError('PDF_OCR_OUTPUT_LIMIT')
            core.copy_source(run/'input/source.pdf',output/'original.pdf')
            observations=[]
            for page in rendered['pages']:
                check();_engine_unchanged(engine);number=page['page'];base=output/'ocr'/('page-%06d'%number)
                base.parent.mkdir(exist_ok=True,mode=0o700)
                command=[engine['executable'],str(output/page['path']),str(base),'-l','kor+eng','--psm','3','--dpi',str(DPI),'-c','tessedit_create_txt=1','-c','tessedit_create_tsv=1']
                core.write_new(run/'logs'/('page-%06d.command.json'%number),command)
                def bounded():
                    check()
                    for ext,limit in (('.txt',MAX_TEXT_BYTES),('.tsv',MAX_TSV_BYTES)):
                        path=base.with_suffix(ext)
                        if path.is_file() and path.stat().st_size>limit:raise ValueError('PDF_OCR_TEXT_LIMIT')
                    return False
                with (run/'logs'/('page-%06d.stdout'%number)).open('xb') as out,(run/'logs'/('page-%06d.stderr'%number)).open('xb') as err:
                    code=run_process(command,cwd=run/'tmp',env=_environment(run/'tmp',engine['tessdata']),
                        stdout=out,stderr=err,timeout=max(.01,deadline-time.monotonic()),cancelled=bounded,lock_fd=lock_fd)
                bounded();_engine_unchanged(engine)
                if code or not base.with_suffix('.txt').is_file() or not base.with_suffix('.tsv').is_file():
                    raise ValueError('PDF_OCR_ENGINE_FAILED')
                raw=base.with_suffix('.txt').read_bytes();text=raw.decode('utf-8',errors='strict')
                words=parse_tsv(base.with_suffix('.tsv').read_bytes(),page['width'],page['height'])
                observations.append({**page,'ocr_status':'text_extracted' if text.strip() else 'empty_text_requires_review',
                    'text_characters':len(text),'text_sha256':hashlib.sha256(raw).hexdigest(),'words':words,
                    'text_path':base.with_suffix('.txt').relative_to(output).as_posix(),
                    'tsv_path':base.with_suffix('.tsv').relative_to(output).as_posix(),
                    'semantic_verified':False,'tables_reconstructed':False,'reading_order_verified':False})
                _inventory(output)
            check();verified=_render(run/'input/source.pdf',output,run,run/'pixel-proof-workers',pages,deadline,check,lock_fd,operation='verify')
            if verified['pages']!=rendered['pages']:raise ValueError('PDF_OCR_PIXEL_PROOF_CHANGED')
            evidence={'schema':SCHEMA,'version':VERSION,'source_sha256':fingerprint,
                'original_page_count':rendered['original_page_count'],'selected_pages':pages,'scope':'selected_pages_only',
                'pages':observations,'engine':engine,'pymupdf_version':rendered['pymupdf_version'],
                'helper_sha256':core.digest(Path(__file__)),'worker_sha256':core.digest(Path(__file__).with_name('pdf_ocr_worker.py')),
                'source_pages_pixel_verified':True,'quality_approved':False}
            core.write_new(output/'source.md',_note(pages,observations,output));core.write_new(output/'source.json',evidence)
            core.write_new(output/'pdf-ocr-evidence.json',evidence)
            inventory=_inventory(output)
            manifest={'schema':SCHEMA,'version':VERSION,'status':'candidate_created','source_id':'sha256:'+fingerprint,
                'source_sha256':fingerprint,'selected_pages':pages,'original_page_count':rendered['original_page_count'],
                'scope':'selected_pages_only','engine':engine,'quality':{'status':'needs_review',
                    'semantic_verified':False,'visual_review_completed':False,'ocr_extracted_pages':sum(p['ocr_status']=='text_extracted' for p in observations),
                    'selected_page_count':len(pages),'whole_document_converted':False,
                    'review_reasons':['pdf_ocr_text_requires_original_review','table_formula_reading_order_not_reconstructed']},
                'evidence_sha256':core.digest(output/'pdf-ocr-evidence.json'),
                'artifacts':[{'path':name,**value} for name,value in inventory.items()]}
            core.write_new(output/'manifest.json',manifest);_inventory(output)
            core.publish(output,run/'results')
            core.write_new(run/'completed.json',{'status':'completed','manifest_sha256':core.digest(run/'results/manifest.json')})
            verify_candidate(run)
            limits.verify_monitor_health()
            return run,manifest
    except BaseException as exc:
        reason=str(exc)
        if not re.fullmatch('[A-Z][A-Z0-9_]*',reason):reason='PDF_OCR_FAILED'
        core.write_new(run/'failure.json',{'status':'failed','reason':reason,'source_sha256':fingerprint,
                                       'selected_pages':pages,'whole_document_converted':False})
        raise


def verify_candidate(run,expected_manifest_sha256=None):
    from . import convert as core
    run=core.safe_path(Path(run),core.PROJECT);root=run/'results';manifest=_read(root/'manifest.json')
    sha=core.digest(root/'manifest.json');completed=_read(run/'completed.json')
    if completed.get('status')!='completed' or completed.get('manifest_sha256')!=sha or (expected_manifest_sha256 and expected_manifest_sha256!=sha):
        raise ValueError('PDF_OCR_CANDIDATE_CHANGED')
    if manifest.get('schema')!=SCHEMA or manifest.get('scope')!='selected_pages_only' or manifest.get('quality',{}).get('whole_document_converted') is not False:
        raise ValueError('PDF_OCR_SCOPE_INVALID')
    inventory=_inventory(root);inventory.pop('manifest.json',None)
    declared={v['path']:{'bytes':v['bytes'],'sha256':v['sha256']} for v in manifest['artifacts']}
    if len(declared)!=len(manifest['artifacts']) or inventory!=declared:raise ValueError('PDF_OCR_CANDIDATE_CHANGED')
    source_sha=manifest['source_sha256']
    if not isinstance(source_sha,str) or not re.fullmatch('[a-f0-9]{64}',source_sha) or manifest.get('source_id')!='sha256:'+source_sha:
        raise ValueError('PDF_OCR_SOURCE_CHANGED')
    if core.digest(run/'input/source.pdf')!=source_sha or core.digest(root/'original.pdf')!=source_sha:
        raise ValueError('PDF_OCR_SOURCE_CHANGED')
    evidence=_read(root/'pdf-ocr-evidence.json')
    if (core.digest(root/'pdf-ocr-evidence.json')!=manifest['evidence_sha256'] or evidence!=_read(root/'source.json') or
            evidence.get('helper_sha256')!=core.digest(Path(__file__)) or
            evidence.get('worker_sha256')!=core.digest(Path(__file__).with_name('pdf_ocr_worker.py')) or
            evidence.get('source_sha256')!=source_sha or evidence.get('quality_approved') is not False or
            evidence.get('selected_pages')!=validate_pages(manifest['selected_pages']) or
            evidence.get('scope')!='selected_pages_only' or evidence.get('source_pages_pixel_verified') is not True or
            evidence.get('original_page_count')!=manifest.get('original_page_count') or
            type(manifest.get('original_page_count')) is not int or not 0<manifest['original_page_count']<=8192 or
            any(n>manifest['original_page_count'] for n in manifest['selected_pages'])):
        raise ValueError('PDF_OCR_EVIDENCE_CHANGED')
    if [p['page'] for p in evidence['pages']]!=manifest['selected_pages']:raise ValueError('PDF_OCR_SCOPE_INVALID')
    for page in evidence['pages']:
        number=page['page']
        if (page['path']!='pages/page-%06d.png'%number or page['text_path']!='ocr/page-%06d.txt'%number or
                page['tsv_path']!='ocr/page-%06d.tsv'%number or page.get('source_page_number')!=number or
                type(page.get('width')) is not int or type(page.get('height')) is not int or
                min(page['width'],page['height'])<=0 or page['width']*page['height']>40_000_000 or page.get('semantic_verified') is not False or
                page.get('tables_reconstructed') is not False or page.get('reading_order_verified') is not False):
            raise ValueError('PDF_OCR_SCOPE_INVALID')
        png=core.safe_path(root/page['path'],root)
        if png.stat().st_size>32*1024**2 or core.digest(png)!=page['sha256']:raise ValueError('PDF_OCR_PAGE_CHANGED')
        raw=core.safe_path(root/page['text_path'],root).read_bytes()
        if len(raw)>MAX_TEXT_BYTES or hashlib.sha256(raw).hexdigest()!=page['text_sha256'] or parse_tsv(core.safe_path(root/page['tsv_path'],root).read_bytes(),page['width'],page['height'])!=page['words']:
            raise ValueError('PDF_OCR_TEXT_CHANGED')
    if (root/'source.md').read_text()!=_note(manifest['selected_pages'],evidence['pages'],root):
        raise ValueError('PDF_OCR_NOTE_CHANGED')
    return manifest


def validate_preview_pages(pages):
    selected=validate_pages(pages)
    if len(selected)>3:raise ValueError('PDF_PREVIEW_SELECTION_LIMIT')
    return selected


def _preview_note(pages):
    pieces=['# PDF 원본 페이지 미리보기\n\n선택한 원본 페이지의 렌더링입니다. OCR·본문 변환·품질 승인을 수행하지 않았습니다.\n']
    for page in pages:
        number=page['page']
        pieces.append('## 원본 %d쪽\n\n![원본 %d쪽](%s)\n'%(number,number,page['path']))
    return '\n\n'.join(pieces)


def create_preview(source,destination,*,source_root,selected_pages,timeout=360,cancelled=None,lock_fd=None):
    """Preserve a read-only source copy and render 1–3 original pages; no OCR."""
    from . import convert as core,library_limits as limits,batch
    from .process import offline_orchestration,Cancelled
    selected=validate_preview_pages(selected_pages)
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=360:
        raise ValueError('PDF_PREVIEW_TIMEOUT_INVALID')
    begun=time.monotonic();deadline=begun+timeout
    source=core.safe_path(Path(source),Path(source_root));destination=core.safe_path(Path(destination),core.PROJECT)
    if source.suffix.lower()!='.pdf' or source.stat().st_size>limits.MAX_SOURCE_BYTES:
        raise ValueError('PDF_PREVIEW_SOURCE_LIMIT')
    source_sha=core.digest(source);run=core.allocate_run(destination)
    for name in ('input','staging','logs','tmp'):(run/name).mkdir(mode=0o700)
    copied=run/'input/source.pdf';core.copy_source(source,copied)
    if core.digest(copied)!=source_sha:raise ValueError('PDF_PREVIEW_SOURCE_CHANGED')
    # This owned copy is read-only after its source fingerprint is verified.
    copied.chmod(0o400)
    output=run/'staging/output';output.mkdir(mode=0o700)
    def checkpoint():
        if cancelled and cancelled():raise Cancelled('CONVERSION_CANCELLED')
        if time.monotonic()>=deadline:raise TimeoutError('PDF_PREVIEW_TIMEOUT')
        if core.digest(source)!=source_sha or core.digest(copied)!=source_sha:
            raise ValueError('PDF_PREVIEW_SOURCE_CHANGED')
        return False
    active=getattr(limits,'_ACTIVE_MONITOR',None)
    if active and (active['record']['scope']!='document' or active['record']['rss_stop_threshold_bytes']>limits.DOCUMENT_RSS_BUDGET_BYTES):
        raise ValueError('PDF_PREVIEW_DOCUMENT_SCOPE_REQUIRED')
    budget=nullcontext() if active else limits.memory_budget(run/'supervision',threshold=limits.DOCUMENT_RSS_BUDGET_BYTES,sample_seconds=.1,scope='document')
    timer=signal.getitimer(signal.ITIMER_REAL)[0]
    if timer and not active:raise ValueError('PDF_PREVIEW_DOCUMENT_SCOPE_REQUIRED')
    deadline_scope=nullcontext() if timer else limits.file_deadline(max(.01,deadline-time.monotonic()),cancelled)
    lease=batch.worker_lock(run) if lock_fd is None else nullcontext(lock_fd)
    try:
        with lease as owned_lock,budget,deadline_scope,offline_orchestration():
            checkpoint()
            rendered=_render(copied,output,run,run/'render-workers',selected,deadline,checkpoint,owned_lock)
            _inventory(output)
            proof=_render(copied,output,run,run/'pixel-proof-workers',selected,deadline,checkpoint,owned_lock,operation='verify')
            if proof['pages']!=rendered['pages'] or proof['original_page_count']!=rendered['original_page_count']:
                raise ValueError('PDF_PREVIEW_PIXEL_PROOF_CHANGED')
            checkpoint()
            evidence={'schema':PREVIEW_SCHEMA,'version':VERSION,'source_sha256':source_sha,
                'original_page_count':rendered['original_page_count'],'selected_pages':selected,
                'scope':'selected_pages_only','pages':rendered['pages'],'pymupdf_version':rendered['pymupdf_version'],
                'source_input_path':'input/source.pdf','source_copy_readonly':True,
                'helper_sha256':core.digest(Path(__file__)),'worker_sha256':core.digest(Path(__file__).with_name('pdf_ocr_worker.py')),
                'source_pages_pixel_verified':True,'ocr_used':False,'text_converted':False,'quality_approved':False}
            core.write_new(output/'preview-evidence.json',evidence);core.write_new(output/'source.json',evidence)
            core.write_new(output/'source.md',_preview_note(rendered['pages']))
            inventory=_inventory(output)
            manifest={'schema':PREVIEW_SCHEMA,'status':'preview_created','source_id':'sha256:'+source_sha,
                'source_sha256':source_sha,'scope':'selected_pages_only','selected_pages':selected,
                'original_page_count':rendered['original_page_count'],'engine':{'name':'PyMuPDF original-page renderer',
                    'version':rendered['pymupdf_version']},'ocr_used':False,'whole_document_converted':False,
                'quality':{'status':'original_page_preview','meaning_verified':False,'visual_review_completed':False},
                'evidence_sha256':core.digest(output/'preview-evidence.json'),
                'artifacts':[{'path':name,**value} for name,value in inventory.items()]}
            core.write_new(output/'manifest.json',manifest);_inventory(output)
            core.publish(output,run/'results')
            core.write_new(run/'completed.json',{'status':'completed','manifest_sha256':core.digest(run/'results/manifest.json')})
            verify_preview(run);limits.verify_monitor_health()
            return run,manifest
    except BaseException as exc:
        reason=str(exc)
        if not re.fullmatch('[A-Z][A-Z0-9_]*',reason):reason='PDF_PREVIEW_FAILED'
        core.write_new(run/'failure.json',{'status':'failed','reason':reason,'source_sha256':source_sha,
            'selected_pages':selected,'ocr_used':False,'whole_document_converted':False})
        raise


def verify_preview(run,expected_manifest_sha256=None):
    from . import convert as core
    run=core.safe_path(Path(run),core.PROJECT);root=run/'results'
    manifest=_read(root/'manifest.json');completed=_read(run/'completed.json');sha=core.digest(root/'manifest.json')
    if (completed.get('status')!='completed' or completed.get('manifest_sha256')!=sha or
            expected_manifest_sha256 is not None and expected_manifest_sha256!=sha):
        raise ValueError('PDF_PREVIEW_CANDIDATE_CHANGED')
    if (manifest.get('schema')!=PREVIEW_SCHEMA or manifest.get('scope')!='selected_pages_only' or
            manifest.get('ocr_used') is not False or manifest.get('whole_document_converted') is not False):
        raise ValueError('PDF_PREVIEW_SCOPE_INVALID')
    selected=validate_preview_pages(manifest['selected_pages'])
    inventory=_inventory(root);inventory.pop('manifest.json',None)
    declared={v['path']:{'bytes':v['bytes'],'sha256':v['sha256']} for v in manifest['artifacts']}
    if len(declared)!=len(manifest['artifacts']) or inventory!=declared:raise ValueError('PDF_PREVIEW_CANDIDATE_CHANGED')
    evidence=_read(root/'preview-evidence.json')
    if (core.digest(root/'preview-evidence.json')!=manifest['evidence_sha256'] or evidence!=_read(root/'source.json') or
            evidence.get('helper_sha256')!=core.digest(Path(__file__)) or
            evidence.get('worker_sha256')!=core.digest(Path(__file__).with_name('pdf_ocr_worker.py')) or
            evidence.get('source_sha256')!=manifest.get('source_sha256') or
            manifest.get('source_id')!='sha256:'+evidence.get('source_sha256','') or
            evidence.get('selected_pages')!=selected or evidence.get('ocr_used') is not False or
            evidence.get('text_converted') is not False or evidence.get('quality_approved') is not False or
            evidence.get('source_pages_pixel_verified') is not True or
            evidence.get('source_input_path')!='input/source.pdf' or evidence.get('source_copy_readonly') is not True):
        raise ValueError('PDF_PREVIEW_EVIDENCE_CHANGED')
    if core.digest(run/'input/source.pdf')!=manifest['source_sha256'] or (run/'input/source.pdf').stat().st_mode&0o222:
        raise ValueError('PDF_PREVIEW_SOURCE_CHANGED')
    count=manifest['original_page_count']
    if type(count) is not int or not 0<count<=8192 or evidence.get('original_page_count')!=count or any(n>count for n in selected):
        raise ValueError('PDF_PREVIEW_SCOPE_INVALID')
    if [p['page'] for p in evidence['pages']]!=selected:raise ValueError('PDF_PREVIEW_SCOPE_INVALID')
    for page in evidence['pages']:
        if (page.get('path')!='pages/page-%06d.png'%page['page'] or page.get('source_page_number')!=page['page'] or
                type(page.get('width')) is not int or type(page.get('height')) is not int or
                min(page['width'],page['height'])<=0 or page['width']*page['height']>40_000_000):
            raise ValueError('PDF_PREVIEW_PAGE_CHANGED')
        path=core.safe_path(root/page['path'],root)
        if path.stat().st_size!=page['bytes'] or path.stat().st_size>32*1024**2 or core.digest(path)!=page['sha256']:
            raise ValueError('PDF_PREVIEW_PAGE_CHANGED')
    if (root/'source.md').read_text()!=_preview_note(evidence['pages']):raise ValueError('PDF_PREVIEW_NOTE_CHANGED')
    return manifest
