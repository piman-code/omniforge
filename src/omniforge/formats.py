"""Format connection and corpus evidence; installation is not qualification.

Receipts refer only to committed local results, never to library advertising.
Real conversion checks do not approve every table, image or document meaning.
"""
import json
from pathlib import Path
import uuid
from . import convert as core, tools

ENGINES = {'pdf': 'opendataloader-pdf', 'hwp': 'kordoc', 'hwpx': 'kordoc',
           'ppt': 'legacy-ppt-records', 'pptx': 'anydoc', 'xls': 'kordoc',
           'xlsx': 'anydoc', 'png': 'tesseract', 'doc': 'anydoc', 'docx': 'anydoc', 'txt':'local-txt'}
ENGINES.update({kind:'anydoc' for kind in ('rtf','odt','ods','odp','epub','csv')})
EVIDENCE_ROOT = core.PROJECT / '.local-runs/format-qualifications'


def result_format(manifest):
    """Historical suffix-labelled results must not qualify the wrong parser."""
    actual = (manifest.get('format_detection') or {}).get('detected_format') or manifest.get('input_format') or 'pdf'
    return 'hwp' if actual == 'hwp3' else actual


def use_synthetic_root(value):
    """Explicit per-process test input, never a persistent scope setting."""
    root = core.safe_path(Path(value), core.PROJECT / '.local-runs')
    marker = core.safe_path(root / 'synthetic-fixtures.json', root)
    if not root.is_dir() or not marker.is_file():
        raise ValueError('SYNTHETIC_FIXTURE_MARKER_REQUIRED')
    try:
        data=json.loads(marker.read_text())
    except (OSError,UnicodeError,ValueError):
        raise ValueError('SYNTHETIC_FIXTURE_MARKER_REQUIRED') from None
    if not isinstance(data,dict) or data.get('synthetic') is not True:
        raise ValueError('SYNTHETIC_FIXTURE_MARKER_REQUIRED')
    core.DATA_ROOT = root
    return root


def register(format_name, runs, *, synthetic, checks):
    if format_name not in ENGINES or not runs or checks is not True:
        raise ValueError('FORMAT_EVIDENCE_REQUIRED')
    evidence = []
    for value in runs:
        run = core.safe_path(Path(value), core.PROJECT)
        if not core.is_complete(run):
            raise ValueError('FORMAT_RESULT_NOT_COMMITTED')
        manifest = json.loads((run / 'results/manifest.json').read_text())
        actual = result_format(manifest)
        if actual != format_name or not manifest.get('source_unchanged') or not manifest.get('copy_unchanged'):
            raise ValueError('FORMAT_EVIDENCE_MISMATCH')
        evidence.append({'run': str(run), 'manifest_sha256': core.digest(run / 'results/manifest.json'),
                         'profile': manifest['conversion_profile']})
    core.safe_path(EVIDENCE_ROOT, core.PROJECT)
    EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    file = EVIDENCE_ROOT / ('evidence-' + uuid.uuid4().hex + '.json')
    core.write_new(file, {'format': format_name, 'synthetic': bool(synthetic),
                        'automatic_checks': True, 'quality_approved': False, 'results': evidence})
    return file


def inventory():
    installed = {key: tools.active(key) for key in set(ENGINES.values()) - {'tesseract', 'legacy-ppt-records','local-txt'}}
    from .documents import _runtime
    installed['local-txt']=_runtime(None,{'detected_format':'txt'})
    from .png_ocr import probe_engine
    probe = probe_engine()
    installed['tesseract'] = probe if probe['available'] else None
    try:
        import importlib.metadata
        importlib.metadata.version('olefile')
        installed['legacy-ppt-records'] = tools.active('anydoc')
    except importlib.metadata.PackageNotFoundError:
        installed['legacy-ppt-records'] = None
    rows = []
    for name, engine in ENGINES.items():
        receipt = installed[engine]
        connected = True
        real, synthetic, historical_real, historical_synthetic = [], [], [], []
        if EVIDENCE_ROOT.exists():
            core.safe_path(EVIDENCE_ROOT, core.PROJECT)
            for file in sorted(EVIDENCE_ROOT.glob('evidence-*.json')):
                try:
                    core.safe_path(file, EVIDENCE_ROOT)
                    data = json.loads(file.read_text())
                    if data.get('format') != name or data.get('automatic_checks') is not True:
                        continue
                    for item in data['results']:
                        run = core.safe_path(Path(item['run']), core.PROJECT)
                        manifest_path = run / 'results/manifest.json'
                        if not core.is_complete(run) or core.digest(manifest_path) != item['manifest_sha256']:
                            continue
                        manifest = json.loads(manifest_path.read_text())
                        if result_format(manifest) != name:
                            continue
                        (historical_synthetic if data.get('synthetic') is True else historical_real).append(str(run))
                        if receipt and manifest['engine']['version'] != receipt['version']:
                            continue
                        # Any adapter code change invalidates its former qualification.
                        if name == 'pdf':
                            if core.conversion_profile() != item['profile']:
                                continue
                        else:
                            from .documents import conversion_profile
                            suffix = (manifest.get('format_detection') or {}).get('original_extension', '.' + name)
                            profile = conversion_profile(run / 'input' / ('source' + suffix))
                            if profile != item['profile']:
                                continue
                        (synthetic if data.get('synthetic') is True else real).append(str(run))
                except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                    continue
        limits = {'png': '독립 PNG: 원이미지 보존과 한글·영문 로컬 OCR을 구분합니다. OCR 오독·빈 결과·실패는 원본 대조가 필요합니다.',
                  'txt': '내장 엄격 디코딩 어댑터: UTF BOM/UTF-8과 한글 CP949 추정을 구분하고 원바이트·줄바꿈을 보존합니다. 추정 인코딩·빈 본문·잘못된 입력은 검토 또는 명시적 거절 대상이며 실자료 의미 정확성은 미검증입니다.',
                  'xls': '실제 BIFF8 XLS: Kordoc 값 추출과 저장값/수식 캐시 근거. 서식은 일부만 표시하며 그림·매크로는 실행/복원하지 않습니다.',
                  'ppt': '실제 구형 PPT: 저장된 슬라이드 구조와 텍스트를 읽습니다. 표 셀·그림·도형 관계의 지원 제한은 결과에 표시합니다.',
                  'hwpx': '실자료 미검증. 합성 문단·표·병합·이미지 확인과 개별 원본 대조가 필요합니다.'}
        rows.append({'format': name, 'engine': engine, 'installed': bool(receipt),
                     'native_format_supported': True,
                     'connected': connected, 'validation': 'real_validated' if real else
                     'synthetic_only' if synthetic else 'not_verified',
                     'actual_conversion_verified': bool(real), 'real_checked_results': len(set(real)),
                     'synthetic_checked_results': len(set(synthetic)), 'quality_review_required': True,
                     'historical_real_checked_results': len(set(historical_real)),
                     'historical_synthetic_checked_results': len(set(historical_synthetic)),
                     'quality_approved': False,
                     'limitation': limits.get(name, 'Automatic local checks; semantic and original-screen approval are separate.')})
    return rows
