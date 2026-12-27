"""Whole-document text recognition for a PDF none of whose pages has a text layer (a scan).

Only convert.convert calls this, and only where it used to refuse the document with
OCR_REQUIRED_NO_EXTRACTABLE_TEXT. A PDF with any text layer never comes here, so its conversion is unchanged.
Recognition is macOS Vision on this Mac, in a fresh network-denied worker. The result is always
needs_review: recognized text is a candidate to compare with the original, never verified content.
"""
import hashlib
import json
from pathlib import Path
import re
import sys
import time

SCHEMA='omniforge.pdf-scan-text.v1'
DPI=200
MAX_PAGES=128
MAX_RESULT_BYTES=64*1024**2
REASON='scanned_page_text_recognized_requires_original_comparison'
EMPTY_REASON='scanned_page_without_recognized_text'
LOW_CONFIDENCE=.5
NOTICE=('> [!warning] 글자 인식(OCR)으로 읽은 문서입니다\n'
        '> 원본에 글자 정보가 없는 스캔본이라 이 Mac 안에서 글자를 인식해 옮겼습니다. '
        '숫자·이름·날짜·표는 틀릴 수 있으니 원본과 대조하세요. 손글씨와 흐린 글씨는 빠지거나 다르게 읽혔을 수 있습니다.')


PARTIAL_NOTICE=('> [!warning] 일부 쪽은 글자 인식(OCR)으로 읽었습니다\n'
                '> 글자 정보가 없는 %s 구간은 이 Mac 안에서 글자를 인식해 옮겼습니다. '
                '그 구간의 숫자·이름·날짜·표는 틀릴 수 있으니 원본과 대조하세요. 손글씨와 흐린 글씨는 빠지거나 다르게 읽혔을 수 있습니다.')


def modules():
    return ('pdf_scan_ocr.py','pdf_scan_ocr_worker.py','vision_text.py')


def _literal(text):
    """Recognized characters as literal Markdown text: nothing in a scan may become markup."""
    text=''.join(' ' if ch=='\t' else ch for ch in text
                 if (ch>=' ' or ch=='\t') and ch!='\x7f' and ch not in '\u2028\u2029\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')
    text=text.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    text=re.sub(r'([\\`*_{}\[\]()#+!|~$=^%])',r'\\\1',text)
    text=text.replace('://',':\\/\\/')                       # a bare address stays text, not a link
    text=re.sub(r'(?i)\bwww\.',lambda m:m.group(0)[:-1]+'\\.',text)
    text=re.sub(r'^(\s*)([-+]|\d+[.)])(\s)',lambda m:m.group(1)+('\\'+m.group(2) if len(m.group(2))==1 else m.group(2)[:-1]+'\\'+m.group(2)[-1])+m.group(3),text)
    text=re.sub(r'^(\s*)(\d+)([.)])(\s*)$',r'\1\2\\\3\4',text)   # a number alone on a line is not a list item
    return re.sub(r'^(\s*)(-+|:)',lambda m:m.group(1)+'\\'+m.group(2),text)


def _rows(lines):
    """Bands of lines that share a height on the page, top to bottom."""
    rows=[]
    for index,line in sorted(enumerate(lines),key=lambda pair:(pair[1]['y']+pair[1]['h']/2,pair[1]['x'])):
        middle=line['y']+line['h']/2
        if rows and abs(middle-rows[-1]['middle'])<=max(line['h'],rows[-1]['height'])*.5:
            rows[-1]['items'].append(index)
        else:
            rows.append({'middle':middle,'height':line['h'],'items':[index]})
    return rows


def _grid_band(lines,items):
    """Three or more short pieces on one band: cells. Text set in three columns fills its columns instead."""
    if len(items)<3:return False
    ordered=sorted(items,key=lambda i:lines[i]['x'])
    fills=sorted(lines[a]['w']/max(lines[b]['x']-lines[a]['x'],1e-6) for a,b in zip(ordered,ordered[1:]))
    return fills[len(fills)//2]<=.75


def page_text(lines):
    """Reading text of one page and the number of table-like rows.

    Vision's own order is kept: it follows columns, tilt and rotation. The one exception is a grid: three or
    more consecutive bands with three or more separate pieces each are a table Vision reads column by column,
    so those bands are written row by row with ' | ' between pieces, where their first piece stood.
    """
    lines=[line for line in lines if line['text'].strip()]
    table={};start=0;rows=_rows(lines)
    while start<len(rows):
        end=start
        while end<len(rows) and _grid_band(lines,rows[end]['items']):end+=1
        if end-start>=3:
            members=[i for row in rows[start:end] for i in row['items']]
            anchor=min(members)
            text='\n'.join(' \\| '.join(_literal(lines[i]['text'].strip()) for i in sorted(row['items'],key=lambda i:lines[i]['x']))
                           for row in rows[start:end])
            for i in members:table[i]=None
            table[anchor]=(text,end-start)
        start=max(end,start+1)
    pieces=[];grid_rows=0
    for index,line in enumerate(lines):
        if index in table:
            if table[index]:
                pieces.append(table[index][0]);grid_rows+=table[index][1]
        else:
            pieces.append(_literal(line['text'].strip()))
    return '\n'.join(pieces),grid_rows


def _recognize(copy,run,timeout,cancelled,lock_fd):
    from . import convert as core
    from . import vision_text
    from .process import run_process
    work=core.allocate_run(run/'scan-text-recognition');worker=Path(__file__).with_name('pdf_scan_ocr_worker.py')
    request={'source':str(copy),'source_sha256':core.digest(copy),'owner':str(run),'dpi':DPI,
             'worker_sha256':core.digest(worker),'recognizer_sha256':core.digest(Path(vision_text.__file__)),
             'state_project_root':str(core.STATE_PROJECT_ROOT) if getattr(core,'STATE_PROJECT_ROOT',None) else None}
    core.write_new(work/'request.json',request);pin=core.digest(work/'request.json')
    # No HOME: in the assembled app the worker's project_scope checks the data folder against the account's
    # home (portable.data_root); a scratch HOME made that check fail with PORTABLE_DATA_ROOT_INVALID.
    environment={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','TMPDIR':str(work)}
    with (work/'stdout.txt').open('xb') as out,(work/'stderr.txt').open('xb') as err:
        code=run_process([sys.executable,'-I','-B',str(worker),str(work)],cwd=work,env=environment,
            stdout=out,stderr=err,timeout=max(.01,timeout),cancelled=cancelled,lock_fd=lock_fd,deny_network=True)
    if core.digest(work/'request.json')!=pin or core.digest(worker)!=request['worker_sha256']:
        raise ValueError('PDF_SCAN_OCR_WORKER_CHANGED')
    if code or not (work/'result.json').is_file():
        reason='PDF_SCAN_OCR_FAILED'
        try:
            reported=json.loads((work/'stderr.txt').read_bytes()[-4096:].decode('utf-8','replace').strip().splitlines()[-1]).get('reason')
            if isinstance(reported,str) and re.fullmatch('[A-Z][A-Z0-9_]{2,80}',reported):reason=reported
        except (ValueError,IndexError,AttributeError,OSError):pass
        raise ValueError(reason)
    if (work/'result.json').stat().st_size>MAX_RESULT_BYTES:raise ValueError('PDF_SCAN_OCR_RESULT_LIMIT')
    result=json.loads((work/'result.json').read_text())
    if result.get('request_sha256')!=pin or result.get('source_sha256')!=request['source_sha256']:
        raise ValueError('PDF_SCAN_OCR_PROOF_CHANGED')
    return result


def convert_scanned(copy,payload,run,*,page_count,timeout,cancelled=None,lock_fd=None,allow_unrecognized=False):
    """Write source.md, source.json, scan-text-evidence.json into payload; return (quality, summary).

    allow_unrecognized: this input is one page range of a longer document. A range nothing was read from
    (a blank sheet) is passed on; the merger refuses the document only when no range read anything.
    """
    from . import convert as core
    if not 0<page_count<=MAX_PAGES:raise ValueError('PDF_SCAN_OCR_PAGE_LIMIT')
    started=time.monotonic()
    result=_recognize(copy,run,timeout,cancelled,lock_fd)
    pages=result.get('pages')
    if (result.get('page_count')!=page_count or not isinstance(pages,list)
            or [page.get('page') for page in pages]!=list(range(1,page_count+1))):
        raise ValueError('PDF_SCAN_OCR_PROOF_CHANGED')
    blocks=[NOTICE];rows=[];evidence_pages=[];empty=[];low=[]
    for page in pages:
        lines=page['lines']
        if (not isinstance(lines,list) or page.get('source_text_characters')!=0 or any(
                not isinstance(line,dict) or not isinstance(line.get('text'),str)
                or any(not isinstance(line.get(key),(int,float)) or isinstance(line.get(key),bool) for key in ('x','y','w','h','confidence'))
                for line in lines)):
            raise ValueError('PDF_SCAN_OCR_PROOF_CHANGED')
        text,grid_rows=page_text(lines)
        characters=len(re.sub(r'\s','',''.join(line['text'] for line in lines)))
        confidence=round(sum(line['confidence'] for line in lines)/len(lines),4) if lines else None
        if not characters:empty.append(page['page'])
        elif confidence is not None and confidence<LOW_CONFIDENCE:low.append(page['page'])
        blocks.append('<!-- page: %d -->\n\n%s'%(page['page'],text if characters else '(이 쪽에서는 글자를 인식하지 못했습니다. 원본을 확인하세요.)'))
        rows.append({'page':page['page'],'text':text,'text_sha256':hashlib.sha256(text.encode()).hexdigest()})
        evidence_pages.append({key:page[key] for key in ('page','width','height','dpi','page_rotation','pixel_sha256','seconds')}
                              |{'recognized_characters':characters,'lines':len(lines),'mean_confidence':confidence,
                                'table_like_rows':grid_rows,'observations':lines})
    if len(empty)==page_count and not allow_unrecognized:
        raise ValueError('SCAN_TEXT_NOT_RECOGNIZED')
    core.write_new(payload/'source.md','\n\n'.join(blocks)+'\n')
    # The page-text schema the range merger already accepts for literal page text.
    core.write_new(payload/'source.json',{'schema':'omniforge.pdf-source-text.v1','pages':rows,
        'actual_engine':result['engine']['name'],'text_origin':'on_device_text_recognition'})
    core.write_new(payload/'scan-text-evidence.json',{'schema':SCHEMA,'source_sha256':core.digest(copy),
        'engine':result['engine'],'pymupdf_version':result['pymupdf_version'],'requested_dpi':DPI,'pages':evidence_pages,
        'network':'denied for the recognizing process','confidence_meaning':'recognizer score, not a probability of being right',
        'quality_approved':False,'ocr_used':True})
    reasons=[REASON]+([EMPTY_REASON] if empty else [])
    quality={'status':'needs_review','review_reasons':reasons,'assets':[],
        'page_count':page_count,'output_page_markers':list(range(1,page_count+1)),
        'dimensions':{'execution':{'status':'succeeded','actual_engine':result['engine']['name'],
                                   'opendataloader_calls':0,'jvm_calls':0,'recognized_pages':page_count-len(empty)},
                      'text_integrity':{'status':'not_verified','reference':'none: the source has no text layer to compare with',
                                        'pages_without_recognized_text':empty,'low_confidence_pages':low,
                                        'semantic_review':False,'independent_visual_text_review':False},
                      'relationships':{'status':'not_verified','tables':'rows joined by position only; cells not reconstructed'},
                      'images':{'status':'not_preserved','page_images_in_result':False},
                      'ocr':{'status':'completed','engine':result['engine']['name'],'candidate_only':True},
                      'screen_validation':{'status':'not_performed'}}}
    summary={'engine':result['engine'],'pages':page_count,'pages_without_recognized_text':empty,
             'low_confidence_pages':low,'requested_dpi':DPI,'seconds':round(time.monotonic()-started,2),
             'network_denied':True,'quality_approved':False}
    return quality,summary
