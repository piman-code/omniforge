"""Read-only, receipt-bound capabilities; engine support is not app support.

No installation, engine conversion, model import/download, or source document
inspection occurs here. Options are returned as a fresh per-queue snapshot.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time

from . import engine_approvals, tools

SCHEMA = 'omniforge.engine-capabilities.v1'
MAX_API_BYTES = 2 * 1024 * 1024
# The engines the app knows, with the version it ships. Any approved version counts as a known API.
KNOWN_VERSIONS = {engine: engine_approvals.BUNDLED_VERSIONS[engine] for engine in ('opendataloader-pdf', 'kordoc', 'anydoc')}
CURRENT_INPUTS = ('pdf', 'hwp', 'hwpx', 'ppt', 'pptx', 'xls', 'xlsx', 'png', 'doc', 'docx', 'txt', 'rtf', 'odt', 'ods', 'odp', 'epub', 'csv')
ROUTES = {'pdf': 'opendataloader-pdf', 'hwp': 'kordoc', 'hwpx': 'kordoc', 'hwp3': 'kordoc',
          'xls': 'kordoc', 'doc': 'anydoc', 'docx': 'anydoc', 'ppt': 'legacy-ppt-records',
          'pptx': 'anydoc', 'xlsx': 'anydoc', 'png': 'local-tesseract', 'txt': 'local-txt'}

ROUTES.update({kind:'anydoc' for kind in ('rtf','odt','ods','odp','epub','csv')})

def _provided(known,scope):
    return {'engine_supported':False,'app_connected':True,'available':bool(known),'app_provided':True,
            'scope':scope,'reason':None if known else 'INSTALLED_API_NOT_VERIFIED'}

def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False).encode()).hexdigest()


def _text(runtime, relative):
    path = runtime / relative
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_API_BYTES:
            return ''
        return path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return ''


def _feature(supported, connected=False, *, available=True, reason=None, scope=None):
    usable = bool(supported and connected and available)
    return {'engine_supported': bool(supported), 'app_connected': bool(connected),
            'available': usable,
            'reason': None if usable else reason or ('APP_ADAPTER_NOT_CONNECTED' if supported else 'ENGINE_UNSUPPORTED'),
            **({'scope': scope} if scope else {})}


def _engine(engine):
    # active() verifies the selected receipt and all registered artifact hashes.
    # A changed runtime is an error; never silently use another engine/version.
    receipt = tools.active(engine)
    if receipt is None:
        return {'id': engine, 'installed': False, 'version': None, 'known_api': False,
                'receipt_sha256': None, 'dependency_missing': [], 'engine_features': {},
                'reason': 'ENGINE_NOT_INSTALLED'}
    version = receipt.get('version')
    known = engine_approvals.approved(engine, version)
    runtime = Path(receipt['path']) / 'runtime'
    missing, features = [], {}
    if engine == 'opendataloader-pdf':
        api = _text(runtime, 'opendataloader_pdf/__init__.py')
        known = known and 'convert' in api and 'run_jar' in api
        features = {
            'markdown': _feature(known, True),
            'markdown_html_tables': _feature(known, True),
            'raw_json': _feature(known, True, scope='preserved_engine_payload'),
            'html_output': _feature(known,True,scope='verified_raw_batch_candidate_download_only'), 'html_input': _feature(False),
            'batch': _feature(known,True,scope='bounded_positive_admission_engine_tool_group'), 'process_reuse': _feature(False, reason='NO_PERSISTENT_JVM_API'),
            'local_ocr': _feature(known, reason='HYBRID_BACKEND_AND_MODELS_NOT_CONNECTED'),
            'hosted_ocr': _feature(known, reason='EXTERNAL_TRANSFER_NOT_ENABLED'),
        }
    elif engine == 'kordoc':
        api = _text(runtime, 'node_modules/kordoc/dist/index.d.ts')
        known = known and 'declare function parse(' in api
        for name in ('@huggingface/transformers', '@hyzyla/pdfium', 'onnxruntime-node',
                     'pdfjs-dist', 'sharp', 'puppeteer-core'):
            dependency = runtime / 'node_modules' / name
            if dependency.is_symlink() or not dependency.is_dir():
                missing.append(name)
        features = {
            'markdown': _feature(known, True), 'markdown_html_tables': _feature(known, True),
            'raw_json': _feature(known, True, scope='preserved_engine_payload'),
            'html_input': _feature(False), 'batch': _feature(known,True,scope='bounded_engine_tool_group'),
            'process_reuse': _feature(known,True,scope='bounded_preservation_worker_group'),
            'alternate_pptx': _feature(known and 'declare function parsePptx(' in api,True,scope='separate_comparison_candidate'),
            'additional_formats': _feature(known and 'declare function parseHwpml(' in api),
            'local_ocr': _feature(known, reason='DEPENDENCIES_AND_MODELS_NOT_VERIFIED'),
            'hosted_ocr': _feature(False, reason='EXTERNAL_TRANSFER_NOT_ENABLED'),
            'generate_hwpx': _feature(known and 'declare function markdownToHwpx(' in api,True,scope='new_file'),
            'patch_hancom': _feature(known and 'declare function patchHwpx(' in api,True,scope='verified_hwpx_copy_only'),
            'preview_hancom': _feature(known and 'declare function renderDocument(' in api,True,scope='candidate_markdown_preview'),
        }
    else:
        api = _text(runtime, 'anydoc/_anydoc.pyi')
        known = known and 'def to_document(' in api and 'def to_markdown_bytes(' in api
        features = {
            'markdown': _feature(known, True), 'markdown_html_tables': _feature(known, True),
            'raw_json': _feature(known, True, scope='preserved_canonical_payload'),
            'html_input': _feature(False), 'batch': _provided(known,'bounded_application_owned_group_no_public_batch_api'),
            'process_reuse': _feature(known,True,scope='bounded_python_worker_group'),
            'additional_formats': _feature(known,True,scope='rtf_csv_odt_ods_odp_epub'), 'local_ocr': _feature(False),
            'hosted_ocr': _feature(known, reason='EXTERNAL_TRANSFER_NOT_ENABLED'),
        }
    if not known:
        for entry in features.values():
            entry.update(engine_supported=False, available=False, reason='INSTALLED_API_NOT_VERIFIED')
    return {'id': engine, 'installed': True, 'version': version, 'known_api': bool(known),
            'receipt_sha256': _hash(receipt), 'dependency_missing': missing,
            'engine_features': features,
            'reason': None if known else 'INSTALLED_API_NOT_VERIFIED'}


def _local_ocr():
    from .png_ocr import probe_engine
    return probe_engine(deadline=time.monotonic() + 3)


def inventory():
    """Fresh capability state without importing optional models or engines."""
    engines = [_engine(engine) for engine in KNOWN_VERSIONS]
    ocr = _local_ocr()
    engines.append({'id': 'local-tesseract', 'installed': bool(ocr.get('available')),
                    'version': ocr.get('version'), 'known_api': bool(ocr.get('available')),
                    'receipt_sha256': _hash(ocr), 'dependency_missing': [] if ocr.get('available') else ['kor+eng OCR runtime'],
                    'engine_features': {'markdown': _feature(True, True, available=ocr.get('available')),
                                        'local_ocr': _feature(True, True, available=ocr.get('available'),
                                                           reason=ocr.get('reason'), scope='png_and_selected_pdf_pages')},
                    'reason': ocr.get('reason')})
    anydoc=next(e for e in engines if e['id']=='anydoc')
    try:
        import importlib.metadata
        importlib.metadata.version('olefile');legacy_ready=anydoc['installed'] and anydoc['known_api']
    except importlib.metadata.PackageNotFoundError:legacy_ready=False
    engines.append({'id':'legacy-ppt-records','installed':bool(legacy_ready),'version':'1','known_api':bool(legacy_ready),
        'receipt_sha256':anydoc['receipt_sha256'],'dependency_missing':[] if legacy_ready else ['olefile/AnyDoc runtime'],
        'engine_features':{'markdown':_feature(bool(legacy_ready),True),'raw_json':_feature(bool(legacy_ready),True,scope='saved_ppt_records')},'reason':None if legacy_ready else 'LEGACY_PPT_RUNTIME_UNAVAILABLE'})
    engines.append({'id': 'local-txt', 'installed': True, 'version': '1', 'known_api': True,
                    'receipt_sha256': None, 'dependency_missing': [],
                    'engine_features': {'markdown': _feature(True, True)}, 'reason': None})
    result = {'schema': SCHEMA, 'engines': engines, 'app_connected': {
        'input_formats': list(CURRENT_INPUTS), 'routes': dict(ROUTES),
        'html_input': False, 'hosted_ocr': False,
        'raw_json_scope': 'verified_canonical_json_in_bundle_and_candidate_artifacts'},
        'dependency_missing': {e['id']: e['dependency_missing'] for e in engines if e['dependency_missing']},
        'quality_verified': False}
    result['fingerprint'] = _hash(result)
    return result


def validate_options(source_format, options, *, capabilities=None):
    """Validate enabled options only; return an independent frozen queue value.

    capabilities is a server-owned inventory snapshot, never browser input.
    Absence/false does not request an unsupported action. Engine changes are
    rejected until a real alternative adapter is connected and verified.
    """
    if not isinstance(source_format, str) or not isinstance(options, dict):
        raise ValueError('ENGINE_OPTIONS_INVALID')
    fmt = source_format.lower().lstrip('.')
    caps = inventory() if capabilities is None else json.loads(json.dumps(capabilities))
    if caps.get('schema') != SCHEMA:
        raise ValueError('ENGINE_CAPABILITY_SNAPSHOT_INVALID')
    fingerprint = caps.pop('fingerprint', None)
    if fingerprint != _hash(caps):
        raise ValueError('ENGINE_CAPABILITY_SNAPSHOT_CHANGED')
    if fmt not in caps['app_connected']['input_formats']:
        raise ValueError('ENGINE_FORMAT_NOT_CONNECTED')
    allowed = {'engine', 'markdown_with_html', 'raw_json', 'batch', 'process_reuse',
               'hosted_ocr', 'ocr_mode', 'output_formats'}
    if set(options) - allowed:
        raise ValueError('UNKNOWN_ENGINE_OPTION')
    engine = caps['app_connected']['routes'][fmt]
    if options.get('engine', engine) != engine:
        raise ValueError('ALTERNATE_ENGINE_NOT_CONNECTED')
    record = next((e for e in caps['engines'] if e['id'] == engine), None)
    if record is None or not record['installed'] or not record['known_api']:
        raise ValueError('ENGINE_UNAVAILABLE')
    feature_map = {'markdown_with_html': 'markdown_html_tables', 'raw_json': 'raw_json',
                   'batch': 'batch', 'process_reuse': 'process_reuse', 'hosted_ocr': 'hosted_ocr'}
    for key, feature in feature_map.items():
        if key not in options:
            continue
        if type(options[key]) is not bool:
            raise ValueError('ENGINE_OPTIONS_INVALID')
        # These adapters are separately supervised tools, not default queue
        # settings. Reporting a tool as connected must not silently enable an
        # unimplemented scheduler route in a frozen conversion queue.
        if options[key] and key in ('batch','process_reuse'):
            raise ValueError('ENGINE_OPTION_REQUIRES_SEPARATE_TOOL:' + key)
        if options[key] and not record['engine_features'].get(feature, {}).get('available', False):
            raise ValueError('ENGINE_OPTION_NOT_CONNECTED:' + key)
    if 'ocr_mode' in options:
        if fmt != 'png' or options['ocr_mode'] not in ('basic', 'precise'):
            raise ValueError('OCR_MODE_NOT_CONNECTED')
        if not record['engine_features'].get('local_ocr', {}).get('available', False):
            raise ValueError('LOCAL_OCR_UNAVAILABLE')
    if 'output_formats' in options:
        formats = options['output_formats']
        if (not isinstance(formats, list) or not formats or len(formats) > 2
                or any(not isinstance(value, str) for value in formats)
                or len(set(formats)) != len(formats)):
            raise ValueError('ENGINE_OUTPUT_FORMAT_INVALID')
        for output in formats:
            feature = {'markdown': 'markdown', 'json': 'raw_json'}.get(output)
            if not feature or not record['engine_features'].get(feature, {}).get('available', False):
                raise ValueError('ENGINE_OUTPUT_NOT_CONNECTED')
    return {'schema': 'omniforge.engine-options.v1', 'source_format': fmt, 'engine': engine,
            'capability_fingerprint': fingerprint, 'options': json.loads(json.dumps(options))}
