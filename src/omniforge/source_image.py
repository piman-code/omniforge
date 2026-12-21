"""Source-rendered partial preservation; never redraw parser output as an original.

Automatic signals are conservative review flags, not semantic quality approval.
Originals and completed results are immutable; call only before publication.
"""
from pathlib import Path
import functools
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

SCHEMA = 'omniforge.source-image.v1'
POLICY = 'verified-source-partial-render-v1'
def _default_renderer():
    # Inside the app this file is Resources/candidate/omniforge/, so the bundled renderer sits at Resources/runtime/
    # (portable.py also sets it explicitly). In a developer checkout (product/src/omniforge/) it is the pinned build input.
    # OMNIFORGE_LIBREOFFICE_APP overrides both.
    if os.environ.get('OMNIFORGE_LIBREOFFICE_APP'):
        return Path(os.environ['OMNIFORGE_LIBREOFFICE_APP'])
    root = Path(__file__).resolve().parents[2]
    bundled = root / 'runtime/libreoffice/LibreOfficeDev.app'
    pinned = root / 'build-inputs/macos-arm64-v1/Contents/Resources/runtime/libreoffice/LibreOfficeDev.app'
    return pinned if not bundled.exists() and pinned.exists() else bundled


LO_APP = _default_renderer()
LO_BIN = LO_APP / 'Contents/MacOS/soffice'
DPI = 144
MAX_PAGES = 128
MAX_CAPTURES = 12
MAX_IMAGE_BYTES = 24 * 1024**2
MAX_RENDER_BYTES = 32 * 1024**2
OFFICE_RENDER_RSS_BYTES = 256 * 1024**2
OFFICE = {'.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx'}
DIFFICULT = {'source_table_grid_difference', 'markdown_table_grid_difference',
             'source_cell_text_not_found', 'relationship_repair_held',
             'pdf_table_cell_text_difference'}


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''): value.update(part)
    return value.hexdigest()


@functools.lru_cache(maxsize=8)
def _renderer_pin(path, stat):
    return sha(Path(path))


def profile():
    import pymupdf
    value = {'policy': POLICY, 'pymupdf_version': pymupdf.VersionBind,
             'dpi': DPI, 'max_pages': MAX_PAGES, 'max_captures': MAX_CAPTURES,
             'network': 'child_network_denied', 'macros': 'security_level_3'}
    worker = Path(__file__).with_name('source_render_worker.py')
    value.update(office_render_isolation='owned-worker-rss-v1',
                 office_render_rss_bytes=OFFICE_RENDER_RSS_BYTES,
                 source_render_worker_sha256=sha(worker))
    if LO_BIN.is_file():
        st = LO_BIN.stat()
        value['libreoffice_binary_sha256'] = _renderer_pin(str(LO_BIN), (st.st_ino, st.st_size, st.st_mtime_ns))
        with (LO_APP/'Contents/Info.plist').open('rb') as f:
            info = plistlib.load(f)
        value['libreoffice_version'] = info.get('CFBundleShortVersionString')
    else: value['libreoffice'] = 'unavailable'
    return value


def _new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode() if isinstance(value, (dict, list)) else value.encode() if isinstance(value, str) else value
    with path.open('xb') as f: f.write(data)


def _checkpoint(cancelled):
    if cancelled and cancelled():
        from .process import Cancelled
        raise Cancelled('SOURCE_IMAGE_CANCELLED')


def _secure_office(source):
    """Container signature outranks ZIP trailers inside an OLE object document."""
    if source.suffix.lower() in {'.doc', '.xls', '.ppt'}:
        import olefile
        if olefile.isOleFile(source):
            with olefile.OleFileIO(source) as o:
                parts_list=o.listdir()
                if any(any(p.lower() in {'vba', 'macros', '_vba_project'} for p in parts) for parts in parts_list):
                    raise ValueError('SOURCE_RENDER_MACRO_DOCUMENT_BLOCKED')
                for parts in parts_list:
                    if parts[-1] not in ('WordDocument','Data','0Table','1Table','Workbook','Book','PowerPoint Document'):continue
                    if o.get_size(parts)>8*1024**2:raise ValueError('SOURCE_RENDER_LINK_INSPECTION_LIMIT')
                    raw=o.openstream(parts).read();folded=raw.upper().replace(b'\x00',b'')
                    if any(token in folded for token in (b'FILE://',b'HTTP://',b'HTTPS://',b'INCLUDETEXT',b'INCLUDEPICTURE',b'DDEAUTO',b'LINK ',b'\\\\')):
                        raise ValueError('SOURCE_RENDER_EXTERNAL_REFERENCE_BLOCKED')
            return
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            if any('vbaproject' in n.lower() or n.lower().endswith('vba.bin') for n in z.namelist()):
                raise ValueError('SOURCE_RENDER_MACRO_DOCUMENT_BLOCKED')
            for name in z.namelist():
                if not (name.endswith('.rels') or name in ('content.xml','settings.xml')):continue
                if z.getinfo(name).file_size>8*1024**2:raise ValueError('SOURCE_RENDER_LINK_INSPECTION_LIMIT')
                for element in ET.fromstring(z.read(name)).iter():
                    if element.get('TargetMode','').lower()=='external':raise ValueError('SOURCE_RENDER_EXTERNAL_REFERENCE_BLOCKED')
                    for key,value in element.attrib.items():
                        if key.rsplit('}',1)[-1]=='href' and (urlsplit(value).scheme or value.startswith(('/', '../'))):
                            raise ValueError('SOURCE_RENDER_EXTERNAL_REFERENCE_BLOCKED')


def render_document(source, work, *, cancelled=None, lock_fd=None):
    """Optional Office rendering has its own budget and owned cleanup boundary."""
    source, work = Path(source), Path(work)
    if source.suffix.lower() not in OFFICE:
        return _render_document_direct(source, work, cancelled=cancelled, lock_fd=lock_fd)
    from .process import run_process
    from . import convert as core
    supervisor = work.parent / (work.name + '-supervision')
    supervisor.mkdir(parents=True, exist_ok=False, mode=0o700)
    worker = Path(__file__).with_name('source_render_worker.py')
    policy = profile()
    request = dict(source=str(source), work=str(work), source_sha256=sha(source),
                   helper_sha256=sha(Path(__file__)), worker_sha256=sha(worker),
                   renderer_app=str(LO_APP), renderer_sha256=policy.get('libreoffice_binary_sha256'),
                   state_project_root=str(core.STATE_PROJECT_ROOT) if getattr(core,'STATE_PROJECT_ROOT',None) else None,
                   rss_budget_bytes=OFFICE_RENDER_RSS_BYTES)
    _new(supervisor/'request.json', request)
    command = [sys.executable, '-I', '-B', str(worker), str(supervisor)]
    from . import library_limits
    registered = [None]
    def observe():
        ready = supervisor/'ready.json'
        if registered[0] is None and (supervisor/'ready.marker').is_file():
            if ready.is_symlink() or ready.stat().st_size>4096:
                raise RuntimeError('PROCESS_SOURCE_RENDER_OWNER_CHANGED')
            ownership=json.loads(ready.read_text())
            pid=ownership.get('worker_pid')
            if (type(pid) is not int or pid<=0 or ownership.get('request_sha256')!=sha(supervisor/'request.json')
                    or ownership.get('worker_sha256')!=request['worker_sha256']):
                raise RuntimeError('PROCESS_SOURCE_RENDER_OWNER_CHANGED')
            library_limits.register_document(pid, OFFICE_RENDER_RSS_BYTES)
            registered[0]=pid
            _new(supervisor/'owned.json', ownership)
            _new(supervisor/'owned.marker', b'')
        return bool(cancelled and cancelled())
    try:
        with (supervisor/'stdout.txt').open('xb') as stdout, (supervisor/'stderr.txt').open('xb') as stderr:
            code = run_process(command, cwd=supervisor,
                env={'PATH':'/usr/bin:/bin', 'LANG':'en_US.UTF-8', 'PYTHONDONTWRITEBYTECODE':'1'},
                stdout=stdout, stderr=stderr, timeout=75, cancelled=observe, lock_fd=lock_fd)
    except subprocess.TimeoutExpired:
        # run_process confirms guardian cleanup before propagating a timeout.
        raise ValueError('SOURCE_RENDER_TIMEOUT') from None
    finally:
        if registered[0] is not None: library_limits.unregister_document(registered[0])
    outcome = supervisor/'outcome.json'
    if not outcome.is_file() or outcome.is_symlink() or outcome.stat().st_size>65536:
        raise RuntimeError('PROCESS_SOURCE_RENDER_OUTCOME_UNAVAILABLE')
    result = json.loads(outcome.read_text())
    reason = result.get('reason')
    if code or result.get('status')!='completed':
        if isinstance(reason,str) and reason.startswith('SOURCE_RENDER_'):
            error=ValueError(reason)
            error.render_metadata={key:result[key] for key in ('error_type','phase','errno') if key in result}
            raise error
        raise RuntimeError(reason if isinstance(reason,str) and reason.startswith(('PROCESS_', 'LIBRARY_')) else 'PROCESS_SOURCE_RENDER_FAILED')
    render = Path(result['render'])
    if (render.is_symlink() or not render.is_file() or not render.resolve().is_relative_to((work/'pdf').resolve())
            or result['receipt'].get('source_sha256')!=request['source_sha256']
            or result['receipt'].get('helper_sha256')!=request['helper_sha256']
            or result['receipt'].get('source_render_sha256')!=sha(render)
            or sha(source)!=request['source_sha256']):
        raise RuntimeError('PROCESS_SOURCE_RENDER_RECEIPT_CHANGED')
    result['receipt'].update(owned_worker_sha256=request['worker_sha256'],
                             office_render_rss_budget_bytes=OFFICE_RENDER_RSS_BYTES)
    return render, result['receipt']


def _render_document_direct(source, work, *, cancelled=None, lock_fd=None):
    """Return exact source PDF or a retained trusted Office render, with receipt.

    HWP/HWPX is deliberately unsupported: generic LO guessing treated HWP
    binary bytes as thousands of text pages; embedded thumbnails are no oracle.
    """
    import pymupdf
    source, work = Path(source), Path(work)
    source_hash = sha(source)
    receipt = {'source_sha256': source_hash, 'source_format': source.suffix.lower()[1:],
               'helper_sha256': sha(Path(__file__)), 'renderer_policy': profile()}
    if source.suffix.lower() == '.pdf':
        receipt.update(renderer='PyMuPDF', renderer_version=pymupdf.VersionBind,
                       command='page.get_pixmap(dpi=144, clip=verified_source_region, alpha=False)',
                       coordinate_system='pdf_points_top_left_72_per_inch', source_render_sha256=source_hash,
                       location_kind='original_pdf_page', visual_fidelity='original_pdf_pixels')
        return source, receipt
    if source.suffix.lower() in {'.hwp', '.hwpx'}:
        raise ValueError('SOURCE_RENDER_HWP_HWPX_UNVERIFIED_FILTER')
    if source.suffix.lower() not in OFFICE:
        raise ValueError('SOURCE_RENDER_UNSUPPORTED_FORMAT')
    if not LO_BIN.is_file() or not Path('/usr/bin/sandbox-exec').is_file():
        raise ValueError('SOURCE_RENDER_EXISTING_ENGINE_MISSING')
    _secure_office(source)
    work.mkdir(parents=True, exist_ok=False)
    profile_root = work/'profile'; (profile_root/'user').mkdir(parents=True)
    _new(profile_root/'user/registrymodifications.xcu', '<?xml version="1.0"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>')
    out = work/'pdf'; out.mkdir()
    temp = work/'tmp'; temp.mkdir()
    quote=lambda value:json.dumps(str(value),ensure_ascii=False)
    sandbox='(version 1)(allow default)(deny network*)(deny file-read-data)(deny file-write*)'
    sandbox+='(allow file-read-data (literal "/"))'
    sandbox+='(allow file-read-data (subpath "/System") (subpath "/usr") (subpath "/Library") (subpath "/private/var/db/timezone") (literal "/dev/urandom") (literal "/dev/null")'
    sandbox+=' (subpath '+quote(LO_APP)+') (subpath '+quote(work)+') (literal '+quote(source)+'))'
    sandbox+='(allow file-write* (subpath '+quote(work)+') (literal "/dev/null"))'
    _new(work/'sandbox.sb',sandbox)
    command = ['/usr/bin/sandbox-exec', '-p', sandbox,
               str(LO_BIN), '-env:UserInstallation='+profile_root.as_uri(), '--headless',
               '--nologo', '--nodefault', '--nofirststartwizard', '--convert-to', 'pdf',
               '--outdir', str(out), str(source)]
    _new(work/'command.json', command)
    from .process import run_process
    with (work/'stdout.txt').open('xb') as stdout, (work/'stderr.txt').open('xb') as stderr:
        code = run_process(command, cwd=work, env={'PATH':'/usr/bin:/bin', 'TMPDIR':str(temp), 'LANG':'en_US.UTF-8'},
                           stdout=stdout, stderr=stderr, timeout=60, cancelled=cancelled, lock_fd=lock_fd)
    if code != 0: raise ValueError('SOURCE_RENDER_ENGINE_FAILED')
    files = list(out.glob('*.pdf'))
    if len(files) != 1: raise ValueError('SOURCE_RENDER_OUTPUT_MISSING')
    result = files[0]
    if result.stat().st_size > MAX_RENDER_BYTES: raise ValueError('SOURCE_RENDER_BYTE_LIMIT')
    with pymupdf.open(result) as document:
        if document.needs_pass or not 0 < len(document) <= MAX_PAGES:
            raise ValueError('SOURCE_RENDER_PAGE_LIMIT_OR_ENCRYPTED')
    if sha(source) != source_hash: raise ValueError('SOURCE_RENDER_SOURCE_CHANGED')
    receipt.update(renderer='LibreOffice native direct + PyMuPDF',
                   renderer_version=profile()['libreoffice_version'], command=command,
                   source_render_sha256=sha(result), coordinate_system='rendered_pdf_points_top_left_72_per_inch',
                   location_kind='source_derived_rendered_pdf_page',
                   visual_fidelity='source_derived_layout_font_formula_not_independently_approved',
                   macros_disabled=True, network_denied=True, external_document_content_reads_denied=True,
                   writes_restricted_to_owned_work=True,
                   limits=['Office source-derived PDF pagination is not original application pagination',
                           'font substitution and equation visual fidelity require independent review',
                           'slide and sheet identities are not inferred from rendered PDF page number'])
    return result, receipt


def _math_object(source):
    suffix = source.suffix.lower()
    if suffix == '.doc':
        import olefile
        if olefile.isOleFile(source):
            with olefile.OleFileIO(source) as o:
                return any(parts and parts[0] == 'ObjectPool' for parts in o.listdir())
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            for n in z.namelist():
                if n.endswith('.xml') and z.getinfo(n).file_size < 8*1024**2:
                    body = z.read(n)
                    if re.search(rb'<(?:\w+:)?oMath(?:Para)?(?:[ >])', body): return True
            return any('/embeddings/' in n for n in z.namelist())
    return False


def _region(page):
    import pymupdf
    drawings = page.get_drawings()
    if len(drawings) < 8: return None
    rect = pymupdf.Rect(drawings[0]['rect'])
    for draw in drawings[1:]: rect |= draw['rect']
    rect = pymupdf.Rect(rect.x0-4, rect.y0-4, rect.x1+4, rect.y1+4) & page.rect
    return rect if rect.width > 2 and rect.height > 2 else None


def _capture(page, box, payload, index, reason, receipt):
    import pymupdf
    clipped = pymupdf.Rect(box)
    if clipped.is_empty or clipped.is_infinite or not page.rect.contains(clipped):
        raise ValueError('SOURCE_IMAGE_REGION_OUTSIDE_PAGE')
    pix = page.get_pixmap(dpi=DPI, clip=clipped, alpha=False)
    if not pix.width or not pix.height or pix.width*pix.height > 16000000:
        raise ValueError('SOURCE_IMAGE_DIMENSION_LIMIT')
    # A blank white render is not useful source preservation.
    from PIL import Image, ImageStat
    bitmap = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
    extrema = bitmap.convert('L').getextrema()
    if extrema[0] >= 250: raise ValueError('SOURCE_IMAGE_EMPTY_RENDER')
    data = pix.tobytes('png')
    if len(data) > MAX_IMAGE_BYTES: raise ValueError('SOURCE_IMAGE_BYTE_LIMIT')
    name = 'source_images/original-region-%03d-page-%04d.png' % (index, page.number+1)
    _new(payload/name, data)
    check = pymupdf.Pixmap(str(payload/name))
    if (check.width, check.height, check.samples) != (pix.width, pix.height, pix.samples):
        raise ValueError('SOURCE_IMAGE_DECODE_MISMATCH')
    return {'image':name, 'image_sha256':sha(payload/name), 'dimensions':[pix.width,pix.height],
            'page':page.number+1, 'page_label':page.get_label(),
            'region':[float(v) for v in clipped], 'page_bounds':[float(v) for v in page.rect],
            'coordinate_system':receipt['coordinate_system'], 'location_kind':receipt['location_kind'],
            'reason':reason, 'render_matches_source_pixels':True,
            'searchable_editable_formula_restored':False}


def apply(source, payload, markdown, quality, *, reference=None, document=None,
          cancelled=None, lock_fd=None, force_preservation=False, sparse_pages=(), actualtext_pages=()):
    """Keep normal Markdown byte prefix and append only verified difficult regions.

    Returns (markdown,evidence). Library/export binding supplies actual owner IDs;
    this helper never guesses a queue, document, version, page, or XML-to-page map.
    """
    from .quality import normalized
    source, payload = Path(source), Path(payload)
    if source.suffix.lower() in {'.hwp', '.hwpx'} and (source.is_symlink() or source.resolve() != source.absolute()):
        raise ValueError('HANCOM_SOURCE_PATH_UNVERIFIED')
    source_hash = sha(source)
    evidence = {'schema':SCHEMA, 'policy':POLICY, 'source_sha256':source_hash,
                'source_format':source.suffix.lower()[1:], 'helper_sha256':sha(Path(__file__)),
                'quality_approved':False, 'preserves_markdown_prefix':True,
                'normal_markdown_sha256':hashlib.sha256(markdown.encode()).hexdigest(),
                'assets':[], 'blocked':[], 'ownership':'bound_by_verified_outer_library_export_pin',
                'status':'not_required'}
    suffix = source.suffix.lower()
    reasons = set(quality.get('review_reasons', []))
    needs = force_preservation or bool(reasons & DIFFICULT)
    has_math = _math_object(source) if suffix in OFFICE else False
    needs = needs or has_math
    if suffix in {'.hwp', '.hwpx'}:
        from .hancom_inventory import inspect
        inventory = inspect(source)
        evidence['hancom_inventory'] = inventory
        if inventory['source_sha256'] not in (None, source_hash):
            raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
        if not inventory['verified']:
            evidence['blocked'].append({'reason': 'SOURCE_HANCOM_INVENTORY_UNVERIFIED',
                'detail': inventory['reason'], 'location': 'source_control_inventory_unverified'})
        for item in inventory['objects']:
            evidence['blocked'].append({'reason': 'SOURCE_HANCOM_' + item['kind'].upper() + '_ORIGINAL_REGION_UNVERIFIED',
                'part': item['part'], 'locator': item['locator'],
                'source_element_id': item['source_element_id'],
                'source_identity_ambiguous': item['source_identity_ambiguous'],
                'page': None, 'page_mapping_verified': False})
        if evidence['blocked'] or needs or reference and reference.get('tables'):
            evidence['blocked'].append({'reason':'SOURCE_RENDER_HWP_HWPX_UNVERIFIED_FILTER', 'location':'source_table_or_math_location_unverified'})
            evidence['status']='blocked'
        else: return markdown, evidence
    elif suffix not in OFFICE | {'.pdf'}: return markdown, evidence
    elif suffix in OFFICE and not needs: return markdown, evidence
    else:
        _checkpoint(cancelled)
        try:
            render, receipt = render_document(source, payload.parent.parent/'source-render-work', cancelled=cancelled, lock_fd=lock_fd)
            evidence['renderer'] = receipt
            # Office rendering must finish owned cleanup before loading MuPDF.
            import pymupdf
            with pymupdf.open(render) as pages:
                if pages.needs_pass or len(pages)>MAX_PAGES: raise ValueError('SOURCE_RENDER_PAGE_LIMIT_OR_ENCRYPTED')
                evidence['source_render_total_pages'] = len(pages)
                targets=[]
                if suffix == '.pdf':
                    # Only source vectors that cannot be safely represented by text
                    # are flagged. Coordinates come directly from the original PDF.
                    for page in pages:
                        _checkpoint(cancelled)
                        number=page.number+1
                        box=page.rect if number in sparse_pages or number in actualtext_pages else _region(page)
                        reason=('source_actualtext_glyph_page_preservation' if number in actualtext_pages else
                                'sparse_text_layer_original_page_preservation' if number in sparse_pages else
                                'complex_source_vector_table_or_formula')
                        if box is not None: targets.append((page.number,box,reason))
                    if not targets and needs:
                        evidence['blocked'].append({'reason':'SOURCE_IMAGE_DIFFICULT_REGION_NOT_VERIFIED', 'location':'missing_unique_original_pdf_region'})
                elif force_preservation and len(pages)!=1:
                    evidence['blocked'].append({'reason':'SOURCE_IMAGE_EMPTY_BODY_MULTI_PAGE_LOCATION_UNVERIFIED'})
                elif force_preservation or has_math and len(pages)==1:
                    # An image-only single-page Office equation is preserved with
                    # an explicit original-only status, never ordinary MD quality.
                    page=pages[0]
                    box=_region(page) or page.rect
                    targets.append((0,box,'original_office_embedded_object_not_editable_markdown'))
                else:
                    # XML table positions are not page numbers. Require source
                    # row/column/cell content to match an independently detected
                    # spatial grid in exactly one actual source-rendered PDF page.
                    # Merely finding the words in prose is never a table location.
                    for table in (reference or {}).get('tables',[]):
                        cells=table.get('cells',[])
                        matches=[]
                        eligible=bool(cells) and all(c.get('rowspan',1)==1 and c.get('colspan',1)==1 for c in cells)
                        if eligible:
                            for page in pages:
                                for rendered_table in page.find_tables().tables:
                                    grid=rendered_table.extract()
                                    if (len(grid)!=table.get('rows') or
                                            any(len(row)!=table.get('cols') for row in grid)):
                                        continue
                                    if all(0<=c['row']<len(grid) and 0<=c['col']<len(grid[c['row']]) and
                                           normalized(grid[c['row']][c['col']] or '')==normalized(c.get('text','')) for c in cells):
                                        matches.append((page.number,pymupdf.Rect(rendered_table.bbox)))
                        if len(matches)==1:
                            targets.append((*matches[0],'source_cell_grid_matches_unique_source_rendered_region'))
                        else:evidence['blocked'].append({'reason':'SOURCE_IMAGE_OFFICE_GRID_LOCATION_UNVERIFIED_OR_AMBIGUOUS',
                            'part':table.get('part'),'matching_render_pages':[n+1 for n,_ in matches],
                            'merged_table_spatial_verification_available':False})
                    if not targets and not evidence['blocked']:
                        evidence['blocked'].append({'reason':'SOURCE_IMAGE_OFFICE_PAGE_AMBIGUOUS_OR_MISSING'})
                if len(targets)>MAX_CAPTURES:
                    evidence['blocked'].append({'reason':'SOURCE_IMAGE_CAPTURE_LIMIT','detected_regions':len(targets)})
                    targets=[]
                seen=set()
                for number,box,reason in targets:
                    _checkpoint(cancelled)
                    signature=(number,tuple(box))
                    if signature in seen:continue
                    seen.add(signature)
                    # A fresh source document per capture avoids cross-page
                    # font-cache effects in MuPDF. Verification uses the same
                    # exact single-page context, without weakening pixel checks.
                    with pymupdf.open(render) as exact:
                        capture=_capture(exact[number],box,payload,len(evidence['assets'])+1,reason,receipt)
                    evidence['assets'].append(capture)
        except ValueError as exc:
            evidence['blocked'].append({'reason':str(exc),**getattr(exc,'render_metadata',{})})
        if sha(source)!=source_hash: raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
        evidence['status']='preserved_original_only' if force_preservation and evidence['assets'] else 'preserved_partial' if evidence['assets'] else 'blocked' if evidence['blocked'] else 'not_required'
    if evidence['status'] == 'not_required': return markdown,evidence
    notice = ('> 복원이 어려운 부분을 실제 원문 렌더 이미지로 보존했습니다. 이미지 속 표·수식은 검색·편집 가능한 복원 완료가 아니며 원문 대조가 필요합니다.\n' if evidence['assets'] else '> 원문 이미지 보완을 완료하지 못했습니다. 정상 본문은 유지했으며, 확인되지 않은 쪽·영역이나 이미지를 근거로 만들지 않았습니다.\n')
    sections=['\n\n## 원문 이미지 보완\n', notice]
    if evidence['status']=='preserved_original_only':
        sections.append('> 원문 이미지 보존 결과입니다. 정상 본문 Markdown 변환이 완료된 것으로 집계하지 않습니다.\n')
    for asset in evidence['assets']:
        location=('원본 PDF' if suffix=='.pdf' else '원문에서 렌더한 PDF')+' '+str(asset['page'])+'쪽'
        sections.extend(['\n### '+location+'\n', '!['+location+'의 검증한 영역]('+asset['image']+')\n', '좌표(왼쪽 위 기준 PDF point): '+', '.join('%g'%v for v in asset['region'])+' · 이유: '+asset['reason']+'\n'])
    if evidence['blocked']:
        sections.append('\n### 보완할 수 없는 근거\n')
        explanations = {'SOURCE_HANCOM_EQUATION_ORIGINAL_REGION_UNVERIFIED': '수식 개체를 발견했지만 정확한 원문 쪽·영역과 이미지가 검증되지 않았습니다.',
            'SOURCE_HANCOM_TABLE_ORIGINAL_REGION_UNVERIFIED': '원문 표 개체를 발견했지만 정확한 원문 쪽·영역과 이미지가 검증되지 않았습니다. 변환된 표의 수나 모양으로 원문 위치를 추정하지 않습니다.',
            'SOURCE_HANCOM_OLE_ORIGINAL_REGION_UNVERIFIED': 'OLE 개체를 발견했지만 정확한 원문 쪽·영역과 이미지가 검증되지 않았습니다.',
            'SOURCE_HANCOM_INVENTORY_UNVERIFIED': '원문의 개체 목록을 확인하지 못해 원문 보완 여부를 승인할 수 없습니다.',
            'SOURCE_RENDER_HWP_HWPX_UNVERIFIED_FILTER': '현재 HWP/HWPX 렌더는 원문 충실도 검증이 완료되지 않았습니다.'}
        sections.extend('- '+explanations.get(entry['reason'], entry['reason'])+' (`'+entry['reason']+'`)\n' for entry in evidence['blocked'])
    sections.append('\n[원문 이미지 위치·지문·렌더 근거](source-image-evidence.json)\n')
    _new(payload/'source-image-evidence.json', evidence)
    quality['review_reasons']=sorted(set(quality.get('review_reasons',[])+['source_image_preservation_requires_review']+(['source_image_reference_blocked'] if evidence['blocked'] else [])))
    quality['status']='needs_review'
    quality.setdefault('dimensions',{})['source_image_preservation']={'status':evidence['status'], 'images':len(evidence['assets']), 'blocked':len(evidence['blocked']), 'quality_approved':False, 'editable_restoration_complete':False}
    return markdown+''.join(sections),evidence


def verify_evidence(root, manifest, *, source=None):
    """Verify immutable evidence/asset/source pairing before display or export."""
    if isinstance(manifest,dict) and isinstance(manifest.get('processing',{}),dict) and manifest.get('processing',{}).get('pdf_reprocess'):
        from .pdf_reprocess import verify_evidence as verify_reprocess
        return verify_reprocess(root,manifest,source=source)
    if isinstance(manifest,dict) and isinstance(manifest.get('processing',{}),dict) and manifest.get('processing',{}).get('pdf_chunks'):
        from .pdf_chunks import verify_evidence as verify_chunks
        return verify_chunks(root,manifest,source=source)
    from . import convert as core
    root=Path(root)
    path=root/'source-image-evidence.json'
    if not path.exists():
        if (root/'pdf-embedded-image-evidence.json').exists() or any(a.get('path') in ('source-image-evidence.json','pdf-embedded-image-evidence.json') for a in manifest.get('artifacts',[])):
            raise ValueError('SOURCE_IMAGE_EVIDENCE_MISSING')
        return None
    path=core.safe_path(path,root)
    evidence=json.loads(path.read_text())
    expected=manifest.get('source_id','').removeprefix('sha256:')
    if evidence.get('schema')!=SCHEMA or evidence.get('source_sha256')!=expected or evidence.get('quality_approved') is not False:
        raise ValueError('SOURCE_IMAGE_SOURCE_OR_SCHEMA_MISMATCH')
    artifacts={a['path']:a for a in manifest.get('artifacts',[])}
    if artifacts.get('source-image-evidence.json',{}).get('sha256')!=sha(path):raise ValueError('SOURCE_IMAGE_EVIDENCE_CHANGED')
    inventory=evidence.get('hancom_inventory')
    current_inventory_pin=(manifest.get('conversion_profile') or {}).get('implementation_sha256',{}).get('hancom_inventory.py')
    if evidence.get('source_format') in {'hwp','hwpx'} and current_inventory_pin and inventory is None:
        raise ValueError('SOURCE_HANCOM_INVENTORY_MISSING')
    if inventory is not None:
        from .hancom_inventory import SCHEMA as INVENTORY_SCHEMA, inspect
        inventory_pin=(manifest.get('conversion_profile') or {}).get('implementation_sha256',{}).get('hancom_inventory.py')
        if (not isinstance(inventory,dict) or inventory.get('schema') != INVENTORY_SCHEMA or
            inventory.get('source_sha256') not in (None,expected) or
            not isinstance(inventory.get('verified'),bool) or not isinstance(inventory.get('objects'),list) or
            inventory.get('verified') is False and not inventory.get('reason') or
            inventory.get('quality_approved') is not False or inventory.get('page_mapping_verified') is not False or
            inventory.get('helper_sha256') != inventory_pin):
            raise ValueError('SOURCE_HANCOM_INVENTORY_BINDING_MISMATCH')
        if source is not None and inspect(source) != inventory:
            raise ValueError('SOURCE_HANCOM_INVENTORY_CHANGED')
    renderer=evidence.get('renderer')
    if evidence.get('assets') and (not isinstance(renderer,dict) or renderer.get('source_sha256')!=expected or renderer.get('helper_sha256')!=evidence.get('helper_sha256')):
        raise ValueError('SOURCE_IMAGE_RENDERER_SOURCE_MISMATCH')
    pin=(manifest.get('conversion_profile') or {}).get('implementation_sha256',{}).get('source_image.py')
    if pin != evidence.get('helper_sha256'):raise ValueError('SOURCE_IMAGE_RENDERER_PIN_MISMATCH')
    if source is not None and sha(Path(source))!=expected:raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
    import pymupdf
    total=evidence.get('source_render_total_pages')
    for asset in evidence.get('assets',[]):
        name=asset.get('image','')
        if not name.startswith('source_images/original-region-'):raise ValueError('SOURCE_IMAGE_ASSET_OWNER_INVALID')
        file=core.safe_path(root/name,root)
        if sha(file)!=asset.get('image_sha256') or artifacts.get(name,{}).get('sha256')!=asset.get('image_sha256'):raise ValueError('SOURCE_IMAGE_ASSET_CHANGED')
        pix=pymupdf.Pixmap(str(file))
        if [pix.width,pix.height]!=asset.get('dimensions'):raise ValueError('SOURCE_IMAGE_DIMENSION_MISMATCH')
        box=pymupdf.Rect(asset['region']);bounds=pymupdf.Rect(asset['page_bounds'])
        if box.is_empty or not bounds.contains(box) or not isinstance(asset.get('page'),int) or asset['page']<1 or not isinstance(total,int) or asset['page']>total:raise ValueError('SOURCE_IMAGE_LOCATION_INVALID')
        if asset.get('coordinate_system') not in ('pdf_points_top_left_72_per_inch','rendered_pdf_points_top_left_72_per_inch'):raise ValueError('SOURCE_IMAGE_COORDINATE_SYSTEM_INVALID')
        if asset.get('coordinate_system')!=renderer.get('coordinate_system') or asset.get('location_kind')!=renderer.get('location_kind'):
            raise ValueError('SOURCE_IMAGE_LOCATION_KIND_MISMATCH')
        if source is not None and evidence.get('source_format')=='pdf':
            with pymupdf.open(source) as original:
                if len(original)!=total:raise ValueError('SOURCE_IMAGE_LOCATION_INVALID')
                page=original[asset['page']-1]
                if list(page.rect)!=asset['page_bounds']:raise ValueError('SOURCE_IMAGE_PAGE_BOUNDS_CHANGED')
                exact=page.get_pixmap(dpi=DPI,clip=box,alpha=False)
                if (exact.width,exact.height,exact.samples)!=(pix.width,pix.height,pix.samples):raise ValueError('SOURCE_IMAGE_ORIGINAL_PIXELS_MISMATCH')
    ledger_path=root/'pdf-embedded-image-evidence.json'
    if ledger_path.exists() or 'pdf-embedded-image-evidence.json' in artifacts:
        ledger_path=core.safe_path(ledger_path,root)
        if not ledger_path.is_file():raise ValueError('SOURCE_IMAGE_EMBEDDED_EVIDENCE_MISSING')
        ledger=json.loads(ledger_path.read_text())
        if ledger.get('schema')!='omniforge.pdf-embedded-images.v1' or ledger.get('source_sha256')!=expected or ledger.get('quality_approved') is not False:
            raise ValueError('SOURCE_IMAGE_EMBEDDED_OWNER_MISMATCH')
        if artifacts.get('pdf-embedded-image-evidence.json',{}).get('sha256')!=sha(ledger_path):raise ValueError('SOURCE_IMAGE_EMBEDDED_EVIDENCE_CHANGED')
        container=ledger.get('original_source_pdf')
        if container:
            name=container.get('path','')
            if name!='source_images/original-source.pdf':raise ValueError('SOURCE_IMAGE_ORIGINAL_CONTAINER_OWNER_INVALID')
            file=core.safe_path(root/name,root)
            if sha(file)!=expected or container.get('sha256')!=expected or artifacts.get(name,{}).get('sha256')!=expected:
                raise ValueError('SOURCE_IMAGE_ORIGINAL_CONTAINER_CHANGED')
        for asset in ledger.get('assets',[]):
            name=asset.get('image','')
            if not name.startswith('source_images/original-embedded-xref-'):raise ValueError('SOURCE_IMAGE_EMBEDDED_ASSET_OWNER_INVALID')
            file=core.safe_path(root/name,root)
            if sha(file)!=asset.get('image_sha256') or artifacts.get(name,{}).get('sha256')!=asset.get('image_sha256'):raise ValueError('SOURCE_IMAGE_EMBEDDED_ASSET_CHANGED')
            pix=pymupdf.Pixmap(str(file))
            if [pix.width,pix.height]!=asset.get('dimensions'):raise ValueError('SOURCE_IMAGE_EMBEDDED_DIMENSIONS_CHANGED')
            if source is not None:
                with pymupdf.open(source) as original:
                    if not 1<=asset.get('source_page',0)<=len(original):raise ValueError('SOURCE_IMAGE_EMBEDDED_LOCATION_INVALID')
                    if asset.get('xref') not in [item[0] for item in original[asset['source_page']-1].get_images(full=True)]:raise ValueError('SOURCE_IMAGE_EMBEDDED_LOCATION_INVALID')
                    image_records=original[asset['source_page']-1].get_images(full=True)
                    actual=next(item for item in image_records if item[0]==asset['xref'])
                    if asset.get('coordinate_system')!='pdf_points_top_left_72_per_inch' or asset.get('smask_xref')!=actual[1] or asset.get('page_regions')!=[list(rect) for rect in original[asset['source_page']-1].get_image_rects(asset['xref'])]:
                        raise ValueError('SOURCE_IMAGE_EMBEDDED_LOCATION_INVALID')
                    for usage in asset.get('usages',[]):
                        if not 1<=usage.get('source_page',0)<=len(original):raise ValueError('SOURCE_IMAGE_EMBEDDED_LOCATION_INVALID')
                        page=original[usage['source_page']-1]
                        matches=[item for item in page.get_images(full=True) if item[0]==usage['xref']]
                        if not matches or matches[0][1]!=usage.get('smask_xref') or usage.get('page_regions')!=[list(rect) for rect in page.get_image_rects(usage['xref'])]:raise ValueError('SOURCE_IMAGE_EMBEDDED_LOCATION_INVALID')
                        if hashlib.sha256(original.extract_image(usage['xref']).get('image',b'')).hexdigest()!=asset['image_sha256']:raise ValueError('SOURCE_IMAGE_EMBEDDED_ORIGINAL_CHANGED')
                    data=original.extract_image(asset['xref']).get('image',b'')
                    if hashlib.sha256(data).hexdigest()!=asset['image_sha256']:raise ValueError('SOURCE_IMAGE_EMBEDDED_ORIGINAL_CHANGED')
    return evidence


def _actualtext_glyph_admission(pages):
    """Identify image-encoded text with substantial original ActualText.

    This never enables OCR or bypasses the parser's hidden-content filters.
    The alternative output explicitly preserves source accessibility text, not
    independently verified visible or semantic text. Original page pixels and
    the complete encoded source remain available for comparison.
    """
    import pymupdf
    from .quality import normalized
    ignore=getattr(pymupdf,'TEXT_IGNORE_ACTUALTEXT',None)
    if ignore is None or pages.xref_get_key(pages.pdf_catalog(),'StructTreeRoot')[0]=='null':
        return None
    source_count=0;glyph_count=0;selected=[];selected_substitution=0;substantial_image_page=False
    for page in pages:
        actual=len(normalized(page.get_text('text',sort=True,flags=pymupdf.TEXTFLAGS_TEXT)))
        glyph=len(normalized(page.get_text('text',sort=True,flags=pymupdf.TEXTFLAGS_TEXT | ignore)))
        source_count+=actual;glyph_count+=glyph
        image_count=len(page.get_images(full=True))
        if actual-glyph>=8 and glyph<actual*.5 and image_count:
            selected.append(page.number+1)
            selected_substitution+=actual-glyph
            substantial_image_page=substantial_image_page or image_count>=16
    if (not selected or not substantial_image_page or selected_substitution<100 or
            source_count-glyph_count<source_count*.25):
        return None
    return {'policy':'source-actualtext-image-glyph-v1', 'pages':selected,
            'source_actualtext_characters':source_count,'rendered_glyph_text_characters':glyph_count,
            'selected_substitution_characters':selected_substitution,
            'source_text_pages_not_limited_by_capture_budget':True,'original_region_capture_budget':MAX_CAPTURES,
            'capture_completion_not_required_for_source_accessibility_text':True,
            'text_scope':'original accessibility ActualText; visible and semantic fidelity unverified',
            'ocr_used':False,'editable_table_restoration_complete':False}


def pdf_admission(source):
    """Generic vector complexity selects a bounded source-text review route.

    It is a resource signal, never a quality verdict or a known-file SHA list.
    Existing worker source/RSS/deadline guards still apply; these are sampled
    application checks rather than a hard native-memory limit.
    """
    import pymupdf
    source=Path(source)
    try:
        opened=pymupdf.open(source)
    except pymupdf.FileDataError:
        # Existing converter validation still opens the copied source before any
        # JVM call. Unreadable admission is not a source-validation bypass.
        return {'policy':'source-vector-complexity-admission-v1',
                'route':'existing_opendataloader','inspection':'unavailable_source_validation_required',
                'quality_approval_rule':False,'known_failure_sha_special_case':False}
    with opened as pages:
        if pages.needs_pass:raise ValueError('PASSWORD_REQUIRED')
        if not 0<len(pages)<=MAX_PAGES:raise ValueError('PDF_SOURCE_ADMISSION_PAGE_LIMIT')
        counts=[len(p.get_cdrawings()) for p in pages]
        glyphs=_actualtext_glyph_admission(pages)
        # The bounded chunk planner puts character-loss pages in ranges of their own. Only
        # an input made of nothing but such pages changes route; neighboring editable ODL
        # tables keep their existing converter and raw structure.
        sort_preservation=None
        proofs=[]
        for page in pages:
            _,text_proof=_preserved_pdf_page_text(page)
            if text_proof['selected_order']!='native':
                proofs=None;break
            proofs.append(text_proof)
        if proofs and len(proofs)==1:
            sort_preservation={'policy':'singleton-native-text-character-preservation-v1',
                               'pages':[1],'text_extraction':proofs[0],
                               'editable_table_restoration_complete':False}
        elif proofs:
            sort_preservation={'policy':'all-native-text-character-preservation-v1',
                               'pages':list(range(1,len(proofs)+1)),'text_extraction':proofs,
                               'editable_table_restoration_complete':False}
    total=sum(counts);peak=max(counts)
    return {'policy':'source-vector-complexity-admission-v1',
            'route':'bounded_source_text_and_image' if glyphs or sort_preservation or peak>=2000 or total>=6000 else 'existing_opendataloader',
            **({'actualtext_glyph_preservation':glyphs} if glyphs else {}),
            **({'actualtext_sort_preservation':sort_preservation} if sort_preservation else {}),
            'pages':len(counts),'total_vector_paths':total,'max_page_vector_paths':peak,
            'threshold_max_page_paths':2000,'threshold_total_paths':6000,
            'quality_approval_rule':False,'known_failure_sha_special_case':False}


def _source_text_literal(text):
    # Escape visible punctuation before Markdown parsing. In particular lists,
    # entities, strike-through, HTML and page-comment-looking source text must
    # remain literal source characters in the rendered reading note.
    return re.sub(r'([\\`*_{}\[\]<>#|!&~.+\-=():])',r'\\\1',text)


def _preserved_pdf_page_text(page, expected_sorted=None):
    """Keep native ActualText whenever word sorting changes source characters.

    Sorting may rebuild a string from geometry and silently discard portions
    of an accessibility replacement. Compare exact non-whitespace characters,
    without normalization, OCR, guessed text or TEXT_IGNORE_ACTUALTEXT.
    """
    from collections import Counter
    sorted_text=page.get_text('text',sort=True)
    if expected_sorted is not None and sorted_text!=expected_sorted:
        raise ValueError('PDF_SOURCE_TEXT_REFERENCE_CHANGED')
    native_text=page.get_text('text',sort=False)
    native=Counter(char for char in native_text if not char.isspace())
    sorted_characters=Counter(char for char in sorted_text if not char.isspace())
    changed=native!=sorted_characters
    selected=native_text if changed else sorted_text
    proof={'policy':'pdf-character-complete-text-v1',
           'selected_order':'native' if changed else 'sorted',
           'native_text_sha256':hashlib.sha256(native_text.encode()).hexdigest(),
           'sorted_text_sha256':hashlib.sha256(sorted_text.encode()).hexdigest(),
           'native_nonwhitespace_characters':sum(native.values()),
           'sorted_nonwhitespace_characters':sum(sorted_characters.values()),
           'sorted_missing_nonwhitespace_characters':sum((native-sorted_characters).values()),
           'sorted_additional_nonwhitespace_characters':sum((sorted_characters-native).values()),
           'reading_order_and_semantic_accuracy_approved':False}
    return selected,proof


def preserve_complex_pdf(source, payload, pages_text, *, cancelled=None, lock_fd=None, actualtext_pages=()):
    """Normal source text on every page, only complex graphics as source images.

    This does not invoke OpenDataLoader/JVM and does not claim table/formula text
    reconstruction. The old engine-memory failures stay intact in prior runs.
    """
    from .quality import normalized
    import pymupdf
    selected=[];text_proofs=[]
    with pymupdf.open(source) as source_pages:
        if len(source_pages)!=len(pages_text):raise ValueError('PDF_SOURCE_PAGE_COUNT_CHANGED')
        for page,expected in zip(source_pages,pages_text):
            _checkpoint(cancelled)
            text,proof=_preserved_pdf_page_text(page,expected)
            selected.append(text);text_proofs.append(proof)
    pages_text=selected
    bad=lambda text: (len(normalized(text))<16 or text.count('\ufffd')>max(2,len(text)//100) or
                     sum(0xE000<=ord(ch)<=0xF8FF or 0xF0000<=ord(ch)<=0xFFFFD or 0x100000<=ord(ch)<=0x10FFFD for ch in text)>max(2,len(text)//100))
    sparse=[n for n,text in enumerate(pages_text,1) if bad(text)]
    if not pages_text or len(sparse)==len(pages_text):
        raise ValueError('PDF_SOURCE_TEXT_PAGE_EMPTY_REVIEW_REQUIRED')
    # Keep source text literal and escape Markdown activation only. No guessed
    # paragraphs, values, equations, table structure or reading order are added.
    pieces=[]
    raw=[]
    with pymupdf.open(source) as source_pages:
        if len(source_pages)!=len(pages_text):raise ValueError('PDF_SOURCE_PAGE_COUNT_CHANGED')
        for number,text in enumerate(pages_text,1):
            _checkpoint(cancelled)
            verified,proof=_preserved_pdf_page_text(source_pages[number-1])
            if verified!=text or proof!=text_proofs[number-1]:
                raise ValueError('PDF_SOURCE_TEXT_REFERENCE_CHANGED')
            pieces.append('<!-- page: %d -->\n\n%s\n'%(number,_source_text_literal(text)))
            raw.append({'page':number,'text':text,'text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                        'text_status':'sparse_or_untrusted_text_with_original_page_image' if number in sparse else 'normal_source_text_layer',
                        'characters':len(text),'reference_method':'actual_pdf_text_layer_no_OCR_no_semantic_approval',
                        'text_extraction':text_proofs[number-1]})
    markdown='\n'.join(pieces)
    quality={'status':'needs_review','review_completed':False,
             'review_reasons':['bounded_pdf_source_text_route_not_opendataloader',
                              'raw_pdf_text_layer_reading_order_and_formula_not_approved'],
             'assets':[], 'dimensions':{
                 'execution':{'status':'source_text_and_partial_images_preserved','actual_engine':'PyMuPDF',
                              'opendataloader_calls':0,'jvm_calls':0,'normal_source_text_pages':len(raw)-len(sparse), 'sparse_page_original_preservation':sparse},
                 'text_integrity':{'status':'source_text_layer_preserved','pages':len(raw),
                                   'extraction_policy':'pdf-character-complete-text-v1',
                                   'native_order_pages':[row['page'] for row in raw if row['text_extraction']['selected_order']=='native'],
                                   'semantic_review':False,'independent_visual_text_review':False},
                 'relationships':{'status':'source_images_only_for_complex_vectors','editable_restoration_complete':False},
                 'images':{'decode':'verified_at_capture','pixel_comparison':'original_source_region'},
                 'screen_validation':{'status':'not_performed'}}}
    _new(Path(payload)/'text-evidence.json',{'schema':'omniforge.pdf-source-text.v1',
        'source_sha256':sha(source),'pages':raw,'extraction_policy':'pdf-character-complete-text-v1',
        'quality_approved':False,'ocr_used':False,'jvm_calls':0})
    _new(Path(payload)/'source.json',{'schema':'omniforge.pdf-source-text.v1','pages':raw,'actual_engine':'PyMuPDF'})
    if actualtext_pages:
        quality['review_reasons'].append('original_actualtext_accessibility_text_not_visual_or_semantic_approval')
        quality['dimensions']['text_integrity']['reference_scope']='source accessibility ActualText and ordinary text; not OCR'
    markdown,evidence=apply(source,payload,markdown,quality,cancelled=cancelled,lock_fd=lock_fd,
                            sparse_pages=sparse,actualtext_pages=actualtext_pages)
    markdown+='\n\n> 이 결과는 원문 PDF 문자층과 어려운 원문 영역을 보존한 검토용 Markdown입니다. OpenDataLoader 변환·표/수식 구조 복원이 완료된 결과가 아닙니다.\n\n[페이지별 원문 문자층·지문](text-evidence.json)\n'
    for asset in evidence['assets']:
        quality['assets'].append({'path':asset['image'],'sha256':asset['image_sha256'],
            'bytes':(Path(payload)/asset['image']).stat().st_size,'decoded':True,
            'width':asset['dimensions'][0],'height':asset['dimensions'][1],'kind':'verified_original_region'})
    # Preserve actual encoded image objects too, including images outside a
    # difficult vector region. These are embedded assets, not recreated charts.
    if Path(source).stat().st_size>MAX_RENDER_BYTES:raise ValueError('PDF_SOURCE_CONTAINER_BYTE_LIMIT')
    container='source_images/original-source.pdf'
    _new(Path(payload)/container,Path(source).read_bytes())
    if sha(Path(payload)/container)!=sha(source):raise ValueError('SOURCE_IMAGE_ORIGINAL_CONTAINER_CHANGED')
    evidence_container={'path':container,'sha256':sha(source),'bytes':Path(source).stat().st_size,
                        'status':'exact_original_pdf_and_all_encoded_assets_preserved',
                        'every_encoded_image_extracted_as_png':False}
    markdown+='\n\n[전체 원문 PDF와 모든 내장 원본 자산](%s)\n'%container
    embedded=[];seen=set();image_bytes=0;encoded_by_hash={};encoded_by_xref={}
    with pymupdf.open(source) as original:
        image_xrefs={item[0] for page in original for item in page.get_images(full=True)}
        # Above this resource threshold preserve the exact container plus page
        # renders, rather than exceeding the unchanged 200-file package cap.
        preflight_hashes=set();preflight_bytes=0
        for xref in image_xrefs:
            raw_image=original.extract_image(xref) or {}
            raw_bytes=raw_image.get('image',b'')
            preflight_bytes+=len(raw_bytes);preflight_hashes.add(hashlib.sha256(raw_bytes).hexdigest())
            if preflight_bytes>MAX_IMAGE_BYTES:break
        separate_images=len(preflight_hashes)<=96 and preflight_bytes<=MAX_IMAGE_BYTES
        evidence_container['encoded_object_count']=len(image_xrefs)
        evidence_container['separate_encoded_image_export']='deduplicated' if separate_images else 'retained_in_exact_original_pdf_only'
        for page in original:
            _checkpoint(cancelled)
            for item in (page.get_images(full=True) if separate_images else []):
                xref=item[0]
                usage={'xref':xref,'source_page':page.number+1,'page_regions':[list(rect) for rect in page.get_image_rects(xref)],'smask_xref':item[1]}
                if xref in seen:
                    if usage not in encoded_by_xref[xref]['usages']:encoded_by_xref[xref]['usages'].append(usage)
                    continue
                seen.add(xref)
                extracted=original.extract_image(xref)
                if not extracted or not extracted.get('image'):raise ValueError('PDF_SOURCE_EMBEDDED_IMAGE_UNAVAILABLE')
                data=extracted['image'];image_bytes+=len(data)
                if image_bytes>MAX_IMAGE_BYTES:raise ValueError('PDF_SOURCE_EMBEDDED_IMAGE_BYTE_LIMIT')
                extension=extracted['ext']
                if extension not in ('png','jpg','jpeg'):raise ValueError('PDF_SOURCE_EMBEDDED_IMAGE_FORMAT_UNVERIFIED')
                image_hash=hashlib.sha256(data).hexdigest()
                if image_hash in encoded_by_hash:
                    encoded_by_hash[image_hash]['usages'].append(usage)
                    encoded_by_xref[xref]=encoded_by_hash[image_hash]
                    continue
                name='source_images/original-embedded-xref-%06d.'%xref+extension
                _new(Path(payload)/name,data)
                decoded=pymupdf.Pixmap(str(Path(payload)/name))
                entry={'image':name,'image_sha256':sha(Path(payload)/name),'dimensions':[decoded.width,decoded.height],
                       'xref':xref,'source_page':page.number+1,
                       'page_regions':[list(rect) for rect in page.get_image_rects(xref)],
                       'coordinate_system':'pdf_points_top_left_72_per_inch',
                       'kind':'original_encoded_embedded_image_not_composited_page_appearance',
                       'smask_xref':item[1],'usages':[usage],'quality_approved':False}
                embedded.append(entry);encoded_by_hash[image_hash]=entry;encoded_by_xref[xref]=entry
                quality['assets'].append({'path':name,'sha256':entry['image_sha256'],'bytes':len(data),
                    'decoded':True,'width':decoded.width,'height':decoded.height,'kind':entry['kind']})
    # Always expose retained container and object-count limits, including when
    # individual raw objects are intentionally kept in the original PDF.
    _new(Path(payload)/'pdf-embedded-image-evidence.json',{'schema':'omniforge.pdf-embedded-images.v1',
        'source_sha256':sha(source),'assets':embedded,'original_source_pdf':evidence_container,'quality_approved':False})
    markdown+='\n[원본 PDF·내장 자산의 지문과 개별 추출 제한](pdf-embedded-image-evidence.json)\n'
    if embedded:
        markdown+='\n\n## 원본 PDF의 내장 이미지\n\n> 원문에서 직접 꺼낸 원래 이미지 객체입니다. 페이지 배치·마스크 합성의 재현과는 구분합니다.\n'
        for entry in embedded:
            markdown+='\n![원본 PDF %d쪽 내장 이미지](%s)\n'%(entry['source_page'],entry['image'])
        evidence['embedded_assets']=embedded
        # apply already writes immutable evidence. Do not rewrite it: keep a
        # separate embedded-image ledger, referenced and hashed at publication.
        markdown+='\n[내장 이미지의 원문 객체·지문](pdf-embedded-image-evidence.json)\n'
        quality['dimensions']['images']['embedded_original_images_preserved']=len(embedded)
    quality['dimensions']['images']['original_pdf_container_preserved']=True
    quality['dimensions']['images']['encoded_image_object_count']=len(image_xrefs)
    quality['dimensions']['images']['separate_encoded_images_mode']=evidence_container['separate_encoded_image_export']
    _new(Path(payload)/'source.md',markdown)
    return markdown,quality,evidence
