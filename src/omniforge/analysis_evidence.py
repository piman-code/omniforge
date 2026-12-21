"""Exact snapshot excerpts and conservative review signals, never semantic approval.

Uses the existing member/document + display-text-offset evidence identity. The
model selects an ID; it cannot supply a quote or an arbitrary source path.
"""
import copy
import hashlib
import re
import unicodedata

VERSION='snapshot-sentence-v1'
CHECK_VERSION='claim-signals-v2'
LABELS={'fact':'모델이 추출한 사실 후보 — 원문 대조 필요','interpretation':'모델 해석','proposal':'제안','unknown':'미확인'}
SIGNALS={
 'FACT_PARAPHRASE_REVIEW':'원문 문장과 다른 표현입니다. 관계·대상·범위를 대조하세요.',
 'MULTIPLE_SOURCE_SENTENCES':'여러 원문 문장을 합쳤습니다. 조건·인과 관계를 대조하세요.',
 'NUMBER_OR_UNIT_MISMATCH':'해당 발췌의 숫자·단위와 주장 사이에 누락/차이가 있습니다.',
 'PERIOD_OR_SCOPE_OMITTED':'해당 발췌의 기간·확인 범위 표현이 주장에 없습니다.',
 'NEGATION_OR_UNKNOWN_OMITTED':'해당 발췌의 부정·미확인 표현이 주장에 없습니다.',
 'CONDITION_OMITTED':'해당 발췌의 조건 표현이 주장에 없습니다.',
 'CONDITION_JOIN_REVIEW':'여러 문장에 조건을 붙였습니다. 원문의 별개 문장을 연결했는지 확인하세요.',
 'NONFACT_MEANING_UNVERIFIED':'해석·제안·미확인의 의미는 자동 검증하지 않았습니다.'}

def digest(text):return hashlib.sha256(text.encode()).hexdigest()
def sentences(text):
    # Punctuation followed by whitespace: decimal points are not boundaries.
    cursor=0
    for m in re.finditer(r'(?<=[.!?。])(?=\s|$)|\n+',text):
        end=m.start() if m.group() else m.end()
        piece=text[cursor:end];left=len(piece)-len(piece.lstrip());right=len(piece.rstrip())
        if right>left:yield cursor+left,cursor+right
        cursor=m.end()
    piece=text[cursor:];left=len(piece)-len(piece.lstrip());right=len(piece.rstrip())
    if right>left:yield cursor+left,cursor+right

def materials(unit):
    result=[]
    for item in unit:
        for a,b in sentences(item['text']):
            x=copy.deepcopy(item);start=item['text_start']+a;end=item['text_start']+b
            key=str(item.get('member_id') or item.get('document_id'))+f':text-{start}-{end}'
            x.update(evidence_id=key,text=item['text'][a:b],text_start=start,text_end=end,
                     parent_evidence_id=item['evidence_id'])
            result.append(x)
    return result

def evidence_for(units,base):
    out={}
    for unit in units:
        for x in materials(unit):
            parent=base[x['parent_evidence_id']];e=copy.deepcopy(parent)
            e.update(text_start=x['text_start'],text_end=x['text_end'],text_sha256=digest(x['text']),
                     excerpt=x['text'],excerpt_sha256=digest(x['text']),mapping_version=VERSION,
                     parent_text_start=parent['text_start'],parent_text_end=parent['text_end'])
            if x['evidence_id'] in out and out[x['evidence_id']]!=e:raise ValueError('ANALYSIS_EVIDENCE_COLLISION')
            out[x['evidence_id']]=e
    return out

def verify(evidence,files,documents):
    from .document_collections import _plain
    from .bundles import local_asset_path
    by_member={str(d.get('member_id') or d.get('document_id')):d for d in documents}
    texts={}
    for key,e in evidence.items():
        member=str(e.get('member_id') or e.get('document_id'));d=by_member.get(member)
        if not d or e.get('source_manifest_sha256')!=d.get('source_manifest_sha256'):raise ValueError('ANALYSIS_EXCERPT_SOURCE_INVALID')
        for field in ('document_id','member_id','queue_id','job_id','reading_note','locator_relative'):
            if e.get(field)!=d.get(field):raise ValueError('ANALYSIS_EXCERPT_SOURCE_INVALID')
        target=e.get('reading_note')
        if target is not None and (local_asset_path(target)!=target or target not in files):raise ValueError('ANALYSIS_EXCERPT_LINK_INVALID')
        source=d['source_relative']
        if source not in texts:texts[source]=_plain(files[source].decode())
        text=texts[source];a=e.get('text_start');b=e.get('text_end');pa=e.get('parent_text_start');pb=e.get('parent_text_end')
        if any(type(n) is not int for n in (a,b,pa,pb)) or not 0<=pa<=a<b<=pb<=len(text):raise ValueError('ANALYSIS_EXCERPT_RANGE_INVALID')
        quote=text[a:b]
        if key!=member+f':text-{a}-{b}' or quote!=e.get('excerpt') or digest(quote)!=e.get('text_sha256') or digest(quote)!=e.get('excerpt_sha256') or e.get('mapping_version')!=VERSION:
            raise ValueError('ANALYSIS_EXCERPT_CHANGED')
    return evidence

def normalized(text):return unicodedata.normalize('NFKC',text)
def numbers(text):
    return re.findall(r'[-+]?\d+(?:[.,]\d+)*(?:\s*(?:만원|억원|원|명|개|년|월|일|%|kg|km|㎏|㎞|mg|mL|L|시간))?',normalized(text))
PROTECTED={
 'PERIOD_OR_SCOPE_OMITTED':r'다음\s*해|내년|장기|현재|이번\s*해|\d{4}년\s*\d{1,2}월|참여자|응답자|전체\s*학생|조사\s*대상|에게만',
 'NEGATION_OR_UNKNOWN_OMITTED':r'미확인|확인되지|하지\s*않|수\s*없|근거가\s*없|추가\s*확인|미실시|아직',
 'CONDITION_OMITTED':r'우천\s*시|비오는\s*날|비가\s*오면|경우에만|제외|단,|때에만'}
def review_claims(result,evidence):
    checks=[]
    for si,s in enumerate(result['sections']):
        for qi,q in enumerate(s['claims']):
            refs=[evidence[key] for key in q['evidence']];quotes=[e['excerpt'] for e in refs];signals=[]
            if q['kind']=='fact':
                if len(quotes)!=1:signals.append('MULTIPLE_SOURCE_SENTENCES')
                if quotes and q['text'] not in quotes:signals.append('FACT_PARAPHRASE_REVIEW')
                # This is a mismatch signal only. No matched numeric bag is called correct.
                source='\n'.join(quotes);claim=normalized(q['text']);source=normalized(source)
                if sorted(numbers(source))!=sorted(numbers(claim)):signals.append('NUMBER_OR_UNIT_MISMATCH')
                if len(quotes)>1 and re.search(r'우천\s*시|비오는\s*날|경우|일\s*때|하면',claim):signals.append('CONDITION_JOIN_REVIEW')
            else:signals.append('NONFACT_MEANING_UNVERIFIED')
            for code,pattern in PROTECTED.items():
                source=normalized('\n'.join(quotes));claim=normalized(q['text'])
                if any(token not in claim for token in re.findall(pattern,source)):signals.append(code)
            checks.append({'section':si,'claim':qi,'evidence':list(q['evidence']),'signals':signals,
                           'version':CHECK_VERSION,'meaning_verified':False})
    return checks

def preserve_part_facts(result,parts):
    """Integration is interpretation only; copied fact candidates retain IDs/text.

    No model sentence is corrected. This separate section shows the immutable
    original part outputs, including repeated text with different source IDs.
    """
    if any(q['kind']=='fact' for s in result['sections'] for q in s['claims']):raise ValueError('ANALYSIS_INTEGRATION_FACT_REWRITE')
    facts=[copy.deepcopy(q) for p in parts for s in p['result']['sections'] for q in s['claims'] if q['kind']=='fact']
    if len(facts)+sum(len(s['claims']) for s in result['sections'])>60:raise ValueError('ANALYSIS_INTEGRATION_FACT_LIMIT')
    if facts:
        sections=[{'heading':f'모델이 선택한 원문 사실 후보 {i//16+1}','claims':facts[i:i+16]} for i in range(0,len(facts),16)]
        if len(sections)+len(result['sections'])>8:raise ValueError('ANALYSIS_INTEGRATION_FACT_LIMIT')
        result={**result,'sections':sections+result['sections']}
    return result
