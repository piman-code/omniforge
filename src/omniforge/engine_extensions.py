"""Installed-engine extensions with immutable staging and owned child cleanup.

Functions produce candidate payloads, never overwrite or select a user result.
The caller owns final quality checks/publication. No runtime installation,
hosted OCR, model downloads, or persistent background worker is enabled.
"""
from __future__ import annotations

from contextlib import nullcontext
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile

from . import convert as core, tools, library_limits
from .bounded_output import write_json_new
from .process import run_process, offline_orchestration

MAX_INPUT_BYTES = library_limits.MAX_SOURCE_BYTES
MAX_OUTPUT_BYTES = 64 * 1024**2
MAX_GROUP_JOBS = 8
EXTRA_EXTENSIONS = frozenset({'.rtf', '.odt', '.ods', '.odp', '.epub', '.csv',
                              '.docm', '.pptm', '.ppsx', '.ppsm', '.xlsm', '.xlsb'})
ANYDOC_EXTRA_FORMATS = frozenset({'rtf', 'odt', 'ods', 'odp', 'epub', 'csv'})
_ODF = {'application/vnd.oasis.opendocument.text': 'odt',
        'application/vnd.oasis.opendocument.spreadsheet': 'ods',
        'application/vnd.oasis.opendocument.presentation': 'odp',
        'application/epub+zip': 'epub'}


def _digest(path):
    return core.digest(Path(path))


def _safe_existing(path, root):
    path = core.safe_path(Path(path), Path(root))
    if not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('ENGINE_EXTENSION_INPUT_RESOURCE_LIMIT')
    return path


def _archive(path):
    """Validate every name and advertised entry size before parsing XML/data."""
    archive = zipfile.ZipFile(path)
    infos = archive.infolist()
    names = set()
    total = 0
    try:
        if len(infos) > 100000:
            raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
        for info in infos:
            name = PurePosixPath(info.filename)
            if (name.is_absolute() or '..' in name.parts or '\\' in info.filename or '\0' in info.filename
                    or info.filename in names or info.flag_bits & 1 or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError('SOURCE_CONTAINER_INVALID')
            names.add(info.filename)
            total += info.file_size
            if info.file_size > 64 * 1024**2 or total > 512 * 1024**2:
                raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
        return archive, names
    except Exception:
        archive.close()
        raise


def detect_format(source):
    """Detect additional formats by actual container identity, not an alias."""
    path = Path(source)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('ENGINE_EXTENSION_INPUT_RESOURCE_LIMIT')
    with path.open('rb') as stream:
        magic = stream.read(64)
    suffix = path.suffix.lower()
    if magic.startswith(b'{\\rtf'):
        kind = 'rtf'
    elif suffix == '.csv':
        from .source_formats import decode_text_source
        if path.stat().st_size > 32 * 1024**2:
            raise ValueError('CSV_RESOURCE_LIMIT')
        text, _ = decode_text_source(path.read_bytes())
        rows = csv.reader(io.StringIO(text))
        cells = 0
        for index, row in enumerate(rows):
            cells += len(row)
            if index >= 100000 or cells > 1000000:
                raise ValueError('CSV_RESOURCE_LIMIT')
        kind = 'csv'
    elif zipfile.is_zipfile(path):
        archive, names = _archive(path)
        with archive:
            if 'mimetype' in names:
                if archive.getinfo('mimetype').file_size > 128:
                    raise ValueError('SOURCE_CONTAINER_INVALID')
                mime = archive.read('mimetype').decode('ascii').strip()
                if mime == 'application/hwp+zip':
                    from .source_formats import detect_source_format
                    kind = detect_source_format(path)['detected_format']
                else:
                    kind = _ODF.get(mime)
                    if not kind or ('content.xml' if kind != 'epub' else 'META-INF/container.xml') not in names:
                        raise ValueError('SOURCE_FORMAT_UNKNOWN')
            elif '[Content_Types].xml' in names:
                if archive.getinfo('[Content_Types].xml').file_size > 16 * 1024**2:
                    raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
                types = ET.fromstring(archive.read('[Content_Types].xml'))
                candidates = set()
                for node in types:
                    part, mime = node.get('PartName', ''), node.get('ContentType', '')
                    if part == '/word/document.xml' and part[1:] in names and mime in {
                            'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml',
                            'application/vnd.ms-word.document.macroEnabled.main+xml'}:
                        candidates.add('docx')
                    if part == '/ppt/presentation.xml' and part[1:] in names and mime in {
                            'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml',
                            'application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml',
                            'application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml',
                            'application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml'}:
                        candidates.add('pptx')
                    if part in {'/xl/workbook.xml', '/xl/workbook.bin'} and part[1:] in names and mime in {
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml',
                            'application/vnd.ms-excel.sheet.macroEnabled.main+xml',
                            'application/vnd.ms-excel.sheet.binary.macroEnabled.main'}:
                        candidates.add('xlsx')
                if len(candidates) != 1:
                    raise ValueError('SOURCE_FORMAT_UNKNOWN')
                kind = candidates.pop()
            else:
                raise ValueError('SOURCE_FORMAT_UNKNOWN')
    else:
        from .source_formats import detect_source_format
        kind = detect_source_format(path)['detected_format']
    return kind


def _selected(engine):
    if engine not in {'anydoc', 'kordoc'}:
        raise ValueError('ENGINE_EXTENSION_ENGINE_UNSUPPORTED')
    receipt = tools.active(engine)
    if receipt is None:
        raise ValueError('ENGINE_UNAVAILABLE')
    return receipt


def worker_command(source, output, kind, receipt, *, operation='convert', request=None):
    """A command inside the caller's existing owned document process tree."""
    if operation not in {'convert', 'group', 'hancom'}:
        raise ValueError('ENGINE_EXTENSION_OPERATION_INVALID')
    runtime = str(Path(receipt['path']) / 'runtime')
    python = (receipt['launch_command'][0] if receipt['id'] == 'anydoc' else sys.executable)
    return [python, '-I', '-S', '-B', str(Path(__file__).with_name('own_engine_worker.py')),
            operation, receipt['id'], runtime, str(source), str(output), kind,
            str(receipt['launch_command'][0]), str(request or '')]


def _output_budget(root):
    size = 0
    for path in Path(root).rglob('*'):
        if path.is_symlink():
            raise ValueError('ENGINE_EXTENSION_OUTPUT_SYMLINK')
        if path.is_file():
            size += path.stat().st_size
            if size > MAX_OUTPUT_BYTES:
                raise ValueError('ENGINE_EXTENSION_OUTPUT_RESOURCE_LIMIT')
    return size


def _owned_run(command, work, *, timeout, cancelled=None, lock_fd=None):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 3600:
        raise ValueError('ENGINE_EXTENSION_TIMEOUT_INVALID')
    scope = (nullcontext() if library_limits._ACTIVE_MONITOR is not None else
             library_limits.memory_budget(work, threshold=library_limits.DOCUMENT_RSS_BUDGET_BYTES,
                                          sample_seconds=library_limits.DOCUMENT_SAMPLE_SECONDS, scope='engine-extension'))
    # The RSS collector starts before engine-leaf OS network denial. The
    # trusted orchestration scope blocks Python networking without denying ps.
    with scope, offline_orchestration():
        library_limits.verify_monitor_health()
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(work / 'tmp'), 'TMPDIR': str(work / 'tmp'), 'LANG': 'en_US.UTF-8'}
        with (work / 'converter.stdout.txt').open('xb') as out, (work / 'converter.stderr.txt').open('xb') as err:
            code = run_process(command, cwd=work, env=env, stdout=out, stderr=err,
                               timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)
        library_limits.verify_monitor_health()
        return code


def convert_payload(source, destination, *, source_root, engine='anydoc', timeout=120,
                    cancelled=None, lock_fd=None, expected_source_hash=None):
    """Produce a fresh payload and evidence, without selecting/publishing it."""
    source = _safe_existing(source, source_root)
    kind = detect_format(source)
    if engine == 'kordoc' and kind not in {'pptx', 'hwp', 'hwpx', 'hwp3'}:
        raise ValueError('KORDOC_EXTENSION_FORMAT_UNSUPPORTED')
    if engine == 'anydoc' and kind not in ANYDOC_EXTRA_FORMATS | {'doc', 'docx', 'ppt', 'pptx', 'xlsx'}:
        raise ValueError('ANYDOC_EXTENSION_FORMAT_UNSUPPORTED')
    receipt = _selected(engine)
    source_hash = _digest(source)
    if expected_source_hash is not None and source_hash != expected_source_hash:
        raise ValueError('SOURCE_CHANGED_BEFORE_RUN')
    work = Path(destination)
    core.safe_path(work, work.parent)
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir(mode=0o700); (work / 'input').mkdir(mode=0o700)
    output = work / 'payload'; output.mkdir(mode=0o700)
    copy = work / 'input' / ('source' + source.suffix.lower())
    with source.open('rb') as incoming, copy.open('xb') as outgoing:
        shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
    if _digest(copy) != source_hash:
        raise ValueError('SOURCE_COPY_MISMATCH')
    if engine == 'kordoc' and kind != 'pptx':
        from .documents import source_reference
        write_json_new(output / 'source-reference.local.json', source_reference(copy, detected_format=kind))
    command = worker_command(copy, output, kind, receipt)
    code = _owned_run(command, work, timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)
    if code:
        raise ValueError('ENGINE_EXTENSION_CONVERSION_FAILED')
    tools.validate_receipt(receipt)
    if not (output / 'source.md').is_file() or not (output / 'source.json').is_file():
        raise ValueError('ENGINE_EXTENSION_OUTPUT_INCOMPLETE')
    output_bytes = _output_budget(output)
    if _digest(source) != source_hash:
        raise ValueError('SOURCE_CHANGED_DURING_RUN')
    record = {'schema': 'omniforge.engine-extension.v1', 'engine': engine, 'version': receipt['version'],
              'format': kind, 'source_sha256': source_hash, 'output_bytes': output_bytes,
              'hosted_ocr': False, 'model_download': False, 'macros_executed': False,
              'status': 'candidate_created', 'quality_status': 'needs_review',
              'source_preserved': True, 'existing_results_overwritten': False}
    write_json_new(work / 'candidate.json', record)
    return output, record


def convert_group(jobs, destination, *, source_root, engine='anydoc', timeout=240,
                  cancelled=None, lock_fd=None):
    """Bounded, short-lived reusable worker; independent per-document outcomes.

    jobs is a list of source paths. A crash stops this group; already written
    per-document outcomes remain immutable and only unfinished items retry.
    """
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= MAX_GROUP_JOBS:
        raise ValueError('ENGINE_EXTENSION_GROUP_LIMIT')
    receipt = _selected(engine)
    sources = [_safe_existing(path, source_root) for path in jobs]
    if sum(path.stat().st_size for path in sources) > MAX_INPUT_BYTES:
        raise ValueError('ENGINE_EXTENSION_GROUP_RESOURCE_LIMIT')
    work = Path(destination); core.safe_path(work, work.parent); work.mkdir(mode=0o700)
    (work / 'tmp').mkdir(mode=0o700)
    requests = []
    for index, source in enumerate(sources):
        item = work / ('item-' + str(index).zfill(3)); item.mkdir(mode=0o700)
        output = item / 'payload'; output.mkdir(mode=0o700)
        copy = item / ('source' + source.suffix.lower())
        with source.open('rb') as incoming, copy.open('xb') as outgoing:
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
        kind = detect_format(copy)
        if engine == 'kordoc' and kind not in {'hwp', 'hwpx', 'hwp3'}:
            raise ValueError('KORDOC_GROUP_FORMAT_UNSUPPORTED')
        source_hash = _digest(source)
        if _digest(copy) != source_hash:
            raise ValueError('SOURCE_COPY_MISMATCH')
        if engine == 'kordoc':
            from .documents import source_reference
            write_json_new(output / 'source-reference.local.json', source_reference(copy, detected_format=kind))
        requests.append({'id': index, 'source': str(copy), 'output': str(output), 'kind': kind,
                         'source_sha256': source_hash})
    request = work / 'group-request.local.json'; write_json_new(request, {'jobs': requests})
    command = worker_command('', work, '', receipt, operation='group', request=request)
    code = _owned_run(command, work, timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)
    if code or not (work / 'group-outcome.json').is_file():
        raise ValueError('ENGINE_EXTENSION_GROUP_INTERRUPTED')
    tools.validate_receipt(receipt)
    outcome = json.loads((work / 'group-outcome.json').read_text())
    for request_row, source in zip(requests, sources):
        if _digest(source) != request_row['source_sha256']:
            raise ValueError('SOURCE_CHANGED_DURING_RUN')
        _output_budget(request_row['output'])
    return outcome


def hancom_document(markdown, destination, *, original=None, source_root=None,
                    timeout=120, cancelled=None, lock_fd=None):
    """Generate a new HWPX or patch an immutable original copy with verification."""
    if not isinstance(markdown, str) or len(markdown.encode('utf-8')) > 8 * 1024**2:
        raise ValueError('HANCOM_MARKDOWN_RESOURCE_LIMIT')
    # An authoring candidate must not leave linked images behind silently.
    if original is None and (re.search(r'!\[[^\]]*\]\(', markdown) or '<img' in markdown.lower()):
        raise ValueError('HANCOM_LINKED_IMAGES_REQUIRE_ASSET_MAP')
    receipt = _selected('kordoc')
    work = Path(destination); core.safe_path(work, work.parent); work.mkdir(mode=0o700)
    (work / 'tmp').mkdir(mode=0o700)
    md = work / 'edited.local.md'
    with md.open('x', encoding='utf-8') as stream: stream.write(markdown)
    original_copy, source_hash = None, None
    if original is not None:
        if source_root is None:
            raise ValueError('HANCOM_SOURCE_ROOT_REQUIRED')
        source = _safe_existing(original, source_root)
        from .source_formats import detect_source_format
        kind = detect_source_format(source)['detected_format']
        if kind not in {'hwpx', 'hwp'}:
            raise ValueError('HANCOM_PATCH_FORMAT_UNSUPPORTED')
        source_hash = _digest(source)
        original_copy = work / ('original-copy.' + kind)
        with source.open('rb') as incoming, original_copy.open('xb') as outgoing:
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
        if _digest(original_copy) != source_hash:
            raise ValueError('SOURCE_COPY_MISMATCH')
    request = work / 'hancom-request.local.json'
    write_json_new(request, {'markdown': str(md), 'original': str(original_copy) if original_copy else None,
                             'source_sha256': source_hash})
    command = worker_command(md, work, '', receipt, operation='hancom', request=request)
    code = _owned_run(command, work, timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)
    if code or not (work / 'hancom-outcome.json').is_file():
        raise ValueError('HANCOM_CANDIDATE_NOT_VERIFIED')
    tools.validate_receipt(receipt)
    result = json.loads((work / 'hancom-outcome.json').read_text())
    if original is not None and _digest(original) != source_hash:
        raise ValueError('SOURCE_CHANGED_DURING_RUN')
    _output_budget(work)
    return result
