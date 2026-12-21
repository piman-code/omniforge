"""Explicit derived review; immutable model output and old scope contracts stay intact."""
import copy
import io
import json
import re
import zipfile
from . import analysis as a, analysis_scope as g, analysis_evidence as grounding, bundles

VERSION = 'analysis-review-addendum-v1'
MAX_CONTEXT = 60
MAX_BYTES = 256000

def period_keys(text):
    text = g.n(text)
    return sorted(set(g.periods(text)) | {re.sub(r'\s+', '', x) for x in re.findall(r'\d{4}년\s*\d{1,2}월(?:\s*\d{1,2}일)?', text)})

def cost_clauses(text):
    """Carry an explicit date only through a contiguous comma/AND cost list."""
    carry=[];out=[]
    for part in re.split(r'([,;\n]|(?<!\d)[.!?](?:\s+|$)|이고|이며)',g.n(text)):
        if part in (';', '\n') or re.fullmatch(r'[.!?]\s*',part):carry=[];continue
        local=period_keys(part)
        if local:carry=local
        costs=set(g.items(part))-{'equipment'}
        if costs:out.append({'items':costs,'periods':carry[:],'bindings':g.bindings(part)})
    return out

def missing_cost_periods(claim,source):
    requested=cost_clauses(claim);missing=set()
    for quoted in cost_clauses(source):
        for shown in requested:
            shared=quoted['items'] & shown['items']
            if not shared:continue
            nums=[x for x in shown['bindings'] if x['item'] in shared]
            if nums and not any(x['value']==y['value'] and x['unit']==y['unit'] and y['item'] in shared for x in nums for y in quoted['bindings']):continue
            if shown['periods']:
                # Other explicit periods may refer to another cost in the same
                # source. Ambiguous relative/calendar paraphrases stay review.
                continue
            missing.update(quoted['periods'])
    return sorted(missing)

def changed_cost_dates(claim,source):
    differences=[]
    # A repeated amount may occur in several periods. Do not cross-match a
    # correctly dated clause against every other occurrence of that amount.
    candidates=[]
    for quoted in cost_clauses(source):
        for shown in cost_clauses(claim):
            shared=quoted['items'] & shown['items']
            if not shared:continue
            nums=[x for x in shown['bindings'] if x['item'] in shared]
            if nums and not any(x['value']==y['value'] and x['unit']==y['unit'] and y['item'] in shared for x in nums for y in quoted['bindings']):continue
            old={x for x in quoted['periods'] if x[0].isdigit()};new={x for x in shown['periods'] if x[0].isdigit()}
            if old and new:candidates.append((quoted,shown,old,new,shared))
    for quoted,shown,old,new,shared in candidates:
        supported=any(not before.isdisjoint(after) and (q == quoted or s == shown) for q,s,before,after,_ in candidates)
        if old.isdisjoint(new) and not supported:differences.append({'source':sorted(old),'claim':sorted(new),'items':sorted(shared)})
    return differences

def review(result, evidence, input_sha256):
    """No inferred citations: limitation context is explicitly for manual comparison."""
    if not isinstance(input_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', input_sha256):
        raise ValueError('ANALYSIS_REVIEW_INPUT_INVALID')
    base = g.review(result, evidence)
    claims = copy.deepcopy(base['claims'])
    for item in claims:
        q = result['sections'][item['section']]['claims'][item['claim']]
        question=q['kind']=='proposal' and bool(re.search(r'확인하|확인할|확인해|검토하|질문|여부',q['text']))
        if item['status'] == 'source_candidate' or question or not (set(g.items(g.n(q['text'])))-{'equipment'}):
            continue
        missing = [{'id': key, 'periods': missing_cost_periods(q['text'],evidence[key]['excerpt'])} for key in q['evidence']]
        missing = [x for x in missing if x['periods']]
        if missing:
            item['status'] = 'held'
            item['reasons'].append({'code': 'COST_PERIOD_OMITTED', 'reason': '비용 의역에 인용 근거의 기준 기간이 보존되지 않음',
                                   'evidence': [x['id'] for x in missing],
                                   'detail': '본문에 없는 기간을 자동 추가하지 않습니다. 문서별 항목·기간을 대조하세요: ' +
                                             '; '.join(x['id'] + ' — ' + ', '.join(x['periods']) for x in missing)})
        changed=[{'id':key,'differences':changed_cost_dates(q['text'],evidence[key]['excerpt'])} for key in q['evidence']]
        changed=[x for x in changed if x['differences']]
        if changed:
            item['status']='held'
            item['reasons'].append({'code':'COST_DATE_CHANGED','reason':'같은 국소 비용 항목의 명시 기준 시점이 다름',
                                   'evidence':[x['id'] for x in changed],'detail':json.dumps(changed,ensure_ascii=False)})
        ambiguous=[key for key in q['evidence'] if len({tuple(x['periods']) for x in cost_clauses(evidence[key]['excerpt']) if x['items'] & (set(g.items(g.n(q['text'])))-{'equipment'})})>1]
        if ambiguous:item['reasons'].append({'code':'COST_PERIOD_RELATION_REVIEW','reason':'복수 기간 비용의 항목별 대응은 수동 대조 필요','evidence':ambiguous,'detail':'같은 금액·항목이 여러 기간에 반복될 수 있습니다. 날짜 일치만으로 대상·기간 관계를 승인하지 않습니다.'})
    limitations = []
    for index, text in enumerate(result.get('limitations', [])):
        # Context selection is lexical only, never a claim-support decision.
        terms = set(g.items(g.n(text)))
        cost_context='비용' in text
        related = [(k, e) for k, e in evidence.items() if terms & set(g.items(g.n(e['excerpt']))) or
                   (cost_context and (g.items(g.n(e['excerpt'])) or '비용' in e['excerpt']))]
        context = [{'id': key, 'member_id': e.get('member_id') or e.get('document_id'),
                    'source_sha256': e.get('source_manifest_sha256'), 'text_start': e.get('text_start'), 'text_end': e.get('text_end'),
                    'excerpt_sha256': g.digest(e['excerpt']), 'periods': period_keys(e['excerpt']), 'items': g.items(g.n(e['excerpt'])),
                    'role': 'manual_comparison_context_not_citation'} for key, e in related[:MAX_CONTEXT]]
        limitations.append({'id': f'limitation-{index+1:04}', 'index': index, 'text_sha256': g.digest(text),
                            'status': 'manual_review', 'meaning_verified': False, 'citation_ids': [],
                            'comparison_context': context, 'omitted_context_count': max(0, len(related)-MAX_CONTEXT),
                            'reason': '인용 없는 모델 한계문장입니다. 대상·항목·기간을 문서별로 수동 대조하세요. 아래는 어휘상 관련된 후보 맥락이며 이 문장의 근거로 자동 인정하지 않습니다.'})
    value = {'version': VERSION, 'base_scope_version': base['version'], 'input_sha256': input_sha256,
             'result_sha256': a.sha(a.encoded(result)), 'meaning_verified': False, 'claims': claims, 'limitations': limitations,
             'counts': {s: sum(q['status'] == s for q in claims) for s in ('source_candidate','review','held')},
             'manual_limitations': len(limitations)}
    if len(a.encoded(value)) > MAX_BYTES:
        raise ValueError('ANALYSIS_REVIEW_OUTPUT_LIMIT')
    return value

def derive_files(root, key):
    value, evidence, _ = a.result(root, key)
    original = a.export_files(root, key)  # Includes a second capture/commit check.
    if json.loads(original['RESULT.json']) != value:
        raise ValueError('ANALYSIS_RESULT_CHANGED')
    if any('excerpt' not in e for e in evidence.values()):
        raise ValueError('ANALYSIS_REVIEW_REQUIRES_SNAPSHOT_EXCERPTS')
    files = {}
    with zipfile.ZipFile(io.BytesIO(original['bundle.zip'])) as z:
        infos = z.infolist()
        if len(infos) > 10000 or sum(x.file_size for x in infos) > 256*1024*1024:
            raise ValueError('ANALYSIS_REVIEW_ARCHIVE_LIMIT')
        prefix = None
        for info in infos:
            parts = info.filename.split('/', 1)
            if len(parts) != 2 or info.is_dir() or info.flag_bits & 1 or (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('ANALYSIS_REVIEW_ARCHIVE_INVALID')
            bundles.local_asset_path(parts[0])
            if prefix is None: prefix = parts[0]
            if parts[0] != prefix: raise ValueError('ANALYSIS_REVIEW_ARCHIVE_INVALID')
            name = bundles.local_asset_path(parts[1])
            if name in files: raise ValueError('ANALYSIS_REVIEW_ARCHIVE_INVALID')
            files[name] = z.read(info)
    if set(files) & {'result.original.md','REVIEW-ADDENDUM.json','DERIVATION.json','commit.json','bundle.zip'}:
        raise ValueError('ANALYSIS_REVIEW_DERIVED_INPUT_REJECTED')
    for name in ('result.md','RESULT.json','EVIDENCE.json'):
        if files.get(name) != original[name]: raise ValueError('ANALYSIS_RESULT_CHANGED')
    if 'SCOPE-REVIEW.json' in original: files['SCOPE-REVIEW.json'] = original['SCOPE-REVIEW.json']
    snapshot_bytes=(a._folder(root,key)/'snapshot.zip').read_bytes()
    if a.sha(snapshot_bytes)!=value['snapshot_sha256']:raise ValueError('ANALYSIS_SNAPSHOT_CHANGED')
    snapshot,_,documents=a.read_files(snapshot_bytes)
    grounding.verify(evidence,snapshot,documents)
    mapping=[{k:d.get(k) for k in ('document_id','member_id','queue_id','job_id','reading_note','locator_relative','source_manifest_sha256','source_relative')} for d in documents]
    supplement = review(value['result'], evidence, value['input_sha256'])
    files['result.original.md'] = original['result.md']
    presentation = {**value, 'scope_review': {**value.get('scope_review', {}), 'claims': supplement['claims']}, 'review_addendum': supplement}
    files['result.md'] = a.result_markdown(value['result'], presentation, evidence).encode()
    files['REVIEW-ADDENDUM.json'] = a.encoded(supplement)
    files['DERIVATION.json'] = a.encoded({'version': VERSION, 'analysis_id': key, 'input_sha256': value['input_sha256'],
        'original_files_sha256': {n:a.sha(b) for n,b in original.items()}, 'snapshot_document_mapping':mapping,
        'derived_files_sha256': {n:a.sha(b) for n,b in files.items()},
        'original_model_result_changed': False, 'new_model_calls': 0, 'meaning_verified': False})
    _, archive = bundles._archive_files('analysis-review-'+key, files)
    files['bundle.zip'] = archive
    files['commit.json'] = a.encoded({n:a.sha(b) for n,b in files.items()})
    verify_files(files)
    return files

def verify_files(files):
    """Checks derived bytes and mapping; hashes are not semantic approval/signatures."""
    if len(files)>10002 or sum(map(len, files.values()))>512*1024*1024:
        raise ValueError('ANALYSIS_REVIEW_OUTPUT_LIMIT')
    for name in files: bundles.local_asset_path(name)
    receipt = json.loads(files['commit.json'])
    if set(receipt) != set(files)-{'commit.json'} or any(receipt[n] != a.sha(files[n]) for n in receipt):
        raise ValueError('ANALYSIS_REVIEW_CHANGED')
    derived = json.loads(files['DERIVATION.json'])
    if derived['version'] != VERSION or any(files.get(n) is None or a.sha(files[n]) != h for n,h in derived['derived_files_sha256'].items()):
        raise ValueError('ANALYSIS_REVIEW_CHANGED')
    value = json.loads(files['RESULT.json']); evidence = json.loads(files['EVIDENCE.json'])
    for name in ('RESULT.json','EVIDENCE.json','SCOPE-REVIEW.json'):
        if name in derived['original_files_sha256'] and a.sha(files[name])!=derived['original_files_sha256'][name]:raise ValueError('ANALYSIS_REVIEW_CHANGED')
    if a.sha(files['result.original.md'])!=derived['original_files_sha256']['result.md']:raise ValueError('ANALYSIS_REVIEW_CHANGED')
    a.validate_result(value['result'],set(evidence),require_grounded=value.get('template_version')==a.TEMPLATE)
    grounding.verify(evidence,files,derived['snapshot_document_mapping'])
    supplement=review(value['result'],evidence,value['input_sha256'])
    if json.loads(files['REVIEW-ADDENDUM.json']) != supplement:
        raise ValueError('ANALYSIS_REVIEW_CHANGED')
    presentation={**value,'scope_review':{**value.get('scope_review',{}),'claims':supplement['claims']},'review_addendum':supplement}
    if files['result.md']!=a.result_markdown(value['result'],presentation,evidence).encode():raise ValueError('ANALYSIS_REVIEW_CHANGED')
    if value.get('scope_review') and json.loads(files['SCOPE-REVIEW.json']) != value['scope_review']:
        raise ValueError('ANALYSIS_REVIEW_CHANGED')
    # Ensure the exact archive delivered to a reader contains the verified files.
    expected={n:b for n,b in files.items() if n not in ('bundle.zip','commit.json')}
    with zipfile.ZipFile(io.BytesIO(files['bundle.zip'])) as z:
        names=z.namelist()
        if len(names)!=len(set(names)) or len(names)!=len(expected) or sum(x.file_size for x in z.infolist())>256*1024*1024:raise ValueError('ANALYSIS_REVIEW_CHANGED')
        prefix=None;contents={}
        for info in z.infolist():
            parts=info.filename.split('/',1)
            if len(parts)!=2 or info.is_dir() or info.flag_bits&1 or (info.external_attr>>16)&0o170000==0o120000:raise ValueError('ANALYSIS_REVIEW_CHANGED')
            bundles.local_asset_path(parts[0]);name=bundles.local_asset_path(parts[1])
            if prefix is None:prefix=parts[0]
            if prefix!=parts[0] or name in contents:raise ValueError('ANALYSIS_REVIEW_CHANGED')
            contents[name]=z.read(info)
        if contents!=expected:raise ValueError('ANALYSIS_REVIEW_CHANGED')
    return True
