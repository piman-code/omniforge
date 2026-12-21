"""Verified presentation-only positions in already committed results.

Whole structural sequences must agree. No word-first-match, OCR, conversion,
source edits, or inference of page/cell/display numbering.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import re

from . import convert as core, reading, document_worker, png_regions, png_ocr

VERSION = 'structural-locations-v1'
MAX_LOCATORS = 512
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
ID = re.compile(r'[a-f0-9]{32}')
FALLBACK = {
    'pdf': 'PDF 페이지/블록과 최종 읽기본문의 검증된 구간 대응이 없습니다. PDF 파일 페이지와 인쇄 쪽번호를 추정하지 않습니다.',
    'ppt': '구형 PPT 근거와 최종 읽기본문의 대응은 이번 위치 매핑에서 검증되지 않았습니다.',
    'xlsx': '시트/셀 근거와 최종 표시 표의 정확한 구간 대응이 검증되지 않았습니다.',
    'xls': '압축된 출력 격자를 원본 셀 주소로 취급하지 않습니다. 검증된 시트/본문 구간 대응이 없습니다.',
    'hwp': '보존 구조와 최종 읽기본문의 섹션/블록 대응이 검증되지 않았습니다.',
    'hwpx': '보존 구조와 최종 읽기본문의 섹션/블록 대응이 검증되지 않았습니다.'}


def plain_nodes(nodes):
    chunks, spans = [], []
    def visit(items):
        for node in items:
            if 'text' in node:
                chunks.append(node['text'])
            elif node['tag'] != 'img' and node.get('attrs', {}).get('class') != 'preview-unavailable':
                visit(node['children'])
                if node['tag'] in {'td', 'th'}:
                    chunks.append('\t')
                elif node['tag'] in reading.BLOCKS | {'li', 'tr', 'br'}:
                    chunks.append('\n')
    size = 0
    for node in nodes:
        before = len(chunks)
        visit([node])
        end = size + sum(len(x) for x in chunks[before:])
        spans.append((size, end))
        size = end
    raw = ''.join(chunks)
    left = len(raw) - len(raw.lstrip())
    return raw.strip(), [(max(0, a-left), max(0, min(len(raw.strip()), b-left))) for a,b in spans]


def plain(markdown):
    return plain_nodes(reading.render(markdown, {}, image_paths=set())['nodes'])[0]


def _signature(node):
    if 'text' in node:
        return ('text', node['text']) if node['text'].strip() else None
    if node['tag'] == 'img' or node.get('attrs', {}).get('class') == 'preview-unavailable':
        return None
    children = [v for n in node['children'] if (v := _signature(n)) is not None]
    attrs = {k:v for k,v in node.get('attrs', {}).items() if k not in {'id','href','src','title'}}
    return (node['tag'], attrs, children)


def _significant(nodes):
    return [(i, s) for i,n in enumerate(nodes) if (s := _signature(n)) is not None]


def _artifact(run, manifest, name):
    from .bundles import local_asset_path
    name = local_asset_path(name)
    entry = next((a for a in manifest.get('artifacts', []) if a['path'] == name), None)
    if entry is None:
        raise ValueError('LOCATOR_EVIDENCE_MISSING')
    path = core.safe_path(run/'results'/name, run/'results')
    if path.stat().st_size > MAX_EVIDENCE_BYTES:
        raise ValueError('LOCATOR_EVIDENCE_LIMIT')
    data = path.read_bytes()
    if len(data) > MAX_EVIDENCE_BYTES or hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError('LOCATOR_EVIDENCE_CHANGED')
    return data


def _json(run, manifest, name):
    return json.loads(_artifact(run, manifest, name))


def _proof(manifest, names):
    return [{'path': n, 'sha256': next(a['sha256'] for a in manifest['artifacts'] if a['path']==n)} for n in names]


def _mapping_fingerprint():
    from importlib.metadata import version
    files={n:core.digest(core.PROJECT/'omniforge'/n) for n in
           ('locators.py','reading.py','document_worker.py','png_regions.py','png_ocr.py')}
    files.update(markdown_it_version=version('markdown-it-py'),pillow_version=version('Pillow'))
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()


def _record(document_id, result_sha, structure_id, label, kind, evidence, body_range, source_range, *, fingerprint=None, **extra):
    fingerprint=fingerprint or _mapping_fingerprint()
    identifier = hashlib.sha256((VERSION+'\0'+fingerprint+'\0'+document_id+'\0'+result_sha+'\0'+structure_id).encode()).hexdigest()[:32]
    return {'id': identifier, 'document_id': document_id, 'result_sha256': result_sha, 'kind':kind,
            'structure_id':structure_id, 'label': label, 'body_range':list(body_range),
            'source_range':list(source_range), 'evidence':evidence, 'mapping_version':VERSION, 'mapping_fingerprint':fingerprint, **extra}


def _chunk_nodes(source, chunks):
    full = reading.render(source, {}, image_paths=set())['nodes']
    significant = _significant(full)
    assigned, cursor = [], 0
    for chunk in chunks:
        fragment = _significant(reading.render(chunk, {}, image_paths=set())['nodes'])
        if not fragment or [s for _,s in fragment] != [s for _,s in significant[cursor:cursor+len(fragment)]]:
            raise ValueError('LOCATOR_RENDER_SEQUENCE_MISMATCH')
        assigned.append([i for i,_ in significant[cursor:cursor+len(fragment)]])
        cursor += len(fragment)
    if cursor != len(significant):
        raise ValueError('LOCATOR_RENDER_SEQUENCE_MISMATCH')
    return full, assigned


def _slides(run, manifest, document_id, body, result_sha):
    data = _json(run, manifest, 'source.json')
    mapping = _json(run, manifest, 'slide-map.json')
    document, slides = data['document'], mapping['slides']
    if (not isinstance(slides, list) or not 1 <= len(slides) <= MAX_LOCATORS or
            mapping.get('order') != 'presentation_relationship_order' or slides != data.get('slides') or
            len(document['blocks']) > 10000 or document.get('notes')):
        raise ValueError('LOCATOR_SLIDE_STRUCTURE_UNSUPPORTED')
    assets = {}
    for a in document.get('assets', []):
        prefix = 'source_images/asset-'+str(a['id']).zfill(4)
        names = [v['path'] for v in manifest['artifacts'] if v['path'].startswith(prefix+'.')]
        if len(names) != 1:
            raise ValueError('LOCATOR_ASSET_AMBIGUOUS')
        assets[a['id']] = names[0]
    source = _artifact(run, manifest, 'source.md').decode()
    if document_worker.render_document(document, assets)[0] != source:
        raise ValueError('LOCATOR_CANONICAL_RENDER_MISMATCH')
    chunks, ranges, offset, block_cursor = [], [], 0, 0
    for ordinal, slide in enumerate(slides, 1):
        start, end = slide['block_start'], slide['block_end_exclusive']
        if (type(start) is not int or type(end) is not int or start!=block_cursor or end<=start or end>len(document['blocks']) or
                slide.get('ordinal') != ordinal or not re.fullmatch(r'ppt/slides/slide[0-9]+\.xml',slide.get('part',''))):
            raise ValueError('LOCATOR_SLIDE_RANGE_INVALID')
        blocks = document['blocks'][start:end]
        # These headings are generated by the saved slide-order adapter. Require
        # the complete canonical sequence, not a user heading/string coincidence.
        first = blocks[0]
        if first.get('kind')!='heading' or first.get('level')!=2 or first.get('content')!=[{'kind':'text','text':f'슬라이드 {ordinal}'}]:
            raise ValueError('LOCATOR_SLIDE_BOUNDARY_INVALID')
        chunk = document_worker.render_document({'blocks':blocks}, assets)[0]
        chunks.append(chunk)
        ranges.append([offset, offset+len(chunk)])
        offset += len(chunk)+1
        block_cursor=end
    if block_cursor!=len(document['blocks']) or '\n'.join(chunks)!=source:
        raise ValueError('LOCATOR_SLIDE_SEQUENCE_MISMATCH')
    nodes, assigned = _chunk_nodes(source,chunks)
    text, spans = plain_nodes(nodes)
    if text!=body:
        raise ValueError('LOCATOR_BODY_MISMATCH')
    proof = _proof(manifest,['source.md','source.json','slide-map.json'])
    fingerprint=_mapping_fingerprint()
    result=[]
    for slide, raw_range, indices in zip(slides,ranges,assigned):
        ordinal=slide['ordinal']
        # Do not derive display numbering from part names or other body numbers.
        displays=[v['stored_text'] for v in slide.get('source_display_numbers',[]) if
                  isinstance(v.get('stored_text'),str) and len(v['stored_text'])<=80 and
                  v.get('status')=='stored_text_preserved_as_inline_run' and not v['stored_text'].lstrip().startswith(('/', '~', '\\')) and
                  not re.search(r'[A-Za-z]:[\\/]',v['stored_text']) and not any(ord(c)<32 for c in v['stored_text'])]
        label=f'슬라이드 {ordinal} (제품 순서)'+(' · 원본 저장 표시 '+', '.join(displays) if displays else ' · 원본 표시번호 unknown')
        result.append(_record(document_id,result_sha,'slide:'+str(ordinal),label,'slide',proof,
                             [spans[indices[0]][0],spans[indices[-1]][1]],raw_range,
                             fingerprint=fingerprint, reading_nodes=indices, product_ordinal=ordinal, source_display_numbers=displays))
    return result


def _box(value, dimensions):
    if (not isinstance(value,list) or len(value)!=4 or any(type(x) not in {float,int} or not math.isfinite(x) for x in value) or
            not 0<=value[0]<value[2]<=dimensions[0] or not 0<=value[1]<value[3]<=dimensions[1]):
        raise ValueError('LOCATOR_COORDINATES_INVALID')
    return value


def _png(run, manifest, document_id, body, result_sha):
    from PIL import Image
    import io
    evidence=_json(run,manifest,'ocr-evidence.json')
    regions=_json(run,manifest,'ocr-regions.json')
    candidates=_json(run,manifest,'ocr-candidates.json')
    raw=_artifact(run,manifest,'ocr-text.txt').decode()
    if (candidates.get('selected')!='precise' or candidates.get('precise',{}).get('text')!=raw or
            candidates['precise'].get('status')!='succeeded' or evidence.get('status')!='succeeded' or
            not evidence.get('selection','').startswith('precise') or regions.get('selection')!=evidence['selection'] or
            regions.get('coordinate_space')!='oriented_source_pixels' or regions.get('original_coordinate_space')!='original_png_pixels'):
        raise ValueError('LOCATOR_SELECTED_OCR_UNVERIFIED')
    scale=regions['scale']
    if type(scale) not in {int,float} or scale not in {1,2} or candidates['precise'].get('scale')!=scale:
        raise ValueError('LOCATOR_OCR_SCALE_INVALID')
    orientation=evidence['orientation']['stored_exif']
    if type(orientation) is not int or orientation not in range(1,9):
        raise ValueError('LOCATOR_ORIENTATION_INVALID')
    original=evidence['original_dimensions'];display=evidence['processed_dimensions']
    if (not isinstance(original,list) or len(original)!=2 or any(type(n) is not int or not 1<=n<=16000 for n in original) or
            original[0]*original[1]>40000000 or display!=(original[::-1] if orientation>=5 else original)):
        raise ValueError('LOCATOR_DIMENSIONS_INVALID')
    original_bytes=_artifact(run,manifest,'source_images/original.png')
    if hashlib.sha256(original_bytes).hexdigest()!=evidence['source_sha256']:
        raise ValueError('LOCATOR_IMAGE_CHANGED')
    with Image.open(io.BytesIO(original_bytes)) as im:
        if im.format!='PNG' or im.n_frames!=1 or list(im.size)!=original or im.getexif().get(274,1)!=orientation:
            raise ValueError('LOCATOR_ORIENTATION_MISMATCH')
        transparent=im.mode in {'RGBA','LA'} or 'transparency' in im.info
    # Follow the producer's display-copy contract, not the presence of a file:
    # ordinary opaque EXIF1 PNGs display the exact preserved original bytes.
    display_path='source_images/display.png' if orientation!=1 or transparent else 'source_images/original.png'
    source=_artifact(run,manifest,'source.md').decode()
    if len(re.findall(r'!\[[^\]\r\n]*\]\('+re.escape(display_path)+r'\)',source))!=1:
        raise ValueError('LOCATOR_DISPLAY_MISMATCH')
    with Image.open(io.BytesIO(_artifact(run,manifest,display_path))) as im:
        if im.format!='PNG' or im.n_frames!=1 or list(im.size)!=display or im.getexif().get(274,1)!=1:
            raise ValueError('LOCATOR_DISPLAY_MISMATCH')
    engine_lines=png_regions.parse_tsv(_artifact(run,manifest,'extracted/ocr-precise.tsv').decode(),display,scale)
    records=regions['regions']
    lines=[(m.start(),m.end(),m.group()) for m in re.finditer(r'[^\r\n]+',raw) if m.group().strip()]
    if not 1<=len(lines)==len(records)==len(engine_lines)<=MAX_LOCATORS:
        raise ValueError('LOCATOR_OCR_LINE_SEQUENCE_MISMATCH')
    literal=png_ocr._literal_markdown(raw)
    # One complete escaped candidate range, never the first occurrence of a
    # keyword. Require its producer heading and all paragraphs in exact order.
    marker='## OCR 추출 텍스트\n\n'+literal
    if source.count(marker)!=1:
        raise ValueError('LOCATOR_OCR_SOURCE_MISMATCH')
    begin=source.index(marker)+len('## OCR 추출 텍스트\n\n')
    if body!=raw:
        raise ValueError('LOCATOR_BODY_MISMATCH')
    prefix, suffix=source[:begin],source[begin+len(literal):]
    full,assigned=_chunk_nodes(source,[prefix,literal,suffix])
    indices=assigned[1]
    if len(indices)!=len(lines) or any(full[i].get('tag')!='p' for i in indices):
        raise ValueError('LOCATOR_OCR_PARAGRAPH_MISMATCH')
    proof=_proof(manifest,['source.md','ocr-text.txt','ocr-evidence.json','ocr-candidates.json','ocr-regions.json',
                            'extracted/ocr-precise.tsv','source_images/original.png']+
                            ([display_path] if display_path!='source_images/original.png' else []))
    result=[]
    fingerprint=_mapping_fingerprint()
    # Escape expansion is cumulative over the original raw range, not a string
    # lookup; repeated equal numbers retain independent ordinals and boxes.
    escaped_offset=0; raw_cursor=0
    for ordinal,((start,end,text),rec,line,index) in enumerate(zip(lines,records,engine_lines,indices),1):
        box=_box(rec['oriented_box'],display);source_box=_box(rec['source_box'],original)
        expected_source=png_regions.source_box(box,original,orientation)
        if (rec.get('id')!=ordinal or rec.get('engine_line')!=line['engine_line'] or rec.get('crop') is not False or
                rec.get('text')!=line['text'] or box!=line['box'] or any(abs(a-b)>.001 for a,b in zip(source_box,expected_source)) or
                ''.join(text.split())!=''.join(rec['text'].split()) or
                reading._text(full[index]['children']).strip()!=text.strip()):
            raise ValueError('LOCATOR_OCR_LINE_SEQUENCE_MISMATCH')
        escaped_offset+=len(png_ocr._literal_markdown(raw[raw_cursor:start]))
        raw_start=begin+escaped_offset
        escaped_offset+=len(png_ocr._literal_markdown(raw[start:end]));raw_cursor=end
        result.append(_record(document_id,result_sha,'ocr-line:'+str(ordinal),f'OCR 영역 {ordinal} (선택 정밀 라인)',
                             'ocr_region',proof,[start,end],[raw_start,begin+escaped_offset],fingerprint=fingerprint,reading_nodes=[index],
                             engine_line=rec['engine_line'], image={'path':display_path,
                             'bbox':[box[0],box[1],box[2]-box[0],box[3]-box[1]],'size':display,'coordinate_system':'display',
                             'source_box':source_box,'exif_orientation':orientation,'scale':scale}))
    return result


def build(run, manifest, document_id, body):
    run=core.safe_path(Path(run),core.PROJECT)
    sha=core.digest(run/'results/manifest.json')
    fmt=(manifest.get('format_detection') or {}).get('detected_format',manifest.get('input_format'))
    mapping={'version':VERSION,'mapping_fingerprint':_mapping_fingerprint(),'result_sha256':sha,'locators':[], 'reason':FALLBACK.get(fmt,'이 형식의 검증된 위치 대응이 없습니다.')}
    try:
        if fmt=='pptx':
            mapping['locators']=_slides(run,manifest,document_id,body,sha)
        elif fmt=='png':
            from PIL import Image
            try:
                mapping['locators']=_png(run,manifest,document_id,body,sha)
            except Image.DecompressionBombError:
                raise ValueError('LOCATOR_DIMENSIONS_INVALID') from None
        if mapping['locators']:
            mapping['reason']=None
    except (OSError,ValueError,KeyError,TypeError,IndexError,RecursionError,AttributeError,OverflowError) as error:
        mapping['locators']=[]
        # Never expose exception payloads containing paths/body/private values.
        code=str(error) if isinstance(error,ValueError) and re.fullmatch(r'LOCATOR_[A-Z_]+',str(error)) else 'LOCATOR_EVIDENCE_UNVERIFIED'
        mapping['reason']=code+' · 검증된 구조/본문 대응이 없어 문서 전체로 연결합니다.'
    return mapping


def navigation(run, manifest, document_id, body, locator_id, *, profile, assets, image_paths, result_sha256):
    from . import bundles, obsidian_export
    bundles.validate_profile(profile)
    if not isinstance(locator_id,str) or not ID.fullmatch(locator_id):
        raise ValueError('LOCATOR_INVALID_ID')
    mapping=build(run,manifest,document_id,body)
    if result_sha256!=mapping['result_sha256']:
        raise ValueError('LOCATOR_RESULT_CHANGED')
    selected=next((x for x in mapping['locators'] if x['id']==locator_id),None)
    if selected is None:
        return {'status':'document_fallback','reason':mapping['reason'] or 'LOCATOR_NOT_FOUND','node_paths':[],'node_ranges':[]}
    source=_artifact(run,manifest,'source.md').decode()
    base=reading.render(source,assets,image_paths=image_paths)['nodes']
    preview=base
    shift=0;translation={i:i for i in selected['reading_nodes']}
    if profile=='obsidian':
        _,files,metadata=bundles.collect(run,profile='obsidian')
        markdown=files[metadata['reading_note']].decode()
        if markdown.startswith('---\n'):
            boundary=markdown.find('\n---\n',4)
            if boundary<0:
                raise ValueError('LOCATOR_PROFILE_RENDER_MISMATCH')
            markdown=markdown[boundary+5:]
        preview=reading.render(markdown,assets,image_paths=image_paths)['nodes']
        a=_significant(base);b=_significant(preview)
        target=[s for _,s in a]
        matches=[n for n in range(len(b)-len(a)+1) if [s for _,s in b[n:n+len(a)]]==target]
        if len(matches)!=1:
            return {'status':'document_fallback','reason':'LOCATOR_PROFILE_RENDER_MISMATCH','node_paths':[],'node_ranges':[]}
        translation={old:b[matches[0]+n][0] for n,(old,_) in enumerate(a)}
    result={'status':'located','reason':None,'label':selected['label'],'locator':selected,
            'node_paths':[[translation[i]] for i in selected['reading_nodes']], 'node_ranges':[], 'evidence':selected['evidence'],
            'render_nodes_sha256':hashlib.sha256(json.dumps(preview,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
    if 'image' in selected:
        if selected['image']['path'] not in image_paths:
            return {'status':'document_fallback','reason':'LOCATOR_DISPLAY_ASSET_UNAVAILABLE','node_paths':[],'node_ranges':[]}
        result['image']=selected['image']
    return result


def export_layer(mapping, source):
    """New display note only. Existing reading note/source/evidence stay exact."""
    markers={}
    for locator in mapping['locators']:
        start,end=locator['source_range']
        if not 0<=start<end<=len(source):
            raise ValueError('LOCATOR_EXPORT_RANGE_INVALID')
        markers.setdefault(start,[]).append(locator)
    output='# 위치로 읽기\n\n원본문의 표시층에 검증된 위치 제목만 추가했습니다. 숫자·내용 정확성 승인이 아닙니다.\n\n'
    cursor=0
    for start,items in sorted(markers.items()):
        output+=source[cursor:start]
        output+='\n\n'+''.join('### loc-'+x['id']+'\n\n' for x in items)
        cursor=start
    output+=source[cursor:]
    return output.encode()
