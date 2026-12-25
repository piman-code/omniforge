"""Loopback-only HTTP interface for the installed offline document engines.

Paths are accepted only when confirming a scope. Queue requests use frozen
document IDs, never arbitrary file paths, commands, uploads or engine options.
Installation accepts fixed engine identifiers and an explicitly selected,
dedicated directory under the current user's home. This is application scope
validation, not an OS sandbox.
"""
import argparse
import errno
from contextlib import contextmanager
import fcntl
import hashlib
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from urllib.parse import quote, urlsplit
import uuid
import zipfile

from . import batch, convert as core, tools
from .engine_jobs import InstallationJobs, InstallationProblem

STATIC = Path(__file__).parent / "web_static"
ID = r"[a-f0-9]{32}"
JOB = r"(?:PDF|DOC)[0-9]{3,6}"


def worker_command(action,args):
    # A switched candidate must not spawn a worker importing the old cwd code.
    if action not in ('flow','batch','library'):
        raise ValueError('WORKER_ACTION_INVALID')
    root=getattr(core,'STATE_PROJECT_ROOT',None)
    if root is not None:
        isolation = ['-I'] if tools.PORTABLE_RECEIPTS is not None else []
        return [sys.executable,*isolation,'-B',str(Path(__file__).resolve().parents[1]/'run_omniforge.py'),
                action,'--state-project-root',str(root),*args]
    return [sys.executable,'-B','-m','omniforge.'+action,*args]


from .problems import Problem  # one class for the __main__ copy of this file and omniforge.web alike


class Application:
    def __init__(self, root=None):
        local = getattr(core,'STATE_PROJECT_ROOT',core.PROJECT) / ".local-runs"
        local.mkdir(exist_ok=True, mode=0o700)
        self.root = core.safe_path(root or local / "web", local)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.closing = False
        from .lifecycle import initialize
        initialize(self)
        self.workers = {}
        self.token = secrets.token_urlsafe(32)
        self.lock_fd = os.open(core.safe_path(self.root / "server.lock", self.root),
                               os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.lock_fd)
            raise RuntimeError("WEB_STATE_ALREADY_OPEN") from None
        self.registry = core.safe_path(self.root / "registry.sqlite", self.root)
        for suffix in ("-journal", "-wal", "-shm"):
            core.safe_path(Path(str(self.registry) + suffix), self.root)
        if not self.registry.exists():
            core.write_new(self.registry, b"")
        with self.db() as db:
            db.execute("PRAGMA journal_mode=TRUNCATE")
            db.execute("CREATE TABLE IF NOT EXISTS queues (id TEXT PRIMARY KEY, request_id TEXT UNIQUE, "
                       "selection TEXT NOT NULL, path TEXT, created_at TEXT NOT NULL)")
        self.installations = InstallationJobs(self.root)
        from .analysis import Jobs
        self.analyses = Jobs(self.root)
        from .retrieval_guardian import Jobs as RetrievalJobs
        self.retrieval = RetrievalJobs()
        from .markdown_privacy import Workspace
        self.markdown_edits = Workspace(forbidden_outputs=[self.root])
        from .markdown_batch import BatchWorkspace
        self.markdown_batch = BatchWorkspace(self.root / 'markdown-batch', forbidden_outputs=[self.root])
        self.folder_picker_lock = threading.Lock()
        self.note_exports = {}
        self.document_previews = {}
        self.document_preview_lock = threading.RLock()
        self.appearance_lock = threading.RLock()
        self.document_preview_pages = {}
        self.document_preview_semaphore = threading.BoundedSemaphore(4)
        from .library import Libraries
        self.libraries = Libraries(self.root)
        from .quality_jobs import Jobs as QualityJobs
        self.quality_jobs = QualityJobs(self.root / "quality-candidates", self.libraries)
        from .engine_tool_jobs import Jobs as EngineToolJobs
        self.engine_tools = EngineToolJobs(self.root / "engine-tools", self.libraries)
        from .engine_update_jobs import Jobs as EngineUpdateJobs
        self.engine_updates = EngineUpdateJobs(self)

    def engine_work_active(self):
        """Something that runs or changes an engine is going on, so the update screen must not replace one now."""
        if self.installations.is_active() or self.quality_jobs.is_active() or self.engine_tools.is_active():
            return True
        from .native_session import status
        return bool(status(self, cached=True)['worker_active'])

    def pick_markdown_folder(self, body):
        exact_keys(body, set())
        if sys.platform != 'darwin':
            raise Problem(409, 'NATIVE_FOLDER_PICKER_UNAVAILABLE')
        if not self.folder_picker_lock.acquire(blocking=False):
            raise Problem(409, 'NATIVE_FOLDER_PICKER_BUSY')
        try:
            # Explicit user click only; no supplied shell/AppleScript/code.
            result = subprocess.run(['/usr/bin/osascript', '-e',
                'POSIX path of (choose folder with prompt "OmniForge에서 열 폴더를 선택하세요")'],
                capture_output=True, timeout=60, check=False)
            if result.returncode:
                # User cancellation and a denied/unavailable OS picker need
                # different UI states. Never expose AppleScript diagnostics.
                cancelled = re.search(rb'\(-128\)', result.stderr or b'')
                raise Problem(409, 'NATIVE_FOLDER_PICKER_CANCELLED' if cancelled else 'NATIVE_FOLDER_PICKER_UNAVAILABLE')
            from .paths import directory_path
            return {'path':str(directory_path(result.stdout.decode('utf-8').strip()))}
        except subprocess.TimeoutExpired:
            raise Problem(409, 'NATIVE_FOLDER_PICKER_TIMEOUT') from None
        finally:
            self.folder_picker_lock.release()

    def open_workspace_folder(self, body):
        exact_keys(body, {'kind', 'library_id', 'job_id'})
        from .paths import directory_path
        if body.get('kind') == 'library':
            cfg = self.libraries.config(body.get('library_id'))
            target = directory_path(cfg['output_root'])
        elif body.get('kind') == 'markdown-batch':
            result = self.markdown_batch.status(body.get('job_id'))
            if not result.get('output_root') or not result.get('saved_documents'):
                raise Problem(409, 'MD_RESULT_NOT_SAVED')
            target = directory_path(result['output_root'])
        else:
            raise Problem(400, 'WORKSPACE_RESULT_INVALID')
        if not target.is_dir():
            raise Problem(409, 'RESULT_FOLDER_MISSING')
        if sys.platform != 'darwin':
            raise Problem(409, 'FOLDER_OPEN_UNAVAILABLE')
        try:
            result = subprocess.run(['/usr/bin/open', str(target)], capture_output=True, timeout=10, check=False)
        except subprocess.TimeoutExpired:
            raise Problem(409, 'FOLDER_OPEN_TIMEOUT') from None
        if result.returncode:
            raise Problem(409, 'FOLDER_OPEN_FAILED')
        return {'opened': True, 'path': str(target)}

    def _native_md_path(self, supplied, *, output=False):
        """Validate native-host MD paths before any scan/output side effects."""
        if not getattr(self, 'native_owner', None):
            return supplied
        from .paths import directory_path
        path = directory_path(supplied)
        if getattr(self, 'native_user_folders', False):
            return str(path)
        outputs = directory_path(self.root.parent / 'outputs')
        roots = [outputs] if output else [directory_path(self.native_input_root), outputs]
        if not any(path.is_relative_to(root) for root in roots):
            raise Problem(403, 'NATIVE_MD_OUTPUT_OUT_OF_SCOPE' if output else 'NATIVE_MD_INPUT_OUT_OF_SCOPE')
        return str(path)

    def workspace_document(self, body, *, _asset_pin=None):
        if self.closing: raise Problem(503, 'SERVER_STOPPING')
        if not isinstance(body, dict) or body.get('action') not in ('preview', 'open'):
            return self._workspace_document(body, _asset_pin=_asset_pin)
        if not self.document_preview_semaphore.acquire(timeout=.5):
            raise Problem(409, 'WORKSPACE_PREVIEW_BUSY')
        try:
            return self._workspace_document(body, _asset_pin=_asset_pin)
        finally:
            self.document_preview_semaphore.release()

    def _workspace_document(self, body, *, _asset_pin=None):
        """Open a registered source by document identity, never a supplied path.

        The same source pin is checked for preview and the explicit open click.
        No source bytes or names are written to diagnostic logs by this API.
        """
        exact_keys(body, {'queue_id', 'library_id', 'document_id', 'action'})
        from .library import database, load_binding, snapshot
        identifier = body.get('document_id')
        if not isinstance(identifier, str) or not re.fullmatch(ID, identifier):
            raise Problem(400, 'WORKSPACE_DOCUMENT_INVALID')
        action = body.get('action')
        if action not in ('preview', 'open'):
            raise Problem(400, 'WORKSPACE_DOCUMENT_INVALID')
        queue_id, library_id = body.get('queue_id'), body.get('library_id')
        if bool(queue_id) == bool(library_id):
            raise Problem(400, 'WORKSPACE_DOCUMENT_INVALID')
        if self.closing:
            raise Problem(503, 'SERVER_STOPPING')
        if queue_id:
            queue = self.queue(queue_id)
            binding = load_binding(queue, expected_queue_id=queue_id)
            cfg = binding['config']
            with database(queue / 'queue.sqlite') as db:
                row = db.execute('SELECT i.relative_path,i.snapshot_json,j.source_path '
                                 'FROM library_items i JOIN jobs j ON j.id=i.job_id '
                                 'WHERE i.document_id=?', (identifier,)).fetchone()
            if row is not None:
                receipt = json.loads(core.safe_path(queue / 'queue-created.json', queue).read_text())
                frozen_path = core.safe_path(queue / 'queue-items.json', queue)
                if core.digest(frozen_path) != receipt.get('items_sha256'):
                    raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
                frozen = next((item for item in json.loads(frozen_path.read_text())
                               if item.get('document_id') == identifier), None)
                if frozen is None or any(frozen.get(field) != row[field]
                                         for field in ('relative_path', 'snapshot_json', 'source_path')):
                    raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        else:
            cfg = self.libraries.config(library_id)
            with database(self.libraries.db_path(library_id)) as db:
                row = db.execute("SELECT relative_path,snapshot_json FROM entries "
                                 "WHERE document_id=? AND generation=(SELECT MAX(generation) "
                                 "FROM scans WHERE state='completed')", (identifier,)).fetchone()
        if row is None:
            raise Problem(404, 'WORKSPACE_DOCUMENT_NOT_FOUND')
        source_root = Path(self._native_md_path(cfg['input_root']))
        relative = row['relative_path']
        if (not isinstance(relative, str) or Path(relative).is_absolute()
                or '..' in Path(relative).parts or '\x00' in relative):
            raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        source = core.safe_path(source_root / relative, source_root)
        if queue_id and row['source_path'] != str(source):
            raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        expected = json.loads(row['snapshot_json'])
        before = source.stat(follow_symlinks=False)
        before_pin = [before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns]
        if not stat.S_ISREG(before.st_mode) or before_pin != expected:
            raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            observed = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
            if not stat.S_ISREG(info.st_mode) or observed != expected:
                raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
            kind, text, truncated = 'unsupported', '', False
            asset_meta, asset = {}, None
            if action == 'preview' and source.suffix.lower() not in ('.txt', '.md'):
                from .document_preview import read_preview
                asset_meta, asset = read_preview(descriptor, source.suffix.lower())
                kind = asset_meta['kind']
                text = asset_meta.get('preview_text', '')
            if action == 'preview' and source.suffix.lower() in ('.txt', '.md'):
                limit = 256 * 1024
                with os.fdopen(os.dup(descriptor), 'rb') as reader:
                    data = reader.read(limit + 1)
                truncated = len(data) > limit
                data = data[:limit]
                encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
                import codecs
                try:
                    text = codecs.getincrementaldecoder(encoding)(errors='strict').decode(data, final=not truncated)
                    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
                        text = ''
                    else:
                        kind = 'text'
                except UnicodeError:
                    text = ''
            if snapshot(source) != expected:
                raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        finally:
            os.close(descriptor)
        if self.closing:
            raise Problem(503, 'SERVER_STOPPING')
        result = {'name': relative, 'path': str(source), 'preview_kind': kind,
                  'preview_text': text, 'preview_truncated': truncated, 'opened': False,
                  'preview_fidelity': asset_meta.get('fidelity'),
                  'preview_reason': asset_meta.get('reason'),
                  'source_sha256': asset_meta.get('source_sha256')}
        if _asset_pin is not None:
            if asset is None or asset_meta.get('source_sha256') != _asset_pin.get('source_sha256') or hashlib.sha256(asset).hexdigest() != _asset_pin.get('preview_sha256'):
                raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
            return asset, asset_meta['content_type']
        if asset is not None:
            with self.document_preview_lock:
                now = time.monotonic()
                self.document_previews = {key: value for key, value in self.document_previews.items() if value['expires'] > now}
                if len(self.document_previews) >= 128:
                    oldest = min(self.document_previews, key=lambda key: self.document_previews[key]['expires'])
                    self.document_previews.pop(oldest)
                token = secrets.token_hex(32)
                self.document_previews[token] = {'body': dict(body), 'source_sha256': asset_meta['source_sha256'],
                    'preview_sha256': hashlib.sha256(asset).hexdigest(), 'expires': now + 3600,
                    'source_path': str(source), 'source_root': str(source_root)}
            result['preview_url'] = '/api/workspace/document-previews/' + token
        if action == 'open':
            if sys.platform != 'darwin':
                raise Problem(409, 'DOCUMENT_OPEN_UNAVAILABLE')
            try:
                opened = subprocess.run(['/usr/bin/open', str(source)], capture_output=True,
                                        timeout=10, check=False)
            except subprocess.TimeoutExpired:
                raise Problem(409, 'DOCUMENT_OPEN_TIMEOUT') from None
            if opened.returncode:
                raise Problem(409, 'DOCUMENT_OPEN_FAILED')
            result['opened'] = True
        return result

    def workspace_document_preview(self, token):
        with self.document_preview_lock:
            if self.closing: raise Problem(503, 'SERVER_STOPPING')
            pin = self.document_previews.get(token)
            if pin is None or pin['expires'] <= time.monotonic():
                raise Problem(404, 'WORKSPACE_PREVIEW_EXPIRED')
        return self.workspace_document(pin['body'], _asset_pin=pin)

    def _document_pdf_page_pin(self, token, page):
        if type(page) is not int or not 1 <= page <= 8192:
            raise Problem(400, 'WORKSPACE_PREVIEW_PAGE_INVALID')
        with self.document_preview_lock:
            if self.closing: raise Problem(503, 'SERVER_STOPPING')
            pin = self.document_previews.get(token)
            if pin is None or pin['expires'] <= time.monotonic():
                raise Problem(404, 'WORKSPACE_PREVIEW_EXPIRED')
            pin = dict(pin)
        _, mime = self.workspace_document(pin['body'], _asset_pin=pin)
        if mime != 'application/pdf': raise Problem(400, 'WORKSPACE_PREVIEW_PDF_REQUIRED')
        identity = {'body': pin['body'], 'source_sha256': pin['source_sha256'], 'page': page,
                    'renderer_sha256': core.digest(Path(__file__).with_name('pdf_ocr.py'))}
        request = 'document-page-' + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        return pin, request

    def workspace_pdf_page_start(self, token, body):
        exact_keys(body, {'page'})
        page = body.get('page'); pin, request = self._document_pdf_page_pin(token, page)
        # The global lock also protects conversion admission. Do not wait behind
        # a long read-only status proof; report busy rather than queue indefinitely.
        if not self.lock.acquire(timeout=1): raise Problem(409, 'WORKSPACE_PREVIEW_BUSY')
        try:
            if self.closing: raise Problem(503, 'SERVER_STOPPING')
            with self.document_preview_lock:
                known = request in self.document_preview_pages
                if not known and len(self.document_preview_pages) >= 64:
                    retired = False
                    for old in tuple(self.document_preview_pages):
                        try:
                            inactive = not self.engine_tools.status(old)['worker_active']
                        except ValueError as exc:
                            if str(exc) != 'ENGINE_TOOL_REQUEST_UNKNOWN' or self.engine_tools.is_active():
                                raise
                            inactive = True
                        if inactive:
                            self.document_preview_pages.pop(old)
                            retired = True
                            break
                    if not retired: raise Problem(409, 'WORKSPACE_PREVIEW_BUSY')
            sources = [{'path': pin['source_path'], 'sha256': pin['source_sha256'],
                        'document_id': pin['body']['document_id'],
                        **{key: pin['body'][key] for key in ('queue_id', 'library_id') if pin['body'].get(key)}}]
            status = self.engine_tools.prepare(request, 'pdf-preview', server_resolved_sources=sources,
                                               source_root=pin['source_root'], selected_pages=[page])
            with self.document_preview_lock:
                self.document_preview_pages.pop(request, None)
                self.document_preview_pages[request] = {'source_sha256': pin['source_sha256'], 'page': page}
            try:
                if not status['completed_candidates'] and not status['worker_active']:
                    if self.installations.is_active() or self.quality_jobs.is_active() or any(not worker['done'] for worker in self.workers.values()):
                        raise Problem(409, 'WORKER_ALREADY_ACTIVE')
                    status = self.engine_tools.start(request, timeout=60)
            except BaseException:
                if not known:
                    with self.document_preview_lock:
                        self.document_preview_pages.pop(request, None)
                raise
        finally:
            self.lock.release()
        return self.workspace_pdf_page(token, page)

    def workspace_pdf_page(self, token, page, *, image=False):
        pin, request = self._document_pdf_page_pin(token, page)
        # An evicted tracking entry retains its immutable engine-tool result.
        # The deterministic server-generated request and current source pin
        # authorize verified reuse without deleting artifacts or limiting page 65.
        status = self.engine_tools.status(request)
        if status.get('source_current') is not True: raise Problem(409, 'WORKSPACE_DOCUMENT_CHANGED')
        result = {'state': status['state'], 'page': page, 'request_id': request,
                  'source_sha256': pin['source_sha256'], 'quality_approved': False}
        if status.get('reason'): result['reason'] = status['reason']
        if not status['candidates']:
            if image: raise Problem(409, 'WORKSPACE_PREVIEW_PAGE_PENDING')
            return result
        if len(status['candidates']) != 1: raise Problem(409, 'WORKSPACE_PREVIEW_PAGE_PROOF_INVALID')
        candidate = status['candidates'][0]; evidence = candidate.get('engine_evidence', {})
        pages = evidence.get('pages', []); count = evidence.get('original_page_count')
        if (candidate.get('source_sha256') != pin['source_sha256'] or evidence.get('source_pages_pixel_verified') is not True
                or evidence.get('ocr_used') is not False or len(pages) != 1 or pages[0].get('page') != page
                or type(count) is not int or not page <= count <= 8192):
            raise Problem(409, 'WORKSPACE_PREVIEW_PAGE_PROOF_INVALID')
        rendered = pages[0]; width, height = rendered.get('width'), rendered.get('height')
        if (type(width) is not int or type(height) is not int or min(width, height) <= 0
                or max(width, height) > 8192 or width * height > 4_000_000):
            raise Problem(413, 'WORKSPACE_PREVIEW_PAGE_PIXEL_LIMIT')
        name = 'pages/page-%06d.png' % page
        artifact = next((item for item in candidate['artifacts'] if item['path'] == name), None)
        if not artifact or artifact['sha256'] != rendered.get('sha256') or artifact['bytes'] > 32 * 1024**2:
            raise Problem(409, 'WORKSPACE_PREVIEW_PAGE_PROOF_INVALID')
        result.update(state='completed', page_count=count, width=width, height=height,
                      fidelity='original_pdf_pixels', image_url='/api/workspace/document-previews/%s/pdf-page/%d/image' % (token, page))
        if image:
            file = self.engine_tools.artifact(request, candidate['candidate_id'], name)
            data = file.read_bytes()
            if len(data) != artifact['bytes'] or hashlib.sha256(data).hexdigest() != artifact['sha256']:
                raise Problem(409, 'WORKSPACE_PREVIEW_PAGE_PROOF_INVALID')
            return data, 'image/png'
        return result

    def _native_md_output(self, supplied=''):
        if not getattr(self, 'native_owner', None):
            return supplied
        return self._native_md_path(supplied or str(self.root.parent / 'outputs' / 'MD 사본'), output=True)

    def markdown_operation(self, operation, body):
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            if operation == 'open':
                exact_keys(body, {'input_root', 'recursive'})
                result = self.markdown_edits.open(self._native_md_path(body.get('input_root')), body.get('recursive', False))
                if getattr(self, 'native_owner', None):
                    result['default_output'] = self._native_md_output()
                    self.markdown_edits.scopes[result['id']]['default_output'] = result['default_output']
                return result
            if operation == 'search':
                exact_keys(body, {'scope_id', 'document_ids', 'options', 'rules'})
                return self.markdown_edits.search(body.get('scope_id'), body.get('document_ids'), body.get('options'),rules=body.get('rules'))
            if operation == 'recheck':
                exact_keys(body, {'export_id'})
                return self.markdown_edits.recheck(body.get('export_id'))
            exact_keys(body, {'preview_id', 'match_ids', 'output_root', 'include_assets'})
            result = self.markdown_edits.save(body.get('preview_id'), body.get('match_ids'),
                                               self._native_md_output(body.get('output_root', '')), body.get('include_assets', False))
            result['download_url'] = '/api/markdown/download/' + result['id']
            return result

    def _name_list_file(self, value, limit):
        """The bytes of an .xlsx the user dropped on the app: a plain file inside a folder the app may read.
        Never a link, never another kind of file, never more than the reader takes."""
        if not isinstance(value, str) or not value.startswith('/') or '\0' in value or len(value) > 4096:
            raise Problem(400, 'NAME_LIST_INVALID')
        path = Path(value)
        if path.suffix.lower() != '.xlsx' or '..' in path.parts:
            raise Problem(400, 'NAME_LIST_INVALID')
        try:
            folder = Path(self._native_md_path(str(path.parent)))
            if folder.resolve() != folder or path.parent.resolve() != folder:
                raise ValueError
            fd = os.open(folder / path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except Problem:
            raise
        except (OSError, ValueError):
            raise Problem(400, 'NAME_LIST_INVALID') from None
        try:
            status = os.fstat(fd)
            if not stat.S_ISREG(status.st_mode):
                raise Problem(400, 'NAME_LIST_INVALID')
            if status.st_size > limit:
                raise Problem(413, 'NAME_LIST_TOO_LARGE')
            os.set_blocking(fd, True)
            with os.fdopen(os.dup(fd), 'rb') as source:
                return source.read(limit + 1)
        except OSError:
            raise Problem(400, 'NAME_LIST_INVALID') from None
        finally:
            os.close(fd)

    def markdown_batch_operation(self, operation, body):
        # Long batch workers own their own locks. Holding Application.lock here
        # would block conversion/status/cancel while reading a large directory.
        if self.closing:
            raise Problem(503, 'SERVER_STOPPING')
        if operation == 'names-import':
            from .xlsx_names import MAX_INPUT, read_report
            if isinstance(body, dict) and set(body) == {'path'}:
                raw = self._name_list_file(body.get('path'), MAX_INPUT)
            else:
                exact_keys(body, {'xlsx_base64'})
                import base64
                encoded = body.get('xlsx_base64')
                if not isinstance(encoded, str) or len(encoded) > 14 * 1024 * 1024:
                    raise Problem(413, 'NAME_LIST_TOO_LARGE')
                try:
                    raw = base64.b64decode(encoded, validate=True)
                except (ValueError, TypeError):
                    raise Problem(400, 'NAME_LIST_INVALID') from None
            report = read_report(raw)
            return {**report, 'count': len(report['names'])}
        if operation == 'names-template-save':
            exact_keys(body, set())
            from . import convenience
            from .xlsx_names import save_template
            try:
                path = save_template(getattr(self, 'downloads_root', None) or Path.home() / 'Downloads' / 'OmniForge')
            except OSError:
                raise Problem(500, 'NAME_TEMPLATE_SAVE_FAILED') from None
            shown = True
            try:
                convenience._open(self, str(path), reveal=True)
            except Exception:
                shown = False  # the file is saved either way; the screen names its place
            return {'path': str(path), 'name': path.name, 'shown_in_finder': shown}
        if operation == 'import':
            exact_keys(body, {'draft_id'})
            with self.markdown_edits.lock:
                scope = self.markdown_edits._get(self.markdown_edits.scopes, body.get('draft_id'))
                self.markdown_edits._root(scope)
                if getattr(self, 'native_owner', None):
                    scope = dict(scope, default_output=self._native_md_output())
                return self.markdown_batch.import_scope(scope)
        if getattr(self, 'native_owner', None) and operation in ('open', 'apply'):
            if not isinstance(body, dict):
                raise Problem(400, 'MD_BATCH_REQUEST_INVALID')
            body = dict(body)
            if operation == 'open':
                exact_keys(body, {'input_root', 'recursive'})
                body['input_root'] = self._native_md_path(body.get('input_root'))
                if not getattr(self, 'native_user_folders', False):
                    body['default_output'] = self._native_md_output()
            else:
                supplied = body.get('output_root', '')
                body['output_root'] = (self._native_md_path(supplied, output=True) if supplied else '') if getattr(self, 'native_user_folders', False) else self._native_md_output(supplied)
        return self.markdown_batch.dispatch(operation, body)

    def vault_sync_operation(self, operation, body):
        if self.closing:
            raise Problem(503, 'SERVER_STOPPING')
        if operation in ('open', 'save', 'preview', 'follow-preview') and isinstance(body, dict):
            body = dict(body, source_root=self._native_md_path(body.get('source_root')),
                        target_root=self._native_md_path(body.get('target_root'), output=True))
        with self.lock:
            if getattr(self, 'vault_sync', None) is None:
                from .vault_sync import VaultSync
                self.vault_sync = VaultSync(self)
        return self.vault_sync.operation(operation, body)

    def note_source(self, key, job, body):
        exact_keys(body, {'profile', 'source_sha256'})
        profile = body.get('profile', 'obsidian')
        from .bundles import validate_profile
        validate_profile(profile)
        descriptor, files = self.result(key, job, profile=profile)
        if not isinstance(body.get('source_sha256'), str) or body['source_sha256'] != descriptor.get('source_sha256'):
            raise Problem(409, 'RESULT_CHANGED')
        if descriptor.get('bundle_export', {}).get('status') == 'changed':
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
        original, original_files = self.result(key, job)
        source = next(path for name, path, _ in original_files if name == 'source.md')
        from . import flow
        scope = flow._queue_scope(self.queue(key))
        if scope is None:
            raise Problem(409, 'EXPORT_OUTPUT_SCOPE_REQUIRED')
        from .paths import validate_scope
        validate_scope(scope)
        pin = (original['attempt_id'], descriptor['source_sha256'], tuple((n, sha) for n, _, sha in files))
        return descriptor, files, source.parent.parent, scope, pin

    def prepare_cleanup(self, key, job, body):
        from . import note_package
        from .markdown_privacy import read_file, digest, MAX_ASSET_BYTES
        with self.lock:
            if self.closing: raise Problem(503, 'SERVER_STOPPING')
            descriptor, files, run, scope, pin = self.note_source(key, job, body)
            source_files = self.note_bytes(files)
            meta = {'reading_note': descriptor.get('reading_note', 'source.md'), 'profile': descriptor['export_profile'], 'source_sha256': descriptor['source_sha256'],
                        'queue_id': key, 'document_id': job, 'attempt_id': descriptor['attempt_id']}
            projected, public = note_package.project(source_files, meta)
            stage = core.allocate_run(self.root / 'markdown-drafts')
            hashes = {}
            for name, data in projected.items():
                target = core.safe_path(stage / name, stage)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                core.write_new(target, data)
                hashes[name] = digest(data)
            def validate():
                _, _, _, _, current = self.note_source(key, job, body)
                if current != pin: raise Problem(409, 'RESULT_CHANGED')
                for name, sha in hashes.items():
                    if digest(read_file(stage, name, MAX_ASSET_BYTES)) != sha:
                        raise Problem(409, 'RESULT_CHANGED')
            value = self.markdown_edits.open_selected(stage, [public['reading_note']],
                default_output=Path(scope['output_root']) / '정리한 문서', validator=validate, asset_hashes={m['output']: hashes[m['output']] for m in public['asset_mapping']},
                document_hashes={public['reading_note']: hashes[public['reading_note']]})
            # Public transition has IDs only; source paths never come from the browser.
            return {'scope_id': value['id'], 'cleanup_url': '/cleanup#draft=' + value['id'],
                    'batch_cleanup_url': '/md-batch#draft=' + value['id'],
                    'reading_note': public['reading_note'], 'asset_count': len(public['asset_mapping'])}

    def cleanup_draft(self, key):
        with self.lock:
            scope = self.markdown_edits._get(self.markdown_edits.scopes, key)
            if not scope.get('validator'): raise Problem(404, 'DRAFT_NOT_FOUND')
            self.markdown_edits._root(scope)
            return {'id': key, 'documents': scope['documents'], 'managed_result': True,
                    'default_output': scope['default_output'], 'recursive': False}

    @staticmethod
    def note_bytes(files):
        from .markdown_privacy import read_file, MAX_ASSET_BYTES
        result = {}; total = 0
        if len(files) > 10000: raise Problem(409, 'BUNDLE_COMPACT_LIMIT')
        for name, path, sha in files:
            if isinstance(path, bytes):
                data = path
            else:
                data = read_file(path.parent, path.name, MAX_ASSET_BYTES)
            total += len(data)
            if len(data) > MAX_ASSET_BYTES or total > 128 * 1024**2:
                raise Problem(409, 'BUNDLE_COMPACT_LIMIT')
            if hashlib.sha256(data).hexdigest() != sha:
                raise Problem(409, 'RESULT_CHANGED')
            result[name] = data
        return result

    def export_note(self, key, job, body):
        from . import note_package
        with self.lock:
            if self.closing: raise Problem(503, 'SERVER_STOPPING')
            descriptor, files, run, scope, pin = self.note_source(key, job, body)
            source_files = self.note_bytes(files)
            metadata = {'reading_note': descriptor.get('reading_note', 'source.md'),
                        'profile': descriptor['export_profile'], 'source_sha256': descriptor['source_sha256'],
                        'queue_id': key, 'document_id': job, 'attempt_id': descriptor['attempt_id']}
            # Export precisely the selected verified preview bytes, including a
            # previously persisted Obsidian note. Never rebuild a different note.
            new = note_package.export_files('document-' + job.lower(), source_files,
                metadata, Path(scope['output_root']), scope=scope)
            if self.note_source(key, job, body)[-1] != pin: raise Problem(409, 'RESULT_CHANGED')
            receipt = json.loads((new / 'export.json').read_text())
            identifier = uuid.uuid4().hex
            tracked = {p.relative_to(new).as_posix(): core.digest(p) for p in new.rglob('*') if p.is_file()}
            self.note_exports[identifier] = (key, job, dict(body), pin, scope, new, receipt, tracked)
            while len(self.note_exports) > 32: self.note_exports.pop(next(iter(self.note_exports)))
            return {'id': identifier, 'profile': receipt['profile'], 'contents': 'compact',
                    'download_url': '/api/notes/' + identifier + '/bundle.zip', 'path': str(new)}

    def note_bundle(self, identifier):
        with self.lock:
            if identifier not in self.note_exports: raise Problem(404, 'NOTE_EXPORT_EXPIRED')
            key, job, body, pin, scope, new, receipt, tracked = self.note_exports[identifier]
            if self.note_source(key, job, body)[-1] != pin: raise Problem(409, 'RESULT_CHANGED')
            for name, sha in tracked.items():
                path = core.safe_path(new / name, Path(scope['output_root']))
                if not path.is_file() or core.digest(path) != sha: raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
            path = core.safe_path(new / receipt['zip'], Path(scope['output_root']))
            from .markdown_privacy import read_file
            data = read_file(new, receipt['zip'], 66 * 1024**2)
            if hashlib.sha256(data).hexdigest() != receipt['zip_sha256']:
                raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
            return path.name, data

    @contextmanager
    def db(self):
        core.safe_path(self.registry, self.root)
        db = sqlite3.connect(self.registry, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def catalog(self, documents=False):
        from .documents import EXTENSIONS
        core.safe_path(core.DATA_ROOT, core.DATA_ROOT)
        found = {}
        for directory, dirs, names in os.walk(core.DATA_ROOT, followlinks=False):
            dirs[:] = []  # Legacy API also defaults to immediate children only.
            for name in sorted(names):
                extension = Path(name).suffix.lower()
                if name.startswith(".") or extension not in (EXTENSIONS if documents else {'.pdf'}):
                    continue
                path = Path(directory) / name
                if path.is_symlink() or not path.is_file():
                    continue
                path = core.safe_path(path, core.DATA_ROOT)
                relative = str(path.relative_to(core.DATA_ROOT))
                key = hashlib.sha256(relative.encode()).hexdigest()[:32]
                found[key] = (path, {"id": key, "name": relative, "bytes": path.stat().st_size,
                                     "format": extension.lstrip('.')})
        return found

    def scope(self, key):
        from . import flow, paths
        if not isinstance(key, str) or not re.fullmatch(ID, key):
            raise Problem(400, "INVALID_SCOPE_ID")
        scope = flow.load_scope(key, self.root)
        paths.validate_scope(scope)
        from .formats import inventory
        return {"id": scope["id"], "input_root": scope["input_root"],
                "output_root": scope["output_root"], "recursive": scope["recursive"],
                "documents": [{k: v for k, v in doc.items() if k in
                               {"id", "name", "bytes", "format"}} for doc in scope["documents"]],
                "formats": inventory()}

    def confirm_scope(self, body):
        from . import flow, paths
        exact_keys(body, {"input_root", "output_root", "recursive"})
        if not {"input_root", "output_root"} <= set(body):
            raise Problem(400, "INVALID_REQUEST_FIELDS")
        with self.lock:
            if self.closing:
                raise Problem(503, "SERVER_STOPPING")
            scope = paths.create_scope(body["input_root"], body["output_root"],
                                       recursive=body.get("recursive", False), state_root=self.root)
            flow.save_scope(scope, self.root)
            return self.scope(scope["id"])

    def queue(self, key):
        if not isinstance(key, str) or not re.fullmatch(ID, key):
            raise Problem(400, "INVALID_QUEUE_ID")
        with self.db() as db:
            row = db.execute("SELECT * FROM queues WHERE id=?", (key,)).fetchone()
        if row is None:
            raise Problem(404, "QUEUE_NOT_FOUND")
        if not row["path"]:
            raise Problem(409, "QUEUE_CREATION_INTERRUPTED")
        queue_root = self.root / "queues"
        queue = core.safe_path(Path(row["path"]), queue_root)
        if not queue.parent.samefile(queue_root) or not re.fullmatch(r"run-[0-9]+", queue.name):
            raise Problem(409, "QUEUE_PATH_INVALID")
        if (queue/'library.json').exists():
            from .library import load_binding
            load_binding(queue,expected_queue_id=key)
        return queue

    def locked_elsewhere(self, queue):
        try:
            with batch.worker_lock(queue):
                return False
        except RuntimeError:
            return True

    def status(self, key, profile='default', offset=0):
        from .bundles import validate_profile
        profile = validate_profile(profile)
        with self.lock:
            queue = self.queue(key)
            library_queue = (queue / 'library.json').exists()
        # Full source/receipt/artifact validation remains unchanged. It can
        # inspect many saved results on a cold start and must not hold the app
        # lock needed by new-folder admission, cancellation or native quit.
        if library_queue:
            value = self.libraries.status(queue, offset=offset)
        elif (queue / "scope.json").exists():
            from . import flow
            value = flow.status(queue, profile=profile)
        else:
            value = batch.status(queue)
        # Refresh owned worker state after the potentially long validation;
        # never report a worker snapshot captured before that read completed.
        with self.lock:
            record = self.workers.get(key)
            active = bool(record and not record["done"])
            locked = self.locked_elsewhere(queue)
            active = active or locked
            value.pop("queue", None)
            value.update(id=key, worker_active=active,
                         cleanup_pending=bool(record and record["done"] and locked),
                         cancel_pending=bool(record and record["cancel"] and not record["done"]),
                         last_exit_code=record["exit"] if record else None)
            if record and record.get('action') == 'export' and record['done'] and record['cancel'] and record['exit'] == 130:
                value['export_cancelled'] = True
            if record and record.get("log_error"):
                value["worker_error"] = record["log_error"]
        if value["state"] in ("starting", "running") and not active:
            value["state"] = "interrupted"
        from .lifecycle import stop_reason
        value['resume_allowed'] = not active and value['state'] in ('cancelled', 'interrupted')
        if value['state'] == 'stopped':
            value['protective_stop_reason'] = stop_reason(queue)
        if library_queue:
            for item in value['items']:
                if item['state']=='running' and not active:item['state']='interrupted'
            return value
        database = batch.connect(queue)
        try:
            names = {row["id"]: Path(row["source_path"]).name
                     for row in database.execute("SELECT id,source_path FROM jobs")}
        finally:
            database.close()
        for item in value["items"]:
            item["name"] = names.get(item["id"], item["id"])
            item.pop("run", None)
            if item["state"] == "running" and not active:
                item["state"] = "interrupted"
        return value

    def provenance_queues(self):
        """Bounded registry view for note provenance (1001 detects overflow)."""
        with self.db() as db:
            return [dict(row) for row in db.execute('SELECT id,path FROM queues WHERE path IS NOT NULL LIMIT 1001')]

    def queues(self):
        with self.db() as db:
            keys = [r[0] for r in db.execute("SELECT id FROM queues WHERE path IS NOT NULL ORDER BY created_at DESC")]
        return {"items": [self.status(key) for key in keys if not (self.queue(key)/'library.json').exists()]}

    def library_queues(self):
        # History discovery is metadata, never content/quality verification.
        # Calling status for every history item re-hashes every published result
        # before startup can select even one queue. Only the selected /page route
        # performs the existing full validation.
        from .native_session import _queue_lock
        from .conversion_options import from_binding
        with self.db() as db:
            rows = db.execute('SELECT id,path FROM queues WHERE path IS NOT NULL ORDER BY created_at DESC').fetchall()
        items = []
        for row in rows:
            key = row['id']
            value = {'id': key, 'state': 'unavailable', 'worker_active': False,
                     'counts': {}, 'total': None, 'items': [],
                     'counts_complete': False, 'verification': 'metadata_only'}
            try:
                if not isinstance(key, str) or not re.fullmatch(ID, key):
                    raise ValueError('INVALID_QUEUE_ID')
                queue_root = self.root / 'queues'
                queue = core.safe_path(Path(row['path']), queue_root)
                if not queue.parent.samefile(queue_root) or not re.fullmatch(r'run-[0-9]+', queue.name):
                    raise ValueError('QUEUE_PATH_INVALID')
                marker = core.safe_path(queue / 'library.json', queue)
                if not marker.exists():
                    continue
                def read_metadata(path):
                    if path.stat().st_size > 1024 * 1024:
                        raise ValueError('LIBRARY_HISTORY_METADATA_LIMIT')
                    return json.loads(path.read_text())
                binding = read_metadata(marker)
                frozen = read_metadata(core.safe_path(queue / 'queue-created.json', queue))
                lib = binding.get('library_id')
                if (binding.get('schema') != 'omniforge.library-queue.v1'
                        or binding.get('queue_id') != key or frozen.get('queue_id') != key
                        or frozen.get('library_sha256') != core.digest(marker)
                        or binding.get('state_root') != str(self.root)
                        or not isinstance(lib, str) or not re.fullmatch(ID, lib)):
                    raise ValueError('LIBRARY_QUEUE_OWNER_CHANGED')
                registration = core.safe_path(self.libraries.root / lib / 'registration.json', self.libraries.root)
                config = read_metadata(registration)
                if config.get('id') != lib or core.digest(registration) != binding.get('registration_sha256'):
                    raise ValueError('LIBRARY_OWNER_CHANGED')
                from .vault_sync import owns_library_output
                if owns_library_output(self, config.get('output_root')):
                    continue  # vault sync's own conversion: its tab shows and resumes it
                queue_db = core.safe_path(queue / 'queue.sqlite', queue)
                db = sqlite3.connect(queue_db.as_uri() + '?mode=ro', uri=True, timeout=1)
                try:
                    db.execute('PRAGMA query_only=ON')
                    recorded_counts = dict(db.execute('SELECT state,COUNT(*) FROM jobs GROUP BY state'))
                    control = db.execute('SELECT state FROM control WHERE id=1').fetchone()
                finally:
                    db.close()
                if control is None:
                    raise ValueError('QUEUE_CONTROL_UNAVAILABLE')
                locked, unknown = _queue_lock(queue, recorded_counts)
                record = self.workers.get(key)
                active = bool(record and not record.get('done', False)) or locked or unknown
                # Completed/reused counts are deliberately not exposed as verified
                # counts. A UI must load the selected queue page before using them.
                value.update(library_id=lib, generation=binding.get('generation'),
                             state='running' if active else 'saved', worker_active=active,
                             recorded_state=control[0], total=sum(recorded_counts.values()),
                             conversion_options=from_binding(binding))
                if unknown:
                    value['lifecycle_error'] = 'NATIVE_QUEUE_LOCK_STATUS_UNKNOWN'
            except (Problem, OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError) as exc:
                record = self.workers.get(key)
                value.update(error=getattr(exc, 'code', None) or batch.safe_error(exc),
                             worker_active=bool(record and not record.get('done', False)))
            items.append(value)
        return {'items': items}

    def create(self, body):
        exact_keys(body, {"request_id", "pdf_ids", "document_ids", "scope_id", "export_profile"})
        from .bundles import validate_profile
        validate_profile(body.get("export_profile", "default"))
        if ('pdf_ids' in body) == ('document_ids' in body):
            raise Problem(400, "INVALID_SELECTION")
        request = body.get("request_id")
        if not isinstance(request, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request):
            raise Problem(400, "INVALID_REQUEST_ID")
        documents = 'document_ids' in body
        selected = body.get("document_ids" if documents else "pdf_ids")
        if (not isinstance(selected, list) or not 1 <= len(selected) <= 1000 or
                any(not isinstance(i, str) or not re.fullmatch(ID, i) for i in selected)):
            raise Problem(400, "INVALID_SELECTION")
        selected = sorted(set(selected))
        scope_id = body.get("scope_id")
        if "scope_id" in body and (not documents or not isinstance(scope_id, str) or not re.fullmatch(ID, scope_id)):
            raise Problem(400, "INVALID_SCOPE_ID")
        selection = json.dumps({"scope_id": scope_id, "document_ids": selected}) if scope_id else json.dumps(selected)
        with self.lock:
            if self.closing:
                raise Problem(503, "SERVER_STOPPING")
            with self.db() as db:
                prior = db.execute("SELECT * FROM queues WHERE request_id=?", (request,)).fetchone()
                if prior:
                    if prior["selection"] != selection:
                        raise Problem(409, "REQUEST_ID_CONFLICT")
                    return self.status(prior["id"]), False
                if scope_id:
                    from . import flow, paths
                    scope = flow.load_scope(scope_id, self.root)
                    paths.resolve_documents(scope, selected)
                else:
                    catalog = self.catalog(documents=documents)
                    if any(i not in catalog for i in selected):
                        raise Problem(400, "UNKNOWN_DOCUMENT_ID" if documents else "UNKNOWN_PDF_ID")
                key = uuid.uuid4().hex
                # Persist intent before creating files. After a crash, an unresolved
                # intent is rejected rather than silently making a duplicate queue.
                db.execute("INSERT INTO queues VALUES(?,?,?,NULL,?)", (key, request, selection, batch.now()))
            queue = (flow.create_queue(scope, selected, self.root / "queues") if scope_id else
                     batch.create_queue([catalog[i][0] for i in selected], self.root / "queues"))
            with self.db() as db:
                db.execute("UPDATE queues SET path=? WHERE id=?", (str(queue), key))
            return self.status(key), True

    def library_queue(self, library_id, body):
        fields=('selected_ids','excluded_ids','naming','markdown_with_html','order','split_pdf','pdf_chunk_pages','output_layout','compare')
        exact_keys(body, {'request_id','generation','mode',*fields})
        if 'compare' in body and (not isinstance(body['compare'],dict) or type(body['compare'].get('enabled',False)) is not bool):
            raise Problem(400,'WORKSPACE_COMPARE_INVALID')
        request=body.get('request_id')
        if not isinstance(request,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request):
            raise Problem(400,'INVALID_REQUEST_ID')
        selection_body={'library_id':library_id,'generation':body.get('generation'),'mode':body.get('mode','focus')}
        selection_body.update({field:body[field] for field in fields if field in body})
        selection=json.dumps(selection_body,sort_keys=True)
        # Resolve idempotent retries without repeating slow folder comparison.
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            self.libraries.config(library_id)
            with self.db() as db:prior=db.execute('SELECT * FROM queues WHERE request_id=?',(request,)).fetchone()
            if prior and prior['selection']!=selection:raise Problem(409,'REQUEST_ID_CONFLICT')
        if prior:return self.status(prior['id'])
        options={field:body[field] for field in fields if field in body}
        compare=options.pop('compare', None)
        if compare and compare.get('enabled'):
            from .workspace_tools import validate_missing_selection
            if 'excluded_ids' in options or 'selected_ids' not in options:raise Problem(400,'WORKSPACE_COMPARE_SELECTION_REQUIRED')
            # B may be a slow volume. Lifecycle admission tracks this request,
            # while status/quit can still acquire the global application lock.
            options['selected_ids']=validate_missing_selection(self, library_id, body.get('generation'), options['selected_ids'], compare, naming=options.get('naming','plain'),output_layout=options.get('output_layout','notes'))
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            self.libraries.config(library_id)
            with self.db() as db:prior=db.execute('SELECT * FROM queues WHERE request_id=?',(request,)).fetchone()
            if prior:
                if prior['selection']!=selection:raise Problem(409,'REQUEST_ID_CONFLICT')
                key=prior['id']
            else:
                key=uuid.uuid4().hex
                queue=self.libraries.create_queue(library_id,body.get('generation'),self.root/'queues',key,body.get('mode','focus'),**options)
                with self.db() as db:db.execute('INSERT INTO queues VALUES(?,?,?,?,?)',(key,request,selection,str(queue),batch.now()))
        return self.status(key)

    def engine_tool_operation(self, action, body):
        if action=='history':
            exact_keys(body,{'queue_id','job_id','source_sha256','offset','limit'})
            if body.get('queue_id'):self.queue(body['queue_id'])
            return self.engine_tools.history(**body)
        if action=='prepare':
            exact_keys(body,{'request_id','operation','queue_id','job_ids','markdown','engine','selected_pages'})
            operation=body.get('operation');rows=[];source_root=None
            if operation!='hancom-new':
                key,ids=body.get('queue_id'),body.get('job_ids')
                if not isinstance(key,str) or not re.fullmatch(ID,key) or not isinstance(ids,list) or not 1<=len(ids)<=8 or len(set(ids))!=len(ids) or any(not isinstance(i,str) or not re.fullmatch(JOB,i) for i in ids):raise Problem(400,'ENGINE_TOOL_SELECTION_INVALID')
                from .library_failure import frozen_item
                from .library import snapshot
                queue=self.queue(key);total=0
                for job in ids:
                    binding,item=frozen_item(queue,job)
                    source_root=Path(binding['config']['input_root'])
                    source=core.safe_path(source_root/item['relative_path'],source_root)
                    if snapshot(source)!=json.loads(item['snapshot_json']):raise Problem(409,'ENGINE_TOOL_SOURCE_CHANGED')
                    total+=source.stat().st_size
                    if total>256*1024**2:raise Problem(413,'ENGINE_TOOL_SOURCE_LIMIT')
                    rows.append({'path':str(source),'sha256':core.digest(source),'library_id':binding['library_id'],
                        'generation':binding['generation'],'document_id':item['document_id'],'job_id':job,'queue_id':key})
            with self.lock:
                if self.closing:raise Problem(503,'SERVER_STOPPING')
                options={k:body[k] for k in ('markdown','engine','selected_pages') if k in body}
                return self.engine_tools.prepare(body.get('request_id'),operation,server_resolved_sources=rows,source_root=source_root,**options)
        exact_keys(body,{'request_id'})
        request=body.get('request_id')
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            if action=='start':
                if self.installations.is_active() or self.quality_jobs.is_active() or any(not w['done'] for w in self.workers.values()):raise Problem(409,'WORKER_ALREADY_ACTIVE')
                # Page previews and page OCR run the app's own tools, never one of the three replaceable engines.
                if self.engine_tools.status(request).get('operation') not in ('pdf-ocr', 'pdf-preview'): self.engine_updates.guard()
                return self.engine_tools.start(request)
            if action=='cancel':return self.engine_tools.cancel(request)
            return self.engine_tools.status(request)

    def engine_tool_artifact(self,request,index,artifact_index):
        status=self.engine_tools.status(request)
        if not 0<=index<len(status['candidates']):raise Problem(404,'ENGINE_TOOL_ARTIFACT_UNKNOWN')
        candidate=status['candidates'][index]
        if not 0<=artifact_index<len(candidate['artifacts']):raise Problem(404,'ENGINE_TOOL_ARTIFACT_UNKNOWN')
        info=candidate['artifacts'][artifact_index]
        path=self.engine_tools.artifact(request,candidate['candidate_id'],info['path'])
        return path,Path(info['path']).name

    def quality_operation(self, action, body):
        if action=='history':
            exact_keys(body,{'queue_id','job_id','source_sha256','offset','limit'})
            self.queue(body.get('queue_id'))
            return self.quality_jobs.history(**body)
        allowed = {'queue_id','job_id','selected_pages','markdown_with_html'} if action=='plan' else ({'queue_id','job_id','selected_pages','markdown_with_html','request_id','full_document'} if action=='prepare' else {'request_id','version_id','expected_manifest_sha256'} if action=='select' else {'request_id'})
        exact_keys(body,allowed)
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            if action in ('plan','prepare'):
                key,job=body.get('queue_id'),body.get('job_id')
                if not isinstance(key,str) or not re.fullmatch(ID,key) or not isinstance(job,str) or not re.fullmatch(JOB,job):raise Problem(400,'QUALITY_SELECTION_INVALID')
                queue=self.queue(key)
                if self.locked_elsewhere(queue):raise Problem(409,'WORKER_ALREADY_ACTIVE')
                options={k:body[k] for k in ('selected_pages','markdown_with_html') if k in body}
                if action=='plan':return self.quality_jobs.plan(queue,job,**options)
                if 'full_document' in body:
                    if type(body['full_document']) is not bool:raise Problem(400,'QUALITY_SELECTION_INVALID')
                    options['full_document']=body['full_document']
                return self.quality_jobs.prepare(queue,job,body.get('request_id'),**options)
            request=body.get('request_id')
            if action=='start':
                if self.engine_tools.is_active() or self.installations.is_active() or any(not w['done'] for w in self.workers.values()):raise Problem(409,'WORKER_ALREADY_ACTIVE')
                self.engine_updates.guard()
                return self.quality_jobs.start(request)
            if action=='select':return self.quality_jobs.select(request,body.get('version_id'),body.get('expected_manifest_sha256'))
            if action=='versions':return {'versions':self.quality_jobs.list_versions(request)}
            if action=='cancel':return self.quality_jobs.cancel(request)
            return self.quality_jobs.status(request)

    def quality_candidate(self, request, version):
        from .pdf_reprocess import _read
        if not re.fullmatch(r'run-[0-9]+',version):raise Problem(400,'QUALITY_VERSION_INVALID')
        view=self.quality_jobs.candidate_view(request,version)
        candidate,manifest=view['run'],view['manifest']
        note=core.safe_path(candidate/'results/source.md',candidate)
        if note.stat().st_size>4*1024**2:raise Problem(413,'PREVIEW_INPUT_TOO_LARGE')
        return {'note':note.read_text(), 'quality':manifest.get('quality',{}),
                'comparison':view['comparison'], 'adoption_gate':view['adoption_gate'],
                'manifest_sha256':core.digest(candidate/'results/manifest.json'),
                'meaning_verified':False,'version_id':version}

    def quality_download(self, request, version, pin, kind):
        """Export a pinned comparison version without replacing its baseline."""
        from .pdf_reprocess import _read,_baseline
        from .bundles import collect,_archive_files
        from .library_export import MAX_PACKAGE_BYTES,MAX_RECEIPT_BYTES
        if kind not in ('note.md','bundle.zip') or not re.fullmatch(r'[a-f0-9]{64}',pin):
            raise Problem(400,'QUALITY_VERSION_INVALID')
        versions=self.quality_jobs.list_versions(request)
        owned=next((v for v in versions if v['id']==version and v['state']=='verified'),None)
        if not owned or owned['manifest_sha256']!=pin:raise Problem(409,'QUALITY_CANDIDATE_CHANGED')
        run=self.quality_jobs.candidate_result_root(request,version).parent
        if core.digest(run/'results/manifest.json')!=pin:raise Problem(409,'QUALITY_CANDIDATE_CHANGED')
        prefix,files,_=collect(run,byte_budget=MAX_PACKAGE_BYTES,metadata_budget=MAX_RECEIPT_BYTES,comparison_at_root=True)
        if sum(map(len,files.values()))>MAX_PACKAGE_BYTES:raise Problem(413,'LIBRARY_OUTPUT_PACKAGE_LIMIT')
        if core.digest(run/'results/manifest.json')!=pin:raise Problem(409,'QUALITY_CANDIDATE_CHANGED')
        if kind=='note.md':return prefix+'-'+version+'.md',files['source.md']
        return _archive_files(prefix+'-'+version,files)

    def start_library(self,key,action,body,*,only_jobs=None):
        # only_jobs: in-process callers narrow a retry to some failed jobs; not part of the HTTP body.
        exact_keys(body,{'timeout'})
        timeout=body.get('timeout',300)
        if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or not 0<timeout<=3600:
            raise Problem(400,'INVALID_TIMEOUT')
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            queue=self.queue(key)
            status = self.libraries.status(queue)
            if status['state'] == 'stopped':
                raise Problem(409, 'QUEUE_PROTECTIVE_STOP_REQUIRES_REVIEW')
            from .library import load_binding,CATALOG_SCHEMA
            if load_binding(queue)['config'].get('catalog_schema')!=CATALOG_SCHEMA:raise Problem(409,'LIBRARY_CATALOG_REQUIRES_NEW_REGISTRATION')
            if self.quality_jobs.is_active() or self.engine_tools.is_active():raise Problem(409,'WORKER_ALREADY_ACTIVE')
            if self.installations.is_active():raise Problem(409,'ENGINE_INSTALL_ALREADY_ACTIVE')
            self.engine_updates.guard()
            if any(not r['done'] for r in self.workers.values()) or self.locked_elsewhere(queue):raise Problem(409,'WORKER_ALREADY_ACTIVE')
            retry_request=None
            if action=='retry':
                from .library import prepare_retry
                try:retry_request=prepare_retry(queue,None if only_jobs is None else frozenset(only_jobs))
                except ValueError as exc:raise Problem(409,str(exc)) from exc
            invocation=core.allocate_run(queue/'workers')
            from .library import prepare_start
            start_token=prepare_start(queue)
            try:
                command=worker_command('library',['run',str(queue),'--timeout',str(timeout),'--start-token',start_token])
                if retry_request:command.extend(['--retry-request',retry_request])
                core.write_new(invocation/'command.json',command)
                with (invocation/'stdout.txt').open('xb') as out,(invocation/'stderr.txt').open('xb') as err:
                    process=subprocess.Popen(command,cwd=core.PROJECT,stdout=out,stderr=err,stdin=subprocess.DEVNULL)
            except BaseException:
                with batch.connect(queue,timeout=1) as db:
                    db.execute("UPDATE control SET state='stopped' WHERE id=1 AND state='starting' AND token=?",(start_token,))
                raise
            record={'process':process,'done':False,'cancel':False,'exit':None,'invocation':invocation,'action':'library'}
            self.workers[key]=record
            thread=threading.Thread(target=self.supervise,args=(key,queue,record),daemon=True)
            record['thread']=thread;thread.start()
            return self.status(key)

    def start(self, key, action, body):
        exact_keys(body, {"timeout", "export_profile", "ocr_mode", "job_ids", "markdown_with_html"})
        from .bundles import validate_profile
        profile = validate_profile(body.get("export_profile", "default"))
        from .documents import validate_ocr_mode
        try:
            ocr_mode = validate_ocr_mode(body.get("ocr_mode", "basic"))
        except ValueError as exc:
            raise Problem(400, "INVALID_OCR_MODE") from exc
        from .conversion_options import validate as validate_conversion_options
        markdown_with_html = validate_conversion_options(body.get("markdown_with_html", False))["markdown_with_html"]
        timeout = body.get("timeout", 300)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 3600:
            raise Problem(400, "INVALID_TIMEOUT")
        with self.lock:
            if self.closing:
                raise Problem(503, "SERVER_STOPPING")
            if self.quality_jobs.is_active() or self.engine_tools.is_active():raise Problem(409,"WORKER_ALREADY_ACTIVE")
            if self.installations.is_active():
                raise Problem(409, "ENGINE_INSTALL_ALREADY_ACTIVE")
            self.engine_updates.guard()
            queue = self.queue(key)
            if (queue/'library.json').exists():return self.start_library(key,action,body)
            if any(not r["done"] for r in self.workers.values()) or self.locked_elsewhere(queue):
                raise Problem(409, "WORKER_ALREADY_ACTIVE")
            scoped = (queue / "scope.json").exists()
            if not scoped and profile != 'default':
                raise Problem(409, 'EXPORT_OUTPUT_SCOPE_REQUIRED')
            invocation = core.allocate_run(queue / "workers")
            command = worker_command('flow' if scoped else 'batch',
                       ["run", str(queue), "--timeout", str(timeout), "--ocr-mode", ocr_mode])
            if markdown_with_html:
                command.append("--markdown-with-html")
            state_project = getattr(core, 'STATE_PROJECT_ROOT', core.PROJECT)
            if not scoped and core.DATA_ROOT.resolve().is_relative_to((state_project / '.local-runs').resolve()):
                command.extend(['--synthetic-input-root', str(core.DATA_ROOT)])
            if action == "retry-skipped":
                ids = body.get('job_ids')
                if not isinstance(ids, list) or not ids or len(ids)>100 or any(not isinstance(x,str) or not re.fullmatch(JOB,x) for x in ids) or len(ids)!=len(set(ids)):
                    raise Problem(400, 'INVALID_SKIP_RETRY_SELECTION')
                current = batch.status(queue)
                skipped = {i['id'] for i in current['items'] if i['state']=='skipped'}
                if set(ids)-skipped: raise Problem(409, 'RETRY_TARGET_NOT_SKIPPED')
                for job in ids: command.extend(['--retry-skipped',job])
            elif 'job_ids' in body:
                raise Problem(400,'UNEXPECTED_JOB_IDS')
            if action == "retry":
                command.append("--retry-failed")
            if scoped:
                command.extend(["--profile", profile])
            core.write_new(invocation / "command.json", command)
            out, err = (invocation / "stdout.txt").open("xb"), (invocation / "stderr.txt").open("xb")
            try:
                process = subprocess.Popen(command, cwd=core.PROJECT, stdout=out, stderr=err, stdin=subprocess.DEVNULL)
            finally:
                out.close()
                err.close()
            record = {"process": process, "done": False, "cancel": False, "exit": None,
                      "invocation": invocation}
            self.workers[key] = record
            thread = threading.Thread(target=self.supervise, args=(key, queue, record), daemon=True)
            record["thread"] = thread
            thread.start()
            return self.status(key)

    def export_results(self, key, body):
        """A fixed export-only worker; never invoke an engine or accept a path."""
        from .bundles import validate_profile
        exact_keys(body, {"export_profile", "refresh_guidance"})
        if type(body.get("refresh_guidance",False)) is not bool:raise Problem(400,"INVALID_REFRESH_GUIDANCE")
        profile = validate_profile(body.get("export_profile", "default"))
        with self.lock:
            if self.closing:
                raise Problem(503, "SERVER_STOPPING")
            queue = self.queue(key)
            if not (queue / "scope.json").exists():
                raise Problem(409, "EXPORT_OUTPUT_SCOPE_REQUIRED")
            if self.installations.is_active() or any(not r["done"] for r in self.workers.values()) or self.locked_elsewhere(queue):
                raise Problem(409, "WORKER_ALREADY_ACTIVE")
            if not any(item["state"] == "completed" for item in self.status(key)["items"]):
                raise Problem(409, "EXPORT_COMPLETED_RESULT_REQUIRED")
            invocation = core.allocate_run(queue / "workers")
            command = worker_command('flow',["export", str(queue), "--profile", profile])
            if body.get("refresh_guidance"):command.append("--refresh-guidance")
            core.write_new(invocation / "command.json", command)
            out, err = (invocation / "stdout.txt").open("xb"), (invocation / "stderr.txt").open("xb")
            try:
                process = subprocess.Popen(command, cwd=core.PROJECT, stdout=out, stderr=err, stdin=subprocess.DEVNULL)
            finally:
                out.close()
                err.close()
            record = {"process": process, "done": False, "cancel": False, "exit": None, "invocation": invocation, "action": "export"}
            self.workers[key] = record
            thread = threading.Thread(target=self.supervise, args=(key, queue, record), daemon=True)
            record["thread"] = thread
            thread.start()
            return self.status(key, profile=profile)

    def project_candidates(self):
        from . import project_collections as projects
        return projects.candidates(self.root)

    def projects(self):
        from . import project_collections as projects
        return {'items': projects.list_projects(self.root)}

    def project_id(self, project_id):
        if not isinstance(project_id, str) or not re.fullmatch(ID, project_id):
            raise Problem(400, 'INVALID_PROJECT_ID')
        return project_id

    def create_project(self, body):
        from . import project_collections as projects
        exact_keys(body, {'title', 'description'})
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            return projects.create(self.root, body.get('title', '프로젝트 모음'),
                                   description=body.get('description', ''))

    def project_status(self, project_id):
        from . import project_collections as projects
        return projects.status(self.root, self.project_id(project_id))

    def save_project(self, project_id, body):
        from . import project_collections as projects
        exact_keys(body, {'expected_generation', 'title', 'description', 'groups', 'members', 'rebind'})
        required = {'expected_generation', 'title', 'description', 'groups', 'members'}
        if not required <= set(body):
            raise Problem(400, 'INVALID_REQUEST_FIELDS')
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            return projects.save(self.root, self.project_id(project_id), **body)

    def refresh_project(self, project_id, body):
        from . import project_collections as projects
        exact_keys(body, {'expected_generation'})
        if 'expected_generation' not in body:
            raise Problem(400, 'INVALID_REQUEST_FIELDS')
        return projects.refresh(self.root, self.project_id(project_id), **body)

    def search_project(self, project_id, body):
        from . import project_collections as projects
        exact_keys(body, {'query', 'title', 'format', 'state', 'group', 'tag', 'scope', 'limit', 'match'})
        if body.get('match')=='similar':
            return projects.search(self.root,self.project_id(project_id),**body,semantic_jobs=self.retrieval)
        return projects.search(self.root, self.project_id(project_id), **body)

    def confirm_project_output(self, project_id, body):
        from . import project_collections as projects
        exact_keys(body, {'output_root'})
        if 'output_root' not in body:
            raise Problem(400, 'INVALID_REQUEST_FIELDS')
        return projects.confirm_output(self.root, self.project_id(project_id), body['output_root'])

    def export_project(self, project_id, body):
        from . import project_collections as projects
        exact_keys(body, {'output_confirmation_id', 'contents'})
        from .document_collections import validate_contents
        contents = validate_contents(body.get('contents', 'reading'))
        confirmation = body.get('output_confirmation_id')
        if not isinstance(confirmation, str) or not re.fullmatch(ID, confirmation):
            raise Problem(400, 'INVALID_OUTPUT_CONFIRMATION_ID')
        # Pinned follow-up reads hold the same application lock while briefly
        # taking queue locks. Serialize export with them, as collection and
        # analysis exports already do; never bypass pin/worker guards.
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            try:
                destination = projects.export(self.root, self.project_id(project_id), confirmation, contents=contents)
            except RuntimeError as exc:
                if str(exc) == 'QUEUE_ALREADY_RUNNING':
                    raise Problem(409, 'WORKER_ALREADY_ACTIVE') from None
                raise
        receipt = json.loads(core.safe_path(destination / 'export.json', destination).read_text())
        export_id = receipt['export_id']
        if not isinstance(export_id, str) or not re.fullmatch(r'run-[0-9]+', export_id):
            raise Problem(409, 'PROJECT_EXPORT_INVALID')
        return {'status': receipt['status'], 'export_id': export_id, 'contents': contents,
                'download_url': f'/api/projects/{project_id}/exports/{export_id}/bundle.zip'}

    def project_bundle(self, project_id, export_id):
        from . import project_collections as projects
        if not re.fullmatch(r'run-[0-9]+', export_id):
            raise Problem(400, 'INVALID_EXPORT_ID')
        name, path = projects.verified_export(self.root, self.project_id(project_id), export_id)
        return name, path.read_bytes()

    def open_project_member(self, project_id, member_id, body):
        from . import project_collections as projects
        from .bundles import validate_profile
        exact_keys(body, {'profile', 'locator_id', 'result_sha256'})
        profile = validate_profile(body.get('profile', 'default'))
        project_id = self.project_id(project_id)
        if not re.fullmatch(ID, member_id):
            raise Problem(400, 'INVALID_PROJECT_MEMBER_ID')
        with self.lock:
            member = projects.resolve_member(self.root, project_id, member_id)
            key, job = member['queue_id'], member['job_id']
            registered = self.queue(key)
            if not registered.samefile(member['queue']):
                raise Problem(409, 'PROJECT_MEMBER_QUEUE_CHANGED')
            if self.locked_elsewhere(registered):
                raise Problem(409, 'WORKER_ALREADY_ACTIVE')
            with batch.worker_lock(registered):
                locked_member = projects.resolve_member(self.root, project_id, member_id)
                if (locked_member['queue_id'] != key or locked_member['job_id'] != job or
                        locked_member['result_sha256'] != member['result_sha256']):
                    raise Problem(409, 'PROJECT_MEMBER_STALE')
                self.validate_member_pin(registered, job, locked_member['result_sha256'])
                result = self.result(key, job, profile=profile)[0]
                _, text, assets, images = self.reading_context(key, job, profile)
                locator = body.get('locator_id')
                if locator is not None:
                    fingerprint = body.get('result_sha256')
                    if (not isinstance(locator, str) or not re.fullmatch(ID, locator) or
                            not isinstance(fingerprint, str) or not re.fullmatch(r'[a-f0-9]{64}', fingerprint)):
                        raise Problem(400, 'INVALID_LOCATION_RESULT_FINGERPRINT')
                    nav = projects.resolve_location(self.root, project_id, member_id, locator,
                            profile=profile, assets=assets, image_paths=images, result_sha256=fingerprint)
                    view = self.navigation_preview(text, assets, images, nav)
                else:
                    from .reading import render
                    view = {'preview': render(text, assets, image_paths=images)}
                # Render and verify locator hashes with the existing renderer's exact
                # allowlist first. Rewrite only verified, known asset URLs afterwards.
                base = (f'/api/projects/{project_id}/members/{member_id}/results/'
                        f'{locked_member["result_sha256"]}/{profile}')
                old_base = f'/api/queues/{key}/jobs/{job}' + (f'/profiles/{profile}' if profile != 'default' else '')
                replacements = {}
                def pinned_url(url):
                    if not isinstance(url, str) or not url.startswith(old_base + '/'):
                        raise Problem(409, 'PROJECT_ASSET_BINDING_INVALID')
                    return base + url[len(old_base):]
                for field in ('markdown_url', 'quality_url', 'reading_note_url', 'bundle_url', 'preview_url'):
                    if field in result:
                        result[field] = pinned_url(result[field])
                for field in ('assets', 'images'):
                    for asset in result.get(field, []):
                        old = asset['url']
                        asset['url'] = pinned_url(old)
                        replacements[old] = asset['url']
                def rewrite_nodes(nodes):
                    for node in nodes:
                        attrs = node.get('attrs', {})
                        for attr in ('src', 'href'):
                            if attrs.get(attr) in replacements:
                                attrs[attr] = replacements[attrs[attr]]
                        rewrite_nodes(node.get('children', []))
                rewrite_nodes(view['preview']['nodes'])
                image = view.get('navigation', {}).get('image')
                if image is not None and image.get('url') in replacements:
                    image['url'] = replacements[image['url']]
                self.validate_member_pin(registered, job, locked_member['result_sha256'])
                return {'queue_id': key, 'job_id': job, 'artifact_base': base, 'result': result, **view}

    def project_artifact(self, project_id, member_id, fingerprint, profile, index=None):
        """Every follow-up fetch stays bound to the project result selected for reading."""
        from . import project_collections as projects
        from .bundles import validate_profile
        project_id = self.project_id(project_id)
        if not re.fullmatch(ID, member_id) or not re.fullmatch(r'[a-f0-9]{64}', fingerprint):
            raise Problem(400, 'INVALID_PROJECT_MEMBER_ID')
        profile = validate_profile(profile)
        with self.lock:
            member = projects.resolve_member(self.root, project_id, member_id)
            key, job = member['queue_id'], member['job_id']
            queue = self.queue(key)
            if not queue.samefile(member['queue']):
                raise Problem(409, 'PROJECT_MEMBER_QUEUE_CHANGED')
            if self.locked_elsewhere(queue):
                raise Problem(409, 'WORKER_ALREADY_ACTIVE')
            with batch.worker_lock(queue):
                current = projects.resolve_member(self.root, project_id, member_id)
                if (current['queue_id'] != key or current['job_id'] != job or
                        current['result_sha256'] != fingerprint):
                    raise Problem(409, 'PROJECT_MEMBER_STALE')
                self.validate_member_pin(queue, job, fingerprint)
                value = self.bundle(key, job, profile=profile) if index is None else self.artifact(key, job, index, profile=profile)
                self.validate_member_pin(queue, job, fingerprint)
                return value

    def validate_member_pin(self, queue, job, expected):
        database = batch.connect(queue)
        try:
            row = database.execute('SELECT * FROM jobs WHERE id=?', (job,)).fetchone()
            attempt = database.execute('SELECT * FROM attempts WHERE id=?', (row['last_attempt'],)).fetchone() if row else None
            from .result_sources import resolve
            try:resolved=resolve(queue,row,attempt)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                raise Problem(409,batch.safe_error(exc)) from None
            run=resolved['run'] if resolved else None
            if (not run or core.digest(core.safe_path(run / 'results/manifest.json', run)) != expected):
                raise Problem(409, 'PROJECT_MEMBER_STALE')
        finally:
            database.close()

    def collection(self, key, collection_id):
        if not isinstance(collection_id, str) or not re.fullmatch(ID, collection_id):
            raise Problem(400, 'INVALID_COLLECTION_ID')
        queue = self.queue(key)
        destination = core.safe_path(queue / 'collections' / collection_id, queue)
        if not destination.is_dir():
            raise Problem(404, 'COLLECTION_NOT_FOUND')
        return destination

    def collections(self, key):
        from . import document_collections as collections
        return {'items': collections.list_collections(self.queue(key))}

    def create_collection(self, key, body):
        from . import document_collections as collections
        exact_keys(body, {'job_ids', 'title'})
        selected = body.get('job_ids')
        if (not isinstance(selected, list) or not 1 <= len(selected) <= 1000 or
                any(not isinstance(item, str) or not re.fullmatch(JOB, item) for item in selected)):
            raise Problem(400, 'INVALID_COLLECTION_SELECTION')
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            destination = collections.create(self.queue(key), selected, title=body.get('title', '문서 모음'))
            return self.collection_status(key, destination.name)

    def collection_status(self, key, collection_id):
        from . import document_collections as collections
        value = collections.status(self.collection(key, collection_id))
        # Read links point to the existing verified result API; no new arbitrary
        # file endpoint is introduced by the catalog.
        for document in value.get('documents', []):
            job = document.get('document_id')
            if (isinstance(job, str) and re.fullmatch(JOB, job) and document.get('conversion_state') in ('completed','reused')
                    and document.get('index_state') in ('indexed','empty_text','body_limit')):
                document['result_url'] = f'/api/queues/{key}/jobs/{job}/result'
        return value

    def search_collection(self, key, collection_id, body):
        from . import document_collections as collections
        exact_keys(body, {'query', 'title', 'format', 'state', 'limit', 'match'})
        if body.get('match')=='similar':
            return collections.search(self.collection(key,collection_id),**body,semantic_jobs=self.retrieval)
        return collections.search(self.collection(key, collection_id), **body)

    def open_location(self, key, collection_id, job, locator_id, body):
        from . import document_collections as collections
        from .bundles import validate_profile
        from .reading import render
        exact_keys(body, {'profile', 'result_sha256'})
        profile = validate_profile(body.get('profile', 'default'))
        fingerprint = body.get('result_sha256')
        if not isinstance(fingerprint, str) or not re.fullmatch(r'[a-f0-9]{64}', fingerprint):
            raise Problem(400, 'INVALID_LOCATION_RESULT_FINGERPRINT')
        if not re.fullmatch(JOB, job) or not re.fullmatch(ID, locator_id):
            raise Problem(400, 'INVALID_LOCATION_ID')
        _, text, assets, image_paths = self.reading_context(key, job, profile)
        navigation = collections.resolve_location(self.collection(key, collection_id), job, locator_id,
                                                   profile=profile, assets=assets, image_paths=image_paths,
                                                   result_sha256=fingerprint)
        return self.navigation_preview(text, assets, image_paths, navigation)

    def navigation_preview(self, text, assets, image_paths, navigation):
        """Validate navigation against the same existing result renderer/assets."""
        from .reading import render
        preview = render(text, assets, image_paths=image_paths)
        paths = navigation.get('node_paths', [])
        valid = isinstance(paths, list) and len(paths) <= 100
        if navigation.get('status') == 'located':
            rendered = hashlib.sha256(json.dumps(preview['nodes'], ensure_ascii=False,
                                                sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            valid = valid and navigation.get('render_nodes_sha256') == rendered
        if valid:
            for path in paths:
                if (not isinstance(path, list) or not 1 <= len(path) <= 128 or
                        any(not isinstance(i, int) or isinstance(i, bool) or not 0 <= i <= 200000 for i in path)):
                    valid = False
                    break
                nodes = preview['nodes']
                try:
                    for index in path:
                        target = nodes[index]
                        nodes = target.get('children', [])
                    if 'tag' not in target:
                        valid = False
                except (IndexError, KeyError, TypeError):
                    valid = False
        image = navigation.get('image')
        if image is not None:
            if not isinstance(image, dict) or image.get('path') not in image_paths:
                valid = False
            else:
                image['url'] = assets[image['path']]
        if not valid:
            navigation = {'status': 'document_fallback', 'label': '문서 전체',
                          'reason': '읽기 표시와 위치 대응을 안전하게 확인할 수 없습니다.',
                          'node_paths': [], 'node_ranges': []}
        return {'navigation': navigation, 'preview': preview}

    def refresh_collection(self, key, collection_id, body):
        from . import document_collections as collections
        exact_keys(body, set())
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            collections.refresh(self.collection(key, collection_id))
            return self.collection_status(key, collection_id)

    def export_collection(self, key, collection_id, body):
        from . import document_collections as collections, flow
        exact_keys(body, {'contents'})
        from .document_collections import validate_contents
        contents = validate_contents(body.get('contents', 'reading'))
        with self.lock:
            if self.closing:
                raise Problem(503, 'SERVER_STOPPING')
            output = self._collection_export_output(key)
            destination = collections.export(self.collection(key, collection_id), Path(output['output_root']), contents=contents)
            if output != self._collection_export_output(key):
                raise Problem(409, 'EXPORT_OUTPUT_SCOPE_CHANGED')
            receipt = json.loads((destination / 'export.json').read_text())
            # The generated run ID is the only download selector. Paths and
            # private scope details stay on the server.
            export_id = receipt['export_id']
            if not isinstance(export_id, str) or not re.fullmatch(r'run-[0-9]+', export_id):
                raise ValueError('COLLECTION_INVALID_EXPORT_ID')
            return {'status': 'exported', 'export_id': export_id, 'contents': contents,
                    'download_url': f'/api/queues/{key}/collections/{collection_id}/exports/{export_id}/bundle.zip',
                    'document_count': receipt.get('document_count', 'unknown')}

    def collection_bundle(self, key, collection_id, export_id):
        from . import document_collections as collections
        if not isinstance(export_id, str) or not re.fullmatch(r'run-[0-9]+', export_id):
            raise Problem(400, 'INVALID_COLLECTION_EXPORT_ID')
        with self.lock:
            library = (self.queue(key) / 'library.json').is_file()
            output = self._collection_export_output(key) if library else None
            name, path = collections.verified_export(self.collection(key, collection_id), export_id)
            data = path.read_bytes()
            if library and output != self._collection_export_output(key):
                raise Problem(409, 'EXPORT_OUTPUT_SCOPE_CHANGED')
            return name, data

    def _collection_export_output(self, key):
        """Resolve the registered output without inventing a legacy scope.

        Library bindings pin registration bytes, queue identity, state ownership
        and current source/output directory identities. Export callers recheck
        this exact context after producing/reading bytes.
        """
        from . import flow
        queue = self.queue(key)
        marker = queue / 'library.json'
        if marker.exists() or marker.is_symlink():
            legacy = queue / 'scope.json'
            if legacy.exists() or legacy.is_symlink():
                raise Problem(409, 'LIBRARY_LEGACY_SCOPE_CONFLICT')
            from .library import load_binding
            binding = load_binding(queue, expected_queue_id=key)
            if Path(binding['state_root']).resolve() != self.root.resolve():
                raise Problem(409, 'LIBRARY_QUEUE_STATE_OWNER_MISMATCH')
            config = self.libraries.config(binding['library_id'])
            if config != binding['config']:
                raise Problem(409, 'LIBRARY_OWNER_CHANGED')
            return {'kind': 'library', 'output_root': config['output_root'], 'binding': binding}
        scope = flow._queue_scope(queue)
        if scope is not None:
            return {'kind': 'flow', 'output_root': scope['output_root'], 'scope': scope}
        raise Problem(409, 'EXPORT_OUTPUT_SCOPE_REQUIRED')

    def install_engines(self, body):
        with self.lock:
            if self.closing:
                raise Problem(503, "SERVER_STOPPING")
            # Keep runtime activation outside live conversion jobs. Separate CLI
            # processes retain their startup runtime snapshot.
            if any(not r["done"] for r in self.workers.values()):
                raise Problem(409, "WORKER_ALREADY_ACTIVE")
            with self.db() as db:
                paths = [row[0] for row in db.execute("SELECT path FROM queues WHERE path IS NOT NULL")]
            if any(self.locked_elsewhere(Path(path)) for path in paths):
                raise Problem(409, "WORKER_ALREADY_ACTIVE")
            self.engine_updates.guard()
            return self.installations.start(body)

    def supervise(self, key, queue, record):
        process = record["process"]
        while process.poll() is None:
            if record["cancel"]:
                try:
                    if record.get('action') == 'export':
                        if not record.get('cancel_signal_sent'):
                            process.terminate()
                            record['cancel_signal_sent'] = True
                    else:
                        batch.request_cancel(queue,timeout=1) if record.get('action')=='library' else batch.request_cancel(queue)
                except (OSError, ValueError, sqlite3.Error):
                    # A DB failure must stop the owned worker, never erase it or
                    # pretend cancellation completed. Its normal signal handler
                    # and guardian preserve partial output and clean its child.
                    process.terminate()
            time.sleep(0.05)
        code = process.wait()
        try:
            core.write_new(record["invocation"] / "exit.json", {"exit_code": code, "ended_at": batch.now()})
        except OSError:
            record["log_error"] = "WORKER_EXIT_RECORD_FAILED"
        finally:
            with self.lock:
                record["exit"] = code
                record["done"] = True
        if record.get('action') == 'library':
            # Leftover working folders of the queue that just ended go to the bin (it checks that
            # every document ended and that no vault save still owns the queue); never raises.
            from . import queue_tidy
            queue_tidy.auto_later(self, key)

    def analysis_export(self, kind, key, body, collection_id=None):
        from . import handoff, project_collections as projects, document_collections as collections, flow
        exact_keys(body, {'mode', 'output_confirmation_id'} if kind=='project' else {'mode'})
        with self.lock:
            if self.closing: raise Problem(503,'SERVER_STOPPING')
            if kind=='project':
                key=self.project_id(key)
                destination=handoff.export(root=self.root,project_id=key,output_confirmation_id=body.get('output_confirmation_id'),mode=body.get('mode','summary'))
                base=f'/api/projects/{key}/analysis'
            else:
                output=self._collection_export_output(key)
                destination=handoff.export(collection=self.collection(key,collection_id),root=self.root,queue_id=key,destination=Path(output['output_root']),mode=body.get('mode','summary'))
                if output != self._collection_export_output(key):raise Problem(409,'EXPORT_OUTPUT_SCOPE_CHANGED')
                base=f'/api/queues/{key}/collections/{collection_id}/analysis'
            receipt=json.loads((destination/'export.json').read_text())
            url=base+'/'+receipt['export_id']
            return {'status':'exported','mode':receipt['mode'],'counts':receipt['counts'],'download_url':url+'/bundle.zip',
                    'request_urls':[url+f'/requests/{i}.txt' for i in range(1,receipt['counts']['parts']+1)]}

    def model_prepare(self,kind,key,body,collection_id=None):
        from . import analysis
        exact_keys(body,{'mode','include_user_structure','context','timeout','output_confirmation_id','runtime'})
        # Only the local model runs here; the cloud preparation path was removed (2026-11-25).
        if body.get('runtime','local')!='local':raise ValueError('ANALYSIS_RUNTIME_SELECTION_INVALID')
        with self.lock:
            exported=self.analysis_export(kind,key,{'mode':body.get('mode','summary'),**({'output_confirmation_id':body.get('output_confirmation_id')} if kind=='project' else {})},collection_id)
            export_id=exported['download_url'].split('/')[-2]
            _,data=self.analysis_artifact(kind,key,export_id,collection_id=collection_id)
            owner={'kind':kind,'key':key,'collection_id':collection_id,'handoff_export_id':export_id}
            value=analysis.prepare(self.root,data,owner=owner,mode=body.get('mode','summary'),include_user_structure=body.get('include_user_structure',False),context=body.get('context',16384),timeout=body.get('timeout',600))
            return {**value,'selection':analysis._read(analysis._folder(self.root,value['id'])/'selection.json'),
                    'confirmation_required':True,'notice':'로컬 모델 실행입니다. 선택 텍스트만 사용하며 이미지·도구·외부 전송은 없습니다. 내용 정확성은 검토가 필요합니다.'}

    def model_source_current(self,key):
        from . import analysis
        meta=analysis._read(analysis._folder(self.root,key)/'input.local.json');o=meta['owner']
        if o.get('kind') not in ('project','collection'):raise ValueError('ANALYSIS_OWNER_INVALID')
        # Same original pin/receipt check; history reading itself does not require a live source.
        _,data=self.analysis_artifact(o['kind'],o['key'],o['handoff_export_id'],collection_id=o.get('collection_id'))
        if analysis.sha(data)!=analysis.status(self.root,key)['snapshot_sha256']:raise ValueError('ANALYSIS_INPUT_CHANGED')
        return True

    def model_operation(self,key,operation,body):
        from . import analysis
        with self.lock:
            if self.closing:raise Problem(503,'SERVER_STOPPING')
            if operation in ('start','retry'):
                exact_keys(body,{'confirmed','input_sha256'})
                state=analysis.status(self.root,key)
                if body.get('input_sha256')!=state['input_sha256']:raise Problem(409,'ANALYSIS_CONFIRMATION_CHANGED')
                self.model_source_current(key)
                return self.analyses.start(key,body.get('confirmed'),retry=operation=='retry')
            if operation=='cancel':
                exact_keys(body,{'generation'});return analysis.cancel(self.root,key,body.get('generation'))
            if operation=='recover':
                exact_keys(body,set());return self.analyses.recover(key)
            exact_keys(body,set());self.model_source_current(key);return analysis.rerun(self.root,key)

    def model_result(self,key):
        from . import analysis
        value,evidence,out=analysis.result(self.root,key)
        try:self.model_source_current(key);source_state='current'
        except (ValueError,Problem,OSError,KeyError):source_state='stale_or_unavailable'
        owner,refs=analysis.source_references(self.root,key,evidence)
        return {'result':value,'evidence':evidence,'owner':owner,'source_references':refs,'source_state':source_state,'source_links_enabled':source_state=='current',
                'markdown_url':f'/api/model-analysis/{key}/result.md','download_url':f'/api/model-analysis/{key}/bundle.zip'}

    def model_compare(self,left,right):
        from . import analysis
        value=analysis.compare(self.root,left,right)
        for side,key in (('left',left),('right',right)):
            owner,refs=analysis.source_references(self.root,key,value[side+'_evidence'])
            value[side+'_owner']=owner;value[side+'_source_references']=refs
        return value

    def model_source_open(self,key,body):
        from . import analysis
        from .bundles import validate_profile
        exact_keys(body,{'evidence_key','owner','snapshot_sha256','source_manifest_sha256','profile'})
        profile=validate_profile(body.get('profile','default'))
        with self.lock:
            identity=analysis.resolve_source(self.root,key,body.get('evidence_key'))
            if body.get('owner')!=identity['owner']:raise Problem(409,'ANALYSIS_SOURCE_OWNER_MISMATCH')
            if body.get('snapshot_sha256')!=identity['snapshot_sha256'] or body.get('source_manifest_sha256')!=identity['source_manifest_sha256']:raise Problem(409,'ANALYSIS_SOURCE_PIN_MISMATCH')
            return self._model_source_view(identity,profile)

    def _model_source_view(self,identity,profile):
        from . import analysis
        from .reading import render
        qid,job=identity['queue_id'],identity['job_id'];queue=self.queue(qid)
        if self.locked_elsewhere(queue):raise Problem(409,'WORKER_ALREADY_ACTIVE')
        with batch.worker_lock(queue):
            self.validate_member_pin(queue,job,identity['source_manifest_sha256'])
            result,text,assets,images=self.reading_context(qid,job,profile)
            preview=render(text,assets,image_paths=images)
            base=f'/api/model-analysis/{identity["analysis_id"]}/sources/{analysis.source_token(identity["evidence_key"])}/results/{identity["source_manifest_sha256"]}/{profile}'
            old=f'/api/queues/{qid}/jobs/{job}'+(f'/profiles/{profile}' if profile!='default' else '')
            replacements={}
            def pin(url):
                if not isinstance(url,str) or not url.startswith(old+'/'):raise Problem(409,'ANALYSIS_ASSET_BINDING_INVALID')
                return base+url[len(old):]
            for field in ('markdown_url','quality_url','reading_note_url','bundle_url','preview_url'):
                if field in result:result[field]=pin(result[field])
            for field in ('assets','images'):
                for asset in result.get(field,[]):
                    url=asset['url'];asset['url']=pin(url);replacements[url]=asset['url']
            def rewrite(nodes):
                for node in nodes:
                    attrs=node.get('attrs',{})
                    for attr in ('src','href'):
                        if attrs.get(attr) in replacements:attrs[attr]=replacements[attrs[attr]]
                    rewrite(node.get('children',[]))
            rewrite(preview['nodes'])
            self.validate_member_pin(queue,job,identity['source_manifest_sha256'])
            return {'queue_id':qid,'job_id':job,'artifact_base':base,'result':result,'preview':preview,'navigation':{'scope':'document','kind':'document','reason':'검증된 저장 발췌의 원출력 문서입니다.'},'source_identity':identity}

    def model_source_artifact(self,key,token,fingerprint,profile,name,index=None):
        from . import analysis
        from .bundles import validate_profile
        profile=validate_profile(profile)
        with self.lock:
            _,evidence,_=analysis.result(self.root,key)
            matches=[eid for eid in evidence if analysis.source_token(eid)==token]
            if len(matches)!=1:raise Problem(404,'ANALYSIS_EVIDENCE_NOT_FOUND')
            identity=analysis.resolve_source(self.root,key,matches[0])
            if identity['source_manifest_sha256']!=fingerprint:raise Problem(409,'ANALYSIS_SOURCE_PIN_MISMATCH')
            if name in ('result','preview'):
                view=self._model_source_view(identity,profile)
                return view['result'] if name=='result' else view['preview']
            queue=self.queue(identity['queue_id']);job=identity['job_id']
            if self.locked_elsewhere(queue):raise Problem(409,'WORKER_ALREADY_ACTIVE')
            with batch.worker_lock(queue):
                self.validate_member_pin(queue,job,fingerprint)
                if name=='bundle.zip':value=self.bundle(identity['queue_id'],job,profile)
                elif name=='artifacts':value=self.artifact(identity['queue_id'],job,index,profile)
                else:
                    _,files=self.result(identity['queue_id'],job,profile=profile)
                    position=next((i for i,(path,_,_) in enumerate(files) if path==name),None)
                    if position is None:raise Problem(404,'ARTIFACT_NOT_FOUND')
                    value=self.artifact(identity['queue_id'],job,position,profile)
                self.validate_member_pin(queue,job,fingerprint)
                return value

    def model_artifact(self,key,name):
        from . import analysis
        if name not in ('result.md','bundle.zip'):raise Problem(404,'ANALYSIS_ARTIFACT_NOT_FOUND')
        files=analysis.export_files(self.root,key)
        return ('analysis-'+key+('.md' if name=='result.md' else '.zip')),files[name]

    def analysis_artifact(self, kind, key, export_id, part=None, collection_id=None):
        from . import handoff, project_collections as projects, document_collections as collections
        with self.lock:
            output = None
            if kind=='project':
                key=self.project_id(key)
                if projects._validate(self.root,key)[2]['state'] != 'ready':raise Problem(409,'PROJECT_STALE')
                owner=projects._project(self.root,key)
                verify=lambda eid:projects.verified_export(self.root,key,eid)
            else:
                if (self.queue(key)/'library.json').is_file():output=self._collection_export_output(key)
                owner=self.collection(key,collection_id)
                if collections._validate(owner)[2]['state'] != 'ready':raise Problem(409,'COLLECTION_STALE')
                verify=lambda eid:collections.verified_export(owner,eid)
            receipt,path=handoff.verified(owner,export_id,verify)
            if part is None:
                value=path.name,path.read_bytes()
            else:
                if type(part) is not int or not 1<=part<=receipt['counts']['parts']:raise Problem(404,'HANDOFF_PART_NOT_FOUND')
                target=path.parent/receipt['folder']/f'analysis/{receipt["mode"]}-part-{part:03d}.txt'
                value=target.name,core.safe_path(target,path.parent).read_bytes()
            if output is not None and output != self._collection_export_output(key):raise Problem(409,'EXPORT_OUTPUT_SCOPE_CHANGED')
            return value

    def skip(self, key, body):
        exact_keys(body, {'job_id', 'attempt_id', 'generation'})
        with self.lock:
            try:
                queue=self.queue(key)
                return batch.request_skip(queue,body.get('job_id'),body.get('attempt_id'),body.get('generation'),timeout=1 if (queue/'library.json').is_file() else 10)
            except ValueError as exc:
                raise Problem(409, str(exc)) from exc

    def cancel(self, key, body):
        exact_keys(body, set())
        with self.lock:
            queue = self.queue(key)
            record = self.workers.get(key)
            if record and not record["done"]:
                if record.get('action') == 'library':
                    # Starting and running are durably cancellable. A finished
                    # or protective-stopped queue must not report acceptance.
                    if not batch.request_cancel(queue, timeout=1)['cancel_requested']:
                        raise Problem(409, "WORKER_NOT_ACTIVE")
                record["cancel"] = True
            elif not self.locked_elsewhere(queue) or not batch.request_cancel(queue)["cancel_requested"]:
                raise Problem(409, "WORKER_NOT_ACTIVE")
            return self.status(key)

    def result(self, key, job, *, verify_all=True, profile='default'):
        from .bundles import validate_profile
        profile = validate_profile(profile)
        if profile != 'default':
            return self.profile_result(key, job, profile)
        if not re.fullmatch(JOB, job):
            raise Problem(400, "INVALID_JOB_ID")
        queue = self.queue(key)
        db = batch.connect(queue)
        try:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if row is None:
                raise Problem(404, "JOB_NOT_FOUND")
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (row["last_attempt"],)).fetchone()
            library_selection=(queue/'library.json').is_file()
            if library_selection:
                from .result_sources import resolve
                try:resolved=resolve(queue,row,attempt)
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    raise Problem(409,batch.safe_error(exc)) from None
                if not resolved:raise Problem(409,'RESULT_NOT_COMPLETED')
                run,manifest,attempt=resolved['run'],resolved['manifest'],resolved['attempt']
            elif row["state"] != "completed":
                raise Problem(409, "RESULT_NOT_COMPLETED")
            else:
                run = batch.attempt_run(queue, attempt)
            if library_selection:
                pass  # The common owner/export/source verifier checked all original artifacts.
            elif verify_all:
                manifest = batch.completed_manifest(queue, attempt)
            elif run:
                # Each image request checks the commit/manifest and then only
                # its own bytes. Rehashing hundreds of other images for each
                # thumbnail would make a large result quadratic in asset size.
                receipt = json.loads(core.safe_path(run / "completed.json", run).read_text())
                file = core.safe_path(run / "results/manifest.json", run)
                manifest = json.loads(file.read_text())
                if (receipt.get("status") != "completed" or core.digest(file) != receipt.get("manifest_sha256") or
                        manifest.get("status") != "converted" or manifest.get("conversion_key") != attempt["conversion_key"] or
                        manifest.get("source_id") != "sha256:" + attempt["source_hash"]):
                    manifest = None
            else:
                manifest = None
            if not manifest:
                raise Problem(409, "RESULT_CHANGED")
        finally:
            db.close()
        files = []
        for artifact in manifest["artifacts"]:
            name = artifact["path"]
            if name in ("source.md", "source.json", "quality.json", "slide-map.json", "spreadsheet-evidence.json",
                        "page-map.json", "selected-pages.pdf", "ocr-text.txt", "ocr-evidence.json", "ocr-candidates.json", "ocr-regions.json", "ocr-review.md", "legacy-evidence.json",
                        "source-image-evidence.json", "pdf-embedded-image-evidence.json", "text-evidence.json", "original.txt", "source_images/original-source.pdf", "hwpx-table-repair.json", "original.ppt", "original.xls") or Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                if Path(name).is_absolute() or any(part in ("", ".", "..") for part in name.split("/")):
                    raise Problem(409, "RESULT_CHANGED")
                # The descriptor was fully checked; artifact requests validate
                # only the selected path again before reading any bytes.
                path = run / "results" / name
                files.append((name, path, artifact["sha256"]))
        base = f"/api/queues/{key}/jobs/{job}/artifacts/"
        descriptor = {"engine": manifest["engine"], "images": [], "export_profile": "default", "attempt_id": attempt["id"],
                      "source_sha256": next(a["sha256"] for a in manifest["artifacts"] if a["path"] == "source.md"),
                      "format_detection": manifest.get("format_detection"),
                      **({"ocr_mode": manifest.get("options", {}).get("ocr_mode", "basic")} if manifest.get("input_format") == "png" else {}),
                      "review_presentation": __import__("omniforge.review", fromlist=["present"]).present(manifest.get("quality"), manifest.get("processing")),
                      "assets": [], "preview_url": f"/api/queues/{key}/jobs/{job}/preview",
                      "bundle_url": f"/api/queues/{key}/jobs/{job}/bundle.zip"}
        if verify_all and (queue / "scope.json").exists():
            from . import flow
            try:
                descriptor["bundle_export"] = flow.export_status_for_verified_attempt(queue, job, attempt["id"])
            except ValueError as exc:
                raise Problem(409, "RESULT_CHANGED") from exc
        for index, (name, _, _) in enumerate(files):
            url = base + str(index)
            image = Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")
            descriptor["assets"].append({"path": name, "url": url, "kind": "image" if image else "link"})
            if name == "source.md":
                descriptor["markdown_url"] = url
            elif name == "quality.json":
                descriptor["quality_url"] = url
            elif image:
                descriptor["images"].append({"name": Path(name).name, "path": name, "url": url})
        return descriptor, files

    def profile_result(self, key, job, profile):
        from .bundles import collect
        old, originals = self.result(key, job)
        source = next(path for name, path, _ in originals if name == 'source.md')
        queue = self.queue(key)
        receipt = None
        if (queue / 'scope.json').exists():
            from . import flow
            try:
                receipt = flow.export_status_for_verified_attempt(queue, job, old['attempt_id'], profile=profile)
            except ValueError as exc:
                raise Problem(409, 'RESULT_CHANGED') from exc
            if receipt and receipt.get('status') == 'changed':
                raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
            if receipt and receipt.get('status') == 'exported':
                generated, metadata = self.persisted_profile_files(queue, job, profile, receipt)
        if not receipt or receipt.get('status') != 'exported':
            _, generated, metadata = collect(source.parent.parent, profile=profile)
        elif generated.get('source.md') != source.read_bytes():
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
        reading_note = metadata.get('reading_note', metadata.get('markdown'))
        if not isinstance(reading_note, str) or reading_note not in generated or 'source.md' not in generated:
            raise Problem(409, 'PREVIEW_MARKDOWN_MISSING')
        files = []
        for name, data in generated.items():
            # All bytes come from the common verified bundle collector, never
            # from browser paths. Private local files are not bundle members.
            if Path(name).is_absolute() or any(p in ('', '.', '..') for p in name.split('/')):
                raise Problem(409, 'RESULT_CHANGED')
            files.append((name, data, hashlib.sha256(data).hexdigest()))
        base = f'/api/queues/{key}/jobs/{job}/profiles/{profile}'
        descriptor = {k: old[k] for k in ('engine', 'format_detection', 'ocr_mode', 'review_presentation', 'source_sha256', 'attempt_id') if k in old}
        descriptor.update(export_profile=profile, images=[], assets=[], reading_note=reading_note,
                          preview_url=base + '/preview', bundle_url=base + '/bundle.zip')
        if receipt:
            descriptor['bundle_export'] = receipt
        for index, (name, _, _) in enumerate(files):
            url = base + '/artifacts/' + str(index)
            image = Path(name).suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.gif')
            descriptor['assets'].append({'path': name, 'url': url, 'kind': 'image' if image else 'link'})
            if name == 'source.md':
                descriptor['markdown_url'] = url
            if name == reading_note:
                descriptor['reading_note_url'] = url
            if name == 'quality.json':
                descriptor['quality_url'] = url
            if image:
                descriptor['images'].append({'name': Path(name).name, 'path': name, 'url': url})
        # Keep source and quality controls available for every profile.
        if 'quality_url' not in descriptor:
            descriptor['quality_url'] = old['quality_url']
        return descriptor, files

    def persisted_profile_files(self, queue, job, profile, public):
        """Display exactly the exported ZIP, without trusting ZIP paths or new builds."""
        from . import flow
        from .reading import _local_reference
        scope = flow._queue_scope(queue)
        db = batch.connect(queue)
        try:
            row = db.execute('SELECT last_attempt FROM jobs WHERE id=?', (job,)).fetchone()
            receipt = flow._latest_receipt(queue, job, row['last_attempt'], profile)
        finally:
            db.close()
        if (not receipt or receipt.get('status') != 'exported' or not flow._valid_export(scope, receipt) or
                receipt.get('zip') != public.get('zip')):
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
        try:
            zipped = core.safe_path(Path(receipt['zip']), Path(scope['output_root']))
            data = zipped.read_bytes()
        except (OSError, ValueError):
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED') from None
        if hashlib.sha256(data).hexdigest() != public.get('zip_sha256'):
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
        prefix = Path(receipt['folder']).name + '/'
        expected = {a['path'][len(prefix):]: a['sha256'] for a in receipt['artifacts']
                    if a['path'].startswith(prefix)}
        files = {}
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for entry in archive.infolist():
                    if (entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16) or
                            not entry.filename.startswith(prefix) or entry.flag_bits & 1 or
                            entry.file_size < 0):
                        raise ValueError('INVALID_PROFILE_ZIP')
                    name = entry.filename[len(prefix):]
                    if _local_reference(name) != name:
                        raise ValueError('INVALID_PROFILE_ZIP')
                    if (not name or Path(name).is_absolute() or '\\' in name or
                            any(p in ('', '.', '..') for p in name.split('/')) or name in files or
                            Path(name).name in {'source.local.json', 'source-map.local.json'} or name not in expected):
                        raise ValueError('INVALID_PROFILE_ZIP')
                    content = archive.read(entry)
                    if hashlib.sha256(content).hexdigest() != expected[name]:
                        raise ValueError('INVALID_PROFILE_ZIP')
                    files[name] = content
            if set(files) != set(expected):
                raise ValueError('INVALID_PROFILE_ZIP')
            metadata = json.loads(files['BUNDLE.json'])
            note = metadata['reading_note']
            if (metadata.get('schema') != 'omniforge.obsidian-bundle.v1' or metadata.get('profile') != profile or
                    not isinstance(note, str) or '/' in note or '\\' in note or not note.endswith('.md') or note not in files):
                raise ValueError('INVALID_PROFILE_ZIP')
            public_names = {'source.md', 'source.odl.md', 'source.kordoc.md', 'source.anydoc.md', 'QUALITY.md',
                            'quality.json', 'selected-pages.pdf', 'page-map.json', 'spreadsheet-evidence.json',
                            'slide-map.json', 'ocr-text.txt', 'ocr-evidence.json', 'ocr-candidates.json', 'ocr-regions.json', 'ocr-review.md', 'legacy-evidence.json',
                            'source-image-evidence.json', 'pdf-embedded-image-evidence.json', 'hwpx-table-repair.json', 'original.xls', 'original.ppt', 'original.txt', 'text-evidence.json', 'REVIEW.json', '검토와 품질 안내.md', 'BUNDLE.json', 'README.md', '자료와 한계.md', note}
            if any(name not in public_names and not name.startswith(('source_images/', 'extracted/')) for name in files):
                raise ValueError('INVALID_PROFILE_ZIP')
            return files, metadata
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile, UnicodeError):
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED') from None

    def reading_context(self, key, job, profile='default'):
        """Reuse the verified profile source/assets for display and navigation."""
        descriptor, files = self.result(key, job, profile=profile)
        note = descriptor.get('reading_note', 'source.md')
        source_index = next((index for index, (name, _, _) in enumerate(files) if name == note), None)
        if source_index is None:
            raise Problem(409, "PREVIEW_MARKDOWN_MISSING")
        _, source = self.artifact(key, job, source_index, profile=profile)
        try:
            text = source.decode("utf-8")
        except UnicodeError:
            raise Problem(409, "PREVIEW_INVALID_UTF8") from None
        if profile != 'default' and text.startswith('---\n'):
            end = text.find('\n---\n', 4)
            if end < 0:
                raise Problem(409, 'PREVIEW_FRONTMATTER_INVALID')
            text = text[end + 5:]
        return descriptor, text, {asset['path']: asset['url'] for asset in descriptor['assets']}, {
            asset['path'] for asset in descriptor['assets'] if asset['kind'] == 'image'}

    def preview(self, key, job, profile='default'):
        """Read verified artifacts only; generated presentation never changes a result."""
        from .reading import render
        _, text, assets, image_paths = self.reading_context(key, job, profile)
        try:
            return render(text, assets, image_paths=image_paths)
        except ImportError:
            # An optional reader dependency never triggers installation or
            # hides the original source, images, quality report and ZIP.
            raise Problem(503, "PREVIEW_RENDERER_UNAVAILABLE") from None

    def artifact(self, key, job, index, profile='default'):
        queue = self.queue(key)
        marker = queue / 'library.json'
        library_selection = profile == 'default' and (marker.exists() or marker.is_symlink())
        if library_selection:self._collection_export_output(key)
        _, files = self.result(key, job, verify_all=False, profile=profile)
        if not 0 <= index < len(files):
            raise Problem(404, "ARTIFACT_NOT_FOUND")
        name, file, expected = files[index]
        def owner_context():
            from .result_sources import resolve
            owned = self._collection_export_output(key)
            if owned['kind'] != 'library':raise ValueError('LIBRARY_ARTIFACT_OWNER_CHANGED')
            db = batch.connect(queue)
            try:
                row = db.execute('SELECT * FROM jobs WHERE id=?', (job,)).fetchone()
                if row is None:raise ValueError('JOB_NOT_FOUND')
                attempt = db.execute('SELECT * FROM attempts WHERE id=?', (row['last_attempt'],)).fetchone()
                resolved = resolve(queue, row, attempt)
                if not resolved:raise ValueError('RESULT_NOT_COMPLETED')
                binding = resolved['binding']
                if binding != owned['binding']:
                    raise ValueError('LIBRARY_OWNER_CHANGED')
                context = {'ownership':owned, 'identity':resolved['identity'],
                           'row':dict(row), 'run':str(resolved['run'])}
                return context, resolved['run'] / 'results'
            finally:db.close()
        try:
            context, artifact_root = owner_context() if library_selection else (None, batch.item_root(queue, job))
            if isinstance(file, bytes):
                data = file
            else:
                # A Library selection can reuse a different queue/job owner.
                # Only the common verifier's exact run/results authorizes it.
                file = core.safe_path(file, artifact_root)
                data = file.read_bytes()
            if library_selection and owner_context()[0] != context:
                raise ValueError('LIBRARY_ARTIFACT_OWNER_CHANGED')
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Problem(409, batch.safe_error(exc) if library_selection else 'RESULT_CHANGED') from None
        if hashlib.sha256(data).hexdigest() != expected:
            raise Problem(409, "RESULT_CHANGED")
        return name, data

    def bundle(self, key, job, profile='default'):
        from .bundles import archive
        descriptor, files = self.result(key, job, profile=profile)
        receipt = descriptor.get('bundle_export')
        if receipt and receipt.get('status') == 'changed':
            raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
        if receipt and receipt.get('status') == 'exported':
            # status verified the folder, ZIP and every persisted receipt hash.
            from . import flow
            scope = flow._queue_scope(self.queue(key))
            zipped = core.safe_path(Path(receipt['zip']), Path(scope['output_root']))
            data = zipped.read_bytes()
            if hashlib.sha256(data).hexdigest() != receipt.get('zip_sha256'):
                raise Problem(409, 'EXPORTED_BUNDLE_CHANGED')
            return zipped.name, data
        if profile != 'default':
            _, originals = self.result(key, job)
            markdown = next(file for name, file, _ in originals if name == 'source.md')
            return archive(markdown.parent.parent, profile=profile)
        markdown = next(file for name, file, _ in files if name == 'source.md')
        return archive(markdown.parent.parent)

    def stop_owned_work(self):
        with self.lock:
            self.closing = True
            records = list(self.workers.values())
            for record in records:
                if not record["done"]:
                    record["cancel"] = True
        from . import note_jobs
        note_jobs.close(self)
        from . import structure_jobs
        structure_jobs.close(self)
        self.markdown_edits.close()
        self.markdown_batch.close()
        self.quality_jobs.close()
        self.engine_tools.close()
        for record in records:
            record["thread"].join(timeout=20)
            if record["thread"].is_alive():
                record["process"].terminate()
                record["thread"].join(timeout=20)
            if record["thread"].is_alive():
                raise RuntimeError("OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED")
        self.retrieval.close()
        self.analyses.close()
        self.installations.close()

    def close(self):
        if not self.lifecycle_managers_closed:
            self.stop_owned_work()
        if self.lock_fd >= 0:
            os.close(self.lock_fd)
            self.lock_fd = -1


def exact_keys(body, allowed):
    if not isinstance(body, dict) or set(body) - allowed:
        raise Problem(400, "INVALID_REQUEST_FIELDS")


NATIVE_STATUS_WAIT = 10.0
MAX_REQUEST_THREADS = 64
BUSY_REPLY = (b'HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json; charset=utf-8\r\n'
              b'Content-Length: 24\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n{"error": "SERVER_BUSY"}')


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, app):
        if address[0] != "127.0.0.1":
            raise ValueError("LOOPBACK_REQUIRED")
        self.app = app
        # One thread per connection, but never without bound: requests beyond the cap get an
        # immediate 503 instead of a thread that competes for the interpreter with all the others.
        self.request_slots = threading.BoundedSemaphore(MAX_REQUEST_THREADS)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.request_slots.acquire(blocking=False):
            try:
                request.settimeout(1)
                request.sendall(BUSY_REPLY)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.request_slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30  # a connection that never sends a request does not keep a request slot forever

    def log_message(self, *_):
        pass  # Never log original titles, payloads, document content or CSRF tokens.

    def send(self, code, data, content_type="application/json; charset=utf-8", filename=None):
        if isinstance(data, (dict, list)):
            data = json.dumps(data, ensure_ascii=False).encode()
        elif isinstance(data, str):
            data = data.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        if filename is not None:
            # Preserve the historic ASCII header; encode titled Korean ZIP
            # names without placing Unicode or control bytes in HTTP headers.
            if re.fullmatch(r'[A-Za-z0-9_.-]+', filename):
                disposition = 'attachment; filename="' + filename + '"'
            else:
                suffix = Path(filename).suffix.lower()
                fallback = 'omniforge' + (suffix if suffix in ('.zip', '.md', '.xlsx') else '.zip')
                disposition = 'attachment; filename="' + fallback + '"; filename*=UTF-8\'\'' + quote(filename, safe='')
            self.send_header("Content-Disposition", disposition)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        # The 10-second request timeout also bounds a whole send; a multi-megabyte reply gets more time.
        if len(data) > 1024 * 1024: self.connection.settimeout(10 + len(data) / (256 * 1024))
        self.wfile.write(data)

    def send_preview(self, data, content_type):
        # A capability is created only by authenticated source identity resolution.
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Disposition', 'inline')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'self'; sandbox")
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, content_type, filename, *, inline=False):
        """Send a verified server-owned artifact with fixed size chunk reads."""
        from .markdown_privacy import directory_fd
        directory = directory_fd(path.parent)
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, 'rb') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise Problem(409, 'MD_OUTPUT_CHANGED')
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Disposition', ('inline' if inline else 'attachment') + '; filename="omniforge-copy' +
                             (Path(filename).suffix if re.fullmatch(r'\.[A-Za-z0-9]{1,8}',Path(filename).suffix) else '.bin') +
                             '"; filename*=UTF-8\'\'' + quote(filename, safe=''))
            self.send_header('Content-Length', str(info.st_size))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            while data := handle.read(65536):
                self.wfile.write(data)

    def guard(self, mutation=False):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts or len(self.headers.get_all("Host", [])) != 1:
            raise Problem(403, "HOST_DENIED")
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {"http://" + h for h in hosts}:
            raise Problem(403, "ORIGIN_DENIED")
        if self.headers.get("Sec-Fetch-Site") in ("cross-site",):
            raise Problem(403, "CROSS_SITE_DENIED")
        if mutation and not secrets.compare_digest(self.headers.get("X-Omniforge-Token", ""), self.server.app.token):
            raise Problem(403, "TOKEN_REQUIRED")
        parts = urlsplit(self.path)
        if parts.scheme or parts.netloc or parts.query or parts.fragment or "%" in parts.path or "\\" in parts.path:
            raise Problem(400, "INVALID_ROUTE")
        if any(part in (".", "..", "") for part in parts.path.split("/")[1:]) and parts.path != "/":
            raise Problem(400, "INVALID_ROUTE")
        return parts.path

    def body(self):
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise Problem(400, "CONTENT_LENGTH_REQUIRED")
        try:
            size = int(self.headers["Content-Length"])
        except ValueError:
            raise Problem(400, "INVALID_CONTENT_LENGTH") from None
        # Larger bodies are scoped to explicit local name-list and selection
        # operations; ordinary API requests keep their existing bound.
        route = urlsplit(self.path).path
        maximum = (14 * 1024 * 1024 if route == '/api/markdown-batch/names-import'
                   else 4 * 1024 * 1024 if re.fullmatch(f'/api/libraries/({ID})/queues', route)
                   else 4 * 1024 * 1024 if route == '/api/markdown-batch/view-save'
                   else 4 * 1024 * 1024 if route in ('/api/vault-sync/start', '/api/vault-sync/save')
                   else 2 * 1024 * 1024 if route in ('/api/markdown-batch/preview', '/api/markdown-batch/rules-save')
                   else 65536)
        if not 0 <= size <= maximum:
            raise Problem(413, "REQUEST_TOO_LARGE")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise Problem(415, "JSON_REQUIRED")
        try:
            return json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError):
            raise Problem(400, "INVALID_JSON") from None

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def do_OPTIONS(self):
        self.send(405, {"error": "METHOD_NOT_ALLOWED"})

    def dispatch(self, mutation):
        self.connection.settimeout(10)
        admitted = False
        try:
            path = self.guard(mutation)
            app = self.server.app
            if mutation:
                body = self.body()
                if path == '/api/native/prepare-quit':
                    from .lifecycle import prepare_quit
                    return self.send(200, prepare_quit(app, body))
                from .lifecycle import admit
                admit(app, path)
                admitted = True
                if path == '/api/workspace/tools':
                    from .workspace_tools import workspace_tools_operation
                    if not isinstance(body, dict): raise Problem(400, 'JSON_OBJECT_REQUIRED')
                    action = body.get('action')
                    return self.send(200, workspace_tools_operation(app, action, {k:v for k,v in body.items() if k != 'action'}))
                if path.startswith('/api/convenience/'):
                    from .convenience import ACTIONS, operation as convenience_operation
                    if not ACTIONS.fullmatch(path[len('/api/convenience/'):]): raise Problem(404, 'ROUTE_NOT_FOUND')
                    return self.send(200, convenience_operation(app, path[len('/api/convenience/'):], body))
                match = re.fullmatch('/api/vault-sync/(open|save|preview|preview-status|start|status|cancel|recent|follow-preview|follow-status|follow-cancel|open-failed-folder|preview-cancel|open-target-folder|open-cancel|practice|open-obsidian)', path)
                if match:
                    return self.send(200, app.vault_sync_operation(match[1], body))
                if path == '/api/direct-conversion-guide/save':
                    from .direct_conversion_guide import save
                    with app.lock:
                        if app.closing: raise Problem(503, 'SERVER_STOPPING')
                        return self.send(201, save(app.root, body))
                if path == '/api/workspace/open-folder':
                    return self.send(200, app.open_workspace_folder(body))
                match = re.fullmatch(r'/api/workspace/document-previews/([a-f0-9]{64})/pdf-page', path)
                if match: return self.send(202, app.workspace_pdf_page_start(match[1], body))
                if path == '/api/ui/appearance':
                    from .ui_preferences import write
                    with app.appearance_lock:
                        if app.closing: raise Problem(503, 'SERVER_STOPPING')
                        value = write(app.root, body)
                    if app.closing: raise Problem(503, 'SERVER_STOPPING')
                    return self.send(200, value)
                if path == '/api/workspace/document':
                    return self.send(200, app.workspace_document(body))
                match=re.fullmatch('/api/engine-tools/(prepare|start|status|cancel|history)',path)
                if match:return self.send(200,app.engine_tool_operation(match[1],body))
                match=re.fullmatch('/api/quality/(plan|prepare|start|status|cancel|versions|select|history)',path)
                if match:return self.send(200,app.quality_operation(match[1],body))
                if path=='/api/libraries':
                    exact_keys(body,{'input_root','output_root','recursive','items'})
                    with app.lock:
                        if app.closing:raise Problem(503,'SERVER_STOPPING')
                    value=app.libraries.register(body.get('input_root'),body.get('output_root'),body.get('recursive',False),body.get('items'))
                    return self.send(201,value)
                match=re.fullmatch(f'/api/libraries/({ID})/(scan|queues|plan)',path)
                if match:
                    if match[2]=='queues':return self.send(201,app.library_queue(match[1],body))
                    if match[2]=='plan':
                        exact_keys(body,{'generation','order','offset','limit'})
                        app.libraries.config(match[1])
                        from .library import database
                        from .library_plan import plan_page
                        with database(app.libraries.db_path(match[1])) as db:
                            value=plan_page(db,body.get('generation'),body.get('order','auto'),body.get('offset',0),body.get('limit',100))
                        return self.send(200,value)
                    exact_keys(body,set())
                    value=app.libraries.scan(match[1])
                    return self.send(200,value)
                match=re.fullmatch(f'/api/library-queues/({ID})/(run|resume|retry|skip|cancel)',path)
                if match:
                    key,action=match.groups()
                    app.libraries.status(app.queue(key))
                    value=app.cancel(key,body) if action=='cancel' else app.skip(key,body) if action=='skip' else app.start_library(key,action,body)
                    return self.send(202,value)
                match = re.fullmatch(f'/api/queues/({ID})/jobs/({JOB})/(cleanup|export-note)', path)
                if match:
                    key, job, action = match.groups()
                    return self.send(201, app.prepare_cleanup(key, job, body) if action == 'cleanup' else app.export_note(key, job, body))
                match=re.fullmatch(f'/api/retrieval/({ID})/cancel',path)
                if match:
                    exact_keys(body,set())
                    return self.send(200,app.retrieval.cancel(match[1]))
                if path == '/api/markdown/pick-folder':
                    return self.send(200, app.pick_markdown_folder(body))
                match = re.fullmatch('/api/markdown/(open|search|save|recheck)', path)
                if match:
                    return self.send(200, app.markdown_operation(match[1], body))
                match = re.fullmatch('/api/markdown-batch/(open|import|documents|discard|preview|status|matches|exclude|apply|cancel|resume|rules-list|rules-save|rules-load|jobs|artifacts|saved-documents|names-import|names-template-save|view-save|view-load|name-groups|name-skip|name-variants|name-variant-pick|name-alias)', path)
                if match:
                    return self.send(200, app.markdown_batch_operation(match[1], body))
                match=re.fullmatch(f'/api/projects/({ID})/model-analysis/prepare',path)
                if match:return self.send(201,app.model_prepare('project',match[1],body))
                match=re.fullmatch(f'/api/queues/({ID})/collections/({ID})/model-analysis/prepare',path)
                if match:return self.send(201,app.model_prepare('collection',match[1],body,match[2]))
                match=re.fullmatch(f'/api/model-analysis/({ID})/source/open',path)
                if match:return self.send(200,app.model_source_open(match[1],body))
                match=re.fullmatch(f'/api/model-analysis/({ID})/(start|retry|cancel|rerun|recover)',path)
                if match:return self.send(202,app.model_operation(match[1],match[2],body))
                if path=='/api/model-analysis/compare':
                    from . import analysis
                    exact_keys(body,{'left','right'});return self.send(200,app.model_compare(body.get('left'),body.get('right')))
                match = re.fullmatch(f'/api/projects/({ID})/analysis', path)
                if match:return self.send(201, app.analysis_export('project',match[1],body))
                match = re.fullmatch(f'/api/queues/({ID})/collections/({ID})/analysis', path)
                if match:return self.send(201, app.analysis_export('collection',match[1],body,match[2]))
                if path == '/api/projects':
                    return self.send(201, app.create_project(body))
                match = re.fullmatch(f'/api/projects/({ID})/(save|refresh|search|output|export)', path)
                if match:
                    project_id, operation = match.groups()
                    method = {'save': app.save_project, 'refresh': app.refresh_project,
                              'search': app.search_project, 'output': app.confirm_project_output,
                              'export': app.export_project}[operation]
                    return self.send(200 if operation == 'search' else 201, method(project_id, body))
                match = re.fullmatch(f'/api/projects/({ID})/members/({ID})/open', path)
                if match:
                    return self.send(200, app.open_project_member(*match.groups(), body))
                match = re.fullmatch('/api/engine-updates/(check|install|revert)', path)
                if match:
                    # The update screen: an engine name and a version only; the approval list decides everything else.
                    return self.send(200 if match[1] == 'revert' else 202, getattr(app.engine_updates, match[1])(body))
                if path == "/api/engines/install":
                    return self.send(202, app.install_engines(body))
                if path == "/api/scopes":
                    return self.send(201, app.confirm_scope(body))
                if path == "/api/queues":
                    result, created = app.create(body)
                    return self.send(201 if created else 200, result)
                match = re.fullmatch(f'/api/queues/({ID})/collections', path)
                if match:
                    return self.send(201, app.create_collection(match[1], body))
                match = re.fullmatch(f'/api/queues/({ID})/collections/({ID})/(search|refresh|export)', path)
                if match:
                    key, collection_id, operation = match.groups()
                    method = {'search': app.search_collection, 'refresh': app.refresh_collection,
                              'export': app.export_collection}[operation]
                    return self.send(200 if operation == 'search' else 201, method(key, collection_id, body))
                match = re.fullmatch(f'/api/queues/({ID})/collections/({ID})/documents/({JOB})/locators/({ID})/open', path)
                if match:
                    return self.send(200, app.open_location(*match.groups(), body))
                match = re.fullmatch(f"/api/queues/({ID})/export", path)
                if match:
                    return self.send(202, app.export_results(match[1], body))
                match = re.fullmatch(f"/api/queues/({ID})/(run|resume|retry|retry-skipped|skip|cancel)", path)
                if match:
                    key, action = match.groups()
                    value = app.cancel(key, body) if action == "cancel" else app.skip(key, body) if action == "skip" else app.start(key, action, body)
                    return self.send(202, value)
            else:
                if path == '/api/ui/appearance':
                    from .ui_preferences import read
                    with app.appearance_lock:
                        if app.closing: raise Problem(503, 'SERVER_STOPPING')
                        value = read(app.root)
                    if app.closing: raise Problem(503, 'SERVER_STOPPING')
                    return self.send(200, value)
                match = re.fullmatch(r'/api/workspace/document-previews/([a-f0-9]{64})/pdf-page/([0-9]{1,4})(/image)?', path)
                if match:
                    token, page, image = match.groups()
                    value = app.workspace_pdf_page(token, int(page), image=bool(image))
                    if image: return self.send_preview(*value)
                    return self.send(200, value)
                match = re.fullmatch(r'/api/workspace/document-previews/([a-f0-9]{64})', path)
                if match:
                    data, mime = app.workspace_document_preview(match[1])
                    return self.send_preview(data, mime)
                if path == '/api/direct-conversion-guide':
                    from .direct_conversion_guide import document
                    return self.send(200, document())
                if path == '/api/direct-conversion-guide/helper.mjs':
                    from .direct_conversion_guide import DATA
                    return self.send(200, (DATA / 'bulk-convert.mjs').read_bytes(),
                                     'text/javascript; charset=utf-8', filename='bulk-convert.mjs')
                match = re.fullmatch(r'/api/direct-conversion-guide/notes/([a-f0-9]{64})\.md', path)
                if match:
                    from .direct_conversion_guide import download
                    name, raw = download(app.root, match[1])
                    return self.send(200, raw, 'text/markdown; charset=utf-8', filename=name)
                match = re.fullmatch(f'/api/library-queues/({ID})/jobs/({JOB})/note-view/(converted|current)/([0-9]{{1,12}})(?:/([a-f0-9]{{64}}))?', path)
                if match:
                    key, job, variant, offset, pin = match.groups()
                    with app.lock:
                        if app.closing: raise Problem(503, 'SERVER_STOPPING')
                        queue = app.queue(key)
                    return self.send(200, app.libraries.note_view(queue, job, variant=variant,
                                                                 offset=int(offset), sha256=pin))
                match = re.fullmatch(fr'/api/library-queues/({ID})/jobs/({JOB})/view-note/(converted|current)/([a-f0-9]{{64}})\.md', path)
                if match:
                    key, job, variant, pin = match.groups()
                    with app.lock:
                        if app.closing: raise Problem(503, 'SERVER_STOPPING')
                        queue = app.queue(key)
                    name, raw = app.libraries.note_download(queue, job, variant=variant, sha256=pin)
                    return self.send(200, raw, 'text/markdown; charset=utf-8', filename=name)
                if path == '/api/markdown-batch/name-template.xlsx':
                    from .xlsx_names import template_bytes
                    return self.send(200, template_bytes(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'OmniForge_이름명단_양식.xlsx')
                if path=='/api/native/status':
                    from .native_session import status as native_status
                    from .single_flight import Busy, gate
                    # The host polls every second and gives up after two; requests that overlap share one fresh run.
                    try:return self.send(200,gate(app,'native_status_gate',1,1).run('status',lambda:native_status(app,cached=True),NATIVE_STATUS_WAIT))
                    except Busy:raise Problem(503,'SERVER_BUSY') from None
                match=re.fullmatch(r'/api/engine-tools/([A-Za-z0-9_-]{8,80})/candidates/([0-9]{1,3})/artifacts/([0-9]{1,5})',path)
                if match:
                    request,index,artifact_index=match.groups()
                    file,name=app.engine_tool_artifact(request,int(index),int(artifact_index))
                    return self.send_file(file,mimetypes.guess_type(name)[0] or 'application/octet-stream',name)
                match=re.fullmatch(r'/api/engine-tools/([A-Za-z0-9_-]{8,80})/candidates/([0-9]{1,3})/artifacts/([0-9]{1,5})/(image|text)',path)
                if match:
                    request,index,artifact_index,view=match.groups()
                    status=app.engine_tools.status(request)
                    file,name=app.engine_tool_artifact(request,int(index),int(artifact_index))
                    if view=='image':
                        if status.get('operation')!='pdf-preview' or file.suffix.lower()!='.png':raise Problem(400,'ENGINE_TOOL_PREVIEW_INVALID')
                        return self.send_file(file,'image/png',name,inline=True)
                    if file.suffix.lower()!='.md' or file.stat().st_size>4*1024**2:raise Problem(413,'PREVIEW_INPUT_TOO_LARGE')
                    return self.send(200,{'note':file.read_text(encoding='utf-8'),'meaning_verified':False})
                if path=='/api/engine-capabilities':
                    from .engine_capabilities import inventory
                    return self.send(200,inventory())
                match=re.fullmatch(r'/api/quality/([A-Za-z0-9_-]{8,80})/(run-[0-9]+)/result',path)
                if match:return self.send(200,app.quality_candidate(*match.groups()))
                match=re.fullmatch(r'/api/quality/([A-Za-z0-9_-]{8,80})/(baseline|run-[0-9]+)/([a-f0-9]{64})/(note\.md|bundle\.zip)',path)
                if match:
                    name,data=app.quality_download(*match.groups())
                    return self.send(200,data,'application/zip' if path.endswith('.zip') else 'text/markdown; charset=utf-8',filename=name)
                if path=='/api/libraries':return self.send(200,app.libraries.list())
                if path=='/api/library-queues':return self.send(200,app.library_queues())
                match=re.fullmatch(f'/api/libraries/({ID})(?:/page/([0-9]{{1,9}}))?',path)
                if match:return self.send(200,app.libraries.page(match[1],offset=int(match[2] or 0)))
                match=re.fullmatch(f'/api/library-queues/({ID})(?:/page/([0-9]{{1,9}}))?',path)
                if match:
                    app.libraries.status(app.queue(match[1]),limit=1)
                    return self.send(200,app.status(match[1],offset=int(match[2] or 0)))
                match=re.fullmatch(f'/api/library-queues/({ID})/jobs/({JOB})/(result|note.md|bundle.zip|(?:assets|files)/[0-9]{{1,5}})',path)
                if match:
                    key,job,kind=match.groups()
                    # Resolve ownership under the application lock; immutable
                    # artifact proofs must not block pause/status/normal quit.
                    with app.lock:
                        if app.closing:raise Problem(503,'SERVER_STOPPING')
                        queue=app.queue(key)
                    value=app.libraries.artifact(queue,job,kind)
                    if kind=='result':return self.send(200,value)
                    name,data=value
                    mime='text/markdown; charset=utf-8' if kind=='note.md' else 'application/zip' if kind=='bundle.zip' else mimetypes.guess_type(name)[0] or 'application/octet-stream'
                    if kind.startswith('files/'):mime='application/octet-stream'
                    return self.send(200,data,mime,filename=name if kind in ('note.md','bundle.zip') or kind.startswith('files/') else None)
                match = re.fullmatch(f'/api/markdown/drafts/({ID})', path)
                if match: return self.send(200, app.cleanup_draft(match[1]))
                match = re.fullmatch(f'/api/notes/({ID})/bundle.zip', path)
                if match:
                    name, data = app.note_bundle(match[1])
                    return self.send(200, data, 'application/zip', filename=name)
                match=re.fullmatch(f'/api/retrieval/({ID})',path)
                if match:return self.send(200,app.retrieval.status(match[1]))
                if path=='/api/model-analysis/runtime':
                    from . import analysis_runtime
                    return self.send(200,analysis_runtime.probe())
                if path=='/api/model-analysis':
                    from . import analysis
                    return self.send(200,{'items':analysis.list_runs(app.root)})
                match=re.fullmatch(f'/api/model-analysis/({ID})',path)
                if match:
                    from . import analysis
                    return self.send(200,analysis.status(app.root,match[1]))
                match=re.fullmatch(fr'/api/model-analysis/({ID})/sources/([a-f0-9]{{64}})/results/([a-f0-9]{{64}})/(default|obsidian)/(result|preview|bundle\.zip|source\.md|quality\.json|artifacts/([0-9]+))',path)
                if match:
                    key,token,fingerprint,profile,name,index=match.groups()
                    value=app.model_source_artifact(key,token,fingerprint,profile,'artifacts' if index is not None else name,int(index) if index is not None else None)
                    if name in ('result','preview'):return self.send(200,value)
                    filename,data=value
                    kind='application/zip' if filename.endswith('.zip') else (mimetypes.guess_type(filename)[0] or 'application/octet-stream')
                    return self.send(200,data,kind,filename=filename if name=='bundle.zip' else None)
                match=re.fullmatch(f'/api/model-analysis/({ID})/result',path)
                if match:return self.send(200,app.model_result(match[1]))
                match=re.fullmatch(fr'/api/model-analysis/({ID})/(result\.md|bundle\.zip)',path)
                if match:
                    name,data=app.model_artifact(*match.groups());return self.send(200,data,'application/zip' if name.endswith('.zip') else 'text/plain; charset=utf-8',filename=name)
                match = re.fullmatch(fr'/api/projects/({ID})/analysis/(run-[0-9]+)/(bundle\.zip|requests/([0-9]+)\.txt)', path)
                if match:
                    name,data=app.analysis_artifact('project',match[1],match[2],int(match[4]) if match[4] else None)
                    return self.send(200,data, 'application/zip' if match[4] is None else 'text/plain; charset=utf-8',filename=name)
                match = re.fullmatch(fr'/api/queues/({ID})/collections/({ID})/analysis/(run-[0-9]+)/(bundle\.zip|requests/([0-9]+)\.txt)', path)
                if match:
                    name,data=app.analysis_artifact('collection',match[1],match[3],int(match[5]) if match[5] else None,match[2])
                    return self.send(200,data, 'application/zip' if match[5] is None else 'text/plain; charset=utf-8',filename=name)
                if path == '/api/projects':
                    return self.send(200, app.projects())
                if path == '/api/projects/candidates':
                    return self.send(200, app.project_candidates())
                match = re.fullmatch(f'/api/projects/({ID})', path)
                if match:
                    return self.send(200, app.project_status(match[1]))
                match = re.fullmatch(fr'/api/projects/({ID})/members/({ID})/results/([a-f0-9]{{64}})/(default|obsidian)/(bundle\.zip|artifacts/([0-9]{{1,5}}))', path)
                if match:
                    project, member, fingerprint, profile, action, index = match.groups()
                    name, data = app.project_artifact(project, member, fingerprint, profile, int(index) if index is not None else None)
                    if action == 'bundle.zip':
                        return self.send(200, data, 'application/zip', filename=name)
                    mime = 'text/plain; charset=utf-8' if name.endswith('.md') else ('application/json; charset=utf-8' if name.endswith('.json') else mimetypes.guess_type(name)[0])
                    return self.send(200, data, mime or 'application/octet-stream')
                match = re.fullmatch(f'/api/projects/({ID})/exports/(run-[0-9]+)/bundle.zip', path)
                if match:
                    name, data = app.project_bundle(*match.groups())
                    return self.send(200, data, 'application/zip', filename=name)
                if path == "/api/engine-updates":
                    return self.send(200, app.engine_updates.status())
                if path == "/api/engines":
                    return self.send(200, app.installations.status())
                if path == "/api/health":
                    return self.send(200, {"status": "ok", "offline_engine": True,
                                           "ai_document_active": False})  # The app no longer sends documents to an AI; the key stays for older shells.
                if path == "/api/session":
                    return self.send(200, {"token": app.token, "engine": {"name": "OpenDataLoader PDF", "version": core.ENGINE_VERSION}})
                if path == "/api/pdfs":
                    return self.send(200, {"items": [v[1] for v in app.catalog().values()], "root_label": "지정 시험 폴더"})
                if path == "/api/documents":
                    from .formats import inventory
                    return self.send(200, {"items": [v[1] for v in app.catalog(documents=True).values()],
                                          "formats": inventory(), "root_label": "지정 시험 폴더"})
                if path == "/api/formats":
                    from .formats import inventory
                    return self.send(200, {"items": inventory()})
                match = re.fullmatch(f"/api/scopes/({ID})", path)
                if match:
                    return self.send(200, app.scope(match[1]))
                if path == "/api/queues":
                    return self.send(200, app.queues())
                match = re.fullmatch(f'/api/queues/({ID})/collections', path)
                if match:
                    return self.send(200, app.collections(match[1]))
                match = re.fullmatch(f'/api/queues/({ID})/collections/({ID})', path)
                if match:
                    return self.send(200, app.collection_status(*match.groups()))
                match = re.fullmatch(f'/api/queues/({ID})/collections/({ID})/exports/(run-[0-9]+)/bundle.zip', path)
                if match:
                    name, data = app.collection_bundle(*match.groups())
                    return self.send(200, data, 'application/zip', filename=name)
                match = re.fullmatch(f"/api/queues/({ID})", path)
                if match:
                    return self.send(200, app.status(match[1]))
                match = re.fullmatch(f"/api/queues/({ID})/jobs/({JOB})/result", path)
                if match:
                    return self.send(200, app.result(*match.groups())[0])
                match = re.fullmatch(f"/api/queues/({ID})/jobs/({JOB})/profiles/(obsidian)/(result|preview|bundle.zip|artifacts/([0-9]{{1,5}}))", path)
                if match:
                    key, job, profile, action, index = match.groups()
                    if action == 'result':
                        return self.send(200, app.result(key, job, profile=profile)[0])
                    if action == 'preview':
                        return self.send(200, app.preview(key, job, profile=profile))
                    if action == 'bundle.zip':
                        name, data = app.bundle(key, job, profile=profile)
                        return self.send(200, data, 'application/zip', filename=name)
                    name, data = app.artifact(key, job, int(index), profile=profile)
                    mime = 'text/plain; charset=utf-8' if name.endswith('.md') else ('application/json; charset=utf-8' if name.endswith('.json') else mimetypes.guess_type(name)[0])
                    return self.send(200, data, mime or 'application/octet-stream')
                match = re.fullmatch(f"/api/queues/({ID})/jobs/({JOB})/preview", path)
                if match:
                    return self.send(200, app.preview(*match.groups()))
                match = re.fullmatch(f"/api/queues/({ID})/jobs/({JOB})/bundle.zip", path)
                if match:
                    name, data = app.bundle(*match.groups())
                    return self.send(200, data, 'application/zip', filename=name)
                match = re.fullmatch(f"/api/queues/({ID})/jobs/({JOB})/artifacts/([0-9]{{1,5}})", path)
                if match:
                    key, job, index = match.groups()
                    name, data = app.artifact(key, job, int(index))
                    mime = "text/plain; charset=utf-8" if name == "source.md" else (
                        "application/json; charset=utf-8" if name == "quality.json" else mimetypes.guess_type(name)[0])
                    return self.send(200, data, mime or "application/octet-stream")
                match = re.fullmatch(f'/api/markdown/download/({ID})', path)
                if match:
                    return self.send(200, app.markdown_edits.download(match[1]), 'application/zip', filename='markdown-copies.zip')
                match = re.fullmatch(f'/api/markdown-batch/download/({ID})/(bundle.zip|md/({ID}))', path)
                if match:
                    kind = 'zip' if match[2] == 'bundle.zip' else 'md'
                    artifact = app.markdown_batch.export_file(match[1], kind, match[3])
                    return self.send_file(artifact, 'application/zip' if kind == 'zip' else 'text/markdown; charset=utf-8',
                                          'markdown-copies.zip' if kind == 'zip' else artifact.name)
                match = re.fullmatch(r'/api/vault-sync/previews/([a-f0-9]{32})/list\.md', path)
                if match:
                    if getattr(app, 'vault_sync', None) is None:raise Problem(404, 'VAULT_SYNC_PREVIEW_UNKNOWN')
                    return self.send(200, app.vault_sync.preview_markdown(match[1]), 'text/markdown; charset=utf-8',
                                     filename='볼트동기화-미리보기.md')
                if path in ("/forge-f.png", "/favicon.png"):
                    return self.send(200, (STATIC / path[1:]).read_bytes(), "image/png")
                if path in ("/", "/cleanup", "/theme.js", "/md-batch", "/workspace.js", "/selection_policy.js", "/workspace.css", "/smart.js", "/document_markdown.js", "/document_markdown.css", "/ui_product.css", "/ui_product.js", "/workspace_tools.js", "/workspace_tools.css", "/note_operations.js", "/note_operations.css", "/mask_documents.js", "/flow_steps.js", "/flow_steps.css", "/convert_steps.js", "/step_common.js", "/ux_flow.js", "/ux_flow.css", "/recent_folders.js", "/ux_shell.js", "/ux_shell.css", "/vault_sync.js", "/vault_sync.css", "/list_expand.js", "/scroll_jump.js", "/scroll_jump.css", "/engine_updates.js", "/engine_updates.css", "/design_base.css", "/design_parts.js"):
                    file = STATIC / ({'/': 'workspace.html', '/cleanup': 'workspace.html', '/md-batch': 'workspace.html'}.get(path, path[1:]))
                    mime = ('text/html' if path in ('/', '/cleanup', '/md-batch') else 'text/javascript' if path.endswith('.js') else 'text/css') + '; charset=utf-8'
                    return self.send(200, file.read_bytes(), mime)
            raise Problem(404, "ROUTE_NOT_FOUND")
        except (Problem, InstallationProblem) as exc:
            self.close_connection = True
            self.send(exc.status, {"error": exc.code})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError) as exc:
            self.close_connection = True
            self.send(409 if isinstance(exc, ValueError) else 500, {"error": batch.safe_error(exc)})
        finally:
            if admitted:
                from .lifecycle import release
                release(app, path)


def port_number(value):
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("WEB_PORT_INVALID: 포트는 0~65535의 정수여야 합니다.") from None
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("WEB_PORT_INVALID: 포트는 0~65535 범위여야 합니다.")
    return port


def startup_error(code, message):
    print(json.dumps({"status": "failed", "error": code, "message": message}, ensure_ascii=False),
          file=sys.stderr, flush=True)
    raise SystemExit(2)


def main():
    parser = argparse.ArgumentParser(description="OmniForge local document UI (127.0.0.1 only)")
    parser.add_argument("--port", type=port_number, default=8765)
    parser.add_argument("--state-root", type=Path, default=core.PROJECT / ".local-runs/web")
    parser.add_argument("--synthetic-input-root", type=Path,
                        help="Explicit non-sensitive fixtures under .local-runs; changes this process only")
    parser.add_argument("--native-owner")
    parser.add_argument("--native-parent-pid", type=int)
    parser.add_argument("--native-user-folders", action="store_true")
    args = parser.parse_args()
    if args.synthetic_input_root is not None:
        from .formats import use_synthetic_root
        use_synthetic_root(args.synthetic_input_root)
    try:
        app = Application(args.state_root)
        from .native_session import configure as configure_native
        try:
            configure_native(app,args.native_owner,args.native_parent_pid,args.synthetic_input_root)
            if args.native_user_folders and not args.native_owner:
                raise ValueError("NATIVE_OWNER_REQUIRED")
            app.native_user_folders = args.native_user_folders
        except ValueError:
            app.close()
            raise
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        code = batch.safe_error(exc)
        if code == "WEB_STATE_ALREADY_OPEN":
            startup_error(code, "같은 내부 상태 폴더를 사용하는 서버가 이미 실행 중입니다. 기존 서버를 사용하거나 별도 --state-root를 지정하세요.")
        startup_error("WEB_STATE_INITIALIZATION_FAILED", "내부 상태 폴더를 열 수 없습니다. 프로젝트 안의 쓰기 가능한 --state-root를 확인하세요.")
    try:
        server = Server(("127.0.0.1", args.port), app)
    except OSError as exc:
        app.close()
        if exc.errno == errno.EADDRINUSE:
            startup_error("WEB_PORT_IN_USE", "포트를 사용 중입니다. 기존 서버를 종료하지 말고 --port로 다른 포트를 지정하세요.")
        if exc.errno in {errno.EACCES, errno.EPERM}:
            startup_error("WEB_BIND_DENIED", "로컬 포트 연결이 허용되지 않았습니다. 실행 환경을 확인하고 필요하면 --port를 바꾸세요.")
        startup_error("WEB_SERVER_START_FAILED", "로컬 웹 서버를 시작하지 못했습니다. 포트와 실행 환경을 확인하세요.")
    except BaseException:
        app.close()
        raise
    stopped = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopped.set())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    from .job_notices import start_watcher
    start_watcher(app)
    # Only the served app tidies by itself; an Application built for a test or a tool never does.
    app.queue_tidy_auto = True
    from . import queue_tidy
    # Once per start: copies older 구조 정리 checks left behind, and previews of 개인정보 가리기 nobody saved.
    queue_tidy.auto_records_later(app)
    app.markdown_batch.auto_tidy = lambda: queue_tidy.auto_enabled(app)
    app.markdown_batch.tidy_later()
    print(json.dumps({"url": f"http://127.0.0.1:{server.server_port}", "state_root": str(app.root)}), flush=True)
    try:
        while not stopped.wait(0.2):
            from .native_session import parent_alive
            if not parent_alive(app):
                stopped.set()
                continue
            if not thread.is_alive():
                raise RuntimeError("SERVER_STOPPED_UNEXPECTEDLY")
    finally:
        # New requests are refused and read-only scans stop at their next check; owned
        # work still finishes or is refused by app.close() exactly as before.
        with app.lock:
            app.closing = True
        server.shutdown()
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
