"""Bounded PNG preservation and installed, offline Tesseract OCR.

This payload adapter never installs a runtime or infers equations/tables.
The common document publisher owns input selection, run state and publication.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from .process import Cancelled, run_process
from .tools import write_new
from . import tools

MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_DIMENSION = 16_000
MAX_OCR_BYTES = 2 * 1024 * 1024
MAX_OCR_SECONDS = 60
MAX_PRECISE_SECONDS = 90
MAX_TOTAL_OCR_PIXELS = 80_000_000
MAX_TOTAL_OCR_BYTES = 4 * 1024 * 1024
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def _environment(work):
    value = {'PATH': '/usr/bin:/bin' if tools.PORTABLE_OCR else '/opt/homebrew/bin:/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
            'HOME': str(work), 'TMPDIR': str(work), 'OMP_THREAD_LIMIT': '2'}
    if tools.PORTABLE_OCR:
        value['TESSDATA_PREFIX'] = tools.PORTABLE_OCR['tessdata']
    return value


def probe_engine(executable=None, *, deadline=None):
    """Report the already installed executable/languages; never download."""
    if tools.PORTABLE_OCR:
        pin = tools.PORTABLE_OCR
        if executable is not None and str(executable) != pin['executable']:
            return {'available': False, 'name': 'Tesseract', 'reason': 'LOCAL_OCR_EXECUTABLE_INVALID'}
        candidate = pin['executable']
        try:
            if tools.digest(candidate) != pin['sha256']:
                raise ValueError('changed')
        except (OSError,ValueError):
            return {'available': False, 'name': 'Tesseract', 'reason': 'LOCAL_OCR_EXECUTABLE_INVALID'}
    else:
        candidate = executable or shutil.which('tesseract', path='/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin')
    if not candidate:
        return {'available': False, 'name': 'Tesseract', 'reason': 'LOCAL_OCR_EXECUTABLE_MISSING'}
    path = Path(candidate)
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        return {'available': False, 'name': 'Tesseract', 'reason': 'LOCAL_OCR_EXECUTABLE_INVALID'}
    try:
        replies = []
        for flag in ('--version', '--list-langs'):
            remaining=10 if deadline is None else min(10,deadline-time.monotonic())
            if remaining<=0:raise subprocess.TimeoutExpired([str(path),flag],0)
            replies.append(subprocess.run([str(path), flag], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=remaining, shell=False, env=_environment('/private/tmp')))
        if any(reply.returncode or len(reply.stdout) > 65536 for reply in replies):
            raise ValueError('LOCAL_OCR_PROBE_FAILED')
        version_text = replies[0].stdout.decode('utf-8', errors='replace').splitlines()[0]
        version = re.fullmatch(r'tesseract ([\w.+-]+)', version_text)
        languages = sorted(line.strip() for line in replies[1].stdout.decode('utf-8', errors='replace').splitlines()
                           if re.fullmatch(r'[A-Za-z_]+', line.strip()))
        available = 'kor' in languages and 'eng' in languages and version is not None
        return {'available': available, 'name': 'Tesseract',
                'version': version.group(1) if version else 'unverified',
                'executable': str(path), 'languages': languages,
                'selected_languages': ['kor', 'eng'],
                'reason': None if available else 'LOCAL_OCR_KOREAN_ENGLISH_DATA_MISSING',
                'hosted_ocr': False, 'download': False}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {'available': False, 'name': 'Tesseract', 'reason': 'LOCAL_OCR_PROBE_FAILED'}


def _literal_markdown(text):
    # OCR is untrusted literal text. Preserve visible characters without making
    # OCR-generated HTML, links or heading/list syntax executable Markdown.
    escaped = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+.!|~\-])', r'\\\1', escaped)


def convert_png(source, destination, *, timeout=120, cancelled=None, lock_fd=None, executable=None, mode='basic'):
    """Create a fresh payload; OCR failure retains a valid original image.

    Invalid/oversized PNG is a document failure. Valid PNG with failed/empty OCR
    is a preserved image result with a separate failed OCR dimension.
    """
    if mode not in {'basic', 'precise'}:
        raise ValueError('INVALID_OCR_MODE')
    if not math.isfinite(timeout) or timeout<=0:
        raise ValueError('PROCESS_TIMEOUT_MUST_BE_POSITIVE')
    started = time.monotonic()
    deadline = started + min(float(timeout), MAX_PRECISE_SECONDS if mode == 'precise' else MAX_OCR_SECONDS)
    source, destination = Path(source), Path(destination)
    if cancelled and cancelled():
        raise Cancelled('CONVERSION_CANCELLED')
    if not destination.is_dir() or destination.is_symlink():
        raise ValueError('PNG_OUTPUT_DIRECTORY_REQUIRED')
    if source.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('PNG_INPUT_RESOURCE_LIMIT')
    raw = source.read_bytes()
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError('PNG_INPUT_RESOURCE_LIMIT')
    if not raw.startswith(PNG_SIGNATURE):
        raise ValueError('PNG_SIGNATURE_INVALID')
    import io
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as original:
                width, height = original.size
                if original.format != 'PNG':
                    raise ValueError('PNG_SIGNATURE_INVALID')
                if width <= 0 or height <= 0 or width * height > MAX_PIXELS or max(width, height) > MAX_DIMENSION:
                    raise ValueError('PNG_PIXEL_RESOURCE_LIMIT')
                frames = getattr(original, 'n_frames', 1)
                orientation = original.getexif().get(274, 1)
                if orientation not in range(1, 9):
                    raise ValueError('PNG_ORIENTATION_INVALID')
                transparent = original.mode in {'RGBA', 'LA'} or 'transparency' in original.info
                original.load()
                prepared = ImageOps.exif_transpose(original)
                rgba = prepared.convert('RGBA')
                canvas = Image.new('RGB', prepared.size, 'white')
                canvas.paste(rgba, mask=rgba.getchannel('A'))
    except ValueError as exc:
        if str(exc).startswith('PNG_'):
            raise
        raise ValueError('PNG_METADATA_OR_DECODE_FAILED') from exc
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise ValueError('PNG_DECODE_FAILED') from exc
    assets = destination / 'source_images'
    assets.mkdir(mode=0o700)
    write_new(assets / 'original.png', raw)
    work = Path(tempfile.mkdtemp(prefix='png-ocr-', dir=destination.parent))
    prepared_path = work / 'prepared.png'
    with prepared_path.open('xb') as handle:
        canvas.save(handle, format='PNG')
    display_path = 'source_images/original.png'
    notes = ['ocr_text_requires_original_comparison', 'formula_table_and_diagram_relationships_not_reconstructed']
    if orientation != 1 or transparent:
        write_new(assets / 'display.png', prepared_path.read_bytes())
        display_path = 'source_images/display.png'
    if orientation != 1:
        notes.append('png_exif_orientation_applied_to_ocr_display_copy_only')
    if transparent:
        notes.append('png_transparency_composited_on_white_for_ocr_display_only')
    if frames > 1:
        notes.append('animated_png_first_frame_only_for_ocr')
    probe = probe_engine(executable, deadline=deadline)
    engine = {key: probe[key] for key in ('name', 'version', 'selected_languages') if key in probe}
    ocr = {'status': 'failed', 'text_extracted': False, 'engine': engine, 'mode':mode,
           'languages': ['kor', 'eng'], 'page_segmentation_mode': 3,
           'orientation': {'stored_exif': orientation, 'applied_to_copy': orientation != 1,
                           'automatic_orientation_inference': False},
           'transparency': {'present': transparent, 'ocr_background': 'white'},
           'source_frames': frames, 'processed_frame': 0,
           'source_image_preserved': True, 'source_sha256': hashlib.sha256(raw).hexdigest(),
           'original_dimensions': [width, height], 'processed_dimensions': list(canvas.size),
           'network_service': None, 'model_download': False, 'formula_reconstruction': False}
    text = ''
    if not probe['available']:
        ocr['error'] = probe['reason']
    else:
        command = [probe['executable'], str(prepared_path), str(work / 'recognized'),
                   '-l', 'kor+eng', '--psm', '3', '--dpi', '300', '-c', 'tessedit_create_txt=1']
        if mode == 'precise':
            command += ['-c', 'tessedit_create_tsv=1']
        write_new(work / 'command.json', command)
        limited = False

        def checkpoint():
            nonlocal limited
            outputs=[path for path in work.iterdir() if path.is_file() and path.suffix in {'.txt','.tsv'}]
            limited = any(path.stat().st_size > MAX_OCR_BYTES for path in outputs) or sum(path.stat().st_size for path in outputs)>MAX_TOTAL_OCR_BYTES
            return limited or bool(cancelled and cancelled())

        try:
            with (work / 'stdout.txt').open('xb') as out, (work / 'stderr.txt').open('xb') as err:
                code = run_process(command, cwd=work, env=_environment(work), stdout=out, stderr=err,
                                   timeout=max(.01, deadline-time.monotonic()), cancelled=checkpoint, lock_fd=lock_fd, deny_network=True)
            ocr['exit_code'] = code
            result = work / 'recognized.txt'
            if checkpoint():
                if not limited:
                    raise Cancelled('CONVERSION_CANCELLED')
                ocr['error'] = 'PNG_OCR_OUTPUT_RESOURCE_LIMIT'
            elif code != 0:
                ocr['error'] = 'PNG_OCR_NONZERO_EXIT'
            elif not result.is_file() or result.is_symlink():
                ocr['error'] = 'PNG_OCR_TEXT_OUTPUT_MISSING'
            else:
                text = result.read_bytes().decode('utf-8', errors='strict')
                if text.strip():
                    ocr.update(status='succeeded', text_extracted=True)
                else:
                    ocr.update(status='empty', error='PNG_OCR_NO_TEXT_RECOGNIZED')
        except Cancelled:
            if not limited:
                raise
            ocr['error'] = 'PNG_OCR_OUTPUT_RESOURCE_LIMIT'
        except subprocess.TimeoutExpired:
            ocr['error'] = 'PNG_OCR_TIMEOUT'
        except (OSError, UnicodeError):
            ocr['error'] = 'PNG_OCR_PROCESS_FAILED'
    ocr['baseline_elapsed_seconds']=round(time.monotonic()-started,3)
    if mode == 'precise':
        text, precision_notes = _precise(canvas, work, destination, probe, text, ocr, deadline,
                                        [width,height], orientation, cancelled, lock_fd)
        notes.extend(precision_notes)
    ocr['elapsed_seconds'] = round(time.monotonic()-started, 3)
    ocr['limits'] = {'total_seconds':min(float(timeout), MAX_PRECISE_SECONDS if mode=='precise' else MAX_OCR_SECONDS),
                     'total_ocr_pixels':MAX_TOTAL_OCR_PIXELS, 'text_bytes':MAX_OCR_BYTES,
                     'all_candidate_output_bytes':MAX_TOTAL_OCR_BYTES,
                     'regions':512, 'words':12000, 'spatial_comparisons':2_000_000}
    if ocr['status'] != 'succeeded':
        notes.append(ocr.get('error', 'PNG_OCR_FAILED'))
        text = ''
    write_new(destination / 'ocr-text.txt', text)
    write_new(destination / 'ocr-evidence.json', ocr)
    markdown = ('# 이미지 문서\n\n'
                '> 한글·영문 로컬 OCR 추출입니다. 글자·숫자·읽기 순서는 원본과 대조해야 합니다. '
                '수식·복잡한 표·도형의 관계는 복원하지 않았습니다.\n\n'
                '## OCR 추출 텍스트\n\n')
    markdown += (_literal_markdown(text) if text else
                 '검색 가능한 OCR 텍스트를 얻지 못했습니다. 이미지 보존은 OCR 성공으로 집계하지 않습니다.\n')
    markdown += ('\n\n## 원본 이미지 확인\n\n![원본 PNG 확인 이미지](' + display_path + ')\n\n'
                 '[보존한 원본 PNG](source_images/original.png) · [추출 원문 텍스트](ocr-text.txt) · '
                 '[OCR 방법과 상태](ocr-evidence.json)\n')
    if mode == 'precise':
        selected='정밀 후보' if ocr.get('selection','').startswith('precise') else '기본 후보로 유지'
        markdown += ('\n## 정밀 후보와 불확실성\n\n'
                     f"> 실제 선택: {selected}. 후보 간 숫자 차이 {ocr.get('numerical_disagreements',0)}곳, "
                     f"기본에서 검출되지 않은 숫자 {ocr.get('new_numeric_regions_unverified',0)}곳은 원본 확인이 필요합니다.\n\n"
                     '정밀 모드는 회색조·대비·확대와 희소 텍스트 분할을 사용합니다. '
                     '수치나 한글이 기본 결과와 달라도 정답으로 보정하지 않습니다. 표 행·열을 복원하지 않았습니다.\n\n'
                     '[기본·정밀 차이와 원본 위치](ocr-review.md) · [후보 원문](ocr-candidates.json) · '
                     '[영역 대응](ocr-regions.json)\n')
        if ocr.get('precise_error'):
            markdown+='\n정밀 처리 제한/실패: '+ocr['precise_error']+'. 기본 결과와 원본 이미지는 보존했습니다.\n'
    write_new(destination / 'source.md', markdown)
    quality = {'status': 'needs_review', 'review_completed': False, 'review_reasons': sorted(notes),
               'dimensions': {'execution': {'status': 'succeeded', 'image_preservation': 'succeeded'},
                   'ocr': {'status': ocr['status'], 'text_extracted': ocr['text_extracted'],
                           'error': ocr.get('error'), 'accuracy': 'not_measured',
                           'mode':mode, 'selection':ocr.get('selection','basic'),
                           'precise_error':ocr.get('precise_error'),
                           'candidate_disagreements':ocr.get('candidate_disagreements',0)},
                   'text_integrity': {'status': 'not_verified', 'reference_is_ground_truth': False},
                   'images': {'status': 'decoded', 'original_bytes_preserved': True,
                              'source_width': width, 'source_height': height},
                   'reading_order': {'status': 'ocr_order_not_verified'},
                   'relationships': {'status': 'not_reconstructed'},
                   'screen_validation': {'status': 'not_performed', 'obsidian': 'not_performed'}}}
    reference = {'method': 'original_png_preserved_ocr_not_ground_truth',
                          'fragments': [], 'cells': [], 'images': [{'path': 'source_images/original.png'}],
                          'limitations': notes}
    options = {'ocr': True, 'ocr_engine': 'Tesseract', 'ocr_mode':mode, 'hosted_ocr': False,
               'model_download': False, 'intermediate_conversion': False}
    support_limits = {'content': 'ocr_text_requires_original_comparison',
                      'formatting': 'paragraph_order_inferred_by_ocr_not_original_layout',
                      'images': 'original_bytes_preserved', 'formulas': 'not_reconstructed',
                      'tables': 'not_reconstructed', 'diagrams': 'not_reconstructed',
                      'ocr_success': ocr['status'] == 'succeeded', 'evidence': 'not_user_accuracy_validation'}
    document = {'schema': 'omniforge.png.v1', 'blocks': [], 'held': notes, 'ocr': ocr,
                'assets': [{'path': display_path, 'media_type': 'image/png'}],
                'adapter_metadata': {'engine': engine, 'ocr': ocr, 'reference': reference,
                                     'quality': quality, 'options': options, 'support_limits': support_limits}}
    write_new(destination / 'source.json', document)
    return dict(document['adapter_metadata'], document=document)


def _precise(canvas, work, destination, probe, baseline, ocr, deadline, dimensions, orientation, cancelled, lock_fd):
    """One bounded alternative, selected by mode and spatial coverage, not truth.

    Both whole-image candidates remain available. Engine-detected line regions
    carry coordinates; no arbitrary crops/whitelist or invented table cells.
    """
    from . import png_regions
    candidates = {'basic':{'psm':3, 'scale':1, 'dpi':300, 'languages':['kor','eng'],
                           'preprocessing':['exif_orientation','white_alpha'],
                           'text':baseline, 'status':ocr['status'], 'error':ocr.get('error'),
                           'exit_code':ocr.get('exit_code'), 'elapsed_seconds':ocr['baseline_elapsed_seconds'],
                           'timing_scope':'image preparation, engine probe and basic OCR'}}
    evidence = {'regions':[], 'differences':[], 'new_numeric_regions':[], 'selection':'basic_fallback', 'error':None}
    selected = baseline
    notes = []
    extracted = destination/'extracted'
    extracted.mkdir(mode=0o700)
    write_new(extracted/'ocr-basic.txt', baseline)
    scale = 2 if (canvas.width*canvas.height*5 <= MAX_TOTAL_OCR_PIXELS and max(canvas.size)*2<=MAX_DIMENSION) else 1
    candidates['precise']={'psm':11,'scale':scale,'dpi':300,'languages':['kor','eng'],
                           'preprocessing':['exif_orientation','white_alpha','grayscale','autocontrast','lanczos' if scale==2 else 'no_resize'],
                           'status':'not_attempted','text':'','error':None,'exit_code':None,'elapsed_seconds':None}
    target_pixels = canvas.width*canvas.height*(1+scale*scale)
    processed_pixels = canvas.width*canvas.height
    limited = False
    def check():
        nonlocal limited
        outputs=[p for p in work.iterdir() if p.is_file() and p.suffix in {'.txt','.tsv'}]
        limited = sum(p.stat().st_size for p in outputs)>MAX_TOTAL_OCR_BYTES or any(p.stat().st_size>MAX_OCR_BYTES for p in outputs)
        return limited or bool(cancelled and cancelled())
    try:
        if cancelled and cancelled():
            raise Cancelled('CONVERSION_CANCELLED')
        if deadline-time.monotonic()<=0:
            raise subprocess.TimeoutExpired(['tesseract'],0)
        if target_pixels>MAX_TOTAL_OCR_PIXELS:
            raise ValueError('PNG_OCR_PIXEL_BUDGET_LIMIT')
        tsv=work/'recognized.tsv'
        if not tsv.is_file() or tsv.is_symlink():
            raise ValueError('PNG_OCR_TSV_MISSING')
        if check():
            if not limited:raise Cancelled('CONVERSION_CANCELLED')
            raise ValueError('PNG_OCR_OUTPUT_RESOURCE_LIMIT')
        basic_lines=png_regions.parse_tsv(tsv.read_text(),canvas.size)
        write_new(extracted/'ocr-basic.tsv',tsv.read_bytes())
        prepared=ImageOps.autocontrast(ImageOps.grayscale(canvas))
        if scale!=1:
            prepared=prepared.resize((canvas.width*scale,canvas.height*scale),Image.Resampling.LANCZOS)
        path=work/'precise.png'
        with path.open('xb') as handle:prepared.save(handle,format='PNG')
        command=[probe['executable'],str(path),str(work/'precise'),'-l','kor+eng','--psm','11','--dpi','300','-c','tessedit_create_txt=1','-c','tessedit_create_tsv=1']
        write_new(work/'precise-command.json',command)
        stage=time.monotonic()
        if deadline-stage<=0:raise subprocess.TimeoutExpired(command,0)
        processed_pixels=target_pixels
        candidates['precise']['status']='running'
        with (work/'precise-stdout.txt').open('xb') as out,(work/'precise-stderr.txt').open('xb') as err:
            code=run_process(command,cwd=work,env=_environment(work),stdout=out,stderr=err,
                             timeout=deadline-stage,cancelled=check,lock_fd=lock_fd,deny_network=True)
        candidates['precise']['exit_code']=code
        if check():
            if not limited:raise Cancelled('CONVERSION_CANCELLED')
            raise ValueError('PNG_OCR_OUTPUT_RESOURCE_LIMIT')
        if code:raise ValueError('PNG_OCR_NONZERO_EXIT')
        text_path,region_path=work/'precise.txt',work/'precise.tsv'
        if any(not p.is_file() or p.is_symlink() for p in (text_path,region_path)):
            raise ValueError('PNG_OCR_TEXT_OUTPUT_MISSING')
        alternative=text_path.read_text(encoding='utf-8',errors='strict')
        lines=png_regions.parse_tsv(region_path.read_text(encoding='utf-8',errors='strict'),canvas.size,scale)
        candidates['precise'].update(status='succeeded' if alternative.strip() else 'empty',text=alternative,
                                     elapsed_seconds=round(time.monotonic()-stage,3))
        write_new(extracted/'ocr-precise.txt',alternative)
        write_new(extracted/'ocr-precise.tsv',region_path.read_bytes())
        evidence.update(png_regions.spatial_evidence(basic_lines,lines,dimensions,orientation))
        if cancelled and cancelled():raise Cancelled('CONVERSION_CANCELLED')
        if time.monotonic()>=deadline:raise subprocess.TimeoutExpired(command,0)
        coverage=evidence['baseline_coverage']
        # A coverage signal is not correctness. Keep original basic when the
        # alternative visibly loses too much detected baseline text or is empty.
        if alternative.strip() and (not baseline.strip() or coverage is not None and coverage>=.8):
            selected=alternative
            evidence['selection']='precise_by_explicit_mode_with_spatial_coverage_guard'
            ocr.update(status='succeeded',text_extracted=True)
            ocr['exit_code']=code
            ocr.pop('error',None)
        else:
            notes.append('png_precise_spatial_coverage_or_empty_fallback')
        if evidence['differences']:
            notes.append('png_ocr_candidates_disagree_check_original_positions')
        if evidence['new_numeric_regions']:
            notes.append('png_precise_new_numeric_regions_are_unverified')
    except Cancelled:
        if not limited:raise
        evidence['error']='PNG_OCR_OUTPUT_RESOURCE_LIMIT'
    except subprocess.TimeoutExpired:
        evidence['error']='PNG_OCR_TOTAL_TIMEOUT'
    except (OSError,UnicodeError,ValueError) as exc:
        evidence['error']=str(exc) if isinstance(exc,ValueError) and str(exc).startswith('PNG_') else 'PNG_OCR_PRECISE_FAILED'
    if evidence['error']:
        notes.extend([evidence['error'],'png_precise_failed_basic_preserved'])
        candidates['precise']['error']=evidence['error']
        if candidates['precise']['status']=='running':
            candidates['precise'].update(status='failed',elapsed_seconds=round(time.monotonic()-stage,3))
    evidence.update(used_ocr_pixels=processed_pixels,projected_ocr_pixels=target_pixels,scale=scale,table_grid_reconstructed=False,
                    selection_uses_ground_truth=False,selection_uses_confidence=False,
                    region_ocr='Tesseract psm11 whole-image detected line regions; no separate crop OCR',
                    engine_order_preserved=True)
    ocr.update(selection=evidence['selection'],precise_error=evidence['error'],
               candidate_disagreements=evidence.get('differences_total',0),
               numerical_disagreements=evidence.get('numeric_differences_total',0),
               new_numeric_regions_unverified=evidence.get('new_numeric_regions_total',0),
               preprocessing=candidates['precise' if evidence['selection'].startswith('precise') else 'basic']['preprocessing'],
               total_ocr_pixels=processed_pixels)
    ocr['page_segmentation_mode']=11 if evidence['selection'].startswith('precise') else 3
    ocr['baseline_status']=candidates['basic']['status']
    candidates.update(selected='precise' if evidence['selection'].startswith('precise') else 'basic',
                      confidence_is_probability=False,numeric_correction=False)
    write_new(destination/'ocr-candidates.json',candidates)
    write_new(destination/'ocr-regions.json',evidence)
    review=('# OCR 후보와 원본 위치\n\n숫자 차이는 정답 판정이 아닙니다. 기본/정밀 추출 원문을 비교하고 '
            '원본 이미지에서 확인하세요. confidence를 정답 확률로 사용하지 않으며 수치 보정·표 재구성을 하지 않습니다.\n\n'
            '[원본 이미지](source_images/original.png) · [기본 추출 원문](extracted/ocr-basic.txt)\n\n'
            f"선택: {evidence['selection']}\n\n")
    if (extracted/'ocr-precise.txt').is_file():review+='[정밀 추출 원문](extracted/ocr-precise.txt)\n\n'
    if evidence['error']:review+=f"정밀 제한/실패: {evidence['error']} — 기본 결과를 보존했습니다.\n\n"
    # OCR contents remain literal even inside guidance, including backticks/HTML.
    if evidence['differences']:
        review+='\n'.join('- 원본 위치 '+str(d['source_box'])+': 기본 '+_literal_markdown(d['basic'])+' / 정밀 '+_literal_markdown(d['precise']) for d in evidence['differences'])+'\n'
    if evidence['new_numeric_regions']:
        review+='\n## 기본에서 검출되지 않은 숫자\n\n추가 추출은 정확 일치가 아닙니다. 다음 값은 원본 위치에서 확인해야 합니다.\n\n'
        review+='\n'.join('- 원본 위치 '+str(d['source_box'])+': '+_literal_markdown(d['text']) for d in evidence['new_numeric_regions'])+'\n'
    write_new(destination/'ocr-review.md',review)
    return selected,notes


def main():
    import sys
    if len(sys.argv) != 3:
        raise SystemExit('PNG_WORKER_EXPECTS_SOURCE_AND_OUTPUT')
    try:
        convert_png(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as exc:
        print(json.dumps({'error_type': type(exc).__name__,
                          'code': str(exc) if isinstance(exc, (ValueError, RuntimeError)) else 'PNG_WORKER_FAILED'}),
              file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
