"""Bounded synthetic retrieval comparison. No model, network or product mutation.

Uses the unchanged common display renderer and AND catalog search. A fixture
commit is an integrity receipt, not a signature or a source-accuracy approval.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import re
import resource
import sys
import time
import unicodedata
import zipfile

from . import document_collections as c, locators

SCHEMA = 'omniforge.retrieval-trial.v1'
VERSION = 'synthetic-keyword-baseline-v1'
MAX_QUERIES = 40
MAX_RECORD = 16 * 1024 * 1024
ID = re.compile(r'[a-f0-9]{32}')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _file(root, relative):
    if (not isinstance(relative, str) or '\\' in relative or '\x00' in relative or
            relative.startswith('/') or any(p in ('', '.', '..') for p in relative.split('/'))):
        raise ValueError('TRIAL_UNSAFE_PATH')
    root = Path(root)
    if root.is_symlink():
        raise ValueError('TRIAL_UNSAFE_PATH')
    cursor = root
    for part in relative.split('/'):
        cursor /= part
        if cursor.is_symlink():
            raise ValueError('TRIAL_UNSAFE_PATH')
    if not cursor.resolve().is_relative_to(root.resolve()):
        raise ValueError('TRIAL_UNSAFE_PATH')
    return cursor


def _read(root, relative, maximum=MAX_RECORD):
    p = _file(root, relative)
    if p.stat().st_size > maximum:
        raise ValueError('TRIAL_SIZE_LIMIT')
    data = p.read_bytes()
    if len(data) > maximum:
        raise ValueError('TRIAL_SIZE_LIMIT')
    return data


def _new(root):
    root = Path(root)
    if any(p.is_symlink() for p in [root, *root.parents]):
        raise ValueError('TRIAL_UNSAFE_PATH')
    root.mkdir()  # Parent must exist; immutable exclusive new destination.
    return root


def _write(root, relative, data):
    p = _file(root, relative)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('xb') as f:
        f.write(data)


def implementation():
    from importlib.metadata import version
    return {'search_version': c.INDEX_VERSION, 'locator_version': locators.VERSION,
            'trial_version': VERSION, 'markdown_it_version': version('markdown-it-py'),
            'files': {name: sha((Path(__file__).parent / name).read_bytes()) for name in
                      ('retrieval_trial.py', 'document_collections.py', 'locators.py', 'reading.py')}}


def create_fixtures(destination):
    """Fixed non-sensitive corpus and held-apart evaluation answers, no discovery."""
    root = _new(destination)
    docs, queries = [], []

    def document(title, body, *, filename=None, canonical=False, record_state='history'):
        identifier = sha(('synthetic-retrieval-v1-' + str(len(docs)+1)).encode())[:32]
        source = '# ' + title + '\n\n' + body + '\n'
        display = locators.plain(source)
        source_path, display_path = f'documents/{identifier}/source.md', f'documents/{identifier}/display.txt'
        _write(root, source_path, source.encode())
        _write(root, display_path, display.encode())
        docs.append({'document_id': identifier, 'title': title,
            'original_filename': filename or title + '.md', 'source_path': source_path,
            'display_path': display_path, 'source_sha256': sha(source.encode()),
            'display_sha256': sha(display.encode()), 'detected_format': 'synthetic-markdown',
            'conversion_state': 'completed', 'quality_status': 'synthetic_unverified',
            'canonical': canonical, 'record_state': record_state,
            'source_revision': 'synthetic-2026-10-07-v1', 'synthetic': True})
        return identifier

    topics = [
        ('우천 활동', '우천 시 야외 프로그램을 중단하고 실내에서 대기한다.', '비 오면 바깥 활동 멈춤'),
        ('다음 해 비용', '다음 해 월 유지비는 아직 미확인이다. 현재 월 유지비는 20만원이다.', '내년 운영 돈 얼마'),
        ('응답 집단', '응답자 20명 중 10명이 동의했다. 전체 대상에게 일반화할 수 없다.', '설문 일부 대답 전체 적용'),
        ('빈 교실', '안전 점검 완료 AND 교실이 비어 있을 때에만 활동한다.', '안전 끝나고 아무도 없는 방'),
        ('장비 대여', '장비 수량은 20개이고 임대 비용은 월 20만원이다.', '기기 빌리는 개수 가격'),
        ('설문 부정', '설문은 실시하지 않았다. 추후 실시를 제안한다.', '조사 안 했는지'),
        ('실내 예외', '실내에서도 대피 경보 시 활동을 중단한다.', '방 안 비상 알람 멈춰야'),
        ('기록 보존', '원문을 보존하며 수정 결과는 별도 사본으로 저장한다.', '원래 파일 안 덮기'),
        ('자산 이동', '노트와 이미지 폴더를 함께 옮겨야 상대 링크가 연결된다.', '그림 안 깨지게 가져가기'),
        ('검색 경계', '이미지 내부의 미추출 문장은 키워드 검색 대상이 아니다.', '사진 안 글 검색 안됨'),
        ('선정자 수', '전체 100명 중 선정자는 20명, 응답자는 10명이다.', '뽑힌 인원 답한 인원'),
        ('기간 구분', '현재 설치비와 장기 총비용은 서로 다른 항목이다.', '처음 쓰는 돈 나중 돈 구별'),
        ('자료 제한', '표와 수식은 원본 대조가 필요하다. 의미 정확성 승인이 아니다.', '계산식 확인 어떻게'),
        ('인터넷 차단', '네트워크 없이 본문을 찾는 로컬 검색이다.', '오프라인 내용 찾기'),
        ('출력 충돌', '동명 결과가 있으면 새로운 폴더에 저장한다.', '같은 이름 파일 덮어쓰기 방지'),
        ('우천 안내', '우천 시 활동 중단. 별도 설문은 내일 실시한다.', '우천 활동'),
        ('예산 기준', '2026년 현재 예산은 20만원이다. 설치비는 이 예산에 포함된다.', '현재 예산'),
        ('반복 수치', '첫 표는 20.5 kg, 둘째 표도 20.5 kg이다.', '20.5'),
        ('소수와 부호', '측정값은 -3.25 kg, 비율은 12.5%이다.', '-3.25 kg'),
        ('기간 한정', '다음 해 월 유지비는 20만원으로 제안되었으며 확정되지 않았다.', '다음 해 월 유지비'),
        ('공백 Unicode', '😀 한글 １２３ Straße. 표시 텍스트는 바꾸지 않는다.', '한글 123 strasse'),
        ('표 표시', '<table><tr><td>표셀</td><td>20만원</td></tr></table>', '표셀 20만원'),
        ('코드 자료', '```text\n<script>literal-marker</script> javascript:alert(1)\n```', 'literal-marker'),
        ('내보내기 경고', '품질 경고는 유지한다. 이미지 보존은 의미 정확성 증명이 아니다.', '품질 경고'),
        ('순서 유지', '슬라이드 순서를 유지하고 원본 표시번호는 모르면 unknown이다.', '슬라이드 순서'),
    ]
    for number, (title, body, query) in enumerate(topics, 1):
        relevant = document(title, body, canonical=True, record_state='approved_current')
        document(title + ' 과거 반례', '다른 대상과 기간의 기록이다. '+ title +' 항목은 여기서 실행하지 않았다.')
        queries.append({'id': f'Q{number:02}', 'category': 'paraphrase', 'query': query,
            'relevant_document_ids': [relevant], 'canonical_only': False,
            'reason': '고정 합성 문장의 의미/대상/기간을 대조하는 정답. 검색 모델 입력과 분리.'})
    for n in range(5):
        name = f'정확 파일명 DOC-{n+1:03} 한글 공백.md'
        relevant = document('동명 제목', f'독립 출처의 문서 {n+1}.', filename=name)
        queries.append({'id': f'Q{26+n:02}', 'category': 'exact', 'kind': 'filename', 'query': name,
                        'relevant_document_ids': [relevant], 'canonical_only': False})
    for n in range(5):
        relevant = document('식별자 검색 기준', f'선택 범위 안의 서로 다른 출처 기록 {n+1}.')
        queries.append({'id': f'Q{31+n:02}', 'category': 'exact', 'kind': 'document_id', 'query': relevant,
                        'relevant_document_ids': [relevant], 'canonical_only': False})
    for n in range(5):
        relevant = document(f'정본 {n+1}', f'정본공통{n+1} 현재 승인된 기록.', canonical=True,
                            record_state='approved_current')
        document(f'정본 {n+1} 과거', f'정본공통{n+1} 이전 기록.', record_state='history')
        document(f'정본 {n+1} 초안', f'정본공통{n+1} 미승인 초안.', record_state='draft')
        queries.append({'id': f'Q{36+n:02}', 'category': 'canonical', 'query': f'정본공통{n+1}',
                        'relevant_document_ids': [relevant], 'canonical_only': True,
                        'reason': '정본 여부는 명시 metadata 필터이며 검색 유사도로 판단하지 않음.'})
    manifest = {'schema': SCHEMA, 'fixture_version': 'retrieval-fixtures-v2', 'synthetic': True,
                'documents': docs, 'implementation': implementation()}
    data, answers = encoded(manifest), encoded(queries)
    _write(root, 'CORPUS.json', data)
    _write(root, 'EVALUATION-ONLY.json', answers)
    _write(root, 'COMMITTED.json', encoded({'schema': SCHEMA, 'corpus_sha256': sha(data),
                                           'evaluation_sha256': sha(answers)}))
    return root


def load_corpus(root):
    receipt = json.loads(_read(root, 'COMMITTED.json', 65536))
    raw = _read(root, 'CORPUS.json')
    if receipt.get('schema') != SCHEMA or sha(raw) != receipt.get('corpus_sha256'):
        raise ValueError('TRIAL_MANIFEST_CHANGED')
    data = json.loads(raw)
    if (data.get('schema') != SCHEMA or data.get('synthetic') is not True or
            not isinstance(data.get('documents'), list) or not 1 <= len(data['documents']) <= c.MAX_DOCUMENTS):
        raise ValueError('TRIAL_CORPUS_LIMIT')
    if data.get('implementation') != implementation():
        raise ValueError('TRIAL_IMPLEMENTATION_CHANGED')
    identifiers = set()
    for doc in data['documents']:
        identifier = doc.get('document_id')
        if not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in identifiers:
            raise ValueError('TRIAL_DOCUMENT_ID')
        identifiers.add(identifier)
        for field, filename in [('source_path', 'source.md'), ('display_path', 'display.txt')]:
            if doc.get(field) != f'documents/{identifier}/{filename}':
                raise ValueError('TRIAL_UNSAFE_PATH')
        for field in ('title', 'original_filename'):
            value = doc.get(field)
            if (not isinstance(value, str) or not value or len(value) > 200 or
                    any(unicodedata.category(x) == 'Cc' for x in value)):
                raise ValueError('TRIAL_METADATA_LIMIT')
        if doc.get('synthetic') is not True or type(doc.get('canonical')) is not bool:
            raise ValueError('TRIAL_METADATA_INVALID')
    return data


def load_questions(root):
    data = load_corpus(root)
    receipt = json.loads(_read(root, 'COMMITTED.json', 65536))
    raw = _read(root, 'EVALUATION-ONLY.json')
    if sha(raw) != receipt['evaluation_sha256']:
        raise ValueError('TRIAL_EVALUATION_CHANGED')
    queries = json.loads(raw)
    ids = {d['document_id'] for d in data['documents']}
    if (not isinstance(queries, list) or not 1 <= len(queries) <= MAX_QUERIES or
            len({q['id'] for q in queries}) != len(queries)):
        raise ValueError('TRIAL_QUERY_LIMIT')
    for q in queries:
        if (not isinstance(q.get('query'), str) or len(q['query']) > c.MAX_QUERY or
                not isinstance(q.get('relevant_document_ids'), list) or
                not q['relevant_document_ids'] or not set(q['relevant_document_ids']) <= ids or
                type(q.get('canonical_only')) is not bool):
            raise ValueError('TRIAL_EVALUATION_INVALID')
    return queries


def _snapshot(root):
    corpus = load_corpus(root)
    entries, bodies, sources, invalid, total = [], {}, {}, [], 0
    for doc in corpus['documents']:
        try:
            source = _read(root, doc['source_path'], c.MAX_BODY_BYTES)
            display = _read(root, doc['display_path'], c.MAX_BODY_BYTES)
            if sha(source) != doc['source_sha256'] or sha(display) != doc['display_sha256']:
                raise ValueError('TRIAL_ARTIFACT_CHANGED')
            body = display.decode()
            if locators.plain(source.decode()) != body:
                raise ValueError('TRIAL_DISPLAY_MISMATCH')
            total += len(display)
            if total > c.MAX_TOTAL_BODY_BYTES:
                raise ValueError('TRIAL_TOTAL_BODY_LIMIT')
        except FileNotFoundError:
            invalid.append({'document_id': doc['document_id'], 'state': 'unavailable', 'reason': 'TRIAL_ARTIFACT_MISSING'})
            continue
        except (ValueError, UnicodeError) as error:
            if str(error) in ('TRIAL_SIZE_LIMIT', 'TRIAL_TOTAL_BODY_LIMIT'):
                raise
            invalid.append({'document_id': doc['document_id'], 'state': 'stale', 'reason': str(error)})
            continue
        entries.append({**doc, 'index_state': 'indexed',
                        'location_reason': '합성 Markdown: 물리 페이지/셀 근거 없음. 표시 텍스트 구간만 제공.'})
        bodies[doc['document_id']] = body
        sources[doc['document_id']] = {'locator_map': {'locators': [], 'reason': entries[-1]['location_reason']}}
    return corpus, entries, bodies, sources, invalid


def search(root, query, *, canonical_only=False, limit=50):
    if type(canonical_only) is not bool:
        raise ValueError('TRIAL_FILTER_INVALID')
    corpus, entries, bodies, sources, invalid = _snapshot(root)
    if canonical_only:
        entries = [d for d in entries if d['canonical']]
    result = c.search_catalog({'id': 'synthetic-trial', 'state': 'ready', 'documents': entries},
                              sources, bodies, query, limit=limit)
    terms = c._normalized(query).split()
    for hit in result['results']:
        body = bodies[hit['document_id']]
        _, _, ranges = c._excerpt(body, terms)
        start = max(0, (ranges[0][0] if ranges else 0)-70)
        hit['excerpt_range'] = [start, start + len(hit['excerpt'])]
        hit['evidence_kind'] = 'verified_display_text_range'
        hit['source_revision'] = next(d['source_revision'] for d in corpus['documents']
                                      if d['document_id'] == hit['document_id'])
    return {**result, 'invalid_documents': invalid,
            'input_sha256': sha(encoded(corpus)), 'canonical_filter': canonical_only,
            'ranking': 'catalog_order_no_relevance_ranking'}


def compare(root, *, cancelled=lambda: False, seconds_limit=120):
    if not isinstance(seconds_limit, (int, float)) or not 0 < seconds_limit <= 120:
        raise ValueError('TRIAL_TIME_LIMIT')
    start = time.perf_counter()
    corpus, questions = load_corpus(root), load_questions(root)
    rows, times = [], []
    for q in questions:
        if cancelled():
            raise ValueError('TRIAL_CANCELLED')
        if time.perf_counter()-start > seconds_limit:
            raise ValueError('TRIAL_TIMEOUT')
        tick = time.perf_counter()
        result = search(root, q['query'], canonical_only=q['canonical_only'])
        milliseconds = (time.perf_counter()-tick)*1000
        unique = list(dict.fromkeys(hit['document_id'] for hit in result['results']))
        expected = set(q['relevant_document_ids'])
        recall = len(expected.intersection(unique[:5])) / len(expected)
        rows.append({**q, 'keyword': {'status': 'executed', 'recall_at_5': recall,
            'top_5_document_ids': unique[:5], 'elapsed_ms': milliseconds, **result},
            'semantic': {'status': 'not_executed', 'recall_at_5': None, 'results': []},
            'combined': {'status': 'not_executed', 'recall_at_5': None, 'results': []}})
        times.append(milliseconds)
    groups = {}
    for name in ('paraphrase', 'exact', 'canonical', 'filename', 'document_id'):
        group = [r for r in rows if r['category'] == name or r.get('kind') == name]
        groups[name] = {'queries': len(group), 'recall_at_5': sum(r['keyword']['recall_at_5'] for r in group)/len(group)}
    elapsed = time.perf_counter()-start
    report = {'schema': SCHEMA, 'version': VERSION, 'input_sha256': sha(encoded(corpus)),
        'evaluation_sha256': sha(_read(root, 'EVALUATION-ONLY.json')), 'implementation': implementation(),
        'document_count': len(corpus['documents']), 'query_count': len(rows), 'rows': rows,
        'keyword': {'status': 'executed', 'index_version': c.INDEX_VERSION,
            'ranking': 'catalog_order_no_relevance_ranking', 'groups': groups,
            'recall_at_5': sum(r['keyword']['recall_at_5'] for r in rows)/len(rows),
            'p95_ms': sorted(times)[math.ceil(len(times)*.95)-1], 'elapsed_seconds': elapsed,
            'process_peak_rss': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'rss_unit': 'bytes' if sys.platform == 'darwin' else 'KiB',
            'memory_scope': 'comparison process high-water RSS; not machine total or model memory',
            'latency_scope': 'serial fixture validation + safe renderer + unchanged search, not warm product query'},
        'semantic': {'status': 'not_executed', 'recall_at_5': None},
        'combined': {'status': 'not_executed', 'recall_at_5': None},
        'limits': {'documents': c.MAX_DOCUMENTS, 'queries': MAX_QUERIES, 'seconds': seconds_limit,
                   'body_bytes': c.MAX_BODY_BYTES, 'total_body_bytes': c.MAX_TOTAL_BODY_BYTES,
                   'result_hits_per_query': c.MAX_RESULTS, 'output_bytes': MAX_RECORD},
        'warnings': ['[SYNTHETIC TEST] 제한된 검색 평가이며 변환/의미 정확도가 아닙니다.',
            '현재 순서는 카탈로그 순서입니다. 정확 ID 검색은 기존 검색 대상이 아닙니다.',
            '정본 필터는 metadata에만 의존합니다. 생성 모델/임베딩/클라우드를 실행하지 않았습니다.',
            '발췌는 변환된 표시 텍스트 범위입니다. 이미지 내부/물리 페이지/셀은 미검증입니다.']}
    if len(encoded(report)) > MAX_RECORD:
        raise ValueError('TRIAL_OUTPUT_LIMIT')
    if cancelled():
        raise ValueError('TRIAL_CANCELLED')
    if time.perf_counter()-start > seconds_limit:
        raise ValueError('TRIAL_TIMEOUT')
    return report


def markdown(report):
    lines = ['# [SYNTHETIC TEST] 검색 비교 기준선', '',
             f"입력 SHA: `{report['input_sha256']}`", '',
             '키워드: 실제 실행. 의미 검색/혼합: 승인 전 미실행. 결과 없음과 미실행은 다릅니다.', '',
             '관련도 순위 없이 기존 카탈로그 순서입니다. 문서 ID 검색을 보완하지 않았습니다.', '',
             '| 평가 묶음 | 질문 수 | 제한된 Recall@5 |', '|---|---:|---:|']
    for name, group in report['keyword']['groups'].items():
        lines.append(f"| {name} | {group['queries']} | {group['recall_at_5']:.3f} |")
    lines += ['', '[기계 판독 결과](COMPARISON.json)', '', '## 질문별 결과', '']
    for row in report['rows']:
        lines += [f"### {row['id']}", '', row['query'].replace('<', '&lt;'), '',
                  f"관련 문서 Recall@5: {row['keyword']['recall_at_5']:.3f}. 일치 문서 {row['keyword']['document_count']}개.", '']
        for hit in row['keyword']['results'][:5]:
            lines += [f"- 문서 `{hit['document_id']}` · {hit['title']} · {hit['source_path']} · 표시 구간 {hit['excerpt_range']}",
                      '```text', hit['excerpt'].replace('```', '` ` `'), '```']
    lines += ['', *report['warnings'], '']
    return '\n'.join(lines)


def save_report(destination, report):
    data = encoded(report)
    if len(data) > MAX_RECORD or report.get('schema') != SCHEMA:
        raise ValueError('TRIAL_OUTPUT_LIMIT')
    root = _new(destination)
    files = {'COMPARISON.json': data, 'COMPARISON.md': markdown(report).encode()}
    for name, content in files.items():
        _write(root, name, content)
    _write(root, 'COMMITTED.json', encoded({'schema': SCHEMA, 'files': {k: sha(v) for k,v in files.items()}}))
    return root


def read_report(root):
    receipt = json.loads(_read(root, 'COMMITTED.json', 65536))
    if receipt.get('schema') != SCHEMA or set(receipt.get('files', {})) != {'COMPARISON.json','COMPARISON.md'}:
        raise ValueError('TRIAL_RESULT_CHANGED')
    for name, expected in receipt['files'].items():
        if sha(_read(root, name)) != expected:
            raise ValueError('TRIAL_RESULT_CHANGED')
    return json.loads(_read(root, 'COMPARISON.json'))


def package_report(result, corpus, destination):
    """Portable public synthetic results + source/evaluation hashes. No private paths."""
    report = read_report(result)
    data, entries, _, _, invalid = _snapshot(corpus)
    if invalid or report['input_sha256'] != sha(encoded(data)):
        raise ValueError('TRIAL_CORPUS_CHANGED')
    files = {n: _read(result, n) for n in ('COMPARISON.json','COMPARISON.md','COMMITTED.json')}
    for name in ('CORPUS.json', 'EVALUATION-ONLY.json', 'COMMITTED.json'):
        files['fixtures/'+name] = _read(corpus, name)
    for d in entries:
        for name in ('source_path', 'display_path'):
            files['fixtures/'+d[name]] = _read(corpus, d[name], c.MAX_BODY_BYTES)
    files['FILES.json'] = encoded({'schema': SCHEMA, 'files': {k: sha(v) for k,v in files.items()},
                                   'scope': 'synthetic public source and evaluation only; no model/real-doc data'})
    if sum(map(len, files.values())) > MAX_RECORD:
        raise ValueError('TRIAL_OUTPUT_LIMIT')
    path = Path(destination)
    if any(p.is_symlink() for p in [path, *path.parents]):
        raise ValueError('TRIAL_UNSAFE_PATH')
    with path.open('xb') as output:
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)
    return path
