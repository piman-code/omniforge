"""Whole-original PDF candidates when reliable page ownership is unavailable.

Default conversion results remain untouched, inside an immutable comparison
wrapper. A content nonregression gate never implies semantic quality approval.
"""
from collections import Counter
import json
import math
from pathlib import Path
import re
import time

SCHEMA = 'omniforge.pdf-full-candidate.v1'
MAX_BYTES = 64 * 1024**2
MAX_FILES = 12000
MODULES = ('pdf_full_candidate.py', 'pdf_reprocess.py', 'convert.py', 'conversion_options.py',
           'pdf_chunks.py', 'native_inspection.py', 'native_inspection_worker.py', 'library_parallel.py',
           'process.py', 'library_limits.py', 'source_image.py', 'source_render_worker.py', 'quality.py',
           'pdf_html_tables.py', 'layout.py', 'tables.py', 'evidence.py', 'list_markers.py',
           'pdf_page_recovery.py', 'note_package.py', 'obsidian_export.py', 'markdown_privacy.py', 'word_boundaries.py')


def _read(path):
    from .pdf_reprocess import _read as read
    return read(path)


def _inventory(root):
    from . import convert as core
    root = Path(root); result = {}; total = 0
    for count, path in enumerate(root.rglob('*')):
        if count >= MAX_FILES: raise ValueError('PDF_FULL_OUTPUT_LIMIT')
        core.safe_path(path, root)
        if path.is_file():
            size = path.stat().st_size; total += size
            if total > MAX_BYTES: raise ValueError('PDF_FULL_OUTPUT_LIMIT')
            result[path.relative_to(root).as_posix()] = {'bytes': size, 'sha256': core.digest(path)}
    return result


def _profile(markdown_with_html):
    from . import convert as core, tools
    from .engine_tool_jobs import _hash_json
    receipt = tools.selected_odl()
    from . import engine_approvals
    if not receipt or not engine_approvals.approved('opendataloader-pdf', receipt.get('version')): raise ValueError('PDF_FULL_ENGINE_UNAVAILABLE')
    return {'schema': SCHEMA, 'runtime_receipt_sha256': _hash_json(receipt),
        'options': {'markdown_with_html': markdown_with_html, 'split_pdf': True, 'pdf_chunk_pages': 40},
        'implementation_sha256': {name: core.digest(Path(__file__).parent / name) for name in MODULES}}


def plan(manager, queue, job, markdown_with_html=None):
    from . import convert as core
    from .pdf_reprocess import _baseline
    resolved, source = _baseline(manager, queue, job)
    manifest = resolved['manifest']; results = resolved['run'] / 'results'
    html = manifest.get('options', {}).get('markdown_with_html', False) if markdown_with_html is None else markdown_with_html
    if type(html) is not bool: raise ValueError('PDF_FULL_OPTIONS_INVALID')
    return {'schema': SCHEMA, 'available': True, 'reason': None, 'whole_document': True,
        'scope': 'whole_document', 'selected_pages': [], 'ranges': [],
        'queue_id': resolved['identity']['queue_id'], 'job_id': job,
        'source': str(source), 'source_sha256': resolved['identity']['source_hash'],
        'source_pages': manifest.get('reference', {}).get('pages'), 'markdown_with_html': html,
        'quality_approved': False, 'localized_review': manifest.get('quality', {}).get('localized_review', {}),
        'baseline': {'identity': resolved['identity'], 'run': str(resolved['run']),
            'manifest_sha256': core.digest(results / 'manifest.json'), 'markdown_sha256': core.digest(results / 'source.md'),
            'json_sha256': core.digest(results / 'source.json'), 'receipt_version': resolved['receipt']['version']}}


def prepare(manager, queue, job, root, request_id, *, markdown_with_html=None):
    from . import convert as core
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
        raise ValueError('PDF_FULL_REQUEST_INVALID')
    value = plan(manager, queue, job, markdown_with_html)
    folder = core.safe_path(Path(root) / request_id, Path(root))
    if folder.exists():
        request = _read(folder / 'request.json')
        if request.get('schema') != SCHEMA or request.get('plan') != value:
            raise ValueError('PDF_FULL_REQUEST_CONFLICT')
        return folder
    profile = _profile(value['markdown_with_html'])
    folder.mkdir(parents=True, mode=0o700)
    core.write_new(folder / 'request.json', {'schema': SCHEMA, 'request_id': request_id,
        'state_root': str(manager.state), 'queue': str(queue), 'job': job, 'plan': value, 'profile': profile,
        'state_project_root': str(getattr(core, 'STATE_PROJECT_ROOT', core.PROJECT)),
        'created_ns': time.time_ns()})
    core.write_new(folder / 'request-pin.json', {'sha256': core.digest(folder / 'request.json')})
    return folder


def _metrics(quality):
    pages = quality.get('pages')
    if not isinstance(pages, list) or not pages: raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
    result = {}
    for page in pages:
        number = page.get('page')
        if type(number) is not int or number <= 0 or number in result:
            raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
        required = ('source_characters', 'missing_character_occurrences', 'missing_nonspace_unicode_occurrences',
                    'missing_word_occurrences', 'ordered_similarity')
        if any(type(page.get(key)) not in (int, float) or not math.isfinite(page[key]) or page[key] < 0 for key in required):
            raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
        source_pin = page.get('source_text_sha256')
        if not isinstance(source_pin, str) or not re.fullmatch(r'[a-f0-9]{64}', source_pin):
            raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
        result[number] = {key: page[key] for key in required} | {'source_text_sha256': source_pin}
    if sorted(result) != list(range(1, len(result) + 1)): raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
    return result


def comparison(before_root, after_root, before_manifest, after_manifest):
    from .pdf_reprocess import protected_content
    reasons = []; protected = {}; text = {'available': False}
    try:
        old = protected_content((before_root / 'source.md').read_bytes(), before_root)
        new = protected_content((after_root / 'source.md').read_bytes(), after_root)
        for kind in ('tables', 'pipe_rows', 'assets'):
            missing = old[kind] - new[kind]
            protected[kind] = {'baseline_occurrences': sum(old[kind].values()),
                'candidate_occurrences': sum(new[kind].values()), 'missing_occurrences': sum(missing.values())}
            if missing: reasons.append({'reason': kind + '_regression'})
        for kind in ('table_order', 'asset_order'):
            observed = iter(new[kind])
            if any(not any(value == wanted for value in observed) for wanted in old[kind]):
                reasons.append({'reason': kind + '_regression'})
    except (ValueError, OSError, UnicodeError, KeyError, TypeError):
        reasons.append({'reason': 'protected_content_comparison_unavailable'})
    try:
        old, new = _metrics(before_manifest['quality']), _metrics(after_manifest['quality'])
        if old.keys() != new.keys(): raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
        before_count = before_manifest.get('reference', {}).get('pages')
        after_count = after_manifest.get('reference', {}).get('pages')
        if (type(before_count) is not int or type(after_count) is not int or
                before_count <= 0 or after_count != before_count or len(old) != before_count or len(new) != after_count):
            raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
        for page in old:
            if any(old[page][key] != new[page][key] for key in ('source_text_sha256', 'source_characters')):
                raise ValueError('PDF_FULL_TEXT_COMPARISON_UNAVAILABLE')
            for key in ('missing_character_occurrences', 'missing_nonspace_unicode_occurrences', 'missing_word_occurrences'):
                if new[page][key] > old[page][key]: reasons.append({'page': page, 'reason': key + '_regression'})
            if new[page]['ordered_similarity'] < old[page]['ordered_similarity']:
                reasons.append({'page': page, 'reason': 'ordered_similarity_regression'})
        text = {'available': True, 'pages': len(old), 'source_reference_sha256_equal': True,
            'baseline': {key: sum(page[key] for page in old.values()) for key in ('missing_character_occurrences',
                'missing_nonspace_unicode_occurrences', 'missing_word_occurrences')},
            'candidate': {key: sum(page[key] for page in new.values()) for key in ('missing_character_occurrences',
                'missing_nonspace_unicode_occurrences', 'missing_word_occurrences')}}
    except (ValueError, KeyError, TypeError): reasons.append({'reason': 'whole_text_comparison_unavailable'})
    gate = {'allowed': not reasons, 'reasons': reasons, 'meaning_verified': False, 'scope': 'whole_document'}
    return {'scope': 'whole_document', 'whole_document': True, 'outside_pages_preserved': None,
        'text': text, 'protected_content': protected, 'adoption_gate': gate, 'meaning_verified': False,
        'quality_approved': False}


def _request(folder):
    from . import convert as core
    folder = core.safe_path(Path(folder), core.PROJECT)
    record = _read(folder / 'request.json')
    if record.get('schema') != SCHEMA or _read(folder / 'request-pin.json').get('sha256') != core.digest(folder / 'request.json'):
        raise ValueError('PDF_FULL_REQUEST_CHANGED')
    return record


def run(request, timeout=360, *, cancelled=None, lock_fd=None):
    from . import convert as core
    from .library import Libraries
    from .library_limits import verify_monitor_health
    from .pdf_reprocess import _baseline
    from .process import Cancelled
    folder = Path(request); record = _request(folder); started = time.monotonic()
    if type(timeout) not in (int, float) or not 0 < timeout <= 360: raise ValueError('PDF_FULL_TIMEOUT_INVALID')
    if _profile(record['plan']['markdown_with_html']) != record['profile']: raise ValueError('PDF_FULL_PROFILE_CHANGED')
    manager = Libraries(record['state_root'])
    if plan(manager, record['queue'], record['job'], record['plan']['markdown_with_html']) != record['plan']:
        raise ValueError('PDF_FULL_BASELINE_CHANGED')
    resolved, source = _baseline(manager, record['queue'], record['job'])
    baseline = resolved['run'] / 'results'; baseline_inventory = _inventory(baseline)
    wrapper = core.allocate_run(folder / 'candidates')
    def remaining():
        if cancelled and cancelled(): raise Cancelled('CANCELLED')
        if _request(folder) != record: raise ValueError('PDF_FULL_REQUEST_CHANGED')
        value = timeout - (time.monotonic() - started)
        if value <= 0: raise TimeoutError('PDF_FULL_TIMEOUT')
        return value
    child, manifest = core.convert(source, wrapper / 'conversion', remaining(), cancelled=cancelled,
        lock_fd=lock_fd, expected_source_hash=record['plan']['source_sha256'], source_root=source.parent,
        markdown_with_html=record['plan']['markdown_with_html'], split_pdf=True, pdf_chunk_pages=40)
    remaining(); verify_monitor_health()
    if not core.is_complete(child): raise ValueError('PDF_FULL_CHILD_INCOMPLETE')
    if (_inventory(baseline) != baseline_inventory or core.digest(source) != record['plan']['source_sha256'] or
            core.digest(child / 'input/source.pdf') != record['plan']['source_sha256']):
        raise ValueError('PDF_FULL_SOURCE_OR_BASELINE_CHANGED')
    value = comparison(baseline, child / 'results', resolved['manifest'], manifest)
    core.write_new(wrapper / 'comparison.json', value)
    core.write_new(wrapper / 'candidate.json', {'schema': SCHEMA, 'request_sha256': core.digest(folder / 'request.json'),
        'source_sha256': record['plan']['source_sha256'], 'baseline_inventory': baseline_inventory,
        'result_run': child.relative_to(wrapper).as_posix(), 'manifest_sha256': core.digest(child / 'results/manifest.json'),
        'result_inventory': _inventory(child / 'results'), 'comparison_sha256': core.digest(wrapper / 'comparison.json'),
        'whole_document': True, 'public_result_changed': False, 'meaning_verified': False})
    remaining(); verify_monitor_health()
    core.write_new(wrapper / 'completed.json', {'schema': SCHEMA, 'status': 'completed',
        'candidate_sha256': core.digest(wrapper / 'candidate.json'), 'comparison_sha256': core.digest(wrapper / 'comparison.json')})
    verify_candidate(folder, wrapper, manager=manager)
    return wrapper, manifest


def verify_candidate(request, candidate, *, manager=None, expected_manifest_sha256=None):
    from . import convert as core
    from .library import Libraries
    from .pdf_reprocess import _baseline
    folder = Path(request); record = _request(folder)
    candidate = core.safe_path(Path(candidate), folder / 'candidates')
    proof = _read(candidate / 'candidate.json'); completion = _read(candidate / 'completed.json')
    if (proof.get('schema') != SCHEMA or completion.get('schema') != SCHEMA or completion.get('status') != 'completed' or
            completion.get('candidate_sha256') != core.digest(candidate / 'candidate.json') or
            completion.get('comparison_sha256') != proof.get('comparison_sha256') or
            core.digest(candidate / 'comparison.json') != proof.get('comparison_sha256') or
            proof.get('request_sha256') != core.digest(folder / 'request.json') or
            proof.get('source_sha256') != record['plan']['source_sha256'] or proof.get('whole_document') is not True or
            proof.get('public_result_changed') is not False or proof.get('meaning_verified') is not False):
        raise ValueError('PDF_FULL_CANDIDATE_CHANGED')
    if not re.fullmatch(r'conversion/run-[0-9]{3,}', str(proof.get('result_run'))):
        raise ValueError('PDF_FULL_RESULT_OWNER_INVALID')
    child = core.safe_path(candidate / proof['result_run'], candidate)
    if (not core.is_complete(child) or core.digest(child / 'results/manifest.json') != proof['manifest_sha256'] or
            _inventory(child / 'results') != proof['result_inventory'] or
            core.digest(child / 'input/source.pdf') != proof['source_sha256'] or
            expected_manifest_sha256 is not None and expected_manifest_sha256 != proof['manifest_sha256']):
        raise ValueError('PDF_FULL_RESULT_CHANGED')
    manager = manager or Libraries(record['state_root'])
    resolved, source = _baseline(manager, record['queue'], record['job'])
    if (resolved['identity'] != record['plan']['baseline']['identity'] or
            core.digest(resolved['run'] / 'results/manifest.json') != record['plan']['baseline']['manifest_sha256'] or
            _inventory(resolved['run'] / 'results') != proof['baseline_inventory'] or
            core.digest(source) != proof['source_sha256']): raise ValueError('PDF_FULL_BASELINE_CHANGED')
    manifest = _read(child / 'results/manifest.json'); value = _read(candidate / 'comparison.json')
    if manifest.get('source_id') != 'sha256:' + proof['source_sha256'] or manifest.get('source_format') != 'pdf':
        raise ValueError('PDF_FULL_RESULT_SOURCE_CHANGED')
    if comparison(resolved['run'] / 'results', child / 'results', resolved['manifest'], manifest) != value:
        raise ValueError('PDF_FULL_COMPARISON_CHANGED')
    return {'run': child, 'manifest': manifest, 'comparison': value, 'adoption_gate': value['adoption_gate']}


def select(request, candidate, *, manager, expected_manifest_sha256):
    from . import convert as core
    folder = Path(request)
    verified = verify_candidate(folder, candidate, manager=manager, expected_manifest_sha256=expected_manifest_sha256)
    if not verified['adoption_gate']['allowed']: raise ValueError('PDF_FULL_ADOPTION_BLOCKED')
    event = core.allocate_run(folder / 'selections'); record = _request(folder)
    value = {'version_id': Path(candidate).name, 'manifest_sha256': expected_manifest_sha256,
        'owner_identity': record['plan']['baseline']['identity'], 'whole_document': True,
        'previous_versions_preserved': True, 'public_result_changed': False, 'quality_approved': False}
    core.write_new(event / 'selection.json', value)
    return {**value, 'selection_id': event.name}
