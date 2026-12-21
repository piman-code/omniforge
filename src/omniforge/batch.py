"""Durable, sequential local PDF queue. No UI, network, or automatic installation."""
import argparse
from contextlib import contextmanager
import datetime
import difflib
import errno
import fcntl
import json
import math
import os
from pathlib import Path
import re
import signal
import sqlite3
import sys
import uuid

from . import convert as core
from .process import Cancelled


def selected_source(source, *, source_root=None):
    extra = {'source_root': source_root} if source_root is not None else {}
    if Path(source).suffix.lower() == '.pdf':
        return core.select_pdf(str(source), None, **extra)
    from .documents import select_source
    return select_source(source, **extra)


def source_profile(source, *, ocr_mode='basic', markdown_with_html=False, split_pdf=False, pdf_chunk_pages=40, source_root=None, split_small=False):
    if source.stat().st_size == 0: raise ValueError('SOURCE_EMPTY')
    if source.suffix.lower() == '.pdf':
        extra={'split_pdf':split_pdf,'pdf_chunk_pages':pdf_chunk_pages} if split_pdf or pdf_chunk_pages!=40 else {}
        if split_small: extra['split_small']=True
        return core.conversion_profile(source, markdown_with_html=markdown_with_html,**extra)
    from .documents import conversion_profile
    return conversion_profile(source, ocr_mode=ocr_mode, markdown_with_html=markdown_with_html, **({'source_root':source_root} if source.suffix.lower() in {'.md','.markdown'} else {}))


def convert_source(source, *args, **kwargs):
    if source.stat().st_size == 0: raise ValueError('SOURCE_EMPTY')
    if source.suffix.lower() == '.pdf':
        return core.convert(source, *args, **kwargs)
    from .documents import convert
    kwargs.pop('split_pdf',None)
    kwargs.pop('pdf_chunk_pages',None)
    kwargs.pop('split_small',None)
    return convert(source, *args, **kwargs)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def connect(queue,*,timeout=10):
    queue = core.safe_path(queue, core.PROJECT)
    database = core.safe_path(queue / "queue.sqlite", queue)
    for suffix in ("-journal", "-wal", "-shm"):
        core.safe_path(Path(str(database) + suffix), queue)
    if not database.is_file():
        raise ValueError("QUEUE_NOT_FOUND")
    db = sqlite3.connect(database, timeout=timeout)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
        db.close()
        raise ValueError("QUEUE_SCHEMA_UNSUPPORTED")
    return db


def create_queue(sources, root, *, scope=None):
    # Freeze the selected paths; a resume never discovers extra input documents.
    source_root = None
    if scope is not None:
        from .paths import validate_scope, resolve_documents
        validate_scope(scope)
        source_root = Path(scope['input_root'])
        allowed = {str(source_root / item.get('relative_path', item['name'])): item['id'] for item in scope['documents']}
        sources = list(sources)
        if any(str(Path(source).absolute()) not in allowed for source in sources):
            raise ValueError('UNKNOWN_DOCUMENT_ID')
        sources = resolve_documents(scope, [allowed[str(Path(source).absolute())] for source in sources])
    selected = []
    for source in sources:
        path = selected_source(source, source_root=source_root) if scope is not None else selected_source(source)
        if not any(path.samefile(prior) for prior in selected):
            selected.append(path)
    if not selected:
        raise ValueError("EMPTY_SELECTION")
    queue = core.allocate_run(root)
    if scope is not None:
        core.write_new(queue / 'scope.json', scope)
    (queue / "items").mkdir(mode=0o700)
    database = queue / "queue.sqlite"
    core.write_new(database, b"")
    db = sqlite3.connect(database)
    try:
        db.execute("PRAGMA journal_mode=TRUNCATE")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.executescript("""
                CREATE TABLE control (id INTEGER PRIMARY KEY CHECK(id=1),
                    state TEXT NOT NULL, token TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0);
                INSERT INTO control(id,state) VALUES(1,'ready');
                CREATE TABLE jobs (id TEXT PRIMARY KEY, source_path TEXT NOT NULL,
                    state TEXT NOT NULL, quality TEXT, error TEXT, last_attempt INTEGER);
                CREATE TABLE attempts (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id), conversion_key TEXT NOT NULL,
                    source_hash TEXT NOT NULL, profile_json TEXT NOT NULL,
                    state TEXT NOT NULL, run_path TEXT, error TEXT,
                    reasons_json TEXT NOT NULL, previous_run TEXT,
                    started_at TEXT NOT NULL, ended_at TEXT);
                PRAGMA user_version=1;
            """)
            for index, path in enumerate(selected, 1):
                item = f"{'PDF' if path.suffix.lower() == '.pdf' else 'DOC'}{index:03d}"
                (queue / "items" / item).mkdir(mode=0o700)
                db.execute("INSERT INTO jobs(id,source_path,state) VALUES(?,?,'waiting')", (item, str(path)))
        core.write_new(queue / "selection.local.json", {"schema": 1, "created_at": now(),
                       "items": [{"id": f"{'PDF' if p.suffix.lower() == '.pdf' else 'DOC'}{i:03d}", "source_path": str(p)}
                                 for i, p in enumerate(selected, 1)]})
        core.write_new(queue / "queue-created.json", {"schema": 1, "selected": len(selected)})
    finally:
        db.close()
    return queue


@contextmanager
def worker_lock(queue):
    path = core.safe_path(Path(queue) / "worker.lock", core.PROJECT)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("QUEUE_ALREADY_RUNNING") from None
        yield fd
    finally:
        # An inherited descriptor keeps this lock while a guardian cleans up.
        os.close(fd)


def item_root(queue, item):
    if not re.fullmatch(r"(?:PDF|DOC)[0-9]{3,6}", item):
        raise ValueError("INVALID_JOB_ID")
    return core.safe_path(Path(queue) / "items" / item, queue)


def attempt_run(queue, attempt):
    if not attempt or not attempt["run_path"]:
        return None
    return core.safe_path(Path(attempt["run_path"]), item_root(queue, attempt["job_id"]))


def completed_manifest(queue, attempt):
    run = attempt_run(queue, attempt)
    if not run or not core.is_complete(run):
        return None
    manifest = json.loads((run / "results/manifest.json").read_text())
    if (manifest.get("conversion_key") != attempt["conversion_key"] or
            manifest.get("source_id") != "sha256:" + attempt["source_hash"]):
        return None
    return manifest


def candidate_comparison(queue, attempt):
    if not attempt["previous_run"]:
        return
    run = attempt_run(queue, attempt)
    old = core.safe_path(Path(attempt["previous_run"]), item_root(queue, attempt["job_id"]))
    previous_md = core.safe_path(old / "results/source.md", old)
    candidate_md = core.safe_path(run / "results/source.md", run)
    if not previous_md.is_file():
        return
    before, after = previous_md.read_text(), candidate_md.read_text()
    report = {"previous_run": str(old), "candidate_run": str(run),
              "reasons": json.loads(attempt["reasons_json"]),
              "previous_markdown_sha256": core.digest(previous_md),
              "candidate_markdown_sha256": core.digest(candidate_md),
              "identical": before == after, "automatically_replaced_previous": False}
    # These optional review files are outside immutable results/manifest.
    if not (run / "comparison.diff").exists():
        core.write_new(run / "comparison.diff", "".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True),
            fromfile="previous/source.md", tofile="candidate/source.md")))
    if not (run / "candidate.json").exists():
        core.write_new(run / "candidate.json", report)


def finish(db, queue, attempt, manifest):
    candidate_comparison(queue, attempt)
    with db:
        if _skip_requested(db, attempt["id"]):
            db.execute("UPDATE skip_requests SET state='completion_won' WHERE attempt_id=?", (attempt["id"],))
        db.execute("UPDATE attempts SET state='completed',error=NULL,ended_at=? WHERE id=?",
                   (now(), attempt["id"]))
        db.execute("UPDATE jobs SET state='completed',quality=?,error=NULL WHERE id=?",
                   (manifest["quality"]["status"], attempt["job_id"]))


def recover(db, queue):
    for attempt in db.execute("SELECT * FROM attempts WHERE state='running'").fetchall():
        manifest = completed_manifest(queue, attempt)
        if manifest:
            finish(db, queue, attempt, manifest)
        else:
            with db:
                skipped = _skip_requested(db, attempt['id'])
                full_cancel = bool(db.execute('SELECT cancel_requested FROM control WHERE id=1').fetchone()[0])
                state, error = ('cancelled','QUEUE_CANCEL_REQUESTED') if full_cancel else ('skipped', 'DOCUMENT_SKIP_REQUESTED') if skipped else ('interrupted', 'INTERRUPTED')
                if skipped: db.execute("UPDATE skip_requests SET state=? WHERE attempt_id=?", ('cancel_won_recovered' if full_cancel else 'recovery_lock_confirmed',attempt['id']))
                db.execute("UPDATE attempts SET state=?,error=?,ended_at=? WHERE id=?", (state, error, now(), attempt['id']))
                db.execute("UPDATE jobs SET state=?,quality=NULL,error=? WHERE id=?", ('cancelled' if full_cancel else 'skipped' if skipped else 'waiting', error, attempt['job_id']))


def changed_reasons(previous, source_hash, profile):
    if not previous:
        return ["first_conversion"]
    reasons = []
    if previous["source_hash"] != source_hash:
        reasons.append("source_changed")
    old = json.loads(previous["profile_json"])
    for key, reason in (("engine", "engine_changed"), ("options", "options_changed"),
                        ("schema", "result_schema_changed"),
                        ("implementation_sha256", "conversion_code_changed")):
        if old.get(key) != profile.get(key):
            reasons.append(reason)
    return reasons


def safe_error(exc):
    message = str(exc)
    # Our own codes raised with an errno (OSError(ENOSPC, 'LIBRARY_STORAGE_RESERVE')) read '[Errno 28] ...' as text.
    if isinstance(exc, OSError) and isinstance(exc.strerror, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,100}", exc.strerror):
        message = exc.strerror
    if message in {'DOCUMENT_ENCRYPTED', 'ANYDOC_ENCRYPTED_DOCUMENT'}:
        return 'DOCUMENT_ENCRYPTED'
    parser_errors = {'EncryptedError': 'DOCUMENT_ENCRYPTED',
                     'MalformedError': 'DOCUMENT_CORRUPT',
                     'UnsupportedError': 'DOCUMENT_UNSUPPORTED',
                     'UnknownFormatError': 'DOCUMENT_FORMAT_UNKNOWN'}
    if message.startswith('CONVERTER_NONZERO_EXIT:'):
        return parser_errors.get(message.partition(':')[2], 'CONVERTER_NONZERO_EXIT')
    return message if re.fullmatch(r"[A-Z][A-Z0-9_]{0,100}", message) else type(exc).__name__


def _skip_schema(db):
    # Additive extension under worker_lock; historical schema/rows are preserved.
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS skip_requests(
            attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id),job_id TEXT NOT NULL,
            generation TEXT NOT NULL,state TEXT NOT NULL,requested_at TEXT NOT NULL)""")


def _skip_requested(db, attempt_id):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='skip_requests'").fetchone()
    return bool(exists and db.execute("SELECT 1 FROM skip_requests WHERE attempt_id=? AND state='requested'", (attempt_id,)).fetchone())


def request_skip(queue, job_id, attempt_id, generation,*,timeout=10):
    if not isinstance(job_id, str) or not re.fullmatch(r'(PDF|DOC)[0-9]{3,}', job_id) or type(attempt_id) is not int or attempt_id < 1 or not isinstance(generation, str):
        raise ValueError('INVALID_SKIP_TARGET')
    db = connect(queue,timeout=timeout)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='skip_requests'").fetchone():
            raise ValueError('SKIP_WORKER_UNSUPPORTED')
        db.execute('BEGIN IMMEDIATE')
        control = db.execute('SELECT * FROM control WHERE id=1').fetchone()
        job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not job or job['state'] != 'running' or job['last_attempt'] != attempt_id or control['state'] != 'running' or control['token'] != generation or control['cancel_requested']:
            raise ValueError('SKIP_TARGET_NOT_RUNNING')
        attempt = db.execute('SELECT * FROM attempts WHERE id=?', (attempt_id,)).fetchone()
        if completed_manifest(queue, attempt):
            raise ValueError('SKIP_TARGET_ALREADY_COMMITTED')
        db.execute("INSERT OR IGNORE INTO skip_requests VALUES(?,?,?,'requested',?)", (attempt_id, job_id, generation, now()))
        db.commit()
        return {'job_id': job_id, 'attempt_id': attempt_id, 'state': 'requested', 'cleanup_confirmed': False}
    finally:
        db.close()


def request_cancel(queue,*,timeout=10):
    db = connect(queue,timeout=timeout)
    try:
        with db:
            cursor = db.execute("UPDATE control SET cancel_requested=1 WHERE id=1 AND state IN ('starting','running')")
        return {"cancel_requested": bool(cursor.rowcount)}
    finally:
        db.close()


def status(queue):
    db = connect(queue)
    try:
        items = []
        for row in db.execute("SELECT * FROM jobs ORDER BY id"):
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (row["last_attempt"],)).fetchone()
            state = row["state"]
            manifest = completed_manifest(queue, attempt) if state == "completed" else None
            if state == "completed" and not manifest:
                state = "result_changed"
            from . import review
            card = review.present((manifest or {}).get("quality"), (manifest or {}).get("processing"), state)
            profile = json.loads(attempt['profile_json']) if attempt else {}
            options = profile.get('options', {})
            items.append({"id": row["id"], "format": Path(row["source_path"]).suffix.lower().lstrip('.'), "state": state, "quality": row["quality"],
                          "review_presentation": card,
                          "attempt_id": row["last_attempt"], "started_at": attempt["started_at"] if attempt else None,
                          "skip_requested": _skip_requested(db, row["last_attempt"]) if state == "running" else False,
                          "attempts": db.execute("SELECT COUNT(*) FROM attempts WHERE job_id=?", (row["id"],)).fetchone()[0],
                          "run": str(attempt_run(queue, attempt)) if attempt and attempt["run_path"] else None,
                          "error": row["error"] or (attempt["error"] if attempt else None),
                          "reasons": json.loads(attempt["reasons_json"]) if attempt else [],
                          **({"ocr_mode": options.get("ocr_mode", "basic")} if options.get("format") == "png" else {})})
        counts = {key: sum(item["state"] == key for item in items)
                  for key in ("waiting", "running", "completed", "failed", "skipped", "cancelled", "result_changed")}
        return {"queue": str(queue), "worker_generation": db.execute("SELECT token FROM control WHERE id=1").fetchone()[0], "state": db.execute("SELECT state FROM control WHERE id=1").fetchone()[0],
                "counts": counts, "quality_needs_review": sum(item["quality"] == "needs_review" for item in items),
                "items": items}
    finally:
        db.close()


def run_queue(queue, *, timeout=120, retry_failed=False, retry_skipped=(), reconvert=(), stopped=None, ocr_mode='basic', markdown_with_html=False, split_pdf=False, pdf_chunk_pages=40):
    from .documents import validate_ocr_mode
    ocr_mode = validate_ocr_mode(ocr_mode)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("TIMEOUT_MUST_BE_POSITIVE")
    queue = core.safe_path(queue, core.PROJECT)
    scope = None
    scope_file = core.safe_path(queue / 'scope.json', queue)
    if scope_file.is_file():
        from .paths import validate_scope, resolve_documents
        scope = json.loads(scope_file.read_text())
        validate_scope(scope)
        input_root = Path(scope['input_root'])
        permitted = {str(input_root / item.get('relative_path', item['name'])): item['id'] for item in scope['documents']}
    with worker_lock(queue) as lock_fd:
        db = connect(queue)
        try:
            # This immutable receipt prevents use of a half-created selection.
            core.safe_path(queue / "queue-created.json", queue).read_text()
            known_ids = {row[0] for row in db.execute("SELECT id FROM jobs")}
            if (set(reconvert) | set(retry_skipped)) - known_ids:
                raise ValueError("UNKNOWN_JOB_ID")
            _skip_schema(db)
            recover(db, queue)
            if retry_skipped and set(retry_skipped) - {r[0] for r in db.execute("SELECT id FROM jobs WHERE state='skipped'")}:
                raise ValueError("RETRY_TARGET_NOT_SKIPPED")
            with db:
                db.execute("UPDATE control SET state='running',token=?,cancel_requested=0 WHERE id=1", (uuid.uuid4().hex,))

            def cancelled():
                return bool((stopped and stopped()) or
                            db.execute("SELECT cancel_requested FROM control WHERE id=1").fetchone()[0])

            for job in db.execute("SELECT * FROM jobs ORDER BY id").fetchall():
                if cancelled():
                    break
                if job["state"] == "skipped" and job["id"] not in retry_skipped:
                    continue
                if retry_skipped and job["id"] not in retry_skipped:
                    continue
                item_root(queue, job["id"])
                previous = db.execute("SELECT * FROM attempts WHERE id=?", (job["last_attempt"],)).fetchone()
                try:
                    if scope is None:
                        source = selected_source(job["source_path"])
                    else:
                        if job['source_path'] not in permitted:
                            raise ValueError('UNKNOWN_DOCUMENT_ID')
                        source = resolve_documents(scope, [permitted[job['source_path']]])[0]
                        source = selected_source(source, source_root=input_root)
                    source_hash = core.digest(source)
                    job_mode = (json.loads(previous["profile_json"]).get("options",{}).get("ocr_mode",ocr_mode) if previous and job["id"] in retry_skipped else ocr_mode)
                    profile = source_profile(source, **({'source_root':input_root if scope is not None else None} if source.suffix.lower() in {'.md','.markdown'} else {}), ocr_mode=job_mode, markdown_with_html=markdown_with_html,
                                             split_pdf=split_pdf,pdf_chunk_pages=pdf_chunk_pages)
                except (OSError, ValueError, RuntimeError) as exc:
                    with db:
                        db.execute("UPDATE jobs SET state='failed',quality=NULL,error=? WHERE id=?", (safe_error(exc), job["id"]))
                    # No document content or filename is exposed by the status stream.
                    print(json.dumps({"item": job["id"], "state": "failed", "error": safe_error(exc)}), flush=True)
                    continue
                key = core.conversion_key(source_hash, profile)
                reasons = changed_reasons(previous, source_hash, profile)
                if job["id"] in reconvert:
                    reasons.append("requested_reconversion")
                if previous and previous["conversion_key"] == key and job["id"] not in reconvert:
                    manifest = completed_manifest(queue, previous)
                    if manifest:
                        finish(db, queue, previous, manifest)
                        print(json.dumps({"item": job["id"], "state": "completed", "reused": True}), flush=True)
                        continue
                    if previous["state"] == "failed" and not retry_failed:
                        continue
                    reasons.append("result_changed" if previous["state"] == "completed" else "retry_incomplete")
                prior = db.execute("SELECT * FROM attempts WHERE job_id=? AND state='completed' ORDER BY id DESC LIMIT 1",
                                   (job["id"],)).fetchone()
                previous_run = str(attempt_run(queue, prior)) if prior else None
                with db:
                    cursor = db.execute("""INSERT INTO attempts(job_id,conversion_key,source_hash,profile_json,
                        state,reasons_json,previous_run,started_at) VALUES(?,?,?,?,'running',?,?,?)""",
                        (job["id"], key, source_hash, json.dumps(profile, sort_keys=True),
                         json.dumps(reasons), previous_run, now()))
                    attempt_id = cursor.lastrowid
                    db.execute("UPDATE jobs SET state='running',quality=NULL,error=NULL,last_attempt=? WHERE id=?", (attempt_id, job["id"]))
                print(json.dumps({"item": job["id"], "state": "running", "attempt": attempt_id}), flush=True)

                def started(run, record):
                    if record["conversion_key"] != key:
                        raise RuntimeError("CONVERSION_PROFILE_CHANGED")
                    with db:
                        db.execute("UPDATE attempts SET run_path=? WHERE id=?", (str(run), attempt_id))

                try:
                    extra = {'source_root': input_root} if scope is not None else {}
                    extra['markdown_with_html'] = markdown_with_html
                    if split_pdf or pdf_chunk_pages!=40:
                        extra.update(split_pdf=split_pdf,pdf_chunk_pages=pdf_chunk_pages)
                    if source.suffix.lower() != '.pdf':
                        extra['ocr_mode'] = job_mode
                    convert_source(source, item_root(queue, job["id"]), timeout,
                                 cancelled=lambda: cancelled() or _skip_requested(db, attempt_id), on_started=started, lock_fd=lock_fd,
                                 expected_source_hash=source_hash, **extra)
                    attempt = db.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
                    manifest = completed_manifest(queue, attempt)
                    if not manifest:
                        raise RuntimeError("COMPLETION_VERIFICATION_FAILED")
                    finish(db, queue, attempt, manifest)
                    print(json.dumps({"item": job["id"], "state": "completed", "quality": manifest["quality"]["status"]}), flush=True)
                except (Exception, KeyboardInterrupt) as exc:
                    # State storage failure is a batch failure, not an ordinary PDF failure.
                    if (isinstance(exc, sqlite3.Error) or
                            (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)) or
                            str(exc).startswith("PROCESS_GUARDIAN") or
                            str(exc) == "CONVERSION_PROFILE_CHANGED"):
                        raise
                    attempt = db.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
                    manifest = completed_manifest(queue, attempt)
                    if manifest:
                        finish(db, queue, attempt, manifest)
                    else:
                        state = ("skipped" if isinstance(exc, Cancelled) and not cancelled() and _skip_requested(db, attempt_id)
                                 else "cancelled" if isinstance(exc, (Cancelled, KeyboardInterrupt)) else "failed")
                        error = "DOCUMENT_SKIP_REQUESTED" if state == "skipped" else safe_error(exc)
                        with db:
                            db.execute("UPDATE attempts SET state=?,error=?,ended_at=? WHERE id=?",
                                       (state, error, now(), attempt_id))
                            db.execute("UPDATE jobs SET state=?,quality=NULL,error=? WHERE id=?", (state, error, job["id"]))
                        if _skip_requested(db,attempt_id):
                            with db:
                                db.execute("UPDATE skip_requests SET state=? WHERE attempt_id=?", ("cleanup_confirmed" if state=="skipped" else "cancel_won" if state=="cancelled" else "failed", attempt_id))
                        print(json.dumps({"item": job["id"], "state": state, "error": error}), flush=True)
                    if isinstance(exc, (Cancelled, KeyboardInterrupt)) and (manifest is None and state != "skipped"):
                        with db:
                            db.execute("UPDATE control SET cancel_requested=1 WHERE id=1")
                        break
            with db:
                db.execute("UPDATE control SET state=? WHERE id=1", ("cancelled" if cancelled() else "finished",))
        except BaseException:
            try:
                with db:
                    db.execute("UPDATE control SET state='stopped' WHERE id=1")
            except sqlite3.Error:
                pass
            raise
        finally:
            db.close()
    return status(queue)


def main():
    parser = argparse.ArgumentParser(description="Local PDF queue: create, run/resume, status, cancel")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create")
    create.add_argument("--source", action="append", required=True)
    create.add_argument("--queues", type=Path, default=core.PROJECT / ".local-runs/batches")
    create.add_argument("--synthetic-input-root", type=Path)
    run = sub.add_parser("run")
    run.add_argument("queue", type=Path)
    run.add_argument("--timeout", type=float, default=120)
    run.add_argument("--retry-failed", action="store_true")
    run.add_argument("--retry-skipped", action="append", default=[], metavar="JOB_ID")
    run.add_argument("--ocr-mode", choices=("basic", "precise"), default="basic", help="PNG only: original psm3 or bounded region candidates")
    run.add_argument("--markdown-with-html", action="store_true")
    run.add_argument("--split-pdf", action="store_true")
    run.add_argument("--pdf-chunk-pages", type=int, default=40)
    run.add_argument("--reconvert", action="append", default=[])
    run.add_argument("--synthetic-input-root", type=Path)
    for name in ("status", "cancel"):
        sub.add_parser(name).add_argument("queue", type=Path)
    skip = sub.add_parser("skip")
    skip.add_argument("queue", type=Path)
    skip.add_argument("--job", required=True)
    skip.add_argument("--attempt", required=True, type=int)
    skip.add_argument("--generation", required=True)
    args = parser.parse_args()
    if getattr(args, 'synthetic_input_root', None) is not None:
        from .formats import use_synthetic_root
        use_synthetic_root(args.synthetic_input_root)
    stop = [False]
    handlers = {}
    if args.action == "run":
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, lambda *_: stop.__setitem__(0, True))
    try:
        if args.action == "create":
            value = status(create_queue(args.source, args.queues))
        elif args.action == "run":
            if args.timeout <= 0:
                raise ValueError("TIMEOUT_MUST_BE_POSITIVE")
            value = run_queue(args.queue, timeout=args.timeout, retry_failed=args.retry_failed,
                              reconvert=args.reconvert, retry_skipped=args.retry_skipped, stopped=lambda: stop[0], ocr_mode=args.ocr_mode, markdown_with_html=args.markdown_with_html,
                              split_pdf=args.split_pdf,pdf_chunk_pages=args.pdf_chunk_pages)
        elif args.action == "skip":
            value = request_skip(args.queue, args.job, args.attempt, args.generation)
        elif args.action == "status":
            value = status(args.queue)
        else:
            value = request_cancel(args.queue)
        print(json.dumps(value, ensure_ascii=False), flush=True)
        if value.get("state") == "cancelled":
            return 130
        return 2 if value.get("counts", {}).get("failed", 0) else 0
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({"status": "stopped", "error": safe_error(exc)}), file=sys.stderr)
        return 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
