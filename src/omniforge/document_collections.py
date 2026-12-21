"""Explicit, immutable catalog snapshots of committed queue results.

No input discovery, conversion, OCR, network, or personal-vault integration.
Only local receipts contain paths. Public catalogs are deliberate allowlists.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sys
import unicodedata
from urllib.parse import quote

from . import batch, bundles, convert as core, flow, obsidian_export, paths, reading, locators

SCHEMA = 'omniforge.collection.v1'
INDEX_VERSION = 'display-text-locators-nfkc-casefold-v3'
MAX_DOCUMENTS = 100
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BODY_BYTES = 16 * 1024 * 1024
MAX_ARTIFACT_BYTES = 256 * 1024 * 1024
MAX_FILES = 10000
MAX_QUERY = 256
MAX_EXCERPT = 240
MAX_RESULTS = 50
MAX_DOCUMENT_HITS = 32
MAX_COLLECTION_LOCATORS = 4096
MAX_RECORD_BYTES = 24 * 1024 * 1024
MAX_EXPORT_BYTES = 2 * MAX_ARTIFACT_BYTES + 4 * 1024 * 1024
ID = re.compile(r'[a-f0-9]{32}')
JOB = re.compile(r'(?:PDF|DOC)[0-9]{3,6}')
RUN = re.compile(r'run-[0-9]{3,6}')
WARNINGS = ['이미지 속 미추출 내용은 검색되지 않습니다.',
            '검증된 구조/본문 대응에만 위치를 제공합니다. 대응 없는 자료는 문서 전체이며 페이지·셀·OCR 좌표를 추측하지 않습니다.',
            'OCR 숫자·소수점·단위는 원본 이미지와 대조하세요. 검색 일치는 내용 정확성 승인이 아닙니다.']


def _implementation():
    from importlib.metadata import version
    result = {name: core.digest(core.PROJECT / 'omniforge' / name) for name in
              ('document_collections.py', 'reading.py', 'locators.py', 'document_worker.py', 'png_regions.py', 'png_ocr.py', 'result_sources.py', 'library.py')}
    result['markdown-it-py.version'] = version('markdown-it-py')
    result['Pillow.version'] = version('Pillow')
    return result


def _json(path, root, maximum=MAX_RECORD_BYTES):
    path = core.safe_path(path, root)
    if path.stat().st_size > maximum:
        raise ValueError('COLLECTION_RECORD_LIMIT')
    return json.loads(path.read_text())


def _queue(queue):
    queue = core.safe_path(Path(queue), core.PROJECT)
    if not (queue / 'queue-created.json').is_file():
        raise ValueError('COLLECTION_QUEUE_REQUIRED')
    core.safe_path(queue / 'queue.sqlite', queue)
    return queue


def _collection(collection):
    collection = core.safe_path(Path(collection), core.PROJECT)
    if collection.parent.name != 'collections' or not ID.fullmatch(collection.name):
        raise ValueError('COLLECTION_INVALID_ID')
    queue = _queue(collection.parent.parent)
    selected = _json(collection / 'selection.json', collection, 64 * 1024)
    if (selected.get('schema') != SCHEMA or selected.get('id') != collection.name or
            not isinstance(selected.get('title'), str)):
        raise ValueError('COLLECTION_INVALID_SELECTION')
    _ids(selected.get('job_ids'))
    return collection, queue, selected


def _ids(values):
    if (not isinstance(values, (list, tuple)) or not values or len(values) > MAX_DOCUMENTS or
            any(not isinstance(v, str) or not JOB.fullmatch(v) for v in values) or len(set(values)) != len(values)):
        raise ValueError('COLLECTION_INVALID_SELECTION')
    return list(values)


@contextmanager
def _lock(collection):
    fd = os.open(core.safe_path(collection / 'index.lock', collection), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('COLLECTION_BUSY') from None
        yield
    finally:
        os.close(fd)


def _public_text(value, default='unknown', maximum=2048):
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return default
    text = str(value)
    if (len(text) > maximum or text.startswith(('/', '~/', '\\')) or re.search(r'(?:/(?:Users|home|private|tmp)/|[A-Za-z]:[\\/]|~/)', text) or
            str(Path.home()) in text):
        return default
    return ''.join(' ' if unicodedata.category(c) in {'Cc', 'Cf'} else c for c in text)


def _list_text(value):
    if isinstance(value, dict):
        return [_public_text(k) + ': ' + _public_text(v) for k, v in list(value.items())[:100]]
    return [_public_text(v) for v in value[:100]] if isinstance(value, list) else []


def _literal(value):
    return re.sub(r'([\\`*_{}\[\]<>!#|])', r'\\\1', _public_text(value))


def _rows(queue, ids):
    db = batch.connect(queue)
    try:
        result = []
        for job_id in ids:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('COLLECTION_DOCUMENT_NOT_FOUND')
            attempt = db.execute('SELECT * FROM attempts WHERE id=?', (row['last_attempt'],)).fetchone()
            result.append((dict(row), dict(attempt) if attempt else None))
        return result
    finally:
        db.close()


def _budget(run, manifest):
    artifacts = manifest.get('artifacts', [])
    if not isinstance(artifacts, list) or len(artifacts) > MAX_FILES:
        raise ValueError('COLLECTION_ARTIFACT_LIMIT')
    total = 0
    for artifact in artifacts:
        file = core.safe_path(run / 'results' / bundles.local_asset_path(artifact['path']), run / 'results')
        total += file.stat().st_size
        if total > MAX_ARTIFACT_BYTES:
            raise ValueError('COLLECTION_ARTIFACT_LIMIT')
    return total


def _name_info(row, run=None):
    original = Path(row['source_path']).name
    map_hash = None
    if run is not None:
        source_map = core.safe_path(run / 'source-map.local.json', run)
        if source_map.is_file():
            mapping = _json(source_map, run, 64 * 1024)
            value = mapping.get('original_path')
            if isinstance(value, str) and value:
                original = value.replace('\\', '/').rsplit('/', 1)[-1]
            map_hash = core.digest(source_map)
    # Only the basename crosses the public boundary. Both provenance sources
    # remain part of the private snapshot, including a missing source map.
    signature = hashlib.sha256((row['source_path'] + '\0' + str(map_hash)).encode()).hexdigest()
    return _public_text(original, maximum=1024), signature


def _plain(markdown):
    return locators.plain(markdown)


def _entry(queue, row, attempt):
    original, name_signature = _name_info(row)
    entry = {'document_id': row['id'], 'title': _public_text(Path(original).stem),
             'original_filename': original, 'original_extension': Path(original).suffix.lower(),
             'detected_format': 'unknown', 'converted_at': 'unknown', 'engine': 'unknown',
             'ocr_mode': 'unknown', 'conversion_state': row['state'], 'index_state': 'no_body',
             'quality_status': _public_text(row['quality']), 'review_reasons': [], 'support_limits': [],
             'source_id': 'unknown', 'source_manifest_sha256': None,
             'bundle_exports': {p: {'status': 'not_requested'} for p in bundles.PROFILES},
             'location_scope': 'document', 'error': _public_text(row['error']) if row['error'] else None}
    private = {'attempt_id': row['last_attempt'], 'run': None, 'manifest_sha256': None,
               'conversion_key': None, 'job_state': row['state'], 'name_signature': name_signature}
    if row['state'] not in ('completed','reused'):
        return entry, private, ''
    from .result_sources import resolve
    resolved = resolve(queue,row,attempt)
    if not resolved:
        entry['index_state'] = 'stale'
        return entry, private, ''
    run = resolved['run']
    private['result_binding'] = resolved['identity']
    private['run'] = str(run)
    original, private['name_signature'] = _name_info(row, run)
    entry.update(original_filename=original, title=_public_text(Path(original).stem), original_extension=Path(original).suffix.lower())
    path = core.safe_path(run / 'results/manifest.json', run)
    manifest = _json(path, run)
    _budget(run, manifest)
    fingerprint = core.digest(path)
    private.update(manifest_sha256=fingerprint, conversion_key=manifest.get('conversion_key'))
    quality = manifest.get('quality') or {}
    engine = manifest.get('engine') or {}
    detection = manifest.get('format_detection') or {}
    processing = manifest.get('processing') or {}
    entry.update(detected_format=_public_text(detection.get('detected_format', manifest.get('input_format'))),
                 converted_at=_public_text(manifest.get('started_at', manifest.get('created_at'))),
                 engine=_public_text(engine.get('name')) if isinstance(engine, dict) else _public_text(engine),
                 engine_version=_public_text(engine.get('version')) if isinstance(engine, dict) else 'unknown',
                 ocr_mode=_public_text((manifest.get('options') or {}).get('ocr_mode')),
                 quality_status=_public_text(quality.get('status')),
                 review_reasons=_list_text(quality.get('review_reasons')),
                 support_limits=_list_text(processing.get('support_limits', processing.get('limitations', []))),
                 source_id=_public_text(manifest.get('source_id')), source_manifest_sha256=fingerprint,
                 index_state='indexed', validation_context=_public_text(manifest.get('validation_context', {}).get('sample_kind', 'unknown'))
                 if isinstance(manifest.get('validation_context'), dict) else 'unknown')
    from . import review
    entry['review_presentation'] = review.present(quality, processing)
    entry['adapter'] = _public_text(processing.get('actual_engine'))
    entry['ocr_status'] = _public_text((quality.get('dimensions', {}).get('ocr') or {}).get('status'))
    for profile in bundles.PROFILES:
        receipt = flow._latest_receipt(queue, row['id'], row['last_attempt'], profile) if row['last_attempt'] else None
        scope = flow._queue_scope(queue)
        state = flow._public_receipt(scope, receipt)['status'] if scope else 'not_requested'
        entry['bundle_exports'][profile] = {'status': state}
    body_path = run / 'results/source.md'
    if entry['detected_format'] == 'png' and any(a['path'] == 'ocr-text.txt' for a in manifest['artifacts']):
        body_path = run / 'results/ocr-text.txt'
        body_kind = 'ocr_literal'
        # Saved mode may precede the options field in historical results.
        if entry['ocr_mode'] == 'unknown' and (run / 'results/ocr-evidence.json').is_file():
            evidence = _json(run / 'results/ocr-evidence.json', run)
            entry['ocr_mode'] = _public_text(evidence.get('mode'))
    else:
        body_kind = 'rendered_display_text'
    entry['search_text_kind'] = body_kind
    if body_path.stat().st_size > MAX_BODY_BYTES:
        entry['index_state'] = 'body_limit'
        return entry, private, ''
    body_bytes = body_path.read_bytes()
    expected = next(a['sha256'] for a in manifest['artifacts'] if a['path'] == body_path.relative_to(run / 'results').as_posix())
    if len(body_bytes) > MAX_BODY_BYTES or hashlib.sha256(body_bytes).hexdigest() != expected:
        raise ValueError('COLLECTION_RESULT_CHANGED')
    body = body_bytes.decode()
    text = body if body_kind == 'ocr_literal' else _plain(body)
    if len(text.encode()) > MAX_BODY_BYTES:
        entry['index_state'] = 'body_limit'
        text = ''
    elif not text.strip():
        entry['index_state'] = 'empty_text'
    if entry['index_state'] == 'indexed':
        private['locator_map'] = locators.build(run, manifest, row['id'], text)
        entry['location_scope'] = 'verified_locations' if private['locator_map']['locators'] else 'document'
        entry['location_reason'] = private['locator_map']['reason']
        entry['location_count'] = len(private['locator_map']['locators'])
    else:
        entry['location_reason'] = '본문이 없거나 검색 한도를 초과했습니다.'
    return entry, private, text


def create(queue, job_ids, title='문서 모음', stopped=None):
    queue, job_ids = _queue(queue), _ids(job_ids)
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise ValueError('COLLECTION_INVALID_TITLE')
    title = _public_text(title).strip()
    if not title:
        raise ValueError('COLLECTION_INVALID_TITLE')
    _rows(queue, job_ids)  # Reject unregistered jobs before creating state.
    root = core.safe_path(queue / 'collections', queue)
    root.mkdir(exist_ok=True, mode=0o700)
    collection = root / secrets.token_hex(16)
    collection.mkdir(mode=0o700)
    core.write_new(collection / 'selection.json', {'schema': SCHEMA, 'id': collection.name,
                   'title': _public_text(title), 'job_ids': job_ids, 'created_at': batch.now()})
    refresh(collection, stopped=stopped)
    return collection


def refresh(collection, stopped=None):
    collection, queue, selected = _collection(collection)
    with _lock(collection), batch.worker_lock(queue):
        new = core.allocate_run(collection / 'indexes')
        entries, sources, bodies, total = [], {}, {}, 0
        locator_total = 0
        try:
            rows = _rows(queue, selected['job_ids'])
            artifact_total = 0
            for row, attempt in rows:
                if row['state'] in ('completed','reused'):
                    from .result_sources import declared_run
                    run = declared_run(queue,row,attempt)
                    if run:
                        artifact_total += _budget(run, _json(run / 'results/manifest.json', run))
                        if artifact_total > MAX_ARTIFACT_BYTES:
                            raise ValueError('COLLECTION_ARTIFACT_LIMIT')
            for row, attempt in rows:
                if stopped and stopped():
                    raise ValueError('COLLECTION_CANCELLED')
                entry, source, body = _entry(queue, row, attempt)
                mapping = source.get('locator_map', {})
                count = len(mapping.get('locators', []))
                if locator_total + count > MAX_COLLECTION_LOCATORS:
                    mapping.update(locators=[],reason='LOCATOR_COLLECTION_LIMIT · 모음 위치 한도로 문서 전체를 제공합니다.')
                    entry.update(location_scope='document',location_count=0,location_reason=mapping['reason'])
                else:
                    locator_total += count
                total += len(body.encode())
                if total > MAX_TOTAL_BODY_BYTES:
                    raise ValueError('COLLECTION_TOTAL_BODY_LIMIT')
                entries.append(entry)
                sources[row['id']], bodies[row['id']] = source, body
            if stopped and stopped():
                raise ValueError('COLLECTION_CANCELLED')
            snapshot = {'schema': SCHEMA, 'id': selected['id'], 'title': selected['title'],
                        'index_version': INDEX_VERSION, 'implementation_sha256': _implementation(),
                        'created_at': batch.now(), 'documents': entries}
            for name, value in [('catalog.json', snapshot), ('sources.local.json', sources), ('text.local.json', bodies)]:
                data = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
                if len(data) > MAX_RECORD_BYTES:
                    raise ValueError('COLLECTION_RECORD_LIMIT')
                core.write_new(new / name, data)
            # Receipt last: interrupted/failed generations never replace a valid index.
            core.write_new(new / 'committed.json', {'schema': SCHEMA, 'files': [
                {'path': name, 'sha256': core.digest(new / name)}
                for name in ('catalog.json', 'sources.local.json', 'text.local.json')]})
        except Exception as exc:
            core.write_new(new / 'failure.json', {'error': batch.safe_error(exc), 'created_at': batch.now()})
            raise
    return status(collection)


def _snapshot(collection):
    root = core.safe_path(collection / 'indexes', collection)
    candidates = []
    if root.is_dir():
        for child in root.iterdir():
            if RUN.fullmatch(child.name) and (child / 'committed.json').is_file():
                candidates.append(child)
                if len(candidates) > 10000:
                    raise ValueError('COLLECTION_GENERATION_LIMIT')
    if not candidates:
        raise ValueError('COLLECTION_INDEX_UNAVAILABLE')
    latest = max(candidates, key=lambda p: int(p.name[4:]))
    commit = _json(latest / 'committed.json', collection, 8192)
    if {x['path'] for x in commit['files']} != {'catalog.json', 'sources.local.json', 'text.local.json'}:
        raise ValueError('COLLECTION_INDEX_CHANGED')
    values = {}
    for item in commit['files']:
        path = core.safe_path(latest / item['path'], collection)
        if path.stat().st_size > MAX_RECORD_BYTES:
            raise ValueError('COLLECTION_INDEX_CHANGED')
        data = path.read_bytes()
        if len(data) > MAX_RECORD_BYTES or hashlib.sha256(data).hexdigest() != item['sha256']:
            raise ValueError('COLLECTION_INDEX_CHANGED')
        values[item['path']] = json.loads(data)
    catalog, sources, bodies = (values[n] for n in ('catalog.json', 'sources.local.json', 'text.local.json'))
    if catalog.get('index_version') != INDEX_VERSION or catalog.get('implementation_sha256') != _implementation():
        raise ValueError('COLLECTION_INDEX_VERSION_CHANGED')
    return latest, catalog, sources, bodies


def _validate(collection):
    collection, queue, selected = _collection(collection)
    latest, catalog, sources, bodies = _snapshot(collection)
    current = {row['id']: (row, attempt) for row, attempt in _rows(queue, selected['job_ids'])}
    scope = flow._queue_scope(queue)
    if [d['document_id'] for d in catalog['documents']] != selected['job_ids']:
        raise ValueError('COLLECTION_INDEX_CHANGED')
    artifact_total = 0
    for entry in catalog['documents']:
        row, attempt = current[entry['document_id']]
        saved = sources[entry['document_id']]
        stale = row['last_attempt'] != saved['attempt_id'] or row['state'] != saved['job_state']
        try:
            stale = stale or _name_info(row, Path(saved['run']) if saved['run'] else None)[1] != saved['name_signature']
        except (OSError, ValueError, KeyError, TypeError):
            stale = True
        if saved['run'] and not stale:
            try:
                from .result_sources import resolve
                resolved = resolve(queue,row,attempt)
                if not resolved:
                    raise ValueError('COLLECTION_RESULT_CHANGED')
                run,manifest = resolved['run'],resolved['manifest']
                artifact_total += _budget(run, manifest)
                if artifact_total > MAX_ARTIFACT_BYTES:
                    raise ValueError('COLLECTION_ARTIFACT_LIMIT')
                stale = (str(run) != saved['run'] or core.digest(run / 'results/manifest.json') != saved['manifest_sha256']
                         or resolved['identity'] != saved.get('result_binding'))
            except (OSError, ValueError, KeyError, TypeError):
                stale = True
        if stale:
            entry['index_state'] = 'stale'
            entry['conversion_state'] = 'result_changed'
            bodies[entry['document_id']] = ''
            saved['locator_map'] = {'locators': [], 'reason':'변경·누락된 결과에는 이전 위치를 제공하지 않습니다.'}
            entry.update(location_scope='document',location_count=0,location_reason=saved['locator_map']['reason'])
        for profile in bundles.PROFILES:
            receipt = flow._latest_receipt(queue, row['id'], row['last_attempt'], profile) if row['last_attempt'] else None
            entry['bundle_exports'][profile] = {'status': flow._public_receipt(scope, receipt)['status'] if scope else 'not_requested'}
    catalog['state'] = 'stale' if any(d['index_state'] == 'stale' for d in catalog['documents']) else 'ready'
    catalog['warnings'] = WARNINGS
    catalog['index_generation'] = latest.name
    return collection, queue, catalog, sources, bodies


def status(collection):
    collection, _, selected = _collection(collection)
    try:
        _, _, catalog, _, _ = _validate(collection)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        catalog = {'id': selected['id'], 'title': selected['title'], 'index_version': INDEX_VERSION,
                   'state': 'index_error', 'error': batch.safe_error(exc), 'documents': [], 'warnings': WARNINGS}
    catalog['exports'] = _exports(collection)
    return catalog


def list_collections(queue):
    queue = _queue(queue)
    root = core.safe_path(queue / 'collections', queue)
    if not root.exists():
        return []
    found = []
    for child in sorted(root.iterdir()):
        if ID.fullmatch(child.name):
            value = status(child)
            found.append({k: value[k] for k in ('id', 'title', 'state', 'index_version')})
            if len(found) >= 1000:
                break
    return found


def _normalized(value, offsets=False):
    # Cluster decomposed Hangul/combining marks; keep a map to the original text
    # so the excerpt is original display text, not a normalized rewrite.
    output, mapping, i = [], [], 0
    def lead(c):
        return '\u1100' <= c <= '\u115f' or '\ua960' <= c <= '\ua97f'
    def vowel(c):
        return '\u1160' <= c <= '\u11a7' or '\ud7b0' <= c <= '\ud7c6'
    def tail(c):
        return '\u11a8' <= c <= '\u11ff' or '\ud7cb' <= c <= '\ud7ff'
    while i < len(value):
        start = i
        i += 1
        if lead(value[start]) and i < len(value) and vowel(value[i]):
            i += 1
            if i < len(value) and tail(value[i]):
                i += 1
        while i < len(value) and unicodedata.combining(value[i]):
            i += 1
        for char in unicodedata.normalize('NFKC', value[start:i]).casefold():
            if char.isspace():
                if not output or output[-1] == ' ':
                    continue
                char = ' '
            output.append(char)
            if offsets:
                mapping.append((start, i))
    return (''.join(output), mapping) if offsets else ''.join(output)


def _excerpt(text, terms):
    normalized, offsets = _normalized(text, offsets=True)
    ranges = []
    for term in terms:
        start = 0
        while len(ranges) < 32:
            position = normalized.find(term, start)
            if position < 0 or not term:
                break
            ranges.append([offsets[position][0], offsets[position+len(term)-1][1]])
            start = position+len(term)
    ranges = sorted({tuple(pair) for pair in ranges})
    start = max(0, (ranges[0][0] if ranges else 0)-70)
    excerpt = text[start:start+MAX_EXCERPT]
    shown = [[max(a,start)-start,min(b,start+len(excerpt))-start] for a,b in ranges
             if a < start+len(excerpt) and b > start]
    return excerpt, shown, [list(pair) for pair in ranges]


def search(collection, query='', *, title='', format='', state='', limit=20, match='keyword', semantic_jobs=None, cancelled=None):
    for value in (query, title, format, state):
        if not isinstance(value, str) or len(value) > MAX_QUERY or any(ord(c) < 32 and not c.isspace() for c in value):
            raise ValueError('COLLECTION_QUERY_LIMIT')
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_RESULTS:
        raise ValueError('COLLECTION_RESULT_LIMIT')
    if match == 'similar':
        from .retrieval_guardian import ManagedSearch, Control
        def load():
            _,_,catalog,sources,bodies=_validate(collection)
            return catalog,sources,bodies
        request=ManagedSearch(collection,load,query,title=title,format=format,state=state,limit=limit)
        return semantic_jobs.start(request) if semantic_jobs is not None else request.run(cancelled or Control())
    _, _, catalog, sources, bodies = _validate(collection)
    return search_catalog(catalog, sources, bodies, query, title=title, format=format, state=state, limit=limit, match=match)


def search_catalog(catalog, sources, bodies, query='', *, title='', format='', state='', limit=20, match='keyword'):
    """Shared bounded AND search of verified catalogs; callers validate sources."""
    for value in (query, title, format, state):
        if not isinstance(value, str) or len(value) > MAX_QUERY or any(ord(c) < 32 and not c.isspace() for c in value):
            raise ValueError('COLLECTION_QUERY_LIMIT')
    if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
        raise ValueError('COLLECTION_RESULT_LIMIT')
    if not isinstance(match, str) or match not in {'keyword', 'exact'}:
        raise ValueError('COLLECTION_SEARCH_MODE')
    exact = _normalized(query).strip() if match == 'exact' else None
    if exact == '':
        raise ValueError('COLLECTION_EXACT_QUERY_REQUIRED')
    terms = _normalized(query).split() if exact is None else []
    results, matches, hit_count, omitted = [], 0, 0, 0
    matched_ids = []
    for entry in catalog['documents']:
        if title and _normalized(title) not in _normalized(entry['title']+'\n'+entry['original_filename']):
            continue
        if format and format != entry['detected_format']:
            continue
        if state and state not in (entry['conversion_state'], entry['quality_status'], entry['index_state']):
            continue
        if exact is not None and not any(exact == _normalized(entry.get(key, '')).strip()
                                         for key in ('document_id', 'member_id', 'original_filename')):
            continue
        body = bodies[entry['document_id']]
        haystack = _normalized(entry['title'] + '\n' + entry['original_filename'] + '\n' + body)
        if not all(term in haystack for term in terms):
            continue
        matches += 1
        matched_ids.append(entry['document_id'])
        mapping = sources[entry['document_id']].get('locator_map', {})
        locations = []
        if terms and entry['index_state'] == 'indexed':
            for locator in mapping.get('locators', []):
                start, end = locator['body_range']
                text = body[start:end]
                normalized = _normalized(text)
                if all(term in normalized for term in terms):
                    locations.append((locator,text))
        if locations:
            hit_count += len(locations)
            omitted += max(0,len(locations)-MAX_DOCUMENT_HITS)
            for locator,text in locations[:MAX_DOCUMENT_HITS]:
                if len(results) >= limit:
                    omitted += 1
                    continue
                excerpt, shown, ranges = _excerpt(text,terms)
                results.append({**entry,'locator':locator,'location_label':locator['label'],'excerpt':excerpt,
                    'excerpt_ranges':shown,'match_ranges':[[a+locator['body_range'][0],b+locator['body_range'][0]] for a,b in ranges],
                    'body_available':True,'match_scope':'location','fallback_reason':None})
        else:
            hit_count += 1
            if len(results) >= limit:
                omitted += 1
                continue
            excerpt, shown, ranges = _excerpt(body,terms)
            normalized = _normalized(body)
            reason = (mapping.get('reason') or entry.get('location_reason') or '구조 위치 근거가 없습니다.')
            if mapping.get('locators') and terms:
                reason = ('문서 내 분산 일치: 모든 검색어가 한 위치에 함께 있지는 않습니다.'
                          if all(t in normalized for t in terms) else '제목·파일명과 본문의 문서 단위 일치입니다.')
            results.append({**entry,'locator':None,'location_label':'문서 전체','excerpt':excerpt,
                'excerpt_ranges':shown,'match_ranges':ranges,'body_available':bool(body),
                'match_scope':('exact_metadata' if exact is not None else
                               'body' if terms and any(t in normalized for t in terms) else 'metadata'),
                'fallback_reason':reason})
    return {'id':catalog['id'],'state':catalog['state'],'index_version':INDEX_VERSION,'search_mode':match,'results':results,
            'matched_document_ids':matched_ids,
            'matched_count':matches,'document_count':matches,'hit_count':hit_count,'returned_hit_count':len(results),
            'truncated':bool(omitted),'omitted_hit_count':omitted,'document_hit_limit':MAX_DOCUMENT_HITS,
            'stale_count':sum(d['index_state']=='stale' for d in catalog['documents']),'warnings':WARNINGS}


def resolve_location(collection, document_id, locator_id, *, profile='default', assets=None, image_paths=None, result_sha256=None):
    collection, _, catalog, sources, bodies = _validate(collection)
    _ids([document_id])
    entry = next((d for d in catalog['documents'] if d['document_id']==document_id),None)
    if entry is None:
        raise ValueError('COLLECTION_UNKNOWN_DOCUMENT')
    if entry['index_state'] != 'indexed':
        return {'status':'document_fallback','reason':entry.get('location_reason') or '결과가 변경되거나 본문 위치가 없습니다.',
                'node_paths':[],'node_ranges':[]}
    run = Path(sources[document_id]['run'])
    manifest = _json(run/'results/manifest.json',run)
    return locators.navigation(run,manifest,document_id,bodies[document_id],locator_id,
             profile=profile,assets=assets or {},image_paths=image_paths or set(),result_sha256=result_sha256)


def _destination(queue, destination):
    destination = paths.directory_path(destination)
    scope = flow._queue_scope(queue)
    if scope and destination.resolve() == Path(scope['output_root']).resolve():
        return paths.allocate_export(scope)
    destination = core.safe_path(destination, core.PROJECT)
    if scope and paths._overlap(destination, Path(scope['input_root'])):
        raise ValueError('INPUT_OUTPUT_OVERLAP')
    if scope and paths._overlap(destination, Path(scope['state_root'])):
        raise ValueError('OUTPUT_STATE_OVERLAP')
    # Export cannot land inside the result/queue tree it is packaging.
    if paths._overlap(destination, queue):
        raise ValueError('COLLECTION_OUTPUT_OVERLAP')
    return core.allocate_run(destination)


def validate_contents(contents):
    if not isinstance(contents, str) or contents not in {'compact', 'reading', 'full'}:
        raise ValueError('COLLECTION_INVALID_CONTENTS')
    return contents


def reading_files(files, metadata):
    """Project a fully validated bundle; original/complete bundles stay untouched."""
    note = metadata['reading_note']
    text = files[note].decode()
    footer = '\n\n---\n\n[자료와 한계](<자료와%20한계.md>) · [보존된 원출력](<source.md>)\n'
    if not text.endswith(footer):
        raise ValueError('COLLECTION_READING_NOTE_CONTRACT')
    text = text[:-len(footer)] + '\n\n---\n\n[자료와 한계](<자료와%20한계.md>)\n'
    selected = {note: text.encode(), '검토와 품질 안내.md': files['검토와 품질 안내.md']}
    # Resolve only dependencies of the note, in the verified bundle namespace.
    # Linked Markdown uses its own parent folder; code literals are inactive.
    from markdown_it import MarkdownIt
    from html.parser import HTMLParser
    from urllib.parse import urlsplit, unquote
    import posixpath
    class Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.paths = []
        def handle_starttag(self, tag, attrs):
            if tag == 'a':
                self.paths.extend(v for k, v in attrs if k == 'href' and v)
    pending = [(note, text)]
    visited = {note, '자료와 한계.md', '검토와 품질 안내.md'}
    while pending:
        current, body = pending.pop()
        visible = obsidian_export.visible_markup(obsidian_export.reference_images(body))
        parser = Links()
        parser.feed(visible)
        links = parser.paths + bundles.image_references(visible)
        for token in MarkdownIt('commonmark', {'html': True}).parse(body):
            links.extend(child.attrGet('href') for child in token.children or [] if child.type == 'link_open')
        for reference in links:
            url = urlsplit(reference)
            if url.scheme or url.netloc or not url.path:
                continue
            raw = unquote(url.path)
            if raw.startswith('/') or '\\' in raw or url.query:
                raise ValueError('BUNDLE_INVALID_ASSET_PATH')
            name = bundles.local_asset_path(posixpath.normpath(posixpath.join(posixpath.dirname(current), raw)))
            if name in visited:
                continue
            if name not in files:
                raise ValueError('BUNDLE_LINK_ASSET_MISSING')
            visited.add(name)
            selected[name] = files[name]
            if name.endswith('.md'):
                pending.append((name, files[name].decode()))
    selected['자료와 한계.md'] = (
        '# 자료와 한계\n\n[읽기 노트](<' + quote(note, safe='.-_') +
        '>) · [검토와 품질 안내](<검토와%20품질%20안내.md>)\n\n'
        '간소한 Obsidian 모음입니다. 읽기 노트와 본문에 사용된 이미지, 짧은 출처·품질 안내를 포함합니다. 본문이 직접 연결한 자료도 함께 보존합니다. '
        '본문·숫자·표를 요약하거나 고치지 않았습니다. 이미지 속 미추출 내용은 검색되지 않습니다.\n\n'
        '원출력과 비교본·상세 근거는 제품 안에 그대로 보존됩니다. 필요하면 전체 자료 포함으로 새 내보내기를 하세요. '
        '간소 번들의 위치 이동은 문서 전체로 제공됩니다. 원본 확인이 필요한 부분은 품질 안내를 보세요.\n\n'
        '노트와 자산 폴더 전체를 함께 옮기세요. 실제 Obsidian 표시와 사용자 수용성은 별도 확인입니다.\n'
    ).encode()
    return selected


def full_comparison_links(files, metadata):
    """Relocate active local links of the exact comparison copy, without edits.

    Copies come only from the validated bundle namespace; existing bounded
    collision/hash checks also apply to these non-image source dependencies.
    """
    name = 'extracted/source.original.md'
    if name not in files:
        return
    from markdown_it import MarkdownIt
    from urllib.parse import urlsplit
    from html.parser import HTMLParser
    original = files[name]
    visible = obsidian_export.visible_markup(obsidian_export.reference_images(original.decode()))
    class Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.paths = []
        def handle_starttag(self, tag, attrs):
            if tag == 'a':
                self.paths.extend(v for k, v in attrs if k == 'href' and v)
    parser = Links()
    parser.feed(visible)
    references = parser.paths + list(bundles.image_references(visible))
    for token in MarkdownIt('commonmark', {'html': True}).parse(original.decode()):
        references.extend(child.attrGet('href') for child in token.children or [] if child.type == 'link_open')
    local = set()
    for reference in references:
        url = urlsplit(reference)
        if url.scheme or url.netloc or not url.path:
            continue
        if url.query:
            raise ValueError('BUNDLE_INVALID_ASSET_PATH')
        local.add(bundles.local_asset_path(url.path))
    aliases = bundles.comparison_assets(files, original, sorted(local))
    metadata.setdefault('export_adjustments', {})['comparison_asset_copies'] = aliases
    metadata['files'] = [{'path': n, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)}
                         for n, b in files.items() if n != 'BUNDLE.json']
    files['BUNDLE.json'] = (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode()


def export_document(entry, source, *, contents='full'):
    """Collect one unchanged Obsidian bundle plus its existing locator layer."""
    doc = dict(entry)
    run = Path(source['run'])
    folder, files, metadata = bundles.collect(run, profile='obsidian')
    mapping = source.get('locator_map', {'version':locators.VERSION,'locators':[],'reason':'구조 근거가 없습니다.'})
    locations = []
    validate_contents(contents)
    if contents == 'full':
        full_comparison_links(files, metadata)
    if contents == 'reading':
        files = reading_files(files, metadata)
    if contents == 'compact':
        from .note_package import project
        files, _ = project(files, {**metadata, 'profile': 'obsidian'})
    if contents == 'full' and mapping['locators']:
        files['위치로 읽기.md'] = locators.export_layer(mapping, files['source.md'].decode())
        guidance = '# 위치 근거\n\n[기존 읽기 노트](<' + quote(metadata['reading_note'],safe='.-_') + '>) · [보존된 원출력](<source.md>) · [위치 목록 근거](<LOCATORS.json>)\n\n'
        guidance += '위치는 저장된 구조와 읽기본문의 대응입니다. 내용 정확성 승인이 아니며 OCR 숫자는 원본과 대조하세요. Obsidian 앱의 앵커 동작은 미검증입니다.\n\n'
        for locator in mapping['locators']:
            target = '위치로 읽기.md#loc-' + locator['id']
            guidance += '- [' + _literal(locator['label']) + '](<' + quote(target,safe='.-_#') + '>)\n'
            locations.append({'id':locator['id'],'kind':locator['kind'],'label':locator['label'],'target':target})
        files['위치 근거.md'] = guidance.encode()
        files['LOCATORS.json'] = (json.dumps(mapping,ensure_ascii=False,indent=2)+'\n').encode()
        if entry['detected_format']=='pptx':
            projection = {'mapping_version':locators.VERSION,'source_artifact':'source.json',
                'source_artifact_sha256':next(x['sha256'] for x in mapping['locators'][0]['evidence'] if x['path']=='source.json'),
                'source_artifact_in_public_bundle':False,
                'validation_method':'whole canonical render equals preserved source.md; ordered slide block ranges',
                'slides':[{'structure_id':x['structure_id'],'source_range':x['source_range'],
                           'body_range':x['body_range'],'label':x['label']} for x in mapping['locators']]}
            files['LOCATION-EVIDENCE.json'] = (json.dumps(projection,ensure_ascii=False,indent=2)+'\n').encode()
    # IDs separate distinct sources even if source bytes/title match.
    relative = 'documents/' + entry['document_id'] + '-' + folder
    doc.update(reading_note=relative + '/' + metadata['reading_note'],
               source_markdown=relative + '/source.md' if contents == 'full' else None, provenance=relative + '/' + (metadata['reading_note'] if contents == 'compact' else '자료와 한계.md'),
               bundle_manifest=relative + '/BUNDLE.json' if contents == 'full' else None, export_state='exported',
               export_contents=contents,
               locations=[{**v,'target':relative+'/'+v['target']} for v in locations],
               location_provenance=relative+'/위치 근거.md' if locations else None)
    return doc, {relative + '/' + name: content for name, content in files.items()}


def export(collection, destination, stopped=None, *, contents='full'):
    validate_contents(contents)
    collection, queue, _ = _collection(collection)
    with _lock(collection), batch.worker_lock(queue):
        _, _, catalog, sources, _ = _validate(collection)
        if catalog['state'] != 'ready':
            raise ValueError('COLLECTION_STALE')
        new = _destination(queue, destination)
        try:
            estimated = sum(_budget(Path(s['run']), _json(Path(s['run']) / 'results/manifest.json', Path(s['run'])))
                            for s in sources.values() if s['run'] and s['manifest_sha256'])
            if estimated > MAX_ARTIFACT_BYTES:
                raise ValueError('COLLECTION_EXPORT_LIMIT')
            prefix = obsidian_export.safe_filename(catalog['title'], collection.name)
            all_files, docs, total = {}, [], 0
            for entry in catalog['documents']:
                if stopped and stopped():
                    raise ValueError('COLLECTION_CANCELLED')
                doc = dict(entry)
                if entry['index_state'] not in {'indexed', 'body_limit', 'empty_text'}:
                    doc.update(reading_note=None, export_state='not_exported_no_body')
                    docs.append(doc)
                    continue
                doc, files = export_document(entry, sources[entry['document_id']], contents=contents)
                for name, content in files.items():
                    total += len(content)
                    if total > MAX_ARTIFACT_BYTES or len(all_files) >= MAX_FILES:
                        raise ValueError('COLLECTION_EXPORT_LIMIT')
                    all_files[name] = content
                docs.append(doc)
            if stopped and stopped():
                raise ValueError('COLLECTION_CANCELLED')
            index = '# ' + _literal(catalog['title']) + '\n\n[출처와 사용 안내](<출처와%20사용%20안내.md>)\n\n'
            for doc in docs:
                label = _literal(doc['title'])
                if doc['reading_note']:
                    label = '[' + label + '](<' + quote(doc['reading_note'], safe='/.-_') + '>)'
                index += ('- ' + label + ' — ' + _literal(doc['original_filename']) + ' · ' + _literal(doc['detected_format'])
                          + ' · 변환 ' + _literal(doc['conversion_state']) + ' · 품질 ' + _literal(doc['quality_status']) + '\n')
                if doc['reading_note']:
                    index += '  [문서 출처·한계](<' + quote(doc['provenance'], safe='/.-_') + '>)\n'
                if doc.get('location_provenance'):
                    index += '  [검증된 위치 목록](<' + quote(doc['location_provenance'],safe='/.-_') + '>)\n'
                if doc['review_reasons'] or doc['support_limits']:
                    index += '  주의: ' + '; '.join(_literal(v) for v in (doc['review_reasons'] + doc['support_limits'])[:4]) + '\n'
                if not doc['reading_note']:
                    index += '  본문 없는 상태 항목이며 성공 문서로 내보내지 않았습니다.\n'
            guidance = ('# 출처와 사용 안내\n\n[문서 목록](<문서%20목록.md>) · [기계 판독 목록](<CATALOG.json>)\n\n'
                        '명시적으로 선택한 한 작업의 결과만 포함했습니다. 재변환·OCR·요약·분류를 실행하지 않았습니다.\n'
                        '문서별 폴더 전체와 자산을 함께 이동하거나 ZIP 전체를 풀어 사용하세요.\n'
                        + '\n'.join(WARNINGS) + '\n\n'
                        '품질 상태·실자료/합성 검증·지원 제한은 원결과를 유지합니다. needs_review는 승인으로 바뀌지 않습니다.\n'
                        '공개 목록은 파일명·실제 형식·엔진·원변환 시각·품질·결과 지문과 상대 링크를 포함합니다. '
                        '홈 경로·private source.local.json·실행 로그·검색 DB는 넣지 않습니다. 원본문 자체의 민감 내용은 자동 가리지 않습니다.\n'
                        'Obsidian 실제 앱 표시와 사용자 수용성은 별도 검증입니다.\n')
            all_files['문서 목록.md'] = index.encode()
            all_files['출처와 사용 안내.md'] = guidance.encode()
            public = {'schema': SCHEMA, 'id': catalog['id'], 'title': catalog['title'],
                      'index_version': INDEX_VERSION, 'index_sha256': core.digest(_snapshot(collection)[0] / 'catalog.json'),
                      'created_at': batch.now(), 'profile': 'obsidian', 'contents': contents, 'documents': docs, 'warnings': WARNINGS,
                      'files': [{'path': n, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)} for n, b in all_files.items()]}
            all_files['CATALOG.json'] = (json.dumps(public, ensure_ascii=False, indent=2) + '\n').encode()
            if len(all_files) > MAX_FILES or sum(map(len, all_files.values())) > MAX_ARTIFACT_BYTES:
                raise ValueError('COLLECTION_EXPORT_LIMIT')
            folder = new / prefix
            folder.mkdir(mode=0o700)
            for name, content in all_files.items():
                if stopped and stopped():
                    raise ValueError('COLLECTION_CANCELLED')
                target = core.safe_path(folder / bundles.local_asset_path(name), folder)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                core.write_new(target, content)
            name, zipped = bundles._archive_files(prefix, all_files)
            if stopped and stopped():
                raise ValueError('COLLECTION_CANCELLED')
            core.write_new(new / name, zipped)
            artifacts = [{'path': p.relative_to(new).as_posix(), 'sha256': core.digest(p)} for p in sorted(new.rglob('*')) if p.is_file()]
            registry = core.allocate_run(collection / 'exports')
            receipt = {'status': 'exported', 'export_id': registry.name, 'collection_id': collection.name,
                       'contents': contents,
                       'folder': prefix, 'zip': name, 'index_sha256': public['index_sha256'], 'artifacts': artifacts}
            core.write_new(new / 'export.json', receipt)
            core.write_new(registry / 'receipt.local.json', {**receipt, 'export_run': str(new)})
        except Exception as exc:
            core.write_new(new / 'failure.json', {'status': 'failed', 'error': batch.safe_error(exc)})
            raise
    return new


def _exports(collection):
    root = core.safe_path(collection / 'exports', collection)
    found = []
    if root.is_dir():
        for directory in sorted(root.iterdir()):
            if RUN.fullmatch(directory.name) and (directory / 'receipt.local.json').is_file():
                value = _json(directory / 'receipt.local.json', collection)
                item = {**{k: value[k] for k in ('export_id', 'folder', 'zip')}, 'status': 'exported'}
                try:
                    verified_export(collection, value['export_id'])
                except (OSError, ValueError, KeyError, TypeError):
                    item.update(status='changed', error='COLLECTION_EXPORT_CHANGED')
                found.append(item)
    return found


def verified_export(collection, export_id):
    collection, queue, _ = _collection(collection)
    if not isinstance(export_id, str) or not RUN.fullmatch(export_id):
        raise ValueError('COLLECTION_INVALID_EXPORT_ID')
    root = core.safe_path(collection / 'exports', collection)
    candidates = []
    if root.is_dir():
        for directory in sorted(root.iterdir(), reverse=True):
            if RUN.fullmatch(directory.name) and (directory / 'receipt.local.json').is_file():
                value = _json(directory / 'receipt.local.json', collection)
                if value['export_id'] == export_id:
                    candidates.append(value)
    if not candidates:
        raise ValueError('COLLECTION_EXPORT_NOT_FOUND')
    value = candidates[0]
    destination = Path(value['export_run'])
    scope = flow._queue_scope(queue)
    parent = paths.directory_path(destination.parent)
    if scope and parent.resolve() == Path(scope['output_root']).resolve():
        if paths._identity(parent) != scope['root_identities']['output']:
            raise ValueError('COLLECTION_EXPORT_CHANGED')
    else:
        core.safe_path(parent, core.PROJECT)
    destination = core.safe_path(destination, parent)
    receipt = _json(destination / 'export.json', destination)
    if receipt != {k: v for k, v in value.items() if k != 'export_run'}:
        raise ValueError('COLLECTION_EXPORT_CHANGED')
    expected = {a['path'] for a in value['artifacts']} | {'export.json'}
    if len(expected) > MAX_FILES + 4:
        raise ValueError('COLLECTION_EXPORT_LIMIT')
    actual = {p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()}
    if expected != actual:
        raise ValueError('COLLECTION_EXPORT_CHANGED')
    total = 0
    for artifact in value['artifacts']:
        path = core.safe_path(destination / bundles.local_asset_path(artifact['path']), destination)
        total += path.stat().st_size
        if total > MAX_EXPORT_BYTES:
            raise ValueError('COLLECTION_EXPORT_LIMIT')
    for artifact in value['artifacts']:
        path = core.safe_path(destination / bundles.local_asset_path(artifact['path']), destination)
        if core.digest(path) != artifact['sha256']:
            raise ValueError('COLLECTION_EXPORT_CHANGED')
    path = core.safe_path(destination / bundles.local_asset_path(value['zip']), destination)
    return path.name, path


def main():
    parser = argparse.ArgumentParser(description='Explicit offline document collections, keyword search and Obsidian export')
    commands = parser.add_subparsers(dest='action', required=True)
    create_parser = commands.add_parser('create')
    create_parser.add_argument('queue', type=Path)
    create_parser.add_argument('--document-id', action='append', required=True)
    create_parser.add_argument('--title', default='문서 모음')
    list_parser = commands.add_parser('list')
    list_parser.add_argument('queue', type=Path)
    for action in ('status', 'refresh', 'search', 'export'):
        command = commands.add_parser(action)
        command.add_argument('collection', type=Path)
        if action == 'search':
            command.add_argument('query', nargs='?', default='')
            command.add_argument('--title', default='')
            command.add_argument('--format', default='')
            command.add_argument('--state', default='')
            command.add_argument('--limit', type=int, default=20)
            command.add_argument('--match', choices=('keyword', 'exact', 'similar'), default='keyword')
        if action == 'export':
            command.add_argument('--output-dir', type=Path, required=True)
            command.add_argument('--contents', choices=('compact', 'reading', 'full'), default='compact')
    args = parser.parse_args()
    stopped = [False]
    from .retrieval_guardian import Control
    search_control=Control()
    def stop(*_):
        stopped[0] = True
        search_control.set()
    signal.signal(signal.SIGINT, stop)
    try:
        if args.action == 'create':
            created = create(args.queue, args.document_id, args.title, stopped=lambda: stopped[0])
            value = {'collection': str(created), **status(created)}
        elif args.action == 'list':
            value = {'collections': list_collections(args.queue)}
        elif args.action == 'search':
            value = search(args.collection, args.query, title=args.title, format=args.format, state=args.state, limit=args.limit, match=args.match, cancelled=search_control)
        elif args.action == 'export':
            exported = export(args.collection, args.output_dir, stopped=lambda: stopped[0], contents=args.contents)
            value = {'export_run': str(exported), **_json(exported / 'export.json', exported)}
        elif args.action == 'refresh':
            value = refresh(args.collection, stopped=lambda: stopped[0])
        else:
            value = status(args.collection)
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return 130 if value.get('status')=='cancelled' else 2 if value.get('state') in {'stale', 'index_error'} or value.get('status')=='failed' else 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(json.dumps({'error': batch.safe_error(exc)}, ensure_ascii=False))
        return 130 if stopped[0] else 2


if __name__ == '__main__':
    raise SystemExit(main())
