"""Durable bounded PDF ranges; completed children are immutable retry checkpoints.

The original 128-page admission remains in force for every converter invocation.
No partial export is committed, and split boundaries always require review.
"""
import copy
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import time

VERSION = 'bounded-pdf-chunks-v2'
SCHEMA = 'omniforge.pdf-chunks.v1'
MAX_OUTPUT_BYTES = 64 * 1024**2
SAME_CAUSE_RANGES = 3
# Failure codes of a page range that are left as they were (the range is halved on the next run and the document
# ends as PDF_CHUNK_PARTIAL): a size, which smaller ranges can get under; a converter that died, which is often
# a size too; and the codes the queue stops on (integrity), which must not become one document's own failure.
GO_ON_CAUSE = re.compile('MEMORY|BUDGET|LIMIT|TIMEOUT|NONZERO_EXIT|CHANGED|MISMATCH|^LIBRARY_|^BUNDLE_|^PROCESS_|^PDF_CHUNK_|^COMPLETION_')
MAX_METADATA_BYTES = 16 * 1024**2
MAX_TOTAL_PAGES = 8192
MAX_PARTS = 8192
MAX_FILES = 12000
MAX_NODES = 250000


STORE_RELEASE_BYTES = 64 * 1024**2


def _verify_page_range(original, derived, first, last):
    """Bind every selected page's semantic text and visible pixels to its source."""
    import pymupdf
    if len(derived) != last-first+1 or derived.needs_pass:
        raise ValueError('PDF_CHUNK_COPY_CHANGED')
    decoded = 0
    for index in range(len(derived)):
        before, after = original[first+index-1], derived[index]
        check = None
        if before.get_text('dict') != after.get_text('dict'):
            check = 'text'
        else:
            a = before.get_pixmap(matrix=pymupdf.Matrix(.5,.5),alpha=False)
            b = after.get_pixmap(matrix=pymupdf.Matrix(.5,.5),alpha=False)
            if (a.width,a.height,a.samples) != (b.width,b.height,b.samples):
                check = 'pixels'
            del a, b
        # Decoded page images stay in MuPDF's store: a range of image-heavy pages (a scan) then holds every
        # page at once and meets the per-document memory budget before any converter runs. The store is
        # emptied once enough image data has gone through, not on every page: emptying it also drops the
        # fonts, and a text PDF that reloads its fonts on each page is checked about ten times slower.
        decoded += 2*sum(image[2]*image[3]*4 for image in before.get_images())
        del before, after
        if decoded > STORE_RELEASE_BYTES:
            pymupdf.TOOLS.store_shrink(100)
            decoded = 0
        if check:
            exc = ValueError('PDF_CHUNK_SOURCE_PAGE_CHANGED')
            exc.document_context = {'first_page':first,'last_page':last,
                                    'page':first+index,'check':check}
            raise exc


def _save_page_range(source, destination, first, last, original=None):
    """Write only the selected pages; objects no remaining page uses are dropped when that is provably safe.

    A range saved with every source object is as large as the whole source, so each range would meet the
    per-document memory, render and output budgets again. Returns True when the unused objects were dropped."""
    import pymupdf
    # insert_pdf copies page content without the document structure tree. Open
    # a fresh original and remove only out-of-range pages instead.
    def selected():
        derived = pymupdf.open(source)
        if last < len(derived):
            derived.delete_pages(last,len(derived)-1)
        if first > 1:
            derived.delete_pages(0,first-2)
        return derived
    with selected() as derived:
        # A tagged PDF binds ActualText through its structure tree, which still points at the removed
        # pages: keep its whole object graph, as before.
        tagged = 'StructTreeRoot' in (derived.xref_object(derived.pdf_catalog()) or '')
        if original is None or tagged:
            derived.save(destination,garbage=0,deflate=False)
            return False
        data = derived.tobytes(garbage=3,deflate=False)
    try:
        with pymupdf.open(stream=data,filetype='pdf') as trimmed:
            _verify_page_range(original,trimmed,first,last)
    except Exception:
        # Not identical page for page: write the full object graph from a fresh copy instead
        # (collecting unused objects changed the one above).
        with selected() as derived:
            derived.save(destination,garbage=0,deflate=False)
        return False
    with open(destination,'xb') as handle:
        handle.write(data)
    return True


def _json(path):
    from . import convert as core
    path = core.safe_path(Path(path), Path(path).parent)
    if path.stat().st_size > MAX_METADATA_BYTES:
        raise ValueError('PDF_CHUNK_METADATA_LIMIT')
    return json.loads(path.read_text())


def _worker_inspect(source, work_root, *, ranges=(), timeout=120, cancelled=None, lock_fd=None,
                    operation='inspect', conversion_root=None, markdown_with_html=False,
                    merge_parts_request=None, merge_payload=None, merge_profile=None,
                    merge_owner=None, merge_page_total=None, inspect_text_preservation=False, split_small=False):
    """Release PDF native caches before each bounded converter is launched."""
    from . import convert as core
    from .process import run_process
    work = core.allocate_run(Path(work_root))
    request = {'source': str(source), 'source_sha256': core.digest(Path(source)),
               'helper_sha256': core.digest(Path(__file__)), 'ranges': list(ranges),
               'state_project_root': str(core.STATE_PROJECT_ROOT) if hasattr(core,'STATE_PROJECT_ROOT') else None,
               'deadline_seconds': timeout}
    pins={name:core.digest(Path(__file__).with_name(name)) for name in
          ('convert.py','process.py','library_limits.py','native_inspection.py',
           'native_inspection_worker.py','library_parallel.py','source_image.py')}
    if split_small: request['split_small']=True
    request.update(operation=operation,dependency_sha256=pins,inspect_text_preservation=inspect_text_preservation,
                   lock_fd=lock_fd,lock_identity=None if lock_fd is None else
                   [os.fstat(lock_fd).st_dev,os.fstat(lock_fd).st_ino],
                   conversion_root=str(conversion_root) if conversion_root is not None else None,
                   markdown_with_html=markdown_with_html,merge_parts=merge_parts_request,
                   merge_payload=str(merge_payload) if merge_payload is not None else None,
                   merge_profile=merge_profile,merge_owner=str(merge_owner) if merge_owner is not None else None,
                   merge_page_total=merge_page_total)
    core.write_new(work / 'request.json', request)
    request_hash = core.digest(work / 'request.json')
    def check():
        try:
            changed=(core.digest(work / 'request.json') != request_hash or
                     core.digest(Path(__file__)) != request['helper_sha256'] or
                     any(core.digest(Path(__file__).with_name(name))!=sha for name,sha in pins.items()) or
                     core.digest(Path(source)) != request['source_sha256'])
        except OSError:
            changed=True
        if changed:
            raise ValueError('PDF_CHUNK_INSPECTION_PIN_CHANGED')
        return bool(cancelled and cancelled())
    with (work / 'stdout.txt').open('xb') as out, (work / 'stderr.txt').open('xb') as err:
        exit_code = run_process([sys.executable, '-I', '-B', str(Path(__file__)), '--inspect', str(work)],
            cwd=work, env={'PATH':'/usr/bin:/bin', 'LANG':'en_US.UTF-8'}, stdout=out, stderr=err,
            timeout=timeout, cancelled=check, lock_fd=lock_fd,inherit_lock=lock_fd is not None)
    check()
    try:
        value = _json(work / 'result.json')
    except (OSError,ValueError):
        # No trustworthy terminal receipt (including a failed disk write) is
        # an infrastructure failure, never permission to continue the queue.
        raise RuntimeError('PROCESS_PDF_CHUNK_OUTCOME_UNAVAILABLE') from None
    if not isinstance(value,dict):
        raise RuntimeError('PROCESS_PDF_CHUNK_OUTCOME_INVALID')
    if value.get('request_sha256') != request_hash:
        raise ValueError('PDF_CHUNK_INSPECTION_PIN_CHANGED')
    if exit_code or value.get('status') != 'completed':
        if type(value.get('errno')) is int:
            if value.get('error','').startswith('PROCESS_') and value['errno'] not in (errno.ENOSPC,errno.EDQUOT,errno.EIO,errno.EROFS):
                raise RuntimeError(value['error'])
            raise OSError(value['errno'],value.get('error','PROCESS_PDF_CHUNK_ACCESS_FAILED'))
        exc = ValueError(value.get('error', 'PDF_CHUNK_INSPECTION_FAILED'))
        context = value.get('document_context')
        if str(exc) == 'PDF_CHUNK_SOURCE_PAGE_CHANGED' and isinstance(context,dict):
            if (set(context)=={'first_page','last_page','page','check'} and
                    all(type(context[name]) is int for name in ('first_page','last_page','page')) and
                    1 <= context['first_page'] <= context['page'] <= context['last_page'] <= MAX_TOTAL_PAGES and
                    context['check'] in ('text','pixels')):
                exc.document_context = context
        raise exc
    for part in value.get('parts', []):
        path = core.safe_path(work / part['path'], work)
        if core.digest(path) != part['sha256']:
            raise ValueError('PDF_CHUNK_COPY_CHANGED')
        part['absolute_path'] = str(path)
    return value


def page_count(source, *, work_root=None, timeout=120, cancelled=None, lock_fd=None):
    from . import convert as core
    # Installed code lives in the app bundle; inspection evidence belongs to
    # the validated state project, just like the child worker's path boundary.
    work_root = work_root or Path(getattr(core, 'STATE_PROJECT_ROOT', core.PROJECT)) / '.local-runs/pdf-chunk-inspections'
    return _worker_inspect(source, work_root, timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)['page_count']


def _planned_ranges(count, chunk_pages, native_text_pages):
    """Keep the usual boundaries; character-loss pages go in ranges of their own, neighbours together.

    A range of nothing but such pages takes the text-preserving route as a whole (source_image.pdf_admission),
    so a run of them needs one converter launch, not one per page."""
    if (type(count) is not int or not 0<count<=MAX_TOTAL_PAGES
            or type(chunk_pages) is not int or not 1<=chunk_pages<=128
            or not isinstance(native_text_pages,list)
            or any(type(page) is not int or not 1<=page<=count for page in native_text_pages)
            or native_text_pages!=sorted(set(native_text_pages))):
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    selected=set(native_text_pages);ranges=[]
    for first in range(1,count+1,chunk_pages):
        last=min(count,first+chunk_pages-1);cursor=first
        for page in range(first+1,last+2):
            if page>last or (page in selected)!=(cursor in selected):
                ranges.append((cursor,page-1));cursor=page
    if len(ranges)>MAX_PARTS:raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    return ranges


def conversion_profile(source, *, markdown_with_html=False, pdf_chunk_pages=40, split_small=False):
    """The page-range profile of a PDF over the one-call page limit, or of any PDF of two or more pages when
    split_small asks for it (a document that failed whole); None when the document is converted whole."""
    from . import convert as core
    from .conversion_options import validate
    selected = validate(markdown_with_html, True, pdf_chunk_pages)
    from .library_limits import MAX_SOURCE_BYTES
    if Path(source).stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError('LIBRARY_SOURCE_SIZE_LIMIT')
    work_root=Path(getattr(core,'STATE_PROJECT_ROOT',core.PROJECT))/'.local-runs/pdf-chunk-inspections'
    inspection=_worker_inspect(source,work_root,inspect_text_preservation=True,split_small=split_small)
    count=inspection['page_count']
    if count <= 128 and not (split_small and count > 1):
        return None
    native_pages=inspection.get('native_text_pages')
    planned=_planned_ranges(count,pdf_chunk_pages,native_pages)
    profile = core.conversion_profile(None, markdown_with_html=markdown_with_html)
    profile = copy.deepcopy(profile)
    profile['options'].update(selected, pdf_chunks={'version':VERSION, 'source_pages':count,
        'max_converter_pages':128, 'chunk_pages':pdf_chunk_pages,
        'native_text_pages':native_pages,'planned_ranges':[list(pair) for pair in planned],
        'range_policy':'group-native-text-character-loss-pages-v2',
        'final_output_limit_bytes':MAX_OUTPUT_BYTES, 'cross_page_relationships':'requires_review',
        **({'split_small':True} if count <= 128 else {})})
    profile['implementation_sha256']['pdf_chunks.py'] = core.digest(Path(__file__))
    profile['implementation_sha256']['pdf_page_recovery.py'] = core.digest(Path(__file__).with_name('pdf_page_recovery.py'))
    for name in ('process.py','library_limits.py','native_inspection.py','native_inspection_worker.py','library_parallel.py'):
        profile['implementation_sha256'][name]=core.digest(Path(__file__).with_name(name))
    for name in ('native_inspection.py','native_inspection_worker.py','library_limits.py','process.py'):
        profile['implementation_sha256'][name] = core.digest(Path(__file__).with_name(name))
    return profile


def _event(ledger, value):
    from . import convert as core
    events = ledger / 'events'
    for index in range(1, 100000):
        path = events / ('event-%06d.json' % index)
        try:
            core.write_new(path, value)
            return
        except FileExistsError:
            continue
    raise ValueError('PDF_CHUNK_EVENT_LIMIT')


def _receipt(ledger, first, last, *, verify=True):
    from . import convert as core
    base = ledger / 'ranges' / ('pages-%06d-%06d' % (first, last))
    if not base.exists():
        return None
    for path in sorted(base.glob('receipt-*.json'), reverse=True):
        record = _json(path)
        if record.get('first_page') != first or record.get('last_page') != last:
            raise ValueError('PDF_CHUNK_LEDGER_CHANGED')
        if record.get('status') != 'completed':
            return record
        if verify:
            run = core.safe_path(ledger / record['run'], base)
            if (not core.is_complete(run) or core.digest(run / 'results/manifest.json') != record['manifest_sha256']
                    or core.digest(run / 'input/source.pdf') != record['copy_sha256']):
                raise ValueError('PDF_CHUNK_COMPLETED_CHANGED')
            manifest = _json(run / 'results/manifest.json')
            if manifest.get('source_id') != 'sha256:' + record['copy_sha256']:
                raise ValueError('PDF_CHUNK_COMPLETED_CHANGED')
            from .source_image import verify_evidence
            verify_evidence(run / 'results', manifest, source=run / 'input/source.pdf')
        return record
    return None


def _next_receipt(base, record):
    from . import convert as core
    for index in range(1, 100000):
        try:
            core.write_new(base / ('receipt-%06d.json' % index), record)
            return
        except FileExistsError:
            continue
    raise ValueError('PDF_CHUNK_EVENT_LIMIT')


def _package_size(root):
    total = files = 0
    for path in Path(root).rglob('*'):
        if path.is_symlink():
            raise ValueError('PDF_CHUNK_OUTPUT_SYMLINK')
        if path.is_file():
            total += path.stat().st_size
            files += 1
            if total > MAX_OUTPUT_BYTES or files > MAX_FILES:
                raise ValueError('PDF_CHUNK_OUTPUT_LIMIT')
    return total


def verify_working_inputs(root, manifest):
    """Cheap SHA ownership check used even by warm completion/display caches."""
    from . import convert as core
    root=Path(root)
    evidence=_json(root/'pdf-chunk-evidence.json')
    owner=core.safe_path(Path(evidence.get('owner_run','')),core.PROJECT)
    if not re.fullmatch(r'run-[0-9]{3,}',owner.name) or root not in (owner/'results',owner/'staging/output'):
        raise ValueError('PDF_CHUNK_INPUT_OWNER_INVALID')
    if evidence.get('source_sha256') != manifest.get('source_id','').removeprefix('sha256:'):
        raise ValueError('PDF_CHUNK_EVIDENCE_OWNER_INVALID')
    original_copy=core.safe_path(owner/'input/source.pdf',owner)
    if core.digest(original_copy)!=evidence.get('source_sha256'):
        raise ValueError('PDF_CHUNK_COPY_CHANGED')
    parts=evidence.get('parts')
    if not isinstance(parts,list) or not parts or len(parts)>MAX_PARTS:
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    for part in parts:
        first,last=part.get('first_page'),part.get('last_page')
        if type(first) is not int or type(last) is not int or not 1<=first<=last or last-first+1>128:
            raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
        expected='input/chunks/pages-%06d-%06d.pdf'%(first,last)
        if part.get('input_path')!=expected or core.digest(core.safe_path(owner/expected,owner))!=part.get('copy_sha256'):
            raise ValueError('PDF_CHUNK_COPY_CHANGED')
    return True


def merge_parts(parts, payload, *, source_hash, profile, page_total, source=None, run_root=None):
    """Copy raw children and derive a separate page/asset namespace and ID space."""
    from . import convert as core
    from .quality import PAGE_PATTERN
    from .pdf_page_recovery import rewrite_page_assets
    if not parts or len(parts) > MAX_PARTS:
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    cursor = 1
    next_id = nodes = 0
    merged = {'file name':'source.pdf', 'number of pages':page_total, 'kids':[]}
    blocks = []
    evidence_parts = []
    image_assets = []
    child_quality = []
    actual_routes=[]
    total_bytes = 0
    run_root=Path(run_root) if run_root is not None else payload.parent.parent
    input_root=core.safe_path(run_root/'input/chunks',core.PROJECT)
    input_root.mkdir(parents=True,exist_ok=True,mode=0o700)
    def put(path, data):
        nonlocal total_bytes
        total_bytes += len(data)
        if total_bytes > MAX_OUTPUT_BYTES:
            raise ValueError('PDF_CHUNK_OUTPUT_LIMIT')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        core.write_new(path, data)
    for part in parts:
        first, last = part['first_page'], part['last_page']
        if first != cursor or type(last) is not int or not first <= last <= page_total or last-first+1 > 128:
            raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
        cursor = last+1
        run = core.safe_path(Path(part['absolute_run']), core.PROJECT)
        if not core.is_complete(run):
            raise ValueError('PDF_CHUNK_COMPLETED_CHANGED')
        root = run / 'results'
        manifest = _json(root / 'manifest.json')
        input_copy = run / 'input/source.pdf'
        if (core.digest(root / 'manifest.json') != part['manifest_sha256'] or core.digest(input_copy) != part['copy_sha256']
                or manifest.get('source_id') != 'sha256:' + part['copy_sha256']):
            raise ValueError('PDF_CHUNK_COMPLETED_CHANGED')
        from .source_image import verify_evidence as check_evidence
        check_evidence(root, manifest, source=input_copy)
        prefix = 'chunks/pages-%06d-%06d/' % (first,last)
        inventory = {}
        for path in sorted(root.rglob('*')):
            core.safe_path(path, root)
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                if total_bytes+path.stat().st_size>MAX_OUTPUT_BYTES:
                    raise ValueError('PDF_CHUNK_OUTPUT_LIMIT')
                data = path.read_bytes()
                inventory[relative] = hashlib.sha256(data).hexdigest()
                put(payload / prefix / relative, data)
        working_input=input_root/('pages-%06d-%06d.pdf'%(first,last))
        core.copy_source(input_copy,working_input)
        if core.digest(working_input)!=part['copy_sha256']:
            raise ValueError('PDF_CHUNK_COPY_CHANGED')
        document = _json(root / 'source.json')
        recognized = isinstance(document,dict) and document.get('text_origin') == 'on_device_text_recognition'
        if (isinstance(document,dict) and document.get('schema') == 'omniforge.pdf-source-text.v1'
                and isinstance(document.get('pages'),list)):
            raw_pages=document['pages']
            if [page.get('page') for page in raw_pages] != list(range(1,last-first+2)):
                raise ValueError('PDF_CHUNK_STRUCTURE_INVALID')
            # Keep literal source-text provenance as its declared child route;
            # never represent these as inferred editable tables.
            document={'number of pages':len(raw_pages),'kids':[
                {'type':'source text','id':index,'page number':page['page'],
                 'content':page['text'],'source_route':'on_device_text_recognition' if recognized else 'bounded_source_text',
                 'text_sha256':page['text_sha256']} for index,page in enumerate(raw_pages)]}
        if not isinstance(document, dict) or document.get('number of pages') != last-first+1 or not isinstance(document.get('kids'), list):
            raise ValueError('PDF_CHUNK_STRUCTURE_INVALID')
        markdown = (root / 'source.md').read_text()
        if recognized:
            from .pdf_scan_ocr import NOTICE
            if not markdown.startswith(NOTICE+'\n\n'):raise ValueError('PDF_CHUNK_STRUCTURE_INVALID')
            markdown = markdown[len(NOTICE)+2:]
        if [int(match.group(1)) for match in PAGE_PATTERN.finditer(markdown)] != list(range(1,last-first+2)):
            raise ValueError('PDF_CHUNK_PAGE_MARKERS_INVALID')
        asset_map = {}
        def asset(relative):
            from .note_package import _target
            relative = _target('page.md', relative)
            if relative not in inventory or relative == 'manifest.json':
                raise ValueError('PDF_CHUNK_ASSET_MISSING')
            asset_map[relative] = prefix + relative
            return prefix + relative
        id_map = {}
        def visit(value, depth=0):
            nonlocal next_id, nodes
            if depth > 128:
                raise ValueError('PDF_CHUNK_STRUCTURE_LIMIT')
            if isinstance(value, dict):
                nodes += 1
                if nodes > MAX_NODES:
                    raise ValueError('PDF_CHUNK_STRUCTURE_LIMIT')
                if 'page number' in value:
                    number = value['page number']
                    if type(number) is not int or not 1 <= number <= last-first+1:
                        raise ValueError('PDF_CHUNK_PAGE_NUMBER_INVALID')
                    value['page number'] = first+number-1
                if 'id' in value:
                    original = value['id']
                    if type(original) is not int or original < 0 or original in id_map:
                        raise ValueError('PDF_CHUNK_ID_INVALID')
                    id_map[original] = next_id
                    value['id'] = next_id
                    next_id += 1
                if value.get('type') == 'image':
                    value['source'] = asset(value.get('source'))
                for child in value.values(): visit(child, depth+1)
            elif isinstance(value,list):
                for child in value: visit(child,depth+1)
        derived = copy.deepcopy(document['kids'])
        visit(derived)
        merged['kids'].extend(derived)
        markdown = rewrite_page_assets(markdown,asset)
        markdown = PAGE_PATTERN.sub(lambda match:'<!-- page: %d -->' % (first+int(match.group(1))-1),markdown)
        blocks.append(markdown)
        for image in manifest.get('quality',{}).get('assets',[]):
            derived_image = copy.deepcopy(image)
            derived_image['path'] = asset(image['path'])
            image_assets.append(derived_image)
        child_quality.append({'first_page':first,'last_page':last,'quality':manifest.get('quality',{})})
        actual_routes.append({'first_page':first,'last_page':last,
            'actual_engine':manifest.get('processing',{}).get('actual_engine') or manifest.get('engine',{}).get('name','unknown'),
            'source_text_preservation_route':manifest.get('result_kind')=='bounded_source_text_and_partial_images',
            'text_recognition_route':recognized,
            'pages_without_recognized_text':len(manifest.get('quality',{}).get('dimensions',{}).get('text_integrity',{}).get('pages_without_recognized_text',[])) if recognized else 0})
        evidence_parts.append({'first_page':first,'last_page':last,'prefix':prefix,
            'input_path':working_input.relative_to(run_root).as_posix(),
            'copy_sha256':part['copy_sha256'],'manifest_sha256':part['manifest_sha256'],
            'inventory':inventory,'asset_map':asset_map,
            'id_map':[{'original_id':key,'derived_id':value} for key,value in id_map.items()]})
    if cursor != page_total+1:
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    read = [row for row in actual_routes if row['text_recognition_route']]
    if read:
        from .pdf_scan_ocr import NOTICE, PARTIAL_NOTICE
        if len(read) == len(actual_routes):
            # Each range passes its unread pages on; a document nothing was read from is still a failure.
            if sum(row['pages_without_recognized_text'] for row in read) == page_total:
                raise ValueError('SCAN_TEXT_NOT_RECOGNIZED')
            blocks.insert(0, NOTICE)
        else:
            blocks.insert(0, PARTIAL_NOTICE % ', '.join('%d~%d쪽' % (row['first_page'], row['last_page']) for row in read[:40]))
    result = '\n\n'.join(blocks)
    put(payload / 'source.md',result.encode())
    put(payload / 'source.json',(json.dumps(merged,ensure_ascii=False,indent=2)+'\n').encode())
    evidence = {'schema':SCHEMA,'version':VERSION,'source_sha256':source_hash,'source_pages':page_total,
        'owner_run':str(run_root),
        'helper_sha256':core.digest(Path(__file__)),'profile_key':core.conversion_key(source_hash,profile),
        'parts':evidence_parts,'quality_approved':False,'cross_page_relationships':'requires_review',
        'merged_markdown_sha256':core.digest(payload/'source.md'),'merged_json_sha256':core.digest(payload/'source.json')}
    put(payload / 'pdf-chunk-evidence.json',(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n').encode())
    # Dedicated marker routes verification through the existing native facade.
    marker = {'schema':SCHEMA,'source_format':'pdf','source_sha256':source_hash,
              'helper_sha256':evidence['helper_sha256'],'quality_approved':False,
              'chunk_evidence_sha256':core.digest(payload/'pdf-chunk-evidence.json'),'assets':[]}
    put(payload/'source-image-evidence.json',(json.dumps(marker,indent=2)+'\n').encode())
    reasons = sorted({'pdf_chunk_boundaries_require_original_review'} | {
        reason for child in child_quality for reason in child['quality'].get('review_reasons',[])})
    quality = {'status':'needs_review','review_reasons':reasons,'assets':image_assets,
               'dimensions':{'execution':{'status':'succeeded','all_ranges_completed':True},
                             'relationships':{'status':'chunk_local_checks_only','cross_page':'not_verified'},
                             'chunks':child_quality}}
    page_metrics=[]
    for child in child_quality:
        metrics=child['quality'].get('pages')
        first,last=child['first_page'],child['last_page']
        if (not isinstance(metrics,list) or [page.get('page') for page in metrics if isinstance(page,dict)]!=list(range(1,last-first+2))):
            page_metrics=[]
            break
        for page in metrics:
            mapped=copy.deepcopy(page)
            mapped['page']=first+page['page']-1
            page_metrics.append(mapped)
    quality.update(page_count=page_total,output_page_markers=list(range(1,page_total+1)),
        actual_engine_by_range=actual_routes,
        boundary_review=[{'last_page':part['last_page'],'next_page':part['last_page']+1,
                          'status':'original_table_and_sentence_boundary_requires_review'} for part in parts[:-1]])
    if len(page_metrics)==page_total:
        from .quality import quality_dimensions,localized_review
        dimensions=quality_dimensions(page_metrics,image_assets)
        quality.update(pages=page_metrics,localized_review=localized_review(page_metrics,page_total,quality['output_page_markers']))
        quality['dimensions'].update({key:value for key,value in dimensions.items() if key not in ('execution','relationships')})
        quality['comparison_scope']='original page metrics verified through corresponding child input; boundary meaning not verified'
    put(payload/'quality.json',(json.dumps(quality,ensure_ascii=False,indent=2)+'\n').encode())
    _package_size(payload)
    return quality, evidence


def verify_evidence(root, manifest, *, source=None):
    """Verify raw child ownership and source-page pixel/text binding before reuse/export."""
    from . import convert as core
    root = Path(root)
    marker = _json(root/'source-image-evidence.json')
    evidence = _json(root/'pdf-chunk-evidence.json')
    expected = manifest.get('source_id','').removeprefix('sha256:')
    artifacts = {item['path']:item for item in manifest.get('artifacts',[])}
    if (not re.fullmatch('[a-f0-9]{64}',expected) or marker.get('schema') != SCHEMA or evidence.get('schema') != SCHEMA
            or evidence.get('source_sha256') != expected or marker.get('source_sha256') != expected
            or evidence.get('version') != VERSION or evidence.get('quality_approved') is not False
            or marker.get('quality_approved') is not False or evidence.get('helper_sha256') != core.digest(Path(__file__))
            or marker.get('helper_sha256') != evidence.get('helper_sha256')
            or manifest.get('conversion_profile',{}).get('implementation_sha256',{}).get('pdf_chunks.py') != evidence.get('helper_sha256')
            or evidence.get('profile_key') != manifest.get('conversion_key')):
        raise ValueError('PDF_CHUNK_EVIDENCE_OWNER_INVALID')
    for name in ('source-image-evidence.json','pdf-chunk-evidence.json','source.md','source.json'):
        path = core.safe_path(root/name,root)
        if artifacts.get(name,{}).get('sha256') != core.digest(path):
            raise ValueError('PDF_CHUNK_EVIDENCE_CHANGED')
    if marker.get('chunk_evidence_sha256') != core.digest(root/'pdf-chunk-evidence.json'):
        raise ValueError('PDF_CHUNK_EVIDENCE_CHANGED')
    if (evidence.get('merged_markdown_sha256') != core.digest(root/'source.md')
            or evidence.get('merged_json_sha256') != core.digest(root/'source.json')):
        raise ValueError('PDF_CHUNK_EVIDENCE_CHANGED')
    count = evidence.get('source_pages')
    small = manifest.get('conversion_profile',{}).get('options',{}).get('pdf_chunks',{}).get('split_small') is True
    if type(count) is not int or not (1 if small else 128) < count <= MAX_TOTAL_PAGES:
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    parts = evidence.get('parts')
    if not isinstance(parts,list) or not parts or len(parts)>MAX_PARTS:
        raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    if source is not None and core.digest(Path(source)) != expected:
        raise ValueError('PDF_CHUNK_SOURCE_CHANGED')
    import pymupdf
    original = pymupdf.open(source) if source is not None else None
    cursor = 1
    try:
        if original is not None and len(original) != count:
            raise ValueError('PDF_CHUNK_SOURCE_CHANGED')
        for part in parts:
            first,last = part.get('first_page'),part.get('last_page')
            if type(first) is not int or type(last) is not int or first != cursor or not first <= last <= count or last-first+1>128:
                raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
            cursor = last+1
            prefix = 'chunks/pages-%06d-%06d/' % (first,last)
            if part.get('prefix') != prefix or not isinstance(part.get('inventory'),dict):
                raise ValueError('PDF_CHUNK_EVIDENCE_OWNER_INVALID')
            child = core.safe_path(root/prefix,root)
            observed={path.relative_to(child).as_posix():core.digest(core.safe_path(path,child))
                      for path in child.rglob('*') if path.is_file()}
            if observed!=part['inventory']:
                raise ValueError('PDF_CHUNK_CHILD_CHANGED')
            for name,sha in part['inventory'].items():
                path = core.safe_path(child/name,child)
                if core.digest(path) != sha or artifacts.get(prefix+name,{}).get('sha256') != sha:
                    raise ValueError('PDF_CHUNK_CHILD_CHANGED')
            owner=core.safe_path(Path(evidence.get('owner_run','')),core.PROJECT)
            if not re.fullmatch(r'run-[0-9]{3,}',owner.name):
                raise ValueError('PDF_CHUNK_INPUT_OWNER_INVALID')
            if root not in (owner/'results',owner/'staging/output'):
                raise ValueError('PDF_CHUNK_INPUT_OWNER_INVALID')
            expected_input='input/chunks/pages-%06d-%06d.pdf'%(first,last)
            if part.get('input_path')!=expected_input:
                raise ValueError('PDF_CHUNK_INPUT_OWNER_INVALID')
            input_copy = core.safe_path(owner/expected_input,owner)
            if (core.digest(child/'manifest.json') != part.get('manifest_sha256')
                    or core.digest(input_copy) != part.get('copy_sha256')):
                raise ValueError('PDF_CHUNK_COPY_CHANGED')
            child_manifest = _json(child/'manifest.json')
            if child_manifest.get('source_id') != 'sha256:'+part['copy_sha256'] or child_manifest.get('status') != 'converted':
                raise ValueError('PDF_CHUNK_CHILD_CHANGED')
            for artifact in child_manifest.get('artifacts',[]):
                if part['inventory'].get(artifact['path']) != artifact['sha256']:
                    raise ValueError('PDF_CHUNK_CHILD_CHANGED')
            from .source_image import verify_evidence as check_child
            check_child(child,child_manifest,source=input_copy)
            with pymupdf.open(input_copy) as derived:
                if len(derived) != last-first+1 or derived.needs_pass:
                    raise ValueError('PDF_CHUNK_COPY_CHANGED')
                if original is not None:
                    _verify_page_range(original,derived,first,last)
            for name,mapped in part.get('asset_map',{}).items():
                if mapped != prefix+name or name not in part['inventory']:
                    raise ValueError('PDF_CHUNK_ASSET_MAP_CHANGED')
        if cursor != count+1:
            raise ValueError('PDF_CHUNK_COVERAGE_INVALID')
    finally:
        if original is not None: original.close()
    _package_size(root)
    return evidence


def shared_cause(reasons, finished):
    """The code every range of this run failed with, when going on in smaller ranges cannot help.

    reasons: the failure code of each range tried in this run, in order (None when it is not a plain code).
    finished: ranges that are done, in this run or an earlier one. A GO_ON_CAUSE is left to the next run;
    so is anything once a range has finished.
    """
    if finished or len(reasons) < SAME_CAUSE_RANGES or not reasons[0] or len(set(reasons)) != 1:
        return None
    return None if GO_ON_CAUSE.search(reasons[0]) else reasons[0]


def halves_help(prior):
    """Is a failed range worth trying again as two halves? Not when it failed for a cause its size has no part in:
    the halves would fail the same way, and each round of them looked like progress to the save that goes on.
    Such a range is tried again whole. A receipt written before causes were recorded is halved as before."""
    reason = prior.get('reason')
    return not isinstance(reason, str) or bool(GO_ON_CAUSE.search(reason))


def _finished_ranges(ledger):
    count = 0
    for base in (ledger / 'ranges').glob('pages-*'):
        receipts = sorted(base.glob('receipt-*.json'))
        try:
            count += bool(receipts) and _json(receipts[-1]).get('status') == 'completed'
        except (OSError, ValueError, AttributeError):
            pass
    return count


def convert(source, root, timeout=120, *, cancelled=None, on_started=None, lock_fd=None,
            expected_source_hash=None, source_root=None, markdown_with_html=False,
            pdf_chunk_pages=40, profile=None):
    from . import convert as core
    from .process import Cancelled
    from .library_limits import MAX_SOURCE_BYTES, verify_monitor_health
    source = core.safe_path(Path(source),Path(source_root) if source_root is not None else core.DATA_ROOT)
    if source.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError('LIBRARY_SOURCE_SIZE_LIMIT')
    source_hash = core.digest(source)
    if expected_source_hash is not None and source_hash != expected_source_hash:
        raise ValueError('SOURCE_CHANGED_BEFORE_RUN')
    profile = profile or conversion_profile(source,markdown_with_html=markdown_with_html,pdf_chunk_pages=pdf_chunk_pages)
    if profile is None:
        raise ValueError('PDF_CHUNK_PROFILE_REQUIRED')
    key = core.conversion_key(source_hash,profile)
    count = profile['options']['pdf_chunks']['source_pages']
    chunk_options=profile['options']['pdf_chunks']
    planned=_planned_ranges(count,pdf_chunk_pages,chunk_options.get('native_text_pages'))
    if (chunk_options.get('range_policy')!='group-native-text-character-loss-pages-v2'
            or chunk_options.get('planned_ranges')!=[list(pair) for pair in planned]):
        raise ValueError('PDF_CHUNK_EVIDENCE_OWNER_INVALID')
    root = core.safe_path(Path(root),core.PROJECT)
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    ledger = root / ('chunk-ledger-'+key)
    if not ledger.exists():
        ledger.mkdir(mode=0o700)
        (ledger/'events').mkdir(mode=0o700)
        (ledger/'ranges').mkdir(mode=0o700)
        core.copy_source(source,ledger/'source.pdf')
        if core.digest(ledger/'source.pdf') != source_hash:
            raise ValueError('SOURCE_COPY_MISMATCH')
        core.write_new(ledger/'binding.json',{'schema':SCHEMA,'source_sha256':source_hash,
            'profile':profile,'conversion_key':key,'page_count':count,'chunk_pages':pdf_chunk_pages})
    binding = _json(ledger/'binding.json')
    if (binding != {'schema':SCHEMA,'source_sha256':source_hash,'profile':profile,'conversion_key':key,
                   'page_count':count,'chunk_pages':pdf_chunk_pages} or core.digest(ledger/'source.pdf') != source_hash):
        raise ValueError('PDF_CHUNK_LEDGER_CHANGED')
    run = core.allocate_run(root)
    (run/'input').mkdir(mode=0o700)
    (run/'staging').mkdir(mode=0o700)
    payload = run/'staging/output'
    payload.mkdir(mode=0o700)
    record = {'schema':core.RESULT_SCHEMA,'status':'running','run_id':run.name,'source_id':'sha256:'+source_hash,
        'source_format':'pdf','input_format':'pdf','engine':profile['engine'],'conversion_profile':profile,
        'conversion_key':key,'options':profile['options'],'processing':{'actual_engine':'opendataloader-pdf',
        'ocr_used':False,'pdf_chunks':{'version':VERSION,'ledger':str(ledger),'source_pages':count,
            'chunk_pages':pdf_chunk_pages,'cross_page_relationships':'requires_review','partial_published':False}},
        'validation_context':{'quality_approved':False,'scope':'this original input; chunk-local checks only'}}
    core.write_new(run/'started.json',record)
    core.write_new(run/'source-map.local.json',{'source_id':record['source_id'],'original_path':str(source)})
    if on_started: on_started(run,record)
    deadline = time.monotonic()+timeout
    def checkpoint():
        if cancelled and cancelled(): raise Cancelled('CANCELLED')
        if time.monotonic() >= deadline: raise TimeoutError('LIBRARY_FILE_TIMEOUT')
        if core.digest(source) != source_hash or core.digest(ledger/'source.pdf') != source_hash:
            raise ValueError('PDF_CHUNK_SOURCE_CHANGED')
        verify_monitor_health()
    parts=[]
    failures=[]
    reasons=[]
    finished_before=_finished_ranges(ledger)
    def handle(first,last):
        checkpoint()
        prior = _receipt(ledger,first,last)
        if prior and prior['status']=='completed':
            parts.append({**prior,'absolute_run':str(ledger/prior['run']),'reused':True})
            _event(ledger,{'first_page':first,'last_page':last,'status':'reused','run':prior['run']})
            return
        if prior and prior['status']=='failed' and first<last and halves_help(prior):
            midpoint=(first+last)//2
            _event(ledger,{'first_page':first,'last_page':last,'status':'retry_smaller_ranges',
                           'ranges':[[first,midpoint],[midpoint+1,last]]})
            handle(first,midpoint)
            handle(midpoint+1,last)
            return
        base = ledger/'ranges'/('pages-%06d-%06d' % (first,last))
        base.mkdir(mode=0o700,exist_ok=True)
        running={'first_page':first,'last_page':last,'status':'running'}
        _event(ledger,running)
        try:
            result = _worker_inspect(ledger/'source.pdf',base/'inspections',ranges=[{'first_page':first,'last_page':last}],
                timeout=max(.01,deadline-time.monotonic()),cancelled=cancelled,lock_fd=lock_fd)
            copy_info=result['parts'][0]
            copied=Path(copy_info['absolute_path'])
            converted=_worker_inspect(copied,base/'converter-workers',
                operation='convert',conversion_root=base/'attempts',markdown_with_html=markdown_with_html,
                timeout=max(.01,deadline-time.monotonic()),cancelled=cancelled,lock_fd=lock_fd)
            child_run=core.safe_path(Path(converted['run']),base/'attempts')
            if core.digest(child_run/'results/manifest.json')!=converted['manifest_sha256']:
                raise ValueError('PDF_CHUNK_COMPLETED_CHANGED')
            if not core.is_complete(child_run): raise ValueError('PDF_CHUNK_COMPLETION_FAILED')
            receipt={**running,'status':'completed','copy_sha256':copy_info['sha256'],
                'run':str(child_run.relative_to(ledger)),'manifest_sha256':core.digest(child_run/'results/manifest.json')}
            _next_receipt(base,receipt)
            _event(ledger,receipt)
            parts.append({**receipt,'absolute_run':str(child_run),'reused':False})
        except (Cancelled,KeyboardInterrupt,TimeoutError):
            _event(ledger,{**running,'status':'interrupted'})
            raise
        except Exception as exc:
            # Integrity, storage and guardian failure remain fatal; never retry
            # changed successful work or conceal lost state as one bad range.
            code=str(exc)
            if (isinstance(exc,OSError) or code.startswith(('PROCESS_','PDF_CHUNK_')) or
                    code in ('SOURCE_COPY_MISMATCH','CONVERSION_PROFILE_CHANGED')):
                raise
            reason=code if re.fullmatch('[A-Z][A-Z0-9_]{2,80}',code) else None
            receipt={**running,'status':'failed','error':type(exc).__name__,**({'reason':reason} if reason else {})}
            _next_receipt(base,receipt)
            _event(ledger,receipt)
            failures.append([first,last])
            reasons.append(reason)
            # Every range so far failed for one cause that smaller ranges cannot change (a broken worker,
            # say): the document fails with that cause now, not after halving down to single pages.
            cause=shared_cause(reasons,finished_before or len(parts))
            if cause: raise ValueError(cause) from None
    try:
        # Keep the conventional single original working source for production
        # library/bundle provenance checks. This durable input is outside the
        # exported output budget, matching ordinary core conversions.
        core.copy_source(ledger/'source.pdf',run/'input/source.pdf')
        if core.digest(run/'input/source.pdf')!=source_hash:
            raise ValueError('SOURCE_COPY_MISMATCH')
        for first,last in planned:
            handle(first,last)
        if failures:
            core.write_new(run/'partial.json',{'status':'partial','failed_ranges':failures,
                'completed_ranges':[[part['first_page'],part['last_page']] for part in parts],
                'partial_published':False,'ledger':str(ledger)})
            raise ValueError('PDF_CHUNK_PARTIAL')
        checkpoint()
        merged=_worker_inspect(source,run/'merge-workers',operation='merge',
            merge_parts_request=parts,merge_payload=payload,merge_profile=profile,
            merge_owner=run,merge_page_total=count,timeout=max(.01,deadline-time.monotonic()),
            cancelled=cancelled,lock_fd=lock_fd)
        quality=_json(payload/'quality.json')
        if core.digest(payload/'quality.json')!=merged['quality_sha256']:
            raise ValueError('PDF_CHUNK_EVIDENCE_CHANGED')
        record['processing']['pdf_chunks'].update(completed_ranges=len(parts),reused_ranges=sum(p['reused'] for p in parts),
            boundary_pages=[part['last_page'] for part in parts[:-1]],final_output_limit_bytes=MAX_OUTPUT_BYTES)
        routes=quality.get('actual_engine_by_range',[])
        actual_engines=sorted({row['actual_engine'] for row in routes})
        record['processing'].update(actual_engine=actual_engines[0] if len(actual_engines)==1 else 'mixed PDF engines',
            actual_engine_by_range=routes,actual_engines=actual_engines,
            ocr_used=any(row.get('text_recognition_route') for row in routes))
        record.update(status='converted',quality=quality,reference={'pages':count,'reference_engine':'bounded child references'},
                      source_unchanged=core.digest(source)==source_hash,
                      copy_unchanged=core.digest(ledger/'source.pdf')==source_hash and core.digest(run/'input/source.pdf')==source_hash,
                      markdown='source.md',result_directory='results')
        record['artifacts']=[{'path':path.relative_to(payload).as_posix(),'bytes':path.stat().st_size,'sha256':core.digest(path)}
                             for path in sorted(payload.rglob('*')) if path.is_file()]
        core.write_new(payload/'manifest.json',record)
        _package_size(payload)
        checkpoint()
        from .native_inspection import inspect as inspect_native
        inspect_native('verify_evidence',root=payload,manifest=record,source=source,
            work_root=run/'merge-inspections',deadline_seconds=max(.01,deadline-time.monotonic()),
            cancelled=cancelled,lock_fd=lock_fd)
        checkpoint()
        core.publish(payload,run/'results')
        core.write_new(run/'completed.json',{'status':'completed','quality_status':quality['status'],
                    'manifest_sha256':core.digest(run/'results/manifest.json')})
        if not core.is_complete(run): raise ValueError('COMPLETION_READBACK_FAILED')
        return run,record
    except BaseException as exc:
        core.write_new(run/'failure.json',{'status':'cancelled' if isinstance(exc,(Cancelled,KeyboardInterrupt)) else 'failed',
            'error_type':type(exc).__name__,'error':str(exc) if re.fullmatch('[A-Z][A-Z0-9_]*',str(exc)) else type(exc).__name__,
            'partial_published':False,'source_unchanged':core.digest(source)==source_hash})
        raise


def _inspect_main(work):
    # Executed as a fresh network-denied native worker under a guardian.
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    from omniforge import convert as core
    from omniforge.library_limits import memory_budget,file_deadline,DOCUMENT_RSS_BUDGET_BYTES,MAX_SOURCE_BYTES,verify_monitor_health
    from omniforge.native_inspection_worker import deny_network
    from omniforge.native_inspection import NETWORK_POLICY
    from omniforge.process import offline_orchestration
    from run_omniforge import project_scope
    work=Path(work)
    request=_json(work/'request.json');pin=core.digest(work/'request.json')
    stopped=[False]
    for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,lambda *_:stopped.__setitem__(0,True))
    outcome={'request_sha256':pin}
    try:
        if request.get('helper_sha256') != core.digest(Path(__file__)):
            raise ValueError('PDF_CHUNK_INSPECTION_PIN_CHANGED')
        if any(core.digest(Path(__file__).with_name(name))!=sha for name,sha in request.get('dependency_sha256',{}).items()):
            raise ValueError('PDF_CHUNK_INSPECTION_PIN_CHANGED')
        inherited_lock=request.get('lock_fd')
        if inherited_lock is not None:
            import stat
            descriptor=os.fstat(inherited_lock)
            if (type(inherited_lock) is not int or not stat.S_ISREG(descriptor.st_mode) or
                    [descriptor.st_dev,descriptor.st_ino]!=request.get('lock_identity')):
                raise ValueError('PROCESS_INHERITED_LOCK_INVALID')
        with project_scope(request['state_project_root']):
            core.safe_path(work,core.PROJECT)
            source=core.safe_path(Path(request['source']),Path(request['source']).parent)
            if source.stat().st_size>MAX_SOURCE_BYTES or core.digest(source)!=request['source_sha256']:
                raise ValueError('PDF_CHUNK_SOURCE_CHANGED')
            with memory_budget(work/'supervision',threshold=DOCUMENT_RSS_BUDGET_BYTES,sample_seconds=.1,scope='document'),file_deadline(request['deadline_seconds'],lambda:stopped[0]),offline_orchestration():
                try:
                    operation=request.get('operation','inspect')
                    if operation=='convert':
                        from omniforge.library_parallel import _isolated_native_inspections
                        core.load_installed_runtime()
                        target=core.safe_path(Path(request['conversion_root']),core.PROJECT)
                        with _isolated_native_inspections(work,request['deadline_seconds'],inherited_lock,
                                lambda:stopped[0],document_source=source):
                            child_run,child=core.convert(source,target,request['deadline_seconds'],
                                source_root=source.parent,cancelled=lambda:stopped[0],lock_fd=inherited_lock,
                                expected_source_hash=request['source_sha256'],markdown_with_html=request['markdown_with_html'],
                                page_range_child=True)
                        if not core.is_complete(child_run):raise ValueError('PDF_CHUNK_COMPLETION_FAILED')
                        outcome.update(status='completed',run=str(child_run),manifest_sha256=core.digest(child_run/'results/manifest.json'))
                    elif operation=='merge':
                        deny_network(NETWORK_POLICY)
                        payload=core.safe_path(Path(request['merge_payload']),core.PROJECT)
                        owner=core.safe_path(Path(request['merge_owner']),core.PROJECT)
                        if payload!=owner/'staging/output':raise ValueError('PDF_CHUNK_INPUT_OWNER_INVALID')
                        merge_parts(request['merge_parts'],payload,source_hash=request['source_sha256'],
                            profile=request['merge_profile'],page_total=request['merge_page_total'],source=source,run_root=owner)
                        outcome.update(status='completed',quality_sha256=core.digest(payload/'quality.json'))
                    elif operation=='inspect':
                        deny_network(NETWORK_POLICY)
                        import pymupdf
                        with pymupdf.open(source) as document:
                            count=len(document)
                            if document.needs_pass: raise ValueError('PASSWORD_REQUIRED')
                            if not 0<count<=MAX_TOTAL_PAGES: raise ValueError('PDF_CHUNK_TOTAL_PAGE_LIMIT')
                            if request.get('inspect_text_preservation') is True and (count>128 or (request.get('split_small') is True and count>1)):
                                from omniforge.source_image import _preserved_pdf_page_text
                                native_pages=[]
                                for page in document:
                                    if stopped[0]:
                                        from omniforge.process import Cancelled
                                        raise Cancelled('LIBRARY_FILE_CANCELLED')
                                    _,proof=_preserved_pdf_page_text(page)
                                    if proof['selected_order']=='native':native_pages.append(page.number+1)
                                outcome['native_text_pages']=native_pages
                            parts=[]
                            for index,item in enumerate(request['ranges']):
                                first,last=item.get('first_page'),item.get('last_page')
                                if type(first) is not int or type(last) is not int or not 1<=first<=last<=count or last-first+1>128:
                                    raise ValueError('PDF_CHUNK_RANGE_INVALID')
                                destination=work/('part-%04d.pdf'%index)
                                _save_page_range(source,destination,first,last,original=document)
                                if destination.stat().st_size>MAX_SOURCE_BYTES: raise ValueError('LIBRARY_SOURCE_SIZE_LIMIT')
                                with pymupdf.open(destination) as derived:
                                    _verify_page_range(document,derived,first,last)
                                parts.append({'first_page':first,'last_page':last,'path':destination.name,
                                              'sha256':core.digest(destination),'bytes':destination.stat().st_size})
                            outcome.update(status='completed',page_count=count,parts=parts)
                    else:raise ValueError('PDF_CHUNK_OPERATION_INVALID')
                finally:
                    verify_monitor_health()
                    if (core.digest(source)!=request['source_sha256'] or core.digest(work/'request.json')!=pin or
                            core.digest(Path(__file__))!=request['helper_sha256'] or any(core.digest(Path(__file__).with_name(name))!=sha for name,sha in request['dependency_sha256'].items())):
                        raise ValueError('PDF_CHUNK_INSPECTION_PIN_CHANGED')
    except BaseException as exc:
        code=str(exc)
        prefix=code.partition(':')[0]
        if prefix.startswith('PROCESS_') and re.fullmatch('[A-Z][A-Z0-9_]*',prefix): code=prefix
        outcome.update(status='failed',error=code if re.fullmatch('[A-Z][A-Z0-9_]*',code) else 'PDF_CHUNK_INSPECTION_FAILED')
        if isinstance(exc,OSError):
            number=getattr(exc,'errno',None)
            outcome['error']=('PROCESS_PDF_CHUNK_STORAGE_FAILED' if number in
                (errno.ENOSPC,errno.EDQUOT,errno.EIO,errno.EROFS) else 'PROCESS_PDF_CHUNK_ACCESS_FAILED')
            if type(number) is int: outcome['errno']=number
        if code == 'PDF_CHUNK_SOURCE_PAGE_CHANGED' and isinstance(getattr(exc,'document_context',None),dict):
            outcome['document_context'] = exc.document_context
    core.write_new(work/'result.json',outcome)
    return 0 if outcome['status']=='completed' else 2


if __name__=='__main__':
    # Loading by file means __package__ is empty until the project import above.
    __package__='omniforge'
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    if len(sys.argv)!=3 or sys.argv[1]!='--inspect': raise SystemExit(2)
    raise SystemExit(_inspect_main(sys.argv[2]))
