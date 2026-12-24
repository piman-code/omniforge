"""Bounded native OpenDataLoader multi-input invocation, raw candidates only.

Page admission/reference reading stays in the existing owned native inspector.
The parent never imports MuPDF. Results do not imply the single-document
layout/table/source-image postprocessing or visual review has been performed.
"""
from __future__ import annotations

from contextlib import nullcontext
import json
import math
from pathlib import Path
import shutil
import sys
import time

from . import convert as core, engine_approvals, tools, library_limits, native_inspection
from .bounded_output import write_json_new
from .process import run_process, offline_orchestration, Cancelled

MAX_JOBS = 8
MAX_SOURCE_BYTES = 256 * 1024**2
MAX_OUTPUT_BYTES = 64 * 1024**2
MAX_PAGES = 128
MAX_TIMEOUT = 360


def _bytes(root):
    size = 0
    for path in Path(root).rglob('*'):
        if path.is_symlink(): raise ValueError('ODL_BATCH_OUTPUT_SYMLINK')
        if path.is_file():
            size += path.stat().st_size
            if size > MAX_OUTPUT_BYTES: raise ValueError('ODL_BATCH_OUTPUT_RESOURCE_LIMIT')
    return size


def convert_group(jobs, destination, *, source_root, timeout=240, cancelled=None, lock_fd=None):
    """One JVM, independent item candidates, immutable copies and references."""
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= MAX_JOBS:
        raise ValueError('ODL_BATCH_JOB_LIMIT')
    if (type(timeout) not in (int, float) or not math.isfinite(timeout)
            or not 0 < timeout <= MAX_TIMEOUT):
        raise ValueError('ODL_BATCH_TIMEOUT_INVALID')
    started = time.monotonic()
    deadline = started + timeout
    def remaining():
        if cancelled and cancelled(): raise Cancelled('CONVERSION_CANCELLED')
        library_limits.verify_monitor_health()
        value = deadline - time.monotonic()
        if value <= 0: raise TimeoutError('LIBRARY_FILE_TIMEOUT')
        return value
    originals = []
    for source in jobs:
        path = core.safe_path(Path(source), Path(source_root))
        if not path.is_file() or path.suffix.lower() != '.pdf': raise ValueError('ODL_BATCH_PDF_REQUIRED')
        if path.stat().st_size > MAX_SOURCE_BYTES: raise ValueError('ODL_BATCH_SOURCE_RESOURCE_LIMIT')
        originals.append(path)
    if sum(path.stat().st_size for path in originals) > MAX_SOURCE_BYTES:
        raise ValueError('ODL_BATCH_SOURCE_RESOURCE_LIMIT')
    receipt = tools.selected_odl()
    if receipt is None: raise ValueError('ENGINE_UNAVAILABLE')
    if not engine_approvals.approved('opendataloader-pdf', receipt.get('version')): raise ValueError('ODL_BATCH_API_NOT_VERIFIED')
    work = Path(destination); core.safe_path(work, core.PROJECT); work.mkdir(mode=0o700)
    (work / 'tmp').mkdir(mode=0o700); (work / 'input').mkdir(mode=0o700)
    (work / 'raw').mkdir(mode=0o700)
    scope = (nullcontext() if library_limits._ACTIVE_MONITOR is not None else
             library_limits.memory_budget(work, threshold=library_limits.DOCUMENT_RSS_BUDGET_BYTES,
                                          sample_seconds=library_limits.DOCUMENT_SAMPLE_SECONDS, scope='odl-batch'))
    with scope, offline_orchestration():
        requests = []
        for index, source in enumerate(originals):
            remaining()
            copied = work / 'input' / ('item-' + str(index).zfill(3) + '.pdf')
            source_hash = core.digest(source)
            with source.open('rb') as incoming, copied.open('xb') as outgoing:
                while chunk := incoming.read(1024**2):
                    remaining(); outgoing.write(chunk)
            if core.digest(copied) != source_hash: raise ValueError('SOURCE_COPY_MISMATCH')
            item = work / ('item-' + str(index).zfill(3)); item.mkdir(mode=0o700)
            payload = item / 'payload'; payload.mkdir(mode=0o700)
            row = {'id': index, 'source': str(copied), 'output': str(payload), 'source_sha256': source_hash,
                   'admission_verified': False, 'pages': None, 'inspection_reason': None}
            try:
                admission = native_inspection.inspect('pdf_admission', source=copied,
                    work_root=item / 'admission', deadline_seconds=remaining(), cancelled=cancelled, lock_fd=lock_fd)
                write_json_new(item / 'source-admission.json', admission)
                pages = admission.get('pages')
                if type(pages) is int and 0 < pages <= MAX_PAGES and admission.get('route') == 'existing_opendataloader':
                    row.update(admission_verified=True, pages=pages)
                    reference = native_inspection.inspect('read_reference', source=copied,
                        work_root=item / 'reference', deadline_seconds=remaining(), cancelled=cancelled, lock_fd=lock_fd)
                    write_json_new(payload / 'source-reference.local.json', {'page_texts': reference[0], 'metadata': reference[1]})
                else:
                    row['inspection_reason'] = ('SOURCE_REQUIRES_PRESERVATION_ROUTE' if admission.get('route') != 'existing_opendataloader'
                                                else 'SOURCE_ADMISSION_UNAVAILABLE')
            except ValueError as exc:
                # A document admission hold is independent; infrastructure,
                # cancellation, pin, deadline and monitor failures propagate.
                row['inspection_reason'] = ('PASSWORD_REQUIRED' if str(exc) == 'PASSWORD_REQUIRED' else
                    'PDF_SOURCE_ADMISSION_PAGE_LIMIT' if str(exc) == 'PDF_SOURCE_ADMISSION_PAGE_LIMIT' else 'PDF_SOURCE_ADMISSION_FAILED')
            requests.append(row)
        request = work / 'batch-request.local.json'
        write_json_new(request, {'schema': 'omniforge.odl-batch-request.v1', 'jobs': requests, 'version': receipt['version'],
            'java': receipt['java_path'], 'jar': receipt['jar_path'], 'java_sha256': receipt['java_sha256'],
            'jar_sha256': receipt['jar_sha256'], 'jvm_options': list(core.JVM_OPTIONS),
            'timeout': remaining(), 'output_root': str(work), 'max_output_bytes': MAX_OUTPUT_BYTES})
        # Existing quality helpers use the validated installed Markdown parser;
        # -I excludes user site/env paths while retaining that system runtime.
        command = [sys.executable, '-I', '-B', str(Path(__file__).with_name('odl_batch_worker.py')), str(request)]
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(work / 'tmp'), 'TMPDIR': str(work / 'tmp'), 'LANG': 'en_US.UTF-8'}
        with (work / 'stdout.txt').open('xb') as out, (work / 'stderr.txt').open('xb') as err:
            code = run_process(command, cwd=work, env=env, stdout=out, stderr=err, timeout=remaining(),
                               cancelled=cancelled, lock_fd=lock_fd)
        remaining()
        tools.validate_receipt(receipt)
        if code or not (work / 'group-outcome.json').is_file(): raise ValueError('ENGINE_EXTENSION_GROUP_INTERRUPTED')
        outcome = json.loads((work / 'group-outcome.json').read_text())
        if outcome.get('version') != receipt['version']: raise ValueError('ODL_BATCH_OUTCOME_CHANGED')
        output_bytes = _bytes(work / 'raw')
        for row, original in zip(requests, originals):
            if core.digest(original) != row['source_sha256'] or core.digest(Path(row['source'])) != row['source_sha256']:
                raise ValueError('SOURCE_CHANGED_DURING_RUN')
            output_bytes += _bytes(row['output'])
            if output_bytes > MAX_OUTPUT_BYTES: raise ValueError('ODL_BATCH_OUTPUT_RESOURCE_LIMIT')
            record = json.loads((Path(row['output']) / 'extension-outcome.json').read_text())
            if record.get('id') != row['id'] or record.get('source_sha256') != row['source_sha256'] or record.get('version') != receipt['version']:
                raise ValueError('ODL_BATCH_OUTCOME_CHANGED')
            if record.get('status') == 'candidate_created' and not row['admission_verified']:
                raise ValueError('ODL_BATCH_ADMISSION_BYPASSED')
        outcome['output_bytes'] = output_bytes
        outcome['elapsed_seconds'] = round(time.monotonic() - started, 3)
        return outcome
