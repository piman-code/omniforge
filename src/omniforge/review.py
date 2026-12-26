"""Conservative presentation of saved evidence; never changes quality decisions."""
import json
import re
from .quality import localized_review
SCHEMA = 'omniforge.review-presentation.v1'

# Explanations name the observed signal, never promote it to a confirmed error.
REASON_GUIDANCE = {
    'text_difference': '추출 텍스트와 변환 본문에 차이가 관측됐습니다. 빠진 문장과 읽기 순서를 원본과 대조하세요.',
    'normalized_character_omission_signal': '문자 누락 신호가 있습니다. 빠진 본문·숫자·단위를 원본과 대조하세요.',
    'nonspace_unicode_omission_signal': '공백을 제외한 문자 누락 신호가 있습니다. 한글·숫자·기호가 빠졌는지 확인하세요.',
    'normalized_character_addition_signal': '문자 추가 신호가 있습니다. 중복 문장이나 반복된 숫자가 원본에도 있는지 확인하세요.',
    'word_occurrence_difference_signal': '단어의 출현 횟수가 다릅니다. 누락·중복을 원본과 대조하세요.',
    'text_corruption_indicator': '깨진 문자 또는 제어문자 신호가 있습니다. 해당 본문·수식은 원본에서 확인하세요.',
    'page_markers_mismatch': '페이지 구분이 원본 페이지 순서와 일치하지 않습니다. 페이지 경계와 누락을 확인하세요.',
    'page_without_extractable_text': '텍스트를 추출하지 못한 페이지가 있습니다. 이미지에만 남은 본문은 검색되지 않을 수 있습니다.',
    'structured_text_differs_from_markdown': '구조화된 추출 내용과 Markdown 본문이 다릅니다. 표·문단의 누락과 순서를 확인하세요.',
    'ocr_text_requires_original_comparison': 'OCR 한글·숫자·소수점·부호·단위는 원본 이미지와 대조하세요. OCR 성공은 내용 정확성 승인이 아닙니다.',
    'png_ocr_candidates_disagree_check_original_positions': 'OCR 후보끼리 값이 다릅니다. 후보 차이와 원본 위치에서 숫자·소수점을 확인하세요.',
    'png_precise_new_numeric_regions_are_unverified': '정밀 OCR에서 추가한 숫자 영역은 정확성이 미검증입니다. 원본 영역에서 값을 확인하세요.',
    'scanned_page_text_recognized_requires_original_comparison': '글자 정보가 없는 스캔본을 이 Mac 안에서 글자 인식(OCR)으로 읽었습니다. 숫자·이름·날짜·표를 원본과 대조하세요. 손글씨와 흐린 글씨는 빠지거나 다르게 읽혔을 수 있습니다.',
    'scanned_page_without_recognized_text': '글자를 인식하지 못한 쪽이 있습니다. 그 쪽의 내용은 원본에서 확인하세요.',
    'pdf_chunk_boundaries_require_original_review': '쪽을 나눠 변환한 뒤 합친 문서입니다. 나눈 경계에서 쪽을 넘는 표·문장이 끊겼을 수 있으니 경계 앞뒤 쪽을 원본과 대조하세요.',
    'formula_table_and_diagram_relationships_not_reconstructed': '수식·표·도형의 관계는 복원하지 않았습니다. 이미지와 원본 배치를 확인하세요.',
}


def assessment(quality=None):
    """Display the scope of completed comparisons without approving a document."""
    q = quality if isinstance(quality, dict) else {}
    dimensions = q.get('dimensions') if isinstance(q.get('dimensions'), dict) else {}
    saved = q.get('assessment') if isinstance(q.get('assessment'), dict) else {}
    result = {'body': 'unverified', 'structure': 'unverified', 'images': 'unverified', 'visual': 'unverified'}
    for key in result:
        allowed = {'checked', 'difference', 'unverified'} if key in ('body', 'structure') else {'file_checks_passed', 'unverified'} if key == 'images' else {'unverified'}
        if isinstance(saved.get(key), str) and saved.get(key) in allowed:
            result[key] = saved[key]
    def dimension(key):
        value = dimensions.get(key)
        return value if isinstance(value, dict) else {}
    if 'body' not in saved:
        body = dimension('text_integrity')
        order = dimension('reading_order')
        if body.get('status') in ('no_automatic_difference_detected', 'no_automatic_fragment_difference_detected'):
            result['body'] = 'checked'
        elif body.get('status') == 'difference_observed' or any(body.get(key, 0) for key in ('missing_normalized_character_occurrences', 'additional_normalized_character_occurrences', 'missing_word_occurrences', 'additional_word_occurrences')):
            result['body'] = 'difference'
        if order.get('status') == 'difference_observed':
            result['body'] = 'difference'
        if result['body'] == 'unverified' and q.get('status') in ('automatic_checks_passed', 'passed'):
            result['body'] = 'checked'
    if 'structure' not in saved:
        relationships = dimension('relationships')
        grid = relationships.get('grid_comparison', relationships.get('table_grid', {}))
        empty_only = isinstance(grid, dict) and grid.get('empty_structure_difference_only') is True
        if relationships.get('status') == 'difference_observed' and not empty_only:
            result['structure'] = 'difference'
        if isinstance(grid, dict) and grid.get('nonempty_cell_relationship_difference_tables', 0):
            result['structure'] = 'difference'
        if isinstance(grid, dict) and grid.get('rendered_grid_comparison') and grid['rendered_grid_comparison'].get('status') != 'matched':
            result['structure'] = 'difference'
        elif relationships.get('status') == 'source_grid_matches_output_ir':
            result['structure'] = 'checked'
        tables = relationships.get('tables', {})
        coordinates = relationships.get('pdf_cell_coordinates', {})
        if isinstance(tables, dict) and isinstance(coordinates, dict):
            differences = {'cell_relationship_mismatch', 'html_row_count_mismatch', 'html_cell_out_of_bounds', 'html_cell_overlap', 'html_grid_gap', 'html_table_count_difference', 'missing_html_table'}
            if coordinates.get('mismatching_cells') or any(isinstance(x, dict) and x.get('issue') in differences for x in tables.get('issues', [])):
                result['structure'] = 'difference'
            elif tables.get('status') == 'html_grid_checks_passed' and tables.get('tables_seen', 0) and coordinates.get('cells_checked', 0) and not any(x.get('cells_without_coordinates') for x in coordinates.get('tables', []) if isinstance(x, dict)):
                result['structure'] = 'checked'

    if 'images' not in saved and dimension('images').get('status') in ('file_checks_passed', 'decoded'):
        result['images'] = 'file_checks_passed'
    labels = {'body': {'checked': '본문 대조 통과', 'difference': '본문 차이 관측', 'unverified': '본문 확인 필요'},
              'structure': {'checked': '표 구조 대조 통과', 'difference': '구조 차이 관측', 'unverified': '구조 확인 필요'},
              'images': {'file_checks_passed': '이미지 파일 검사 통과', 'unverified': '이미지 대조 미검증'},
              'visual': {'unverified': '시각 대조 미검증'}}
    if dimension('text_integrity').get('status') == 'no_automatic_fragment_difference_detected':
        labels['body']['checked'] = '본문 조각 대조 통과'
    result['labels'] = {key: labels[key][value] for key, value in result.items() if key in labels}
    result['summary_label'] = result['labels']['body'] if result['body'] != 'unverified' else result['labels']['structure']
    if result['structure'] == 'difference':
        result['summary_label'] = '구조 차이 관측' if result['body'] != 'difference' else '본문·구조 차이 관측'
    result['quality_approved'] = False
    return result

def present(quality=None, processing=None, state='completed'):
    q = quality if isinstance(quality, dict) else {}
    d = q.get('dimensions') if isinstance(q.get('dimensions'), dict) else {}
    p = processing if isinstance(processing, dict) else {}
    reasons = [x for x in q.get('review_reasons', []) if isinstance(x,str)] if isinstance(q.get('review_reasons', []),list) else []
    labels={'unknown':'관측 근거 부족','not_verified':'미검증','needs_review':'검토 신호 있음','difference_observed':'차이 관측','no_automatic_difference_detected':'자동 차이 미관측 · 의미 미검증','no_automatic_fragment_difference_detected':'추출 조각 차이 미관측 · 의미 미검증','file_checks_passed':'파일 검사만 통과 · 표시/내용 미검증','decoded':'파일 디코딩 확인 · 내용 미검증','no_output_image_references':'출력 이미지 참조 없음 · 누락 여부 별도 확인','no_markdown_image_references':'Markdown 이미지 참조 없음 · 누락 여부 별도 확인'}
    display_assessment = assessment(q)
    observations = {}
    for key, label in [('text_integrity','본문'),('relationships','표·숫자 관계'),('images','수식·그림')]:
        v=d.get(key) if isinstance(d.get(key),dict) else {}
        status=v.get('status','unknown')
        status=status if isinstance(status,str) and re.fullmatch('[a-z_]{1,80}',status) else 'unknown'
        observations[key]={'label':label,'observed_status':status,'observed_label':labels.get(status,'관측 코드 있음 · 의미 미검증'), 'meaning_verified':False}
    ocr=d.get('ocr') if isinstance(d.get('ocr'),dict) else {}
    limits=p.get('support_limits',p.get('limitations',[]))
    if isinstance(limits,dict):
        allowed={'content','diagrams','evidence','formatting','formulas','images','ocr_success','tables','text','values','dates','numbers','styles','macros','formula_cache','merged_cells','coordinates','relationships'}
        limits=[str(k)+': '+str(v) for k,v in limits.items() if k in allowed and isinstance(v,(str,bool,int,float))]
    limits=[x for x in limits if isinstance(x,str)] if isinstance(limits,list) else []
    checks=[]
    checks.extend(dict.fromkeys(REASON_GUIDANCE[x] for x in reasons if x in REASON_GUIDANCE))
    boundaries=[row.get('last_page') for row in q.get('boundary_review',[]) if isinstance(row,dict)] if isinstance(q.get('boundary_review'),list) else []
    boundaries=[n for n in boundaries if type(n) is int and 0<n<=8192]
    if boundaries and 'pdf_chunk_boundaries_require_original_review' in reasons:
        shown=', '.join('%d~%d쪽'%(n,n+1) for n in boundaries[:20])
        checks.append('나눈 경계: '+shown+(' 외 %d곳'%(len(boundaries)-20) if len(boundaries)>20 else '')+'.')
    if reasons and not checks:checks.append('자동 검사에서 제한 또는 미검증 신호가 있습니다. 자세한 검사 코드와 원본을 확인하세요.')
    if isinstance(ocr.get('status'),str) and ocr.get('status') in {'failed','empty','timeout','unavailable'}:checks.append('OCR 텍스트가 없거나 불완전합니다. 이미지 보존을 OCR 성공으로 집계하지 않습니다.')
    if ocr:checks.append('OCR 검색 텍스트는 숫자·소수점·부호·단위를 원본 이미지와 대조하세요. confidence는 정답 확률이 아닙니다.')
    checks.append('표의 셀·병합·숫자 관계와 수식·그림의 의미는 원본 확인이 필요합니다.')
    checks.append('이미지 보존·링크 검사 성공은 내용 정확성이나 이미지 속 내용의 검색 가능성을 보장하지 않습니다.')
    reasons=[x if re.fullmatch('[A-Za-z0-9_]{1,100}',x) else 'nonpublic_or_unstructured_reason' for x in reasons[:32]]
    limits=[re.sub(r'(?:/(?:Users|home|private|tmp)/[^\s]+|~/[^\s]+|[A-Za-z]:[\\/][^\s]+)','[비공개 경로 제외]',x)[:500] for x in limits[:32]]
    location=localized_review(q.get('pages'),q.get('page_count'),q.get('output_page_markers'))
    localized=state=='completed' and location.get('available') is True and location.get('mapping_reliable') is True
    scope='원본 중심 확인' if ocr or reasons else '검토 범위 판단 근거 부족'
    if localized and location['affected_pages']:scope='문제 신호가 있는 페이지 우선 확인 · 공통 미검증 항목 유지'
    if display_assessment['body']=='checked':scope=display_assessment['labels']['body']+' · 구조와 시각 대조 범위 별도 표시'
    elif display_assessment['body']=='difference':scope='관측한 본문 차이 우선 확인'
    if state!='completed':scope='완료 본문 없음'
    quality_status=q.get('status','unknown')
    quality_status=quality_status if isinstance(quality_status,str) and quality_status in {'needs_review','automatic_checks_passed','passed','ok','preserved_needs_review','unknown'} else 'unknown'
    state=state if state in {'completed','failed','skipped','cancelled','waiting','running','result_changed','interrupted'} else 'unknown'
    return {'schema':SCHEMA,'processing_state':state,'quality_status':quality_status,
            'review_scope':scope,'location_scope':'page' if localized else 'document','localized_review':localized,'location_observations':location,
            'next_action':('표시된 페이지의 문제 신호를 먼저 대조하세요. 나머지 본문은 유지되며 의미·표·수식·그림은 별도 확인이 필요합니다.' if localized and location['affected_pages'] else display_assessment['labels']['body']+'했습니다. 구조 확인과 시각 대조는 표시된 미검증 범위를 확인하세요.' if display_assessment['body']=='checked' else '관측한 본문·구조 신호와 미검증 항목을 원본에 대조하세요.') if state=='completed' else '처리 상태를 확인하고 명시적으로 재시도하세요.',
            'assessment':display_assessment,'summary_label':display_assessment['summary_label'],
            'observations':observations,'important_guidance':checks,'detected_reasons':reasons,
            'format_limits':limits,'unverified':['본문 의미 정확성','표·수식·그림 관계','사용자 수용성','실제 Obsidian 표시'],
            'interpretation':'문자·ngram·순서 유사도는 추출 텍스트 비교 신호이며 의미 정확도가 아닙니다.',
            'quality_decision_changed':False}

def markdown(card):
    lines=['# 검토와 품질 안내','',f"처리 상태: {card['processing_state']} · 기존 품질 상태: {card['quality_status']}",'',f"검토 안내: {card['review_scope']}",'',card['next_action'],'']
    lines += ['- '+x for x in card['important_guidance']]
    location=card.get('location_observations',{})
    if card.get('localized_review') and location.get('locations'):
        lines+=['','## 위치별 확인 필요','', '| 페이지 | 관측 이유 |','| --- | --- |']
        for item in location['locations']:
            guidance=' '.join(REASON_GUIDANCE.get(code,'원본 대조가 필요한 관측 신호입니다.') for code in item['reason_codes'])
            lines.append('| '+str(item['page'])+' | '+guidance+' |')
        lines+=['',str(location['observed_page_count'])+'쪽 중 '+str(location['affected_page_count'])+'쪽에 위치별 신호가 있습니다. 나머지 '+str(len(location['pages_without_local_signal']))+'쪽 본문도 유지합니다. 자동 차이 미관측은 의미 정확성 승인이 아닙니다.']
    boundary='위치별 추출 신호와 공통 미검증 항목을 구분해 확인하세요.' if card.get('localized_review') else '위치가 확정되지 않아 문서 전체 확인이 필요합니다.'
    lines += ['', '## 검증 범위', '', '내용 정확성은 검증되지 않았습니다. '+boundary, '', card['interpretation'], '', '## 형식 공통 제한 · 실제 검출 코드와 구분', '']
    # Nontrusted evidence stays a JSON literal, not executable markup.
    lines += ['```json',json.dumps({'observations':card['observations'],'detected_reasons':card['detected_reasons'],'format_limits':card['format_limits'],'unverified':card['unverified']},ensure_ascii=False,indent=2),'```','']
    return '\n'.join(lines)
