"""Explicit local document scopes shared by the CLI and loopback web app.

Listing reads filesystem metadata only. A scope freezes the selected directory,
recursion policy and document identities; it never changes a global data root.
These application checks are not an OS filesystem sandbox.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import uuid

from . import convert as core

SCHEMA = "omniforge.path-scope.v1"
ID = re.compile(r"[a-f0-9]{32}")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
OUTPUT_NAME = "변환 결과"
LEGACY_OUTPUT_NAME = "OmniForge 결과"


def directory_path(value):
    """Accept an explicit absolute local path without symlinks or traversal."""
    if not isinstance(value, (str, os.PathLike)):
        raise ValueError("DIRECTORY_PATH_REQUIRED")
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or CONTROL.search(raw):
        raise ValueError("INVALID_DIRECTORY_PATH")
    if len(raw) > 4096 or ".." in raw.split("/") or not Path(raw).is_absolute():
        raise ValueError("ABSOLUTE_DIRECTORY_PATH_REQUIRED")
    path = Path(raw)
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("SYMLINK_NOT_ALLOWED")
        if part.exists() and not part.is_dir():
            raise ValueError("DIRECTORY_REQUIRED")
    return path


def _identity(path, *, document=False):
    info = path.stat(follow_symlinks=False)
    expected = stat.S_ISREG if document else stat.S_ISDIR
    if not expected(info.st_mode):
        raise ValueError("SUPPORTED_DOCUMENT_REQUIRED" if document else "DIRECTORY_REQUIRED")
    result = {"device": info.st_dev, "inode": info.st_ino}
    if document:
        result.update(size=info.st_size, mtime_ns=info.st_mtime_ns)
    return result


def _overlap(first, second):
    first, second = first.resolve(), second.resolve()
    if first.is_relative_to(second) or second.is_relative_to(first):
        return True
    # macOS realpath can keep a caller's case spelling. Compare filesystem
    # identities as well, including an existing root against the other path's
    # ancestors; a not-yet-created output below an alias must still be blocked.
    for root, candidate in ((first, second), (second, first)):
        if root.exists():
            for ancestor in (candidate, *candidate.parents):
                if ancestor.exists() and root.samefile(ancestor):
                    return True
    return False


def _validate_roots(input_root, output_root, state_root):
    source = directory_path(input_root)
    output = directory_path(source / OUTPUT_NAME if output_root == "" else output_root)
    state_root = directory_path(state_root)
    if not source.is_dir():
        raise ValueError("INPUT_DIRECTORY_NOT_FOUND")
    core.safe_path(state_root, core.PROJECT)
    if _overlap(source, output) and output not in (source / OUTPUT_NAME, source / LEGACY_OUTPUT_NAME):
        raise ValueError("INPUT_OUTPUT_OVERLAP")
    if _overlap(source, state_root) or _overlap(output, state_root):
        raise ValueError("STATE_DIRECTORY_OVERLAP")
    return source, output, state_root


def _writable(path):
    """Probe only a newly owned file; do not infer writability from mode bits."""
    directory_path(path)
    probe = path / (".omniforge-write-probe-" + uuid.uuid4().hex)
    descriptor = None
    try:
        descriptor = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        identity = os.fstat(descriptor)
        os.write(descriptor, b"OmniForge output write probe\n")
        os.fsync(descriptor)
    except OSError:
        raise ValueError("OUTPUT_DIRECTORY_NOT_WRITABLE") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
            try:
                current = probe.stat(follow_symlinks=False)
                if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                    probe.unlink()
            except FileNotFoundError:
                pass


def _catalog(source, recursive, scope_id):
    from .documents import EXTENSIONS
    documents = []
    pending = [source]
    while pending:
        directory = pending.pop()
        core.safe_path(directory, source)
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda item: item.name)
        for entry in entries:
            if entry.name.startswith(".") or entry.is_symlink() or (entry.is_dir(follow_symlinks=False) and entry.name.casefold() in (OUTPUT_NAME.casefold(), LEGACY_OUTPUT_NAME.casefold())):
                continue
            if entry.is_dir(follow_symlinks=False):
                if recursive:
                    pending.append(Path(entry.path))
                continue
            if Path(entry.name).suffix.lower() not in EXTENSIONS or not entry.is_file(follow_symlinks=False):
                continue
            path = core.safe_path(Path(entry.path), source)
            identity = _identity(path, document=True)
            name = path.relative_to(source).as_posix()
            identifier = hashlib.sha256((scope_id + "\0" + name).encode()).hexdigest()[:32]
            documents.append({"id": identifier, "name": name, "bytes": identity["size"],
                              "format": path.suffix.lower().lstrip("."), "identity": identity})
            if len(documents) > 10000:
                raise ValueError("INPUT_CATALOG_TOO_LARGE")
    return sorted(documents, key=lambda item: item["name"])


def create_scope(input_root, output_root, *, recursive=False, state_root):
    if not isinstance(recursive, bool):
        raise ValueError("RECURSIVE_BOOLEAN_REQUIRED")
    source, output, state = _validate_roots(input_root, output_root, state_root)
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    source, output, state = _validate_roots(source, output, state)
    _writable(output)
    scope_id = uuid.uuid4().hex
    return {"schema": SCHEMA, "id": scope_id, "input_root": str(source),
            "output_root": str(output), "state_root": str(state), "recursive": recursive,
            "root_identities": {"input": _identity(source), "output": _identity(output), "state": _identity(state)},
            "documents": _catalog(source, recursive, scope_id)}


def validate_scope(scope):
    try:
        if (not isinstance(scope, dict) or scope.get("schema") != SCHEMA or
                not isinstance(scope.get("id"), str) or not ID.fullmatch(scope["id"]) or
                not isinstance(scope.get("recursive"), bool)):
            raise ValueError("INVALID_PATH_SCOPE")
        source, output, state = _validate_roots(scope["input_root"], scope["output_root"], scope["state_root"])
        for key, path in (("input", source), ("output", output), ("state", state)):
            if not path.is_dir() or _identity(path) != scope["root_identities"][key]:
                raise ValueError("SCOPE_DIRECTORY_CHANGED")
        if not isinstance(scope["documents"], list) or len(scope["documents"]) > 10000:
            raise ValueError("INVALID_PATH_SCOPE")
        seen = set()
        for item in scope["documents"]:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("INVALID_PATH_SCOPE")
            name, identifier = item["name"], item.get("id")
            parts = name.split("/")
            if (not name or Path(name).is_absolute() or any(part in ("", ".", "..") for part in parts) or
                    any(ord(c) < 32 or ord(c) == 127 for c in name) or
                    (not scope["recursive"] and len(parts) != 1) or
                    identifier != hashlib.sha256((scope["id"] + "\0" + name).encode()).hexdigest()[:32] or
                    identifier in seen or not isinstance(item.get("identity"), dict)):
                raise ValueError("INVALID_PATH_SCOPE")
            seen.add(identifier)
        # Check the directory can still be listed without opening document bodies.
        with os.scandir(source):
            pass
        return scope
    except (KeyError, TypeError, AttributeError):
        raise ValueError("INVALID_PATH_SCOPE") from None


def resolve_documents(scope, identifiers):
    validate_scope(scope)
    if (not isinstance(identifiers, (list, tuple)) or not 1 <= len(identifiers) <= 1000 or
            any(not isinstance(value, str) or not ID.fullmatch(value) for value in identifiers)):
        raise ValueError("INVALID_DOCUMENT_SELECTION")
    catalog = {item["id"]: item for item in scope["documents"]}
    from .documents import EXTENSIONS
    selected = []
    for identifier in dict.fromkeys(identifiers):
        if identifier not in catalog:
            raise ValueError("UNKNOWN_DOCUMENT_ID")
        item = catalog[identifier]
        path = core.safe_path(Path(scope["input_root"]) / item["name"], Path(scope["input_root"]))
        if path.suffix.lower() not in EXTENSIONS or not path.is_file():
            raise ValueError("SUPPORTED_DOCUMENT_REQUIRED")
        if _identity(path, document=True) != item["identity"]:
            raise ValueError("SELECTED_DOCUMENT_CHANGED")
        selected.append(path)
    return selected


def allocate_export(scope):
    validate_scope(scope)
    output = Path(scope["output_root"])
    _writable(output)
    for index in range(1, 100000):
        destination = output / f"run-{index:03d}"
        try:
            destination.mkdir(mode=0o700)
            core.safe_path(destination, output)
            return destination
        except FileExistsError:
            continue
    raise ValueError("NO_NEW_EXPORT_DIRECTORY")
