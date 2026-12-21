"""Durable, create-only installation jobs. No document access is involved."""
import copy
import json
from pathlib import Path
import re
import threading
import uuid

from . import convert as core, tools


class InstallationProblem(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class InstallationJobs:
    def __init__(self, root):
        self.root = root / "engine-installs"
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.thread = None
        self.closing = False
        self.jobs = {}
        self.requests = {}
        self.current = None
        for directory in sorted(self.root.iterdir(), key=lambda p: p.lstat().st_mtime_ns):
            if not directory.is_dir() or not re.fullmatch(r"[a-f0-9]{32}", directory.name):
                continue
            core.safe_path(directory, self.root)
            try:
                intent = json.loads(core.safe_path(directory / "intent.json", directory).read_text())
                job = intent["job"]
                if (not isinstance(job, dict) or job.get("id") != directory.name or
                        job.get("state") not in ("running", "completed", "failed") or
                        not isinstance(job.get("items"), list) or
                        any(not isinstance(item, dict) for item in job["items"]) or
                        not isinstance(intent["request_id"], str)):
                    raise ValueError("INVALID_INSTALL_INTENT")
                self.requests[intent["request_id"]] = (intent["selection"], directory.name)
            except (OSError, ValueError, KeyError, TypeError):
                # A torn write never prevents opening the local application.
                # Preserve all bytes and expose the interrupted attempt.
                job = {"id": directory.name, "state": "failed", "items": [],
                       "phase": "중단", "error": "INSTALLATION_INTENT_INCOMPLETE"}
            for event in sorted(directory.glob("event-*.json"), reverse=True):
                try:
                    value = json.loads(core.safe_path(event, directory).read_text())
                    if (not isinstance(value, dict) or value.get("id") != directory.name or
                            value.get("state") not in ("running", "completed", "failed") or
                            not isinstance(value.get("items"), list) or
                            any(not isinstance(item, dict) for item in value["items"])):
                        raise ValueError("INVALID_INSTALL_EVENT")
                    job = value
                    break
                except (OSError, ValueError, KeyError, TypeError):
                    continue
            if job["state"] == "running":
                job["state"] = "failed"
                job["error"] = "INSTALLATION_INTERRUPTED"
                for item in job["items"]:
                    if item["state"] == "running":
                        item.update(state="failed", error="INSTALLATION_INTERRUPTED")
            self.jobs[directory.name] = job
            self.current = directory.name

    def is_active(self):
        with self.lock:
            return bool(self.thread and self.thread.is_alive())

    def status(self):
        value = tools.inventory()
        with self.lock:
            value["job"] = copy.deepcopy(self.jobs.get(self.current))
        return value

    def start(self, body):
        if not isinstance(body, dict) or set(body) != {"request_id", "engines", "install_root"}:
            raise InstallationProblem(400, "INVALID_INSTALL_REQUEST")
        request = body["request_id"]
        if not isinstance(request, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request):
            raise InstallationProblem(400, "INVALID_REQUEST_ID")
        engines = body["engines"]
        if (not isinstance(engines, list) or not engines or len(engines) > 3 or
                any(not isinstance(item, str) or item not in tools.TARGETS for item in engines)):
            raise InstallationProblem(400, "INVALID_ENGINE_SELECTION")
        if not isinstance(body["install_root"], str):
            raise InstallationProblem(400, "INVALID_INSTALL_ROOT")
        try:
            install_root = tools.validate_install_root(Path(body["install_root"]))
        except (ValueError, OSError) as exc:
            raise InstallationProblem(400, "INVALID_INSTALL_ROOT") from exc
        engines = sorted(set(engines))
        selection = {"engines": engines, "install_root": str(install_root)}
        with self.lock:
            if self.closing:
                raise InstallationProblem(503, "SERVER_STOPPING")
            prior = self.requests.get(request)
            if prior:
                if prior[0] != selection:
                    raise InstallationProblem(409, "REQUEST_ID_CONFLICT")
                return copy.deepcopy(self.jobs[prior[1]])
            if self.is_active():
                raise InstallationProblem(409, "ENGINE_INSTALL_ALREADY_ACTIVE")
            key = uuid.uuid4().hex
            directory = self.root / key
            directory.mkdir(mode=0o700)
            job = {"id": key, "state": "running", "phase": "설치 준비",
                   "error": None, "items": [{"id": item, "state": "waiting"} for item in engines]}
            core.write_new(directory / "intent.json", {"request_id": request, "selection": selection, "job": job})
            self.requests[request] = (selection, key)
            self.jobs[key] = job
            self.current = key
            self.thread = threading.Thread(target=self.run, args=(key, engines, install_root), daemon=True)
            self.thread.start()
            return copy.deepcopy(job)

    def save(self, key):
        directory = self.root / key
        count = len(list(directory.glob("event-*.json")))
        core.write_new(directory / f"event-{count:06}.json", self.jobs[key])

    def progress(self, key, event):
        with self.lock:
            job = self.jobs[key]
            job["phase"] = event.get("phase", job["phase"])
            if event.get("id"):
                for item in job["items"]:
                    if item["id"] == event["id"]:
                        item.update({name: event[name] for name in ("state", "version", "path", "error") if name in event})
            self.save(key)

    def run(self, key, engines, install_root):
        try:
            receipts = tools.install(engines, install_root, callback=lambda event: self.progress(key, event))
            launchers = tools.publish_launchers(receipts)
            core.load_installed_runtime()
            with self.lock:
                job = self.jobs[key]
                for receipt in receipts:
                    for item in job["items"]:
                        if item["id"] == receipt["id"]:
                            item.update(state="completed", version=receipt["version"], path=receipt["path"])
                job.update(state="completed", phase="실행 검사 완료", launchers=launchers)
                self.save(key)
        except Exception as exc:
            with self.lock:
                job = self.jobs[key]
                job.update(state="failed", error=type(exc).__name__ + ":" + str(exc)[:180])
                try:
                    self.save(key)
                except OSError:
                    job["error"] = "INSTALLATION_RESULT_RECORD_FAILED"

    def close(self):
        with self.lock:
            self.closing = True
            thread = self.thread
        if thread:
            thread.join(timeout=1800)
            if thread.is_alive():
                raise RuntimeError("INSTALLATION_SHUTDOWN_UNCONFIRMED")
