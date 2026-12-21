"""Thin cwd-independent entry point; uses the interpreter supplied by the user.

No installation, environment mutation, shell command, or new conversion path.
"""
import importlib.metadata
import json
from pathlib import Path
import runpy
import re
import sys
import hashlib
import plistlib
from contextlib import contextmanager, ExitStack

PROJECT = Path(__file__).resolve().parent


def installed_scope_matches(project, root):
    """Accept only a pinned OmniForge bundle and its explicit existing data root.

    This is a local scope and integrity check, not publisher authentication.
    The normal run/candidate rule remains unchanged.
    """
    project, root = Path(project), Path(root)
    if any(p.is_symlink() for p in (project, *project.parents)):
        return False
    if project.name != 'candidate' or project.parent.name != 'Resources' or project.parent.parent.name != 'Contents':
        return False
    app = project.parents[2]
    allowed = {Path.home()/'Applications/OmniForge.app', Path('/Applications/OmniForge.app')}
    try:
        relative = app.relative_to(root)
        staged = (len(relative.parts) == 5 and relative.parts[0] == '.local-runs'
                  and re.fullmatch(r'run-[0-9]{3,}', relative.parts[2])
                  and relative.parts[3:] == ('build', 'OmniForge.app'))
    except ValueError:
        staged = False
    if app not in allowed and not staged:
        return False
    if any(p.is_symlink() for p in (app/'Contents/Info.plist', project.parent/'installed-scope.json', project/'run_omniforge.py')):
        return False
    try:
        info = plistlib.loads((app/'Contents/Info.plist').read_bytes())
        receipt = json.loads((project.parent/'installed-scope.json').read_text())
        if not isinstance(info, dict) or not isinstance(receipt, dict):
            return False
        if info.get('CFBundleIdentifier') != 'local.omniforge.candidate':
            return False
        if receipt.get('schema') != 'omniforge.installed-scope.v1' or receipt.get('app_path') != str(app) or receipt.get('state_project_root') != str(root):
            return False
        if hashlib.sha256((project/'run_omniforge.py').read_bytes()).hexdigest() != receipt.get('entrypoint_sha256'):
            return False
        fingerprint = hashlib.sha256()
        for p in sorted((project/'omniforge').rglob('*')):
            if p.is_symlink():
                return False
            if p.is_file() and p.suffix in ('.py', '.js', '.mjs', '.html', '.css'):
                fingerprint.update(p.relative_to(project).as_posix().encode())
                fingerprint.update(hashlib.sha256(p.read_bytes()).digest())
        return fingerprint.hexdigest() == receipt.get('code_sha256')
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException):
        return False
MODULES = {'web': 'omniforge.web', 'flow': 'omniforge.flow',
           'batch': 'omniforge.batch',
           'library': 'omniforge.library',
           'collections': 'omniforge.document_collections',
           'projects': 'omniforge.project_collections',
           'handoff': 'omniforge.handoff', 'analysis': 'omniforge.analysis',
           'content': 'omniforge.markdown_privacy'}
LIBRARIES = ('markdown-it-py', 'Pillow', 'olefile')


@contextmanager
def project_scope(value, *, native_manifest_sha256=None):
    """Explicit data boundary for a nested candidate; code identity stays local.

    Only the containing product root is allowed. Browser requests cannot set
    this option. The mapping lasts for this invocation, not a global setting.
    native_manifest_sha256 is only main's startup claim for `web`; workers
    calling this again leave it None and keep the full payload hash walk.
    """
    if value is None:
        yield
        return
    root=Path(value)
    portable_config = PROJECT.parent/'native-config.json'
    portable_mode = (PROJECT.parent.name == 'Resources' and portable_config.is_file() and
                     json.loads(portable_config.read_text()).get('schema') == 'omniforge.native-portable.v1')
    if portable_mode:
        from omniforge import portable
        portable.load(PROJECT, root)
    if (not root.is_absolute() or any(p.is_symlink() for p in (root,*root.parents)) or
            not root.is_dir() or (not portable_mode and (not (root/'run_omniforge.py').is_file() or
            not (root/'omniforge').is_dir()))):
        raise ValueError('CANDIDATE_PROJECT_SCOPE_INVALID')
    try:
        relative=PROJECT.relative_to(root)
        nested = (len(relative.parts)==4 and relative.parts[0]=='.local-runs' and
                  relative.parts[-1]=='candidate' and re.fullmatch(r'run-[0-9]{3,}',relative.parts[2]))
    except ValueError:
        nested = False
    if (not portable_mode and not nested and not installed_scope_matches(PROJECT, root) or
            any(p.is_symlink() for p in (PROJECT,*PROJECT.parents))):
        raise ValueError('CANDIDATE_PROJECT_SCOPE_INVALID')
    from omniforge import tools
    registry=tools.REGISTRY
    tools.REGISTRY=root/'.local-runs/engines'
    try:
        with ExitStack() as stack:
            if portable_mode:
                stack.enter_context(portable.engine_scope(PROJECT, root, native_manifest_sha256=native_manifest_sha256))
            from omniforge import convert as core
            original=core.safe_path
            previous=getattr(core,'STATE_PROJECT_ROOT',None)
            def scoped_path(path,boundary):
                chosen=Path(boundary).absolute()
                if chosen==PROJECT:
                    chosen=root
                elif chosen==PROJECT/'.local-runs':
                    chosen=root/'.local-runs'
                return original(path,chosen)
            core.safe_path=scoped_path
            core.STATE_PROJECT_ROOT=root
            try:
                yield
            finally:
                core.safe_path=original
                if previous is None:
                    del core.STATE_PROJECT_ROOT
                else:
                    core.STATE_PROJECT_ROOT=previous
    finally:
        tools.REGISTRY=registry


def runtime_status():
    result = {'python': '.'.join(map(str, sys.version_info[:3])),
              'validated_python_series': '3.14', 'libraries': [], 'ready': True}
    if sys.version_info[:2] != (3, 14):
        result.update(ready=False, error='PYTHON_RUNTIME_NOT_VALIDATED')
    for name in LIBRARIES:
        try:
            version = importlib.metadata.version(name)
            result['libraries'].append({'name': name, 'version': version, 'available': True})
        except importlib.metadata.PackageNotFoundError:
            result['libraries'].append({'name': name, 'available': False})
            result.update(ready=False, error=result.get('error', 'LOCAL_LIBRARY_MISSING'))
    return result


def safe_code(exc):
    code = str(exc).partition(':')[0]
    return code if re.fullmatch(r'[A-Z][A-Z0-9_]{0,100}', code) else 'LOCAL_RUNTIME_CHECK_FAILED'


def check():
    # Keep diagnostics independent of convert's startup engine validation.
    from omniforge import tools, png_ocr
    value = runtime_status()
    value['engines'] = []
    # PDF reference checks use this host library; other formats need not stop
    # when only this optional-format runtime is missing.
    try:
        pdf_library = {'name': 'PyMuPDF', 'version': importlib.metadata.version('PyMuPDF'), 'available': True}
    except importlib.metadata.PackageNotFoundError:
        pdf_library = {'name': 'PyMuPDF', 'available': False}
    value['libraries'].append(pdf_library)
    for engine in ('opendataloader-pdf', 'kordoc', 'anydoc'):
        try:
            receipt = tools.active(engine)
            ready = receipt is not None
            error = None if receipt else 'EXISTING_CONVERTER_MISSING'
            if engine == 'opendataloader-pdf' and not pdf_library['available']:
                ready, error = False, 'LOCAL_LIBRARY_MISSING'
            value['engines'].append({'id': engine, 'ready': ready,
                                     'version': receipt['version'] if receipt else None, 'error': error})
        except Exception as exc:
            value['engines'].append({'id': engine, 'ready': False, 'error': safe_code(exc)})
    probe = png_ocr.probe_engine()
    value['engines'].append({'id': 'tesseract', 'ready': bool(probe['available']),
                             'version': probe.get('version'), 'error': probe.get('reason')})
    value['ready'] = value['ready'] and all(row['ready'] for row in value['engines'])
    value['notice'] = '도구 준비 상태이며 문서 품질 승인이 아닙니다. 누락·변경 도구는 자동 설치하지 않습니다.'
    print(json.dumps(value, ensure_ascii=False))
    return 0 if value['ready'] else 2


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ('-h', '--help'):
        print('사용법: Python -B /프로젝트/run_omniforge.py [web|flow|collections|projects|handoff|analysis|check] [기존 옵션]\n'
              '기본 web. 현재 검증 Python 3.14를 사용합니다. 다른 cwd에서도 절대 script 경로로 실행할 수 있습니다.\n'
              '종료: Ctrl+C. 포트 충돌: web --port 다른번호. 설치·자동실행·외부 접속 설정을 하지 않습니다.')
        return 0
    action = args.pop(0) if args else 'web'
    scope=None
    if '--state-project-root' in args:
        index=args.index('--state-project-root')
        if index+1>=len(args) or args.count('--state-project-root')!=1:
            print(json.dumps({'error':'CANDIDATE_PROJECT_SCOPE_INVALID'}),file=sys.stderr)
            return 2
        scope=args[index+1]
        del args[index:index+2]
    if action == 'portable-prepare':
        native_manifest=None
        # Only a claim: portable.native_verified also requires the bundle's own
        # native shell as the direct parent before the repeat hash walk is skipped.
        if len(args)==2 and args[0]=='--native-verified-manifest' and re.fullmatch(r'[a-f0-9]{64}',args[1]):
            native_manifest=args.pop(1);args.pop(0)
        if args or scope is None:
            print(json.dumps({'ready':False,'error':'PORTABLE_DATA_ROOT_INVALID'}))
            return 2
        sys.path.insert(0, str(PROJECT))
        from omniforge import portable
        return portable.main(PROJECT, scope, native_manifest)
    if action not in (*MODULES, 'check'):
        print(json.dumps({'error': 'UNKNOWN_ENTRYPOINT', 'allowed': [*MODULES, 'check']}, ensure_ascii=False), file=sys.stderr)
        return 2
    native_manifest=None
    if '--native-verified-manifest' in args:
        # Only a claim for the native shell's own `web` backend; see
        # portable.engine_scope. Any other form or action is refused.
        index=args.index('--native-verified-manifest')
        if (action!='web' or scope is None or args.count('--native-verified-manifest')!=1 or index+1>=len(args) or
                not re.fullmatch(r'[a-f0-9]{64}',args[index+1])):
            print(json.dumps({'error':'NATIVE_VERIFIED_MANIFEST_INVALID'}),file=sys.stderr)
            return 2
        native_manifest=args[index+1]
        del args[index:index+2]
    status = runtime_status()
    if not status['ready']:
        status['notice'] = '검증된 Python 3.14와 기존 로컬 라이브러리로 다시 실행하세요. 자동 설치하지 않습니다.'
        print(json.dumps(status, ensure_ascii=False), file=sys.stderr)
        return 2
    sys.path.insert(0, str(PROJECT))
    if action == 'check':
        if args:
            print(json.dumps({'error': 'CHECK_TAKES_NO_ARGUMENTS'}), file=sys.stderr)
            return 2
        try:
            with project_scope(scope):
                return check()
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            print(json.dumps({'status':'failed','error':safe_code(exc)},ensure_ascii=False),file=sys.stderr)
            return 2
    # Fixed module allowlist, no subprocess/shell and no interpreter path copy.
    sys.argv = [str(PROJECT / 'run_omniforge.py'), *args]
    try:
        with project_scope(scope, native_manifest_sha256=native_manifest):
            runpy.run_module(MODULES[action], run_name='__main__')
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'status': 'failed', 'error': safe_code(exc),
                          'message': '로컬 실행 준비를 확인하지 못했습니다. 같은 Python으로 check를 실행해 누락·변경 항목을 확인하세요. 자동 설치하거나 다른 도구로 우회하지 않습니다.'}, ensure_ascii=False), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
