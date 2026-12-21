"""Bounded local workspace views, immutable drafts and link-request text.

No converters, queues, authentication providers or remote transports are invoked.
Every user path uses the host's existing native/synthetic scope validator.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import unicodedata
import uuid

from .paths import directory_path, _overlap
from .markdown_privacy import directory_fd, read_file, relative

MAX_DOCUMENTS = 10000
MAX_SCAN_ENTRIES = 20000
MAX_MD_BYTES = 512 * 1024
MAX_MD_TOTAL = 8 * 1024 * 1024
MAX_STRUCTURE_DOCUMENTS = 500
MAX_DRAFT_BYTES = 1024 * 1024
ID = re.compile(r'[a-f0-9]{32}\Z')
DEFAULT_PURPOSE = '수업 준비 때 관련 근거를 빠르게 찾기'
DEFAULT_PERSPECTIVE = '주제·근거·적용 사례의 연결'
SCHEMA = 'omniforge.workspace-draft.v1'


def _keys(body, allowed):
    if not isinstance(body, dict) or set(body) - set(allowed):
        raise ValueError('WORKSPACE_FIELDS_INVALID')


def _text(value, limit=512):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError('WORKSPACE_TEXT_INVALID')
    return value.strip()


def _path(app, value, *, output=False, state=False):
    path = directory_path(value)
    if not state:
        path = directory_path(app._native_md_path(str(path), output=output))
        if _overlap(path, Path(app.root)):
            raise ValueError('WORKSPACE_STATE_OVERLAP')
    return path


def _name(value):
    return unicodedata.normalize('NFC', relative(value))


def _walk(root, recursive=True, *, include_directories=False, excluded_prefixes=(), limit=None):
    """Descriptor-relative walk: never follow swapped symlinks or hidden dirs."""
    found, visited = [], 0
    limit = limit or MAX_SCAN_ENTRIES
    def walk(fd, prefix):
        nonlocal visited
        for name in sorted(os.listdir(fd)):
            visited += 1
            if visited > limit:
                raise ValueError('WORKSPACE_SCAN_LIMIT')
            if name.startswith('.'):
                continue
            rel = prefix + name
            if any(rel == p or rel.startswith(p + '/') for p in excluded_prefixes):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                raise ValueError('WORKSPACE_SYMLINK_NOT_ALLOWED')
            if stat.S_ISDIR(info.st_mode):
                if include_directories:
                    found.append({'path': rel, 'is_directory': True})
                if recursive:
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        walk(child, rel + '/')
                    finally:
                        os.close(child)
            elif stat.S_ISREG(info.st_mode):
                found.append({'path': rel, 'bytes': info.st_size})
    fd = directory_fd(root)
    try:
        walk(fd, '')
    finally:
        os.close(fd)
    return found


def _catalog(app, library_id, generation=None):
    cfg = app.libraries.config(library_id)
    docs, offset, expected = [], 0, None
    while True:
        page = app.libraries.page(library_id, offset=offset, limit=100)
        if expected is None:
            expected = page['generation']
        if page['generation'] != expected or (generation is not None and generation != expected):
            raise ValueError('WORKSPACE_GENERATION_CHANGED')
        docs.extend(page['documents'])
        if page['total'] > MAX_DOCUMENTS or len(docs) > MAX_DOCUMENTS:
            raise ValueError('WORKSPACE_DOCUMENT_LIMIT')
        offset += len(page['documents'])
        if offset >= page['total']:
            break
        if not page['documents']:
            raise ValueError('WORKSPACE_CATALOG_CHANGED')
    return cfg, expected, docs


def _comparison(app, cfg, docs, compare, naming):
    _keys(compare, {'enabled', 'target_root', 'mode', 'mapping', 'naming', 'anonymization_mapping_id'})
    mode, mapping = compare.get('mode', 'stem'), compare.get('mapping', 'notes')
    if mode not in ('stem', 'full') or mapping not in ('notes', 'plain'):
        raise ValueError('WORKSPACE_COMPARE_INVALID')
    if naming not in ('plain', 'brand', 'date'):
        raise ValueError('WORKSPACE_NAMING_INVALID')
    target = _path(app, compare.get('target_root') or cfg['output_root'])
    if not target.is_dir():
        raise ValueError('WORKSPACE_TARGET_MISSING')
    source = _path(app, cfg['input_root'])
    if target == source:
        raise ValueError('WORKSPACE_COMPARE_SAME_ROOT')
    target_entries = _walk(target, include_directories=True)
    all_b = [r for r in target_entries if not r.get('is_directory')]
    b_dirs = {r['path'][3:] if mapping == 'notes' else r['path'] for r in target_entries
              if r.get('is_directory') and (mapping != 'notes' or r['path'].startswith('노트/'))}
    excluded = [str(target.relative_to(source))] if target.is_relative_to(source) else []
    source_dirs = [r['path'] for r in _walk(source, cfg.get('recursive', False), include_directories=True, excluded_prefixes=excluded)
                   if r.get('is_directory')]
    missing_folders = [{'path': folder, 'documents': sum(r['name'].startswith(folder + '/') for r in docs)}
                       for folder in source_dirs if folder not in b_dirs]
    mapped = [dict(r, relative=r['path'][3:]) for r in all_b if r['path'].startswith('노트/')] if mapping == 'notes' else [dict(r, relative=r['path']) for r in all_b]
    key = lambda p: _name(str(PurePosixPath(p).with_suffix('')) if mode == 'stem' else p)
    by_key = {}
    for row in mapped:
        by_key.setdefault(key(row['relative']), []).append(row)
    # Use the same filename escaping/length policy as actual publication.
    from .library_export import _output_names
    from .batch import now
    outputs = {}
    for row in docs:
        out = _output_names([], 'document.md', PurePosixPath(row['name']), cfg['id'], row['id'], '0'*64, 0, naming, now()[:10], '')[0]
        outputs[row['id']] = out if mapping == 'notes' else out[3:]
    output_counts = Counter(unicodedata.normalize('NFC', p).casefold() for p in outputs.values())
    b_paths = {unicodedata.normalize('NFC', r['path']).casefold() for r in all_b}
    anonymous = {}
    mapping_id = compare.get('anonymization_mapping_id', '')
    if mapping_id:
        from .note_operations import mapping_entries, origin_matches, same_directory
        entries = mapping_entries(app, mapping_id, target)
        renamed_counts = Counter(normalized for normalized in (unicodedata.normalize('NFC', e['renamed']).casefold() for e in entries))
        for entry in entries:
            mapped_source = entry['source'][3:] if mapping == 'notes' and entry['source'].startswith('노트/') else entry['source']
            entry['valid'] = entry['valid'] and renamed_counts[unicodedata.normalize('NFC', entry['renamed']).casefold()] == 1
            keys={key(mapped_source)}
            keys.update(key(origin['relative']) for origin in entry.get('origins',[]) if same_directory(Path(origin['root']),source))
            for lookup in keys:anonymous.setdefault(lookup, []).append(entry)
    for row in docs:
        matches = by_key.get(key(row['name']), [])
        output = outputs[row['id']]
        status, reason = 'missing', 'B_MISSING'
        if row.get('bytes') is None:
            status, reason = 'review', 'SOURCE_SIZE_UNKNOWN'
        elif row['bytes'] == 0:
            status, reason = 'review', 'SOURCE_EMPTY'
        elif output_counts[unicodedata.normalize('NFC', output).casefold()] > 1:
            status, reason = 'review', 'AMBIGUOUS_SOURCE_OUTPUT'
        elif mapping_id and key(row['name']) not in anonymous:
            status, reason = 'review', 'MAPPING_RECORD_MISSING'
        elif key(row['name']) in anonymous:
            entries = anonymous[key(row['name'])]
            if len(entries) != 1:
                status, reason = 'review', 'MAPPING_AMBIGUOUS'
            elif not entries[0]['valid']:
                status, reason = 'review', 'MAPPING_STALE'
            elif not origin_matches(app,entries[0],source,row['name']):
                status, reason = 'review', 'MAPPING_SOURCE_MISMATCH'
            else:
                status, reason = 'matched', 'LOCAL_MAPPING_VERIFIED'
                matches = [{'relative': entries[0]['renamed']}]
        elif len(matches) > 1:
            status, reason = 'review', 'AMBIGUOUS_B_NAME'
        elif matches and matches[0]['bytes'] == 0:
            status, reason = 'review', 'B_EMPTY'
        elif matches:
            status, reason = 'matched', 'NAME_MATCH_ONLY'
        elif unicodedata.normalize('NFC', output).casefold() in b_paths:
            status, reason = 'review', 'OUTPUT_PATH_EXISTS'
        row['comparison'] = {'status': status, 'reason': reason, 'output_relative': output,
                             'matches': [m['relative'] for m in matches[:5]], 'content_verified': False}
    return {'target_root': str(target), 'mode': mode, 'mapping': mapping,
            'output_layout': 'notes' if mapping == 'notes' else 'flat',
            'existing_files': len(all_b), 'missing_folders': missing_folders, 'anonymization_mapping_id': mapping_id,
            'name_match_is_conversion_proof': False}


def _quality(row):
    value = row.get('recorded_review_presentation') if row.get('metadata_only') else row.get('review_presentation')
    if isinstance(value, dict):
        assessment = value.get('assessment') or {}
        if assessment.get('body') == 'difference': return 'difference'
        if assessment.get('structure') in ('needs_review', 'difference'): return 'structure'
        if assessment.get('body') == 'checked': return 'checked'
    return 'unverified'


def _queue_rows(app, queue_id):
    """Read queue metadata once; artifact proofs stay on existing result APIs."""
    from .library import load_binding
    from . import convert as core
    from .review import present
    queue = app.queue(queue_id)
    binding = load_binding(queue, expected_queue_id=queue_id)
    db_path = core.safe_path(queue / 'queue.sqlite', queue)
    db = sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=1)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN')
        control = dict(db.execute('SELECT * FROM control WHERE id=1').fetchone())
        has_schedule = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='processing_schedule'").fetchone()
        join = ' JOIN processing_schedule s ON s.job_id=j.id' if has_schedule else ''
        order = 's.ordinal' if has_schedule else 'j.id'
        values = db.execute(f'''SELECT j.id,j.state,j.quality,j.error,j.last_attempt AS attempt_id,
            i.document_id,i.relative_path AS name,i.snapshot_json,i.export_json,
            (SELECT profile_json FROM attempts a WHERE a.id=j.last_attempt) AS recorded_profile,
            (SELECT COUNT(*) FROM attempts a WHERE a.job_id=j.id) AS attempts
            FROM jobs j JOIN library_items i ON i.job_id=j.id {join} ORDER BY {order} LIMIT ?''',
            (MAX_DOCUMENTS + 1,)).fetchall()
    finally:
        db.close()
    if len(values) > MAX_DOCUMENTS: raise ValueError('WORKSPACE_DOCUMENT_LIMIT')
    with app.lock:
        record = app.workers.get(queue_id)
        locked = app.locked_elsewhere(queue)
        active = bool(record and not record['done']) or locked
        worker = {'worker_active': active, 'cancel_pending': bool(record and record.get('cancel') and not record['done']),
                  'cleanup_pending': bool(record and record['done'] and locked), 'last_exit_code': record.get('exit') if record else None}
    rows = []
    for value in values:
        row = dict(value)
        snapshot = json.loads(row.pop('snapshot_json'))
        row['bytes'] = snapshot[2] if isinstance(snapshot, list) and len(snapshot) >= 3 and type(snapshot[2]) is int else None
        receipt = json.loads(row.pop('export_json') or 'null')
        profile = json.loads(row.pop('recorded_profile') or 'null')
        if row['state'] == 'running' and not active: row['state'] = 'interrupted'
        row.update(format=PurePosixPath(row['name']).suffix.lower().lstrip('.'), eligible=False,
                   metadata_only=True, metadata_notice='저장된 작업 목록 · 결과/품질 무결성은 열 때 재검증',
                   review_presentation=present(None, state=row['state']),
                   provenance={'verified': False, 'error': 'WORKSPACE_METADATA_ONLY'})
        row['chunk_progress_available'] = row['format'] == 'pdf' and bool(row['attempt_id'])
        if isinstance(profile, dict) and isinstance(profile.get('engine'), dict):
            row['recorded_engine'] = {key: str(profile['engine'][key])[:200] for key in ('name', 'version') if key in profile['engine']}
        if receipt:
            base = '/api/library-queues/' + queue_id + '/jobs/' + row['id']
            row.update(note_path=receipt.get('note_path'), result_url=base+'/result', download_md=base+'/note.md', download_zip=base+'/bundle.zip')
            row['recorded_quality'] = receipt.get('quality', {}).get('status', 'unknown')
            row['recorded_review_presentation'] = present(receipt.get('quality'), state='completed' if row['state'] == 'reused' else row['state'])
            recorded = _quality(row)
            row['recorded_quality_view'] = {'label': '기록: ' + {'checked': '본문 대조 통과', 'difference': '본문 차이 관측', 'structure': '구조 차이 관측', 'unverified': '확인 필요'}[recorded],
                                            'tone': {'checked': 'good', 'difference': 'bad', 'structure': 'warn', 'unverified': 'muted'}[recorded],
                                            'current_integrity_verified': False}
        rows.append(row)
    state = control['state']
    if state == 'running' and not active: state = 'interrupted'
    counts = dict(Counter(row['state'] for row in rows))
    summary = {**worker, 'id': queue_id, 'library_id': binding['library_id'], 'generation': binding['generation'],
               'state': state, 'counts': counts, 'total': len(rows), 'worker_generation': control.get('token'),
               'resume_allowed': not active and state in ('cancelled', 'interrupted'),
               'mode': binding['mode'], 'conversion_options': binding.get('conversion_options', {}),
               'naming': binding.get('naming', 'legacy'), 'processing_order': binding.get('processing_order', {}),
               'output_layout': binding.get('output_layout', 'notes'),
               'metadata_only': True}
    if state == 'stopped':
        from .lifecycle import stop_reason
        summary['protective_stop_reason'] = stop_reason(queue)
    return binding['config'], binding['generation'], rows, summary


def queue_progress(app, body):
    _keys(body, {'queue_id', 'job_id'})
    from . import convert as core
    from .library import load_binding
    queue = app.queue(body.get('queue_id'))
    load_binding(queue, expected_queue_id=body.get('queue_id'))
    identifier = body.get('job_id')
    if not isinstance(identifier, str) or not re.fullmatch(r'(?:PDF|DOC)[0-9]{6,}', identifier):
        raise ValueError('WORKSPACE_JOB_INVALID')
    db_path = core.safe_path(queue/'queue.sqlite', queue)
    db = sqlite3.connect(db_path.as_uri()+'?mode=ro', uri=True, timeout=1)
    try:
        row = db.execute('''SELECT a.run_path,i.relative_path FROM jobs j JOIN library_items i ON i.job_id=j.id
            LEFT JOIN attempts a ON a.id=j.last_attempt WHERE j.id=?''', (identifier,)).fetchone()
    finally: db.close()
    if not row: raise ValueError('WORKSPACE_JOB_MISSING')
    value = None
    if row[0] and PurePosixPath(row[1]).suffix.lower() == '.pdf':
        owner = core.safe_path(Path(row[0]), queue/'items'/identifier)
        record = json.loads(read_file(owner, 'started.json', 1024*1024))
        from .pdf_chunk_status import progress
        value = progress(owner.parent, conversion_key=record.get('conversion_key'))
    return {'chunk_progress': value, 'observational': True, 'quality_verified': False}


def _filter(rows, filters, sort, direction):
    _keys(filters, {'search', 'extensions', 'sizes', 'min_bytes', 'max_bytes', 'process', 'quality'})
    search = _text(filters.get('search', ''), 500).casefold()
    for field in ('extensions', 'sizes', 'process', 'quality'):
        values = filters.get(field, [])
        if not isinstance(values, list) or len(values) > 100 or any(not isinstance(x, str) for x in values):
            raise ValueError('WORKSPACE_FILTER_INVALID')
    for field in ('min_bytes', 'max_bytes'):
        if filters.get(field) not in (None, '') and (type(filters[field]) is not int or filters[field] < 0):
            raise ValueError('WORKSPACE_SIZE_FILTER_INVALID')
    def include(row):
        size = row.get('bytes')
        category = 'unknown' if size is None else 'zero' if size == 0 else 'positive'
        return (not search or search in row['name'].casefold()) and all(
            not filters.get(k) or value in filters[k] for k, value in (
                ('extensions', row.get('format')), ('sizes', category),
                ('process', row['process']), ('quality', row['quality_filter']))) and all(
            filters.get(k) in (None, '') or size is not None and (size >= filters[k] if k == 'min_bytes' else size <= filters[k])
            for k in ('min_bytes', 'max_bytes'))
    if sort not in ('name', 'size', 'process', 'quality') or direction not in ('asc', 'desc'):
        raise ValueError('WORKSPACE_SORT_INVALID')
    selected = [r for r in rows if include(r)]
    if sort == 'size':
        known = sorted((r for r in selected if r.get('bytes') is not None), key=lambda r: (r['bytes'], r['name']), reverse=direction == 'desc')
        return known + [r for r in selected if r.get('bytes') is None]
    field = {'name': 'name', 'process': 'process', 'quality': 'quality_filter'}[sort]
    return sorted(selected, key=lambda r: (str(r.get(field, '')), r['name']), reverse=direction == 'desc')


def documents(app, body):
    _keys(body, {'library_id', 'queue_id', 'generation', 'offset', 'limit', 'filters', 'sort', 'direction', 'compare', 'naming'})
    offset, limit = body.get('offset', 0), body.get('limit', 100)
    if type(offset) is not int or offset < 0 or type(limit) is not int or limit not in (100, 300, 500):
        raise ValueError('WORKSPACE_PAGE_INVALID')
    queue_summary = None
    if body.get('queue_id'):
        cfg, generation, rows, queue_summary = _queue_rows(app, body['queue_id'])
        library_id = queue_summary['library_id']
    else:
        library_id = body.get('library_id')
        cfg, generation, rows = _catalog(app, library_id, body.get('generation'))
        rows = [dict(r) for r in rows]
        for row in rows:
            row['eligible'] = row.get('bytes') is not None and row['bytes'] > 0
    comparison = None
    compare = body.get('compare')
    if compare is not None and not isinstance(compare, dict): raise ValueError('WORKSPACE_COMPARE_INVALID')
    if compare and compare.get('enabled', True):
        if queue_summary:
            raise ValueError('WORKSPACE_COMPARE_QUEUE_FORBIDDEN')
        comparison = _comparison(app, cfg, rows, compare, body.get('naming', compare.get('naming', 'plain')))
    for row in rows:
        row['process'] = row.get('state') or row.get('comparison', {}).get('status') or ('review' if not row['eligible'] else 'pending')
        row['quality_filter'] = _quality(row)
        if 'comparison' in row:
            row['eligible'] = row['eligible'] and row['comparison']['status'] == 'missing'
    filtered = _filter(rows, body.get('filters') or {}, body.get('sort', 'name'), body.get('direction', 'asc'))
    page = filtered[offset:offset + limit]
    return {'library_id': library_id, 'generation': generation, 'total': len(rows), 'filtered_total': len(filtered),
            'offset': offset, 'limit': limit, 'documents': page, 'items': page,
            'eligible_ids': [r['id'] for r in page if r['eligible']], 'comparison': comparison,
            'queue_summary': queue_summary, 'input_root': cfg['input_root'], 'output_root': cfg['output_root']}


def validate_missing_selection(app, library_id, generation, selected_ids, compare, *, naming='plain', output_layout='notes'):
    if not isinstance(selected_ids, list) or not selected_ids or len(selected_ids) > MAX_DOCUMENTS or any(not isinstance(x, str) or not ID.fullmatch(x) for x in selected_ids) or len(set(selected_ids)) != len(selected_ids):
        raise ValueError('WORKSPACE_SELECTION_INVALID')
    cfg, _, rows = _catalog(app, library_id, generation)
    target = _path(app, compare.get('target_root') or cfg['output_root'])
    if target != directory_path(cfg['output_root']):
        raise ValueError('WORKSPACE_COMPARE_OUTPUT_MISMATCH')
    result = _comparison(app, cfg, rows, compare, naming)
    if output_layout != result['output_layout']:
        raise ValueError('WORKSPACE_OUTPUT_LAYOUT_MISMATCH')
    eligible = {r['id'] for r in rows if r['comparison']['status'] == 'missing'}
    if not set(selected_ids) <= eligible:
        raise ValueError('WORKSPACE_SELECTION_NO_LONGER_MISSING')
    return list(selected_ids)


def _publish(root, name, value):
    """Atomic complete-file publication with exclusive destination creation."""
    data = (json.dumps(value, ensure_ascii=False, sort_keys=True) + '\n').encode()
    if len(data) > MAX_DRAFT_BYTES:
        raise ValueError('WORKSPACE_DRAFT_LIMIT')
    fd = directory_fd(root, create=True)
    temporary = '.workspace-pending-' + uuid.uuid4().hex
    try:
        out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.fsync(fd)
    finally:
        # Only our exclusively created staging name is cleaned, never a target.
        try: os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError: pass
        os.close(fd)


def _storage(app):
    return _path(app, Path(app.root) / 'workspace-tools', state=True)


def _preferences(app):
    root = _storage(app)
    default = str(root / 'drafts')
    if not root.exists():
        return {'default_folder': default}
    found = []
    for path in root.glob('preference-*.json'):
        value = json.loads(read_file(root, path.name, 8192))
        if set(value) != {'schema', 'created_at', 'default_folder'} or value['schema'] != 'omniforge.workspace-preference.v1':
            raise ValueError('WORKSPACE_PREFERENCE_INVALID')
        found.append(value)
        if len(found) > 1000:
            raise ValueError('WORKSPACE_PREFERENCE_LIMIT')
    return max(found, key=lambda v: v['created_at']) if found else {'default_folder': default}


def _draft_root(app, supplied=None):
    path = directory_path(supplied or _preferences(app)['default_folder'])
    default = _storage(app) / 'drafts'
    return _path(app, path, output=True, state=path == default)


def _settings(app, value):
    allowed = {'library_id', 'queue_id', 'selected_ids', 'input_root', 'output_root', 'recursive', 'naming', 'order', 'split_pdf', 'markdown_with_html', 'compare'}
    _keys(value, allowed)
    result = dict(value)
    for field in ('library_id', 'queue_id'):
        if field in result and (not isinstance(result[field], str) or not ID.fullmatch(result[field])):
            raise ValueError('WORKSPACE_ID_INVALID')
    ids = result.get('selected_ids', [])
    if not isinstance(ids, list) or len(ids) > MAX_DOCUMENTS or any(not isinstance(x, str) or not ID.fullmatch(x) for x in ids):
        raise ValueError('WORKSPACE_SELECTION_INVALID')
    for field in ('input_root', 'output_root'):
        if result.get(field):
            result[field] = str(_path(app, result[field], output=field == 'output_root'))
    for field in ('recursive', 'split_pdf', 'markdown_with_html'):
        if field in result and type(result[field]) is not bool:
            raise ValueError('WORKSPACE_OPTION_INVALID')
    for field, values in [('naming', ('plain', 'brand', 'date')), ('order', ('auto', 'list', 'engine', 'small', 'large', 'folder'))]:
        if field in result and result[field] not in values:
            raise ValueError('WORKSPACE_OPTION_INVALID')
    if 'compare' in result:
        if not isinstance(result['compare'], dict): raise ValueError('WORKSPACE_COMPARE_INVALID')
        c = dict(result['compare'])
        _keys(c, {'enabled', 'target_root', 'mode', 'mapping', 'anonymization_mapping_id'})
        if c.get('anonymization_mapping_id') and (not isinstance(c['anonymization_mapping_id'], str) or not ID.fullmatch(c['anonymization_mapping_id'])):
            raise ValueError('WORKSPACE_COMPARE_INVALID')
        if type(c.get('enabled', False)) is not bool or c.get('mode', 'stem') not in ('stem', 'full') or c.get('mapping', 'notes') not in ('notes', 'plain'):
            raise ValueError('WORKSPACE_COMPARE_INVALID')
        if c.get('target_root'): c['target_root'] = str(_path(app, c['target_root']))
        result['compare'] = c
    return result


def settings_operation(app, action, body):
    _keys(body, {'folder'} if action in ('settings/status', 'settings/default') else {'id', 'folder'} if action == 'settings/load' else {'name', 'folder', 'settings'})
    if action == 'settings/default':
        root = _draft_root(app, body.get('folder'))
        value = {'schema': 'omniforge.workspace-preference.v1', 'created_at': datetime.now(timezone.utc).isoformat(), 'default_folder': str(root)}
        _publish(_storage(app), 'preference-' + uuid.uuid4().hex + '.json', value)
        return {'default_folder': str(root)}
    root = _draft_root(app, body.get('folder'))
    if action == 'settings/save':
        identifier = uuid.uuid4().hex
        record = {'schema': SCHEMA, 'id': identifier, 'name': _text(body.get('name', '작업 설정'), 120),
                  'created_at': datetime.now(timezone.utc).isoformat(), 'settings': _settings(app, body.get('settings', {}))}
        _publish(root, 'omniforge-workspace-' + identifier + '.json', record)
        return {**record, 'path': str(root / ('omniforge-workspace-' + identifier + '.json')), 'auto_start': False}
    def load(identifier):
        if not isinstance(identifier, str) or not ID.fullmatch(identifier): raise ValueError('WORKSPACE_DRAFT_ID_INVALID')
        name = 'omniforge-workspace-' + identifier + '.json'
        record = json.loads(read_file(root, name, MAX_DRAFT_BYTES))
        if not isinstance(record, dict) or record.get('schema') != SCHEMA or record.get('id') != identifier or set(record) != {'schema', 'id', 'name', 'created_at', 'settings'}:
            raise ValueError('WORKSPACE_DRAFT_INVALID')
        record['settings'] = _settings(app, record['settings'])
        return {**record, 'path': str(root / name), 'requires_recompare': True, 'auto_start': False}
    if action == 'settings/load': return load(body.get('id'))
    drafts, warnings = [], []
    if root.exists():
        names = sorted(root.glob('omniforge-workspace-*.json'))
        if len(names) > 1000: raise ValueError('WORKSPACE_DRAFT_LIST_LIMIT')
        for path in names:
            try: drafts.append(load(path.name[len('omniforge-workspace-'):-5]))
            except (ValueError, OSError): warnings.append('DRAFT_UNAVAILABLE')
    return {'default_folder': _preferences(app)['default_folder'], 'folder': str(root),
            'drafts': sorted(drafts, key=lambda r: r['created_at'], reverse=True), 'warnings': warnings}


def structure_operation(app, action, body):
    _keys(body, {'root', 'recursive', 'mode', 'purpose', 'perspective', 'link_style', 'moc'})
    recursive = body.get('recursive', True)
    if type(recursive) is not bool or type(body.get('moc', False)) is not bool:
        raise ValueError('WORKSPACE_OPTION_INVALID')
    mode = body.get('mode', 'local')
    if mode not in ('local', 'ai'): raise ValueError('WORKSPACE_STRUCTURE_MODE_INVALID')
    root = _path(app, body.get('root'))
    if not root.is_dir(): raise ValueError('WORKSPACE_ROOT_MISSING')
    docs, total, warnings = [], 0, []
    # The request text is meant for a cloud AI: only 3등급 notes go in it (document_grades).
    from . import document_grades as grades
    folders, cloud_text, held = grades.read(app.root), action == 'structure/prompt', set()
    entries = [entry for entry in _walk(root, recursive)
               if PurePosixPath(entry['path']).suffix.lower() == '.md']
    for entry in entries:
        if len(docs) >= MAX_STRUCTURE_DOCUMENTS:
            warnings.append({'path': entry['path'], 'reason': 'MD_DOCUMENT_LIMIT'}); continue
        if entry['bytes'] > MAX_MD_BYTES:
            warnings.append({'path': entry['path'], 'reason': 'MD_SIZE_LIMIT'}); continue
        if total + entry['bytes'] > MAX_MD_TOTAL:
            warnings.append({'path': entry['path'], 'reason': 'MD_TOTAL_BYTES_LIMIT'}); continue
        raw = read_file(root, entry['path'], min(MAX_MD_BYTES, MAX_MD_TOTAL - total))
        if total + len(raw) > MAX_MD_TOTAL:
            raise ValueError('WORKSPACE_STRUCTURE_BYTES_LIMIT')  # Changed since enumeration; fail closed.
        total += len(raw)
        try: text = raw.decode('utf-8-sig')
        except UnicodeError:
            warnings.append({'path': entry['path'], 'reason': 'MD_ENCODING_UNSUPPORTED'}); continue
        if '\x00' in text:
            warnings.append({'path': entry['path'], 'reason': 'MD_TEXT_INVALID'}); continue
        if cloud_text and grades.effective(folders, root / entry['path'], grades.front_matter(text)[0])['grade'] != 3:
            held.add(str(PurePosixPath(entry['path']).with_suffix(''))); continue
        headings, links = [], []
        fenced = False
        for line in text.splitlines():
            if re.match(r'^\s*(```|~~~)', line): fenced = not fenced; continue
            if fenced: continue
            heading = re.match(r'^#{1,6}\s+(.+)', line)
            if heading and len(headings) < 100: headings.append(heading[1][:240])
            for match in re.finditer(r'(?<!!)\[\[([^\]\n]{1,512})\]\]', line):
                target = match[1].split('|', 1)[0].split('#', 1)[0].strip()
                if target and len(links) < 100: links.append(target)
        docs.append({'path': entry['path'], 'bytes': len(raw), 'headings': headings, 'links': links, 'body_included': False})
    paths = {str(PurePosixPath(d['path']).with_suffix('')): d for d in docs}
    stems = Counter(PurePosixPath(p).name for p in paths)
    evidence, unresolved = [], []
    for path, doc in paths.items():
        kept = []
        for raw in doc['links']:
            target = raw[:-3] if raw.endswith('.md') else raw
            if target in paths: resolved = target
            elif '/' not in target and stems[target] == 1: resolved = next(p for p in paths if PurePosixPath(p).name == target)
            else: unresolved.append({'from': path, 'target': raw, 'reason': 'LINK_TARGET_MISSING_OR_AMBIGUOUS'}); continue
            kept.append(raw); evidence.append({'from': path, 'to': resolved, 'reason': 'existing_wikilink'})
        if cloud_text:
            # In text for a cloud AI a link stays only when it names a 3등급 note already listed: a link that
            # does not resolve may name a held 1·2등급 note (any spelling), a skipped one or one outside the folder.
            doc['links'] = kept
    unresolved_count = len(unresolved)
    if cloud_text: unresolved = []
    by_heading = {}
    for path, doc in paths.items():
        for heading in set(doc['headings']): by_heading.setdefault(heading, []).append(path)
    for heading, members in by_heading.items():
        for first, second in zip(members, members[1:]):
            if len(evidence) >= 2000: break
            evidence.append({'from': first, 'to': second, 'reason': 'same_heading_semantics_unverified', 'heading': heading})
    coverage = {'total_documents': len(entries) - len(held), 'analyzed_documents': len(docs),
                'skipped_documents': len(entries) - len(held) - len(docs), 'read_bytes': total,
                'limits': {'documents': MAX_STRUCTURE_DOCUMENTS, 'file_bytes': MAX_MD_BYTES, 'total_bytes': MAX_MD_TOTAL}}
    result = {'root': str(root), 'documents': docs, 'evidence': evidence[:2000], 'unresolved_links': unresolved[:1000],
              'warnings': warnings, 'partial': bool(warnings), 'coverage': coverage,
              'ai_used': False, 'body_included': False, 'mode': mode, 'grade_held_count': len(held), **({'unresolved_link_count': unresolved_count} if cloud_text else {})}
    return result


FAVORITE_ALIAS_LIMIT = 40


def _favorite_aliases(value, paths):
    """Display names for saved folders: one line, at most 40 characters, only for listed paths. Empty means none."""
    if not isinstance(value, dict) or set(value) - set(paths):
        raise ValueError('WORKSPACE_FAVORITES_INVALID')
    aliases = {}
    for path, alias in value.items():
        if not isinstance(alias, str) or len(alias) > FAVORITE_ALIAS_LIMIT or any(ord(c) < 32 or ord(c) == 127 for c in alias):
            raise ValueError('WORKSPACE_FAVORITES_INVALID')
        if alias.strip():
            aliases[path] = alias.strip()
    return aliases


RECENT_TABS = ('convert', 'md', 'mask', 'ai', 'links')
RECENT_LIMIT = 5


def _recent_paths(value):
    if (not isinstance(value, list) or len(value) > RECENT_LIMIT or len(value) != len(set(map(str, value)))
            or any(not isinstance(p, str) or not p.startswith('/') or len(p) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in p) for p in value)):
        raise ValueError('WORKSPACE_RECENT_INVALID')
    return value


def _recent_read(root, tab):
    """One small file per tab; newest first. Missing means none yet."""
    try:
        value = json.loads(read_file(root, 'recent-' + tab + '.json', 64 * 1024))
    except FileNotFoundError:
        return []
    if not isinstance(value, dict) or set(value) != {'tab', 'paths'} or value['tab'] != tab:
        raise ValueError('WORKSPACE_RECENT_INVALID')
    return _recent_paths(value['paths'])


def _recent_write(root, tab, paths):
    """Whole-file replace: the list is a convenience, so only the latest version is kept."""
    _replace_json(root, 'recent-' + tab + '.json', {'tab': tab, 'paths': paths})


def _replace_json(root, name, value):
    """Write a small JSON file atomically (temporary file in the same folder, then os.replace)."""
    data = (json.dumps(value, ensure_ascii=False, sort_keys=True) + '\n').encode()
    fd = directory_fd(root, create=True)
    temporary = '.workspace-pending-' + uuid.uuid4().hex
    try:
        out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try: os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError: pass
        os.close(fd)


def recent_operation(app, action, body):
    """Recently picked folders per tab: recorded only for a folder picked in the dialog or from this list."""
    _keys(body, {'tab', 'path'} if action != 'folders/recent' else {'tab'})
    tab = body.get('tab')
    if tab not in RECENT_TABS:
        raise ValueError('WORKSPACE_RECENT_TAB_INVALID')
    with app.lock:
        root = _storage(app) / 'recent-folders'
        if action == 'folders/recent':
            return {'tab': tab, 'paths': _recent_read(root, tab) if root.exists() else []}
        try:
            paths = _recent_read(root, tab) if root.exists() else []
        except ValueError:
            # A damaged list is replaced by the next pick instead of blocking the picker for good.
            paths = []
        if action == 'folders/recent-add':
            # The same path check as a saved favorite, plus the folder must be there now.
            path = _path(app, _text(body.get('path'), 4096))
            try:
                fd = directory_fd(path)
            except FileNotFoundError:
                raise ValueError('WORKSPACE_FOLDER_NOT_FOUND') from None
            except PermissionError:
                # Closed to the app (macOS folder access turned off, or no read permission): the screen explains how to allow it.
                raise ValueError('WORKSPACE_FOLDER_ACCESS_DENIED') from None
            except NotADirectoryError:
                raise ValueError('WORKSPACE_FOLDER_UNREADABLE') from None
            os.close(fd)
            path = str(path)
            updated = [path] + [p for p in paths if p != path][:RECENT_LIMIT - 1]
        else:
            path = _text(body.get('path'), 4096)
            updated = [p for p in paths if p != path]
        if updated != paths:
            _recent_write(root, tab, updated)
        return {'tab': tab, 'paths': updated}


# 원본→볼트 동기화 탭의 폴더 짝 (2026-11-04): saved pair sets (name + two folders) and the recent pairs opened in ①.
# Two small files under workspace-tools/vault-sync, kept by the local server only; the per-pair settings
# (allowed extensions, note naming, masked names) stay in vault-sync/<pair_id> and are not copied here.
# A damaged file reads as an empty list: these are conveniences, replaced by the next save rather than repaired.
PAIR_SET_LIMIT = 20
PAIR_SET_NAME_LIMIT = 60
RECENT_PAIR_LIMIT = 5
PAIR_ACTIONS = {'vault/pairs': set(), 'vault/pair-sets-save': {'name', 'source', 'target'},
                'vault/pair-sets-rename': {'id', 'name'}, 'vault/pair-sets-remove': {'id'},
                'vault/recent-pairs-add': {'source', 'target'}}


def _one_line(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))


def _pair_name(value):
    """A set name: one line, 1~60 characters once trimmed."""
    if not isinstance(value, str) or not _one_line(value.strip(), PAIR_SET_NAME_LIMIT):
        raise ValueError('WORKSPACE_PAIR_SET_NAME_INVALID')
    return value.strip()


def _pair_folder(app, value):
    """The same check as a recent folder: absolute, no control characters, outside the state folder, there now."""
    path = _path(app, _text(value, 4096))
    try:
        fd = directory_fd(path)
    except FileNotFoundError:
        raise ValueError('WORKSPACE_FOLDER_NOT_FOUND') from None
    except PermissionError:
        # Closed to the app (macOS folder access turned off, or no read permission): the screen explains how to allow it.
        raise ValueError('WORKSPACE_FOLDER_ACCESS_DENIED') from None
    except NotADirectoryError:
        raise ValueError('WORKSPACE_FOLDER_UNREADABLE') from None
    os.close(fd)
    return str(path)


def _pair_folders(app, body):
    source, target = _pair_folder(app, body.get('source')), _pair_folder(app, body.get('target'))
    if source == target:
        raise ValueError('WORKSPACE_PAIR_SAME_FOLDER')
    return source, target


def _stored_path(value):
    return _one_line(value, 4096) and value.startswith('/')


def _pair_set_ok(item):
    return (isinstance(item, dict) and set(item) == {'id', 'name', 'source', 'target', 'created_at'}
            and isinstance(item['id'], str) and re.fullmatch('[0-9a-f]{32}', item['id']) is not None
            and _one_line(item['name'], PAIR_SET_NAME_LIMIT) and _stored_path(item['source'])
            and _stored_path(item['target']) and item['source'] != item['target'] and isinstance(item['created_at'], str))


def _recent_pair_ok(item):
    return (isinstance(item, dict) and set(item) == {'source', 'target'} and _stored_path(item['source'])
            and _stored_path(item['target']) and item['source'] != item['target'])


def _pair_read(root, name, key, ok, limit):
    """The stored list, or [] when the file is missing, unreadable, damaged, over the limit or repeating."""
    try:
        value = json.loads(read_file(root, name, 256 * 1024))
    except (FileNotFoundError, ValueError, OSError):
        return []
    items = value.get(key) if isinstance(value, dict) else None
    if not isinstance(items, list) or len(items) > limit or not all(ok(item) for item in items):
        return []
    keys = [(item['source'], item['target']) for item in items]
    ids = [item['id'] for item in items if 'id' in item]
    if len(keys) != len(set(keys)) or len(ids) != len(set(ids)):
        return []
    return items


def _pair_lists(root):
    if not root.exists():
        return [], []
    return (_pair_read(root, 'pair-sets.json', 'sets', _pair_set_ok, PAIR_SET_LIMIT),
            _pair_read(root, 'recent-pairs.json', 'pairs', _recent_pair_ok, RECENT_PAIR_LIMIT))


def _pair_set(sets, value):
    for item in sets:
        if isinstance(value, str) and item['id'] == value:
            return item
    raise ValueError('WORKSPACE_PAIR_SET_UNKNOWN')


def _pair_view(sets, recent):
    """Both lists with a `missing` flag: a set whose folder is gone stays listed (never removed on its own)."""
    gone = lambda item: not (os.path.isdir(item['source']) and os.path.isdir(item['target']))
    return {'sets': [{**item, 'missing': gone(item)} for item in sets],
            'recent': [{**item, 'missing': gone(item)} for item in recent]}


def pair_sets_operation(app, action, body):
    _keys(body, PAIR_ACTIONS[action])
    with app.lock:
        root = _storage(app) / 'vault-sync'
        sets, recent = _pair_lists(root)
        if action == 'vault/pair-sets-save':
            name = _pair_name(body.get('name'))
            source, target = _pair_folders(app, body)
            same = next((item for item in sets if item['source'] == source and item['target'] == target), None)
            if same is not None:
                same['name'] = name  # one entry per folder pair: saving it again only renames it
            elif len(sets) >= PAIR_SET_LIMIT:
                raise ValueError('WORKSPACE_PAIR_SETS_LIMIT')
            else:
                sets.append({'id': uuid.uuid4().hex, 'name': name, 'source': source, 'target': target,
                             'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
            _replace_json(root, 'pair-sets.json', {'sets': sets})
        elif action == 'vault/pair-sets-rename':
            _pair_set(sets, body.get('id'))['name'] = _pair_name(body.get('name'))
            _replace_json(root, 'pair-sets.json', {'sets': sets})
        elif action == 'vault/pair-sets-remove':
            found = _pair_set(sets, body.get('id'))
            sets = [item for item in sets if item is not found]
            _replace_json(root, 'pair-sets.json', {'sets': sets})
        elif action == 'vault/recent-pairs-add':
            source, target = _pair_folders(app, body)
            pair = {'source': source, 'target': target}
            updated = [pair] + [item for item in recent if item != pair][:RECENT_PAIR_LIMIT - 1]
            if updated != recent:
                _replace_json(root, 'recent-pairs.json', {'pairs': updated})
            recent = updated
        return _pair_view(sets, recent)


def _grade_view(folders, path):
    from . import document_grades as grades
    key = grades._key(path)
    value = grades.effective(folders, os.path.join(key, '_'))
    return {'path': str(path), 'grade': folders.get(key), 'effective': value['grade'], 'source': value['source'], 'from_folder': value['folder']}


def grades_operation(app, action, body):
    """Folder risk grades: kept in app state, never written into the user's folder."""
    from . import document_grades as grades
    if action == 'grades/folders-save':
        _keys(body, {'path', 'grade'})
        path = _path(app, _text(body.get('path'), 4096))
        try:
            fd = directory_fd(path)
        except FileNotFoundError:
            raise ValueError('WORKSPACE_FOLDER_NOT_FOUND') from None
        os.close(fd)
        with app.lock:
            folders = grades.save(app.root, path, body.get('grade'))
        return _grade_view(folders, path)
    _keys(body, {'path'})
    path = _path(app, _text(body.get('path'), 4096))
    folders = grades.read(app.root)
    fd = directory_fd(path)
    try:
        names = sorted(n for n in os.listdir(fd) if not n.startswith('.')
                       and stat.S_ISDIR(os.stat(n, dir_fd=fd, follow_symlinks=False).st_mode))
    finally:
        os.close(fd)
    base = grades._key(path)
    deeper = sorted(k for k in folders if k.startswith(base.rstrip('/') + '/') and os.path.dirname(k) != base)
    return {**_grade_view(folders, path), 'subfolders': [{'name': n, **_grade_view(folders, path / n)} for n in names[:200]],
            'subfolder_count': len(names), 'deeper': [{'path': k, 'grade': folders[k]} for k in deeper[:100]], 'deeper_count': len(deeper),
            'default': grades.DEFAULT}


def workspace_tools_operation(app, action, body):
    if getattr(app, 'closing', False): raise ValueError('SERVER_STOPPING')
    if action == 'folders/validate':
        _keys(body, {'path'})
        path = _path(app, _text(body.get('path'), 4096))
        # A typed folder that is missing or closed to the app is the user's to fix: say which, not a server error.
        try:
            fd = directory_fd(path)
        except FileNotFoundError:
            raise ValueError('WORKSPACE_FOLDER_NOT_FOUND') from None
        except PermissionError:
            # Closed to the app (macOS folder access turned off, or no read permission): the screen explains how to allow it.
            raise ValueError('WORKSPACE_FOLDER_ACCESS_DENIED') from None
        except NotADirectoryError:
            raise ValueError('WORKSPACE_FOLDER_UNREADABLE') from None
        os.close(fd)
        return {'path': str(path)}
    if action in ('folders/last', 'folders/last-save'):
        # The picker's starting folder: the one picked last in the folder dialog, whichever tab asked.
        # No folder picked yet, a damaged record, or a folder that is gone all read as "none".
        _keys(body, {'path'} if action.endswith('-save') else set())
        with app.lock:
            root = _storage(app) / 'recent-folders'
            if action == 'folders/last-save':
                path = _path(app, _text(body.get('path'), 4096))
                try:
                    fd = directory_fd(path)
                except FileNotFoundError:
                    raise ValueError('WORKSPACE_FOLDER_NOT_FOUND') from None
                except PermissionError:
                    # Closed to the app (macOS folder access turned off, or no read permission): the screen explains how to allow it.
                    raise ValueError('WORKSPACE_FOLDER_ACCESS_DENIED') from None
                except NotADirectoryError:
                    raise ValueError('WORKSPACE_FOLDER_UNREADABLE') from None
                os.close(fd)
                _replace_json(root, 'last-folder.json', {'path': str(path)})
                return {'path': str(path)}
            try:
                value = json.loads(read_file(root, 'last-folder.json', 16 * 1024)) if root.exists() else {}
                path = value.get('path') if isinstance(value, dict) else None
                if not isinstance(path, str) or not path.startswith('/') or '\0' in path or not Path(path).is_dir():
                    path = ''
            except (OSError, ValueError):
                path = ''
            return {'path': path}
    if action in ('folders/favorites', 'folders/favorites-save'):
        _keys(body, {'paths', 'aliases'} if action.endswith('-save') else set())
        with app.lock:
            root = _storage(app) / 'favorite-folders'
            records = []
            if root.exists():
                fd = directory_fd(root)
                os.close(fd)
                for file in root.glob('favorites-*.json'):
                    value = json.loads(read_file(root, file.name, 256 * 1024))
                    # Records written before aliases existed have no 'aliases' key; they read as no aliases.
                    if (set(value) not in ({'revision', 'paths'}, {'revision', 'paths', 'aliases'}) or type(value['revision']) is not int
                            or not isinstance(value['paths'], list) or len(value['paths']) > 10
                            or any(not isinstance(p, str) or not p.startswith('/') for p in value['paths'])):
                        raise ValueError('WORKSPACE_FAVORITES_INVALID')
                    value['aliases'] = _favorite_aliases(value.get('aliases', {}), value['paths'])
                    records.append(value)
                    if len(records) > 1000:
                        raise ValueError('WORKSPACE_FAVORITES_LIMIT')
            latest = max(records, key=lambda r: r['revision']) if records else {'revision': 0, 'paths': [], 'aliases': {}}
            if action == 'folders/favorites-save':
                paths = body.get('paths')
                if not isinstance(paths, list) or len(paths) > 10:
                    raise ValueError('WORKSPACE_FAVORITES_INVALID')
                raw_aliases = body.get('aliases', {})
                if not isinstance(raw_aliases, dict) or set(raw_aliases) - set(p for p in paths if isinstance(p, str)):
                    raise ValueError('WORKSPACE_FAVORITES_INVALID')
                # Aliases follow their folder through the same path check as the folder itself.
                checked = [(str(_path(app, _text(path, 4096))), path) for path in paths]
                paths = [path for path, _ in checked]
                if len(paths) != len(set(paths)):
                    raise ValueError('WORKSPACE_FAVORITES_INVALID')
                aliases = _favorite_aliases({path: raw_aliases[raw] for path, raw in checked if raw in raw_aliases}, paths)
                if paths != latest['paths'] or aliases != latest['aliases']:
                    if len(records) >= 1000:
                        raise ValueError('WORKSPACE_FAVORITES_LIMIT')
                    latest = {'revision': latest['revision'] + 1, 'paths': paths, 'aliases': aliases}
                    _publish(root, 'favorites-' + uuid.uuid4().hex + '.json', latest)
            return {'paths': latest['paths'], 'aliases': latest['aliases']}
    if action in ('folders/recent', 'folders/recent-add', 'folders/recent-remove'):
        return recent_operation(app, action, body)
    if action in PAIR_ACTIONS:
        return pair_sets_operation(app, action, body)
    if action in ('grades/folders', 'grades/folders-save'):
        return grades_operation(app, action, body)
    if isinstance(action, str) and action.startswith('notes/'):
        from .note_operations import operation
        return operation(app, action, body)
    if action == 'documents': return documents(app, body)
    if action == 'queue/progress': return queue_progress(app, body)
    if action in ('settings/status', 'settings/default', 'settings/save', 'settings/load'):
        return settings_operation(app, action, body)
    # 'structure/prompt' (a request text built outside a scan) was removed 2026-11-25; see structure_ai.prompt.
    if action == 'structure/analyze': return structure_operation(app, action, body)
    raise ValueError('WORKSPACE_ACTION_INVALID')
