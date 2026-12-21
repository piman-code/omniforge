"""User-selected local folders → existing converters → portable exports.

Scopes and queues remain in project-local state; only document bundles are
written to the selected output directory. No network or installer is invoked.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import signal
import sys

from . import batch, bundles, convert as core, paths

DEFAULT_STATE = core.PROJECT / ".local-runs/user-flows"


def _state_root(root):
    root = paths.directory_path(root)
    root = core.safe_path(root, core.PROJECT)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def save_scope(scope, state_root):
    paths.validate_scope(scope)
    state = _state_root(state_root)
    if not state.samefile(Path(scope["state_root"])):
        raise ValueError("SCOPE_STATE_DIRECTORY_MISMATCH")
    directory = core.safe_path(state / "scopes", state)
    directory.mkdir(mode=0o700, exist_ok=True)
    destination = core.safe_path(directory / (scope["id"] + ".json"), directory)
    if destination.exists():
        if json.loads(destination.read_text()) != scope:
            raise ValueError("SCOPE_ALREADY_EXISTS")
    else:
        core.write_new(destination, scope)
    return destination


def load_scope(scope_id, state_root):
    if not isinstance(scope_id, str) or not paths.ID.fullmatch(scope_id):
        raise ValueError("INVALID_SCOPE_ID")
    state = paths.directory_path(state_root)
    core.safe_path(state, core.PROJECT)
    destination = core.safe_path(state / "scopes" / (scope_id + ".json"), state)
    if not destination.is_file():
        raise ValueError("SCOPE_NOT_FOUND")
    try:
        scope = json.loads(destination.read_text())
    except (ValueError, UnicodeError):
        raise ValueError("INVALID_PATH_SCOPE") from None
    if not isinstance(scope, dict) or scope.get("id") != scope_id:
        raise ValueError("INVALID_PATH_SCOPE")
    paths.validate_scope(scope)
    if not state.samefile(Path(scope["state_root"])):
        raise ValueError("SCOPE_STATE_DIRECTORY_MISMATCH")
    return scope


def create_queue(scope, document_ids, queue_root):
    selected = paths.resolve_documents(scope, document_ids)
    queue_root = core.safe_path(Path(queue_root), Path(scope["state_root"]))
    return batch.create_queue(selected, queue_root, scope=scope)


def _queue_scope(queue):
    queue = core.safe_path(queue, core.PROJECT)
    scope_path = core.safe_path(queue / "scope.json", queue)
    if not scope_path.is_file():
        return None
    try:
        scope = json.loads(scope_path.read_text())
    except (ValueError, UnicodeError):
        raise ValueError("INVALID_PATH_SCOPE") from None
    # Parsing the frozen scope does not require the original input to remain
    # present when inspecting a committed result or its export receipt.
    if not isinstance(scope, dict) or scope.get("schema") != paths.SCHEMA:
        raise ValueError("INVALID_PATH_SCOPE")
    return scope


def _latest_receipt(queue, job, attempt_id, profile="default"):
    directory = core.safe_path(queue / "exports", queue)
    pattern = re.compile(re.escape(job) + "-" + str(attempt_id) + r"-([0-9]{3,})\.json")
    found = []
    if directory.exists():
        for candidate in directory.iterdir():
            match = pattern.fullmatch(candidate.name)
            if match:
                found.append((int(match[1]), core.safe_path(candidate, directory)))
    if not found:
        return None
    for _, file in sorted(found, reverse=True):
        try:
            value = json.loads(file.read_text())
            if not isinstance(value, dict):
                raise ValueError("EXPORT_RECEIPT_INVALID")
            # Historical receipts belong to the unchanged default profile.
            if value.get("profile", "default") != profile:
                continue
            if value.get("job") != job or value.get("attempt") != attempt_id:
                raise ValueError("EXPORT_RECEIPT_INVALID")
            return value
        except (OSError, ValueError, UnicodeError):
            return {"status": "changed", "error": "EXPORT_RECEIPT_INVALID"}
    return None


def _valid_export(scope, receipt):
    try:
        output = paths.directory_path(scope["output_root"])
        expected = scope["root_identities"]["output"]
        info = output.stat(follow_symlinks=False)
        if {"device": info.st_dev, "inode": info.st_ino} != expected:
            return False
        export = core.safe_path(Path(receipt["export_run"]), output)
        if not export.parent.samefile(output) or not re.fullmatch(r"run-[0-9]+", export.name):
            return False
        folder = core.safe_path(Path(receipt["folder"]), export)
        zipped = core.safe_path(Path(receipt["zip"]), export)
        if not folder.is_dir() or not zipped.is_file():
            return False
        artifacts = receipt["artifacts"]
        if not isinstance(artifacts, list) or not artifacts:
            return False
        expected_files = set()
        for artifact in artifacts:
            name = artifact["path"]
            if not isinstance(name, str) or Path(name).is_absolute() or any(p in {"", ".", ".."} for p in name.split("/")):
                return False
            file = core.safe_path(export / name, export)
            if not file.is_file() or core.digest(file) != artifact["sha256"]:
                return False
            if name in expected_files:
                return False
            expected_files.add(name)
        actual_files = {file.relative_to(export).as_posix() for file in export.rglob("*") if file.is_file()}
        return expected_files == actual_files
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _public_receipt(scope, receipt):
    if receipt is None:
        return {"status": "pending"}
    if receipt.get("status") == "exported":
        if _valid_export(scope, receipt):
            value = {"status": "exported", "folder": receipt["folder"], "zip": receipt["zip"],
                     "export_run": receipt["export_run"], "quality_approved": False}
            zip_relative = Path(receipt["zip"]).relative_to(Path(receipt["export_run"])).as_posix()
            value["zip_sha256"] = next(a["sha256"] for a in receipt["artifacts"] if a["path"] == zip_relative)
            if receipt.get("profile"):
                value["profile"] = receipt["profile"]
            if receipt.get("reading_note"):
                value["reading_note"] = receipt["reading_note"]
            return value
        return {"status": "changed", "error": "EXPORTED_BUNDLE_CHANGED"}
    return {"status": receipt.get("status") if receipt.get("status") in {"failed", "changed"} else "changed",
            "error": receipt.get("error", "EXPORT_RECEIPT_INVALID")}


def export_status_for_verified_attempt(queue, job, attempt_id, *, profile="default"):
    """Selected-result lookup after its caller verified the completed manifest.

    Preserve the same output identity, complete file/hash and ZIP checks as
    queue status, without validating every unrelated document and profile.
    This is not a cache: rebind the current job/attempt on each request.
    """
    profile = bundles.validate_profile(profile)
    queue = core.safe_path(queue, core.PROJECT)
    batch.item_root(queue, job)
    scope = _queue_scope(queue)
    if scope is None:
        return {"status": "not_requested"}
    db = batch.connect(queue)
    try:
        row = db.execute("SELECT state,last_attempt FROM jobs WHERE id=?", (job,)).fetchone()
        if (not row or row["state"] != "completed" or type(attempt_id) is not int or
                row["last_attempt"] != attempt_id):
            raise ValueError("RESULT_CHANGED")
    finally:
        db.close()
    return _public_receipt(scope, _latest_receipt(queue, job, attempt_id, profile))


def status(queue, *, profile="default"):
    profile = bundles.validate_profile(profile)
    queue = core.safe_path(queue, core.PROJECT)
    value = batch.status(queue)
    scope = _queue_scope(queue)
    if scope is None:
        for item in value["items"]:
            item["bundle_export"] = {"status": "not_requested"}
            item["bundle_exports"] = {name: {"status": "not_requested"} for name in bundles.PROFILES}
        value["export_profile"] = profile
        return value
    database = batch.connect(queue)
    try:
        attempts = {row["id"]: row["last_attempt"] for row in database.execute("SELECT id,last_attempt FROM jobs")}
    finally:
        database.close()
    for item in value["items"]:
        attempt_id = attempts[item["id"]]
        item["bundle_exports"] = {
            name: ({"status": "not_requested"} if attempt_id is None or item["state"] != "completed" else
                   _public_receipt(scope, _latest_receipt(queue, item["id"], attempt_id, name)))
            for name in bundles.PROFILES}
        item["bundle_export"] = item["bundle_exports"][profile]
    value["export_counts"] = {state: sum(item["bundle_export"]["status"] == state for item in value["items"])
                              for state in ("exported", "failed", "changed", "pending")}
    value["output_root"] = scope["output_root"]
    value["export_profile"] = profile
    value["scope"] = {key: scope[key] for key in ("id", "input_root", "output_root", "recursive")}
    return value


def _write_receipt(queue, job, attempt, receipt):
    directory = core.safe_path(queue / "exports", queue)
    directory.mkdir(mode=0o700, exist_ok=True)
    for index in range(1, 100000):
        destination = directory / f"{job}-{attempt}-{index:03d}.json"
        try:
            core.write_new(destination, receipt)
            return destination
        except FileExistsError:
            continue
    raise ValueError("NO_NEW_EXPORT_RECEIPT")


def run_queue(queue, *, timeout=120, retry_failed=False, retry_skipped=(), reconvert=(), stopped=None, profile="default", ocr_mode="basic", markdown_with_html=False):
    profile = bundles.validate_profile(profile)
    queue = core.safe_path(queue, core.PROJECT)
    batch.run_queue(queue, timeout=timeout, retry_failed=retry_failed, retry_skipped=retry_skipped, reconvert=reconvert, stopped=stopped, ocr_mode=ocr_mode, markdown_with_html=markdown_with_html)
    if _queue_scope(queue) is None:
        return status(queue, profile=profile)
    return export_queue(queue, profile=profile, stopped=stopped)


def export_queue(queue, *, profile="default", stopped=None, refresh_guidance=False):
    """Export committed attempts without loading engines or reconverting inputs."""
    profile = bundles.validate_profile(profile)
    queue = core.safe_path(queue, core.PROJECT)
    scope = _queue_scope(queue)
    if scope is None:
        raise ValueError("EXPORT_OUTPUT_SCOPE_REQUIRED")
    # Reuse the queue lock for exports. Concurrent resumes cannot publish two
    # exports or overwrite receipts for the same conversion attempt.
    with batch.worker_lock(queue):
        database = batch.connect(queue)
        try:
            jobs = database.execute("SELECT * FROM jobs ORDER BY id").fetchall()
            for job in jobs:
                if stopped and stopped():
                    break
                if job["state"] != "completed" or job["last_attempt"] is None:
                    continue
                attempt = database.execute("SELECT * FROM attempts WHERE id=?", (job["last_attempt"],)).fetchone()
                run = batch.attempt_run(queue, attempt)
                if not batch.completed_manifest(queue, attempt):
                    continue
                prior = _latest_receipt(queue, job["id"], attempt["id"], profile)
                if prior and prior.get("status") == "exported" and _valid_export(scope, prior):
                    if not refresh_guidance or any(a["path"].endswith("/REVIEW.json") for a in prior.get("artifacts", [])):
                        continue
                receipt = {"schema": "omniforge.bundle-export.v1", "job": job["id"], "attempt": attempt["id"],
                           "profile": profile, "created_at": batch.now(), "conversion_completed": True,
                           "quality_approved": False}
                try:
                    paths.validate_scope(scope)
                    exported = bundles.export(run, Path(scope["output_root"]), scope=scope, profile=profile)
                    metadata = json.loads((exported / "export.json").read_text())
                    receipt.update(status="exported", export_run=str(exported),
                                   folder=str(exported / metadata["folder"]), zip=str(exported / metadata["zip"]),
                                   source_manifest_sha256=metadata["source_manifest_sha256"],
                                   artifacts=[{"path": file.relative_to(exported).as_posix(), "sha256": core.digest(file)}
                                              for file in sorted(exported.rglob("*")) if file.is_file()])
                    if metadata.get("reading_note"):
                        receipt["reading_note"] = metadata["reading_note"]
                    if not _valid_export(scope, receipt):
                        raise ValueError("EXPORT_VERIFICATION_FAILED")
                except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                    receipt = {**receipt, "status": "failed", "error": batch.safe_error(exc)}
                    for key in ("export_run", "folder", "zip", "artifacts"):
                        receipt.pop(key, None)
                _write_receipt(queue, job["id"], attempt["id"], receipt)
        finally:
            database.close()
    value = status(queue, profile=profile)
    if stopped and stopped():
        value["state"] = "cancelled"
        value["export_cancelled"] = True
    return value


def main():
    parser = argparse.ArgumentParser(description="Offline documents from explicit input folders to portable Markdown/assets bundles")
    commands = parser.add_subparsers(dest="action", required=True)
    listing = commands.add_parser("list", help="Confirm folders and list metadata; no document contents are read")
    listing.add_argument("--input-dir", required=True, type=Path)
    listing.add_argument("--output-dir", type=Path, default=None)
    listing.add_argument("--recursive", action="store_true", help="Explicitly include subfolders")
    listing.add_argument("--state-root", type=Path, default=DEFAULT_STATE)
    convert = commands.add_parser("convert", help="Convert only the selected IDs from a confirmed scope")
    convert.add_argument("--scope-id", required=True)
    convert.add_argument("--document-id", required=True, action="append")
    convert.add_argument("--state-root", type=Path, default=DEFAULT_STATE)
    convert.add_argument("--timeout", type=float, default=120)
    convert.add_argument("--markdown-with-html", action="store_true")
    convert.add_argument("--ocr-mode", choices=("basic", "precise"), default="basic", help="PNG only; precise uses bounded extra OCR candidates")
    convert.add_argument("--profile", choices=("default", "obsidian"), default="default")
    running = commands.add_parser("run", help="Run/resume a frozen queue, then export completed documents")
    running.add_argument("queue", type=Path)
    running.add_argument("--timeout", type=float, default=120)
    running.add_argument("--retry-failed", action="store_true")
    running.add_argument("--retry-skipped", action="append", default=[], metavar="JOB_ID")
    running.add_argument("--reconvert", action="append", default=[])
    running.add_argument("--markdown-with-html", action="store_true")
    running.add_argument("--ocr-mode", choices=("basic", "precise"), default="basic", help="Changing PNG OCR mode creates a fresh conversion candidate")
    running.add_argument("--profile", choices=("default", "obsidian"), default="default")
    exporting = commands.add_parser("export", help="Export completed results with no conversion or engine execution")
    exporting.add_argument("queue", type=Path)
    exporting.add_argument("--refresh-guidance", action="store_true", help="Create fresh bundles if older exports lack the derived review guide; originals are preserved")
    exporting.add_argument("--profile", choices=("default", "obsidian"), default="default")
    checking = commands.add_parser("status")
    checking.add_argument("queue", type=Path)
    checking.add_argument("--profile", choices=("default", "obsidian"), default="default")
    args = parser.parse_args()
    stopped = [False]
    handlers = {}
    try:
        if args.action == "list":
            state = _state_root(args.state_root)
            scope = paths.create_scope(args.input_dir, args.output_dir or "", recursive=args.recursive, state_root=state)
            save_scope(scope, state)
            from .formats import inventory
            value = {"scope_id": scope["id"], "input_root": scope["input_root"], "output_root": scope["output_root"],
                     "recursive": scope["recursive"], "documents": [{key: item[key] for key in ("id", "name", "bytes", "format")}
                                                                   for item in scope["documents"]], "formats": inventory()}
        elif args.action == "status":
            value = status(args.queue, profile=args.profile)
        else:
            for sig in (signal.SIGINT, signal.SIGTERM):
                handlers[sig] = signal.signal(sig, lambda *_: stopped.__setitem__(0, True))
            if args.action == "export":
                value = export_queue(args.queue, profile=args.profile, stopped=lambda: stopped[0], refresh_guidance=args.refresh_guidance)
            elif args.action == "convert":
                core.load_installed_runtime()
                scope = load_scope(args.scope_id, args.state_root)
                queue = create_queue(scope, args.document_id, Path(scope["state_root"]) / "queues")
                value = run_queue(queue, timeout=args.timeout, stopped=lambda: stopped[0], profile=args.profile, ocr_mode=args.ocr_mode, markdown_with_html=args.markdown_with_html)
            else:
                core.load_installed_runtime()
                value = run_queue(args.queue, timeout=args.timeout, retry_failed=args.retry_failed,
                                  reconvert=args.reconvert, retry_skipped=args.retry_skipped, stopped=lambda: stopped[0], profile=args.profile, ocr_mode=args.ocr_mode, markdown_with_html=args.markdown_with_html)
        print(json.dumps(value, ensure_ascii=False), flush=True)
        if value.get("state") == "cancelled":
            return 130
        return 2 if (value.get("counts", {}).get("failed", 0) or
                     any(value.get("export_counts", {}).get(name, 0) for name in ("failed", "changed", "pending"))) else 0
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({"status": "stopped", "error": batch.safe_error(exc)}), file=sys.stderr)
        return 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
