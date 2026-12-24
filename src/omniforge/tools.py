"""Explicit, verified engine installation; conversion never installs anything.

User-wide means a shared user directory, not a change to system site-packages.
Each installation and receipt is new; interrupted attempts remain available.
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shlex
import shutil
import ssl
import stat
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
import zipfile

from . import engine_approvals

PROJECT = Path(__file__).resolve().parent.parent
REGISTRY = PROJECT / ".local-runs/engines"
RECOMMENDED_ROOT = Path.home() / ".local/share/omniforge/tools"
JAVA = Path("/Library/Java/JavaVirtualMachines/temurin-26.jdk/Contents/Home/bin/java")
CERTIFICATE = Path("/Library/Frameworks/Python.framework/Versions/3.14/lib/python3.14/site-packages/certifi/cacert.pem")
# "version" is the one shipped inside the app; which other versions may run, and every package hash,
# comes from the approval list (engine_approvals).
TARGETS = {
    "kordoc": {"name": "Kordoc", "version": engine_approvals.BUNDLED_VERSIONS["kordoc"], "package": "kordoc"},
    "opendataloader-pdf": {"name": "OpenDataLoader PDF", "version": engine_approvals.BUNDLED_VERSIONS["opendataloader-pdf"],
                           "package": "opendataloader-pdf"},
    "anydoc": {"name": "AnyDoc", "version": engine_approvals.BUNDLED_VERSIONS["anydoc"], "package": "firecrawl-anydoc"},
}
PORTABLE_RECEIPTS = None
PORTABLE_OCR = None
PORTABLE_CODEX = None
PORTABLE_RENDERER = None
MAX_DOWNLOAD = 150 * 1024 * 1024
MAX_EXTRACT = 500 * 1024 * 1024


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def write_new(path, value, mode=0o600):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    data = value.encode() if isinstance(value, str) else value
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def validate_install_root(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or "\x00" in str(path):
        raise ValueError("ABSOLUTE_INSTALL_DIRECTORY_REQUIRED")
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError("INSTALL_SYMLINK_NOT_ALLOWED")
    home = Path.home().resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(home) or resolved == home:
        raise ValueError("DEDICATED_DIRECTORY_UNDER_HOME_REQUIRED")
    # A dedicated project child is allowed, but neither project nor ancestors.
    if PROJECT.resolve().is_relative_to(resolved):
        raise ValueError("DEDICATED_INSTALL_DIRECTORY_REQUIRED")
    from .convert import DATA_ROOT as data  # the default input folder must never become an install folder
    if resolved.is_relative_to(data) or data.is_relative_to(resolved):
        raise ValueError("TEST_DOCUMENT_DIRECTORY_NOT_INSTALL_ROOT")
    if path.exists() and not path.is_dir():
        raise ValueError("INSTALL_DIRECTORY_REQUIRED")
    return path


def _relative_file(root, relative):
    item = PurePosixPath(relative)
    if not relative or item.is_absolute() or ".." in item.parts or "\\" in relative:
        raise ValueError("ARTIFACT_PATH_INVALID")
    result = root.joinpath(*item.parts)
    for part in (result, *result.parents):
        if part.is_symlink():
            raise ValueError("ARTIFACT_SYMLINK_NOT_ALLOWED")
        if part == root:
            break
    if not result.resolve().is_relative_to(root.resolve()):
        raise ValueError("ARTIFACT_OUTSIDE_INSTALLATION")
    return result


def validate_receipt(receipt):
    if receipt.get('schema') == 'omniforge.portable-engine.v1':
        if not PORTABLE_RECEIPTS or PORTABLE_RECEIPTS.get(receipt.get('id')) != receipt:
            raise ValueError('PORTABLE_ENGINE_NOT_SELECTED')
        attempt = Path(receipt['path'])
        expected = set()
        for row in receipt['artifacts']:
            path = _relative_file(attempt, row['path'])
            if not path.is_file() or digest(path) != row['sha256']:
                raise ValueError('PORTABLE_ENGINE_ARTIFACT_CHANGED')
            expected.add(row['path'])
        actual = set()
        for p in (attempt/'runtime').rglob('*'):
            if p.is_symlink():
                raise ValueError('PORTABLE_ENGINE_ARTIFACT_CHANGED')
            if p.is_file():
                actual.add(p.relative_to(attempt).as_posix())
        if actual != expected:
            raise ValueError('PORTABLE_ENGINE_ARTIFACT_CHANGED')
        for row in receipt['executables']:
            if digest(Path(row['path'])) != row['sha256']:
                raise ValueError('PORTABLE_ENGINE_EXECUTABLE_CHANGED')
        if receipt['id'] == 'opendataloader-pdf' and (digest(Path(receipt['java_path'])) != receipt['java_sha256'] or
                digest(Path(receipt['jar_path'])) != receipt['jar_sha256']):
            raise ValueError('PORTABLE_ENGINE_EXECUTABLE_CHANGED')
        return receipt
    engine = receipt.get("id")
    if engine not in TARGETS or not engine_approvals.approved(engine, receipt.get("version")):
        raise ValueError("RECEIPT_VERSION_NOT_SUPPORTED")
    if receipt.get("verification") != "startup_verified":
        raise ValueError("RECEIPT_NOT_VERIFIED")
    root = validate_install_root(receipt["install_root"])
    path = Path(receipt["path"])
    expected = root / engine / receipt["version"]
    if path.parent != expected or not re.fullmatch(r"attempt-[a-f0-9]{32}", path.name):
        raise ValueError("RECEIPT_INSTALL_PATH_INVALID")
    if path.is_symlink() or not path.is_dir():
        raise ValueError("INSTALLATION_MISSING_OR_SYMLINK")
    for parent in (path.parent, *path.parent.parents):
        if parent.is_symlink():
            raise ValueError("INSTALL_SYMLINK_NOT_ALLOWED")
        if parent == root:
            break
    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("RECEIPT_ARTIFACTS_REQUIRED")
    seen = set()
    for artifact in artifacts:
        relative = artifact["path"]
        if relative in seen:
            raise ValueError("DUPLICATE_ARTIFACT")
        seen.add(relative)
        file = _relative_file(path, relative)
        if not file.is_file() or digest(file) != artifact.get("sha256"):
            raise ValueError("ENGINE_INTEGRITY_MISMATCH")
    runtime = path / "runtime"
    # Detect new executable modules that would not be covered by a stale receipt.
    actual = {f.relative_to(path).as_posix() for f in runtime.rglob("*") if f.is_file()}
    if any(f.is_symlink() for f in runtime.rglob("*")) or actual != seen:
        raise ValueError("ENGINE_RUNTIME_CONTENT_CHANGED")
    for external in receipt.get("executables", []):
        file = Path(external["path"])
        if not file.is_file() or digest(file) != external["sha256"]:
            raise ValueError("ENGINE_EXECUTABLE_CHANGED")
    if engine == "opendataloader-pdf":
        jar = _relative_file(path, "runtime/opendataloader_pdf/jar/opendataloader-pdf-cli.jar")
        if receipt.get("jar_path") != str(jar) or receipt.get("java_path") != str(JAVA):
            raise ValueError("ODL_RUNTIME_PATH_INVALID")
        if digest(jar) != receipt.get("jar_sha256"):
            raise ValueError("ODL_JAR_INTEGRITY_MISMATCH")
        if not JAVA.is_file() or digest(JAVA) != receipt.get("java_sha256"):
            raise ValueError("JAVA_INTEGRITY_MISMATCH")
    return receipt


def active(engine):
    if PORTABLE_RECEIPTS is not None:
        receipt = PORTABLE_RECEIPTS.get(engine)
        if receipt is None:
            raise ValueError('PORTABLE_ENGINE_MISSING')
        return validate_receipt(receipt)
    if engine not in TARGETS:
        raise ValueError("UNKNOWN_ENGINE")
    for item in (REGISTRY, *REGISTRY.parents):
        if item.is_symlink():
            raise ValueError("REGISTRY_DIRECTORY_SYMLINK_NOT_ALLOWED")
        if item == PROJECT:
            break
    if not REGISTRY.is_dir():
        return None
    for file in sorted(REGISTRY.glob("receipt-*.json"), reverse=True):
        try:
            if file.is_symlink():
                raise ValueError("REGISTRY_RECEIPT_SYMLINK")
            receipt = json.loads(file.read_text())
            if receipt.get("id") == engine:
                return validate_receipt(receipt)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # An activated installation becoming invalid is an error, never an
            # invitation to silently execute an older or different engine.
            raise ValueError(f"REGISTERED_ENGINE_INVALID:{file.name}:{exc}") from exc
    return None


def selected_odl():
    return active("opendataloader-pdf")


def inventory():
    targets = []
    for engine, target in TARGETS.items():
        receipt = active(engine)
        targets.append({"id": engine, "name": target["name"],
                        "target_version": target["version"],
                        "version": receipt["version"] if receipt else None,
                        "installed": bool(receipt), "path": receipt["path"] if receipt else None,
                        "verification": receipt["verification"] if receipt else "not_registered"})
    return {"recommended_root": str(RECOMMENDED_ROOT), "targets": targets, "job": None}


def _url(url, hosts):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("OFFICIAL_HTTPS_URL_REQUIRED")
    return url


class _OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, hosts, maximum=MAX_DOWNLOAD):
    _url(url, hosts)
    context = ssl.create_default_context(cafile=str(CERTIFICATE) if CERTIFICATE.is_file() else None)
    # Ignore ambient HTTP proxies: package fetches use only verified official HTTPS.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                        urllib.request.HTTPSHandler(context=context),
                                        _OfficialRedirect(hosts))
    request = urllib.request.Request(url, headers={"User-Agent": "OmniForge-engine-installer/1"})
    with opener.open(request, timeout=90) as response:
        _url(response.url, hosts)
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("DOWNLOAD_SIZE_LIMIT")
    return data


def _metadata(url, hosts):
    return json.loads(_fetch(url, hosts, 4 * 1024 * 1024))


def extract_wheel(archive, destination):
    destination.mkdir()
    with zipfile.ZipFile(archive) as wheel:
        entries = wheel.infolist()
        if len(entries) > 20000 or sum(i.file_size for i in entries) > MAX_EXTRACT:
            raise ValueError("WHEEL_SIZE_LIMIT")
        names = set()
        # Validate all entries before writing the first one.
        for entry in entries:
            name = entry.filename
            parts = PurePosixPath(name)
            mode = entry.external_attr >> 16
            if (not name or parts.is_absolute() or ".." in parts.parts or "\\" in name
                    or name.endswith(".pth") or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))):
                raise ValueError("UNSAFE_WHEEL_ENTRY")
            if name in names:
                raise ValueError("DUPLICATE_WHEEL_ENTRY")
            names.add(name)
            _relative_file(destination, name)
        for entry in entries:
            output = destination.joinpath(*PurePosixPath(entry.filename).parts)
            if entry.is_dir():
                output.mkdir(parents=True, exist_ok=True)
            else:
                output.parent.mkdir(parents=True, exist_ok=True)
                write_new(output, wheel.read(entry))


def _run(command, attempt, label, timeout=180):
    env = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "HOME": str(attempt / "home"),
           "TMPDIR": str(attempt / "tmp"), "LANG": "en_US.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1"}
    for dirname in ("home", "tmp"):
        (attempt / dirname).mkdir(exist_ok=True)
    if CERTIFICATE.is_file():
        env.update({"SSL_CERT_FILE": str(CERTIFICATE), "NODE_EXTRA_CA_CERTS": str(CERTIFICATE)})
    write_new(attempt / f"{label}-command.json", command)
    try:
        completed = subprocess.run(command, cwd=attempt, env=env, shell=False,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        write_new(attempt / f"{label}-stdout.txt", exc.stdout or b"")
        write_new(attempt / f"{label}-stderr.txt", exc.stderr or b"")
        write_new(attempt / f"{label}-result.json", {"timeout": True})
        raise RuntimeError("ENGINE_COMMAND_TIMEOUT") from exc
    write_new(attempt / f"{label}-stdout.txt", completed.stdout)
    write_new(attempt / f"{label}-stderr.txt", completed.stderr)
    write_new(attempt / f"{label}-result.json", {"returncode": completed.returncode})
    if completed.returncode != 0:
        raise RuntimeError(f"ENGINE_COMMAND_FAILED:{label}:exit={completed.returncode}:see={attempt / (label + '-stderr.txt')}")
    return completed.stdout.decode("utf-8", errors="replace")


def _python_command(runtime, code):
    return [sys.executable, "-I", "-S", "-B", "-c",
            "import sys;sys.path.insert(0," + repr(str(runtime)) + ");" + code]


def _install_python(engine, attempt):
    target = TARGETS[engine]
    url = f"https://pypi.org/pypi/{target['package']}/{target['version']}/json"
    metadata = _metadata(url, {"pypi.org"})
    if metadata["info"]["version"] != target["version"] or metadata["info"]["name"].replace("_", "-") != target["package"]:
        raise ValueError("PACKAGE_METADATA_MISMATCH")
    dependencies = metadata["info"].get("requires_dist") or []
    if any("extra ==" not in requirement for requirement in dependencies):
        raise ValueError("UNEXPECTED_REQUIRED_DEPENDENCY")
    candidates = [entry for entry in metadata["urls"] if entry["filename"].endswith(".whl")]
    if engine == "anydoc":
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise ValueError("ANYDOC_APPROVED_WHEEL_REQUIRES_MAC_ARM64")
        candidates = [entry for entry in candidates if entry["filename"].endswith("-cp310-abi3-macosx_11_0_arm64.whl")]
    else:
        candidates = [entry for entry in candidates if entry["filename"].endswith("-py3-none-any.whl")]
    if len(candidates) != 1:
        raise ValueError("EXACT_COMPATIBLE_WHEEL_REQUIRED")
    package = candidates[0]
    approved_hash = engine_approvals.entry(engine, target["version"])["package_hash"]
    if package["digests"]["sha256"] != approved_hash:
        raise ValueError("OFFICIAL_PACKAGE_HASH_CHANGED")
    data = _fetch(package["url"], {"files.pythonhosted.org"})
    archive = attempt / "package.whl"
    write_new(archive, data)
    if digest(archive) != approved_hash:
        raise ValueError("PACKAGE_HASH_MISMATCH")
    runtime = attempt / "runtime"
    extract_wheel(archive, runtime)
    common = "import importlib.metadata as m;"
    common += f"assert m.distribution({target['package']!r}).version == {target['version']!r};"
    if engine == "opendataloader-pdf":
        if not JAVA.is_file():
            raise FileNotFoundError("EXISTING_JAVA_REQUIRED")
        code = common + "from opendataloader_pdf.wrapper import main;raise SystemExit(main(['--help']))"
        launch = _python_command(runtime, "import os;os.environ['PATH']="
                                 + repr(str(JAVA.parent) + ":/usr/bin:/bin")
                                 + ";from opendataloader_pdf.wrapper import main;raise SystemExit(main())")
    else:
        code = common + "import anydoc;print(m.distribution('firecrawl-anydoc').version);print(anydoc.format_from_extension('.docx'))"
        # The official distribution exposes a Python API. Do not invent a
        # package __main__ or report an unsupported native conversion command.
        launch = _python_command(runtime, "import argparse,importlib.metadata as m;"
                                 "p=argparse.ArgumentParser(description='AnyDoc local Python API runtime; this launcher checks the installation.');"
                                 "p.add_argument('--version',action='version',version=m.distribution('firecrawl-anydoc').version);"
                                 "p.parse_args();p.print_help()")
    command = _python_command(runtime, code)
    _run(command, attempt, "verify", 60)
    _run(launch + ["--help"], attempt, "launcher-verify", 60)
    result = {"source_url": url, "package_hash": approved_hash, "command": command,
              "launch_command": launch,
              "executables": [{"path": sys.executable, "sha256": digest(Path(sys.executable))}]}
    if engine == "opendataloader-pdf":
        jar = runtime / "opendataloader_pdf/jar/opendataloader-pdf-cli.jar"
        if not jar.is_file():
            raise FileNotFoundError("ODL_JAR_MISSING")
        result.update({"jar_path": str(jar), "jar_sha256": digest(jar),
                       "java_path": str(JAVA), "java_sha256": digest(JAVA)})
        _run([str(JAVA), "-XX:-UsePerfData", "-version"], attempt, "java-verify", 30)
    return result


def _install_kordoc(attempt):
    target = TARGETS["kordoc"]
    url = f"https://registry.npmjs.org/kordoc/{target['version']}"
    metadata = _metadata(url, {"registry.npmjs.org"})
    if metadata.get("name") != "kordoc" or metadata.get("version") != target["version"]:
        raise ValueError("PACKAGE_METADATA_MISMATCH")
    integrity = metadata["dist"]["integrity"]
    if not integrity.startswith("sha512-"):
        raise ValueError("NPM_SHA512_INTEGRITY_REQUIRED")
    expected = base64.b64decode(integrity.removeprefix("sha512-"), validate=True)
    data = _fetch(metadata["dist"]["tarball"], {"registry.npmjs.org"})
    archive = attempt / "package.tgz"
    write_new(archive, data)
    if hashlib.sha512(data).digest() != expected:
        raise ValueError("PACKAGE_HASH_MISMATCH")
    node = Path.home() / ".local/bin/node"
    if not node.is_file():
        executable = shutil.which("node")
        if not executable:
            raise FileNotFoundError("EXISTING_NODE_REQUIRED")
        node = Path(executable)
    npm = Path("/opt/homebrew/bin/npm").resolve()
    if not npm.is_file():
        raise FileNotFoundError("EXISTING_NPM_REQUIRED")
    node_version = _run([str(node), "--version"], attempt, "node-version").strip()
    if not re.fullmatch(r"v\d+\.\d+\.\d+", node_version) or int(node_version[1:].split(".")[0]) < 20:
        raise ValueError("NODE_20_OR_NEWER_REQUIRED")
    runtime = attempt / "runtime"
    runtime.mkdir()
    # npm rejects loading one path as both user and global configuration.
    # Separate new empty files isolate this command without touching settings.
    user_config, global_config = attempt / "empty-user.npmrc", attempt / "empty-global.npmrc"
    write_new(user_config, b"")
    write_new(global_config, b"")
    command = [str(node), str(npm), "install", "--prefix", str(runtime), str(archive),
               "--ignore-scripts", "--omit=optional", "--omit=dev", "--omit=peer",
               "--no-audit", "--no-fund", "--registry", "https://registry.npmjs.org",
               "--userconfig", str(user_config), "--globalconfig", str(global_config),
               "--cache", str(attempt / "cache"), "--bin-links=false", "--strict-ssl=true"]
    _run(command, attempt, "npm-install", 600)
    package = runtime / "node_modules/kordoc/package.json"
    if json.loads(package.read_text()).get("version") != target["version"]:
        raise ValueError("INSTALLED_VERSION_MISMATCH")
    launch = [str(node), str(runtime / "node_modules/kordoc/dist/cli.js")]
    command = launch + ["--version"]
    if _run(command, attempt, "verify", 60).strip() != target["version"]:
        raise ValueError("STARTUP_VERSION_MISMATCH")
    return {"source_url": url, "package_hash": "sha512-" + base64.b64encode(expected).decode(),
            "command": command, "launch_command": launch,
            "executables": [{"path": str(node), "sha256": digest(node)}]}


def _install_one(engine, root, callback):
    target = TARGETS[engine]
    path = root / engine / target["version"] / ("attempt-" + uuid.uuid4().hex)
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError("INSTALL_SYMLINK_NOT_ALLOWED")
        if parent == root:
            break
    path.mkdir(parents=True)
    def notify(state, phase, **extra):
        if callback:
            callback({"id": engine, "state": state, "phase": phase,
                      "version": target["version"], "path": str(path), **extra})
    notify("running", "official_package_and_startup")
    try:
        detail = _install_kordoc(path) if engine == "kordoc" else _install_python(engine, path)
        artifacts = []
        for file in sorted((path / "runtime").rglob("*")):
            if file.is_symlink():
                raise ValueError("INSTALLER_CREATED_SYMLINK")
            if file.is_file():
                artifacts.append({"path": file.relative_to(path).as_posix(), "sha256": digest(file)})
        receipt = {"id": engine, "version": target["version"], "path": str(path),
                   "install_root": str(root), "verification": "startup_verified",
                   "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   "artifacts": artifacts, **detail}
        validate_receipt(receipt)
        write_new(path / "receipt.json", receipt)
        for directory in (REGISTRY, *REGISTRY.parents):
            if directory.is_symlink():
                raise ValueError("REGISTRY_DIRECTORY_SYMLINK_NOT_ALLOWED")
            if directory == PROJECT:
                break
        REGISTRY.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        write_new(REGISTRY / f"receipt-{stamp}-{uuid.uuid4().hex}.json", receipt)
        notify("completed", "startup_verified")
        return receipt
    except Exception as exc:
        write_new(path / "failure.json", {"id": engine, "error": str(exc),
                                           "exception": type(exc).__name__, "activated": False})
        notify("failed", "stopped", error=str(exc))
        raise


def install(engines, install_root=RECOMMENDED_ROOT, callback=None):
    if PORTABLE_RECEIPTS is not None:
        raise ValueError('PORTABLE_ENGINES_ARE_BUNDLED_NO_INSTALL')
    if not isinstance(engines, (list, tuple)) or not engines or any(engine not in TARGETS for engine in engines):
        raise ValueError("VALID_ENGINE_LIST_REQUIRED")
    if len(set(engines)) != len(engines):
        raise ValueError("DUPLICATE_ENGINE_REQUEST")
    root = validate_install_root(install_root)
    root.mkdir(parents=True, exist_ok=True)
    # No concurrent changes to the same directory tree during an installation.
    lock = root / ".install.lock"
    try:
        fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise ValueError("INSTALL_LOCK_UNAVAILABLE") from exc
    import fcntl
    with os.fdopen(fd, "r+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("INSTALL_ALREADY_RUNNING") from exc
        receipts = []
        for engine in engines:
            receipt = active(engine)
            if receipt and Path(receipt["install_root"]).samefile(root):
                if callback:
                    callback({"id": engine, "state": "completed", "phase": "startup_verified",
                              "version": receipt["version"], "path": receipt["path"]})
                receipts.append(receipt)
            else:
                receipts.append(_install_one(engine, root, callback))
        return receipts


def publish_launchers(receipts):
    """Publish new user-wide commands without replacing an existing command."""
    directory = Path.home() / ".local/bin"
    for parent in (directory, *directory.parents):
        if parent.is_symlink():
            raise ValueError("LAUNCHER_DIRECTORY_SYMLINK_NOT_ALLOWED")
    directory.mkdir(parents=True, exist_ok=True)
    results = []
    for receipt in receipts:
        validate_receipt(receipt)
        path = directory / receipt["id"]
        content = "#!/bin/sh\nexec " + shlex.join(receipt["launch_command"]) + ' "$@"\n'
        try:
            write_new(path, content, 0o700)
            results.append({"id": receipt["id"], "path": str(path), "published": True})
        except FileExistsError:
            results.append({"id": receipt["id"], "path": str(path), "published": False,
                            "warning": "EXISTING_COMMAND_PRESERVED"})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="OmniForge verified user-wide engine installer")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    installer = sub.add_parser("install")
    installer.add_argument("--install-root", type=Path, default=RECOMMENDED_ROOT)
    installer.add_argument("--engines", nargs="+", choices=TARGETS, default=list(TARGETS))
    installer.add_argument("--publish-launchers", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            result = inventory()
        else:
            receipts = install(args.engines, args.install_root)
            result = {"receipts": receipts, "launchers": publish_launchers(receipts) if args.publish_launchers else []}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "exception": type(exc).__name__}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
