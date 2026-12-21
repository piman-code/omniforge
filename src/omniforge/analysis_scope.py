"""Bounded, local evidence scope checks. Never a semantic accuracy approval.

Model annotations are retained as proposals. Observations are lexical signals
from the exact cited sentence only, not inferred facts or replacement citations.
"""
import hashlib
import json
import re
import unicodedata
from decimal import Decimal
LEGACY_VERSION = 'claim-scope-gate-v1'
VERSION = 'claim-scope-gate-v2'
VERSIONS = (LEGACY_VERSION, VERSION)
REVIEW_CODES = {'ANNOTATION_REVIEW','SUBJECT_SCOPE_REVIEW','CONDITION_SCOPE_MISSING','CONDITION_PARAPHRASE_REVIEW','COST_SCOPE_MISSING'}
FIELDS = ('subject','item','quantity','unit','period','polarity','status','conditions','condition_operator','population_role')
LABELS = {'PERIOD_CONFLATION':'인용한 문서별 기간을 같은 기간으로 합침',
 'PERIOD_OR_ITEM_CHANGED':'국소 근거의 기간 또는 비용/수량 항목과 다름',
 'POLARITY_CHANGED':'명시적 부정·미확인을 미언급 또는 확인 상태로 바꿈',
 'PLAN_TO_EXECUTION':'조건부 방침·제안을 실제 실행으로 표현',
 'MANDATORY_AND_LOST':'필수 AND 조건 일부 삭제 또는 OR 변경',
 'PROPOSAL_STATUS_CHANGED':'제안·미확정 상태를 확정으로 표현',
 'LOCAL_NUMBER_UNSUPPORTED':'인용한 국소 항목·단위에서 숫자를 지지하지 않음',
 'BUDGET_DOUBLE_COUNT':'예산과 구성 비용을 더한 새 총예산은 지지되지 않음',
 'UNSUPPORTED_PREMISE':'인용에 없는 시점 차이·의도·반응·인과 전제를 추가',
 'POPULATION_GENERALIZATION':'선정/응답 집단 근거를 전체 모집단으로 확대',
 'ANNOTATION_REVIEW':'모델 범위 구조의 자연어 대응은 미확인',
 'ANNOTATION_UNSUPPORTED':'모델 범위 구조가 인용한 국소 근거와 대응하지 않음',
 'SCOPE_NOT_ANNOTATED':'모델 범위 구조 미제공 · 자연어 원문 대조 필요',
 'MEANING_UNVERIFIED':'제한된 검사로 자연어 의미/선택 완전성을 승인하지 않음',
 'SUBJECT_SCOPE_REVIEW':'주장 대상의 국소 근거 연결 미확인',
 'MANDATORY_COMPLETION_LOST':'국소 조건의 완료 요건이 주장에 보존되지 않은 신호',
 'CONDITION_SCOPE_MISSING':'필수 AND 조건의 모델 범위 구조가 비어 있거나 연결되지 않음',
 'CONDITION_PARAPHRASE_REVIEW':'조건 의역·관계 대응 미확인 · 원문 대조 필요',
 'COST_SCOPE_MISSING':'복합 비용 주장 중 항목별 모델 범위 구조 누락 또는 불명확'}
SCOPE_SCHEMA = {'type':'array','minItems':1,'maxItems':3,'items':{'type':'object','additionalProperties':False,
 'required':['evidence',*FIELDS], 'properties':{'evidence':{'type':'array','minItems':1,'maxItems':3,'items':{'type':'string'}},
 **{f:{'type':'string','maxLength':80} for f in FIELDS if f!='conditions'},
 'conditions':{'type':'array','maxItems':5,'items':{'type':'string','maxLength':80}}}}}
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def n(s):return unicodedata.normalize('NFKC',s).casefold()
def compact(s):return re.sub(r'\s+','',n(s))
def validate_scope(values,allowed):
 if not isinstance(values,list) or len(values)>3:raise ValueError('ANALYSIS_SCOPE_SCHEMA')
 for v in values:
  if not isinstance(v,dict) or not isinstance(v.get('evidence'),list) or not 1<=len(v['evidence'])<=3 or len(set(v['evidence']))!=len(v['evidence']) or any(e not in allowed for e in v['evidence']):raise ValueError('ANALYSIS_SCOPE_CITATION_INVALID')
  if set(v)!={'evidence',*FIELDS}:raise ValueError('ANALYSIS_SCOPE_SCHEMA')
  for f in FIELDS:
   if f=='conditions':
    if not isinstance(v[f],list) or len(v[f])>5 or any(not isinstance(x,str) or len(x)>80 for x in v[f]):raise ValueError('ANALYSIS_SCOPE_SCHEMA')
   elif not isinstance(v[f],str) or len(v[f])>80:raise ValueError('ANALYSIS_SCOPE_SCHEMA')
   if any(ord(c)<32 or ord(c)==127 for c in (''.join(v[f]) if f=='conditions' else v[f])):raise ValueError('ANALYSIS_SCOPE_SCHEMA')
 return values
PERIODS={'next_year':r'다음\s*해|차기\s*연도|내년','long_term':r'장기','current':r'현재|이번\s*해|올해'}
ITEMS={'maintenance':r'유지비|운영비','rental':r'대여비|임대료','installation':r'설치비','budget':r'예산','total_cost':r'총비용|총\s*비용','equipment':r'장비(?!\s*(?:대여비|임대료))|수량'}
NUM=re.compile(r'(?<![\w.])(-?\d+(?:\.\d+)?)\s*(만원|억원|원|명|개|%|배|kg|km|시간|개월)(?!\w*[a-z])')
def periods(t):return [k for k,v in PERIODS.items() if re.search(v,t)]
def items(t):return [k for k,v in ITEMS.items() if re.search(v,t)]
def polarity(t):
 if re.search(r'실시하지\s*않|미실시|실시\s*안\s*함',t):return 'not_performed'
 if re.search(r'미언급|언급되지|언급(?:이|은|도)?\s*없|미명시|명시되지',t):return 'unmentioned'
 if re.search(r'미확인|미확정|확인되지|확정되지|추가\s*확인',t):return 'unknown'
 return 'unspecified'
def planned(t):return bool(re.search(r'제안|허용|방침|때에만|경우에만|시에만',t))
def bindings(t):
 result=[]
 # Relation is retained per clause. A number elsewhere in the document is never used.
 for m in NUM.finditer(n(t)):
  before=n(t)[max(0,m.start()-40):m.start()];after=n(t)[m.end():m.end()+25]
  candidates=[(x.end(),k) for k,p in ITEMS.items() for x in re.finditer(p,before)]
  item=max(candidates)[1] if candidates else 'unspecified'
  prior=list(NUM.finditer(n(t)[:m.start()]))
  rolebefore=n(t)[prior[-1].end() if prior else max(0,m.start()-40):m.start()]
  roleafter=re.split(r'[,;.]|(?:이고|이며)|\d',after,1)[0]
  roles=[(x.end(),k) for k,p in [('population',r'전체|모집단'),('respondents',r'응답자?'),('selected',r'선정|설문\s*대상|조사\s*대상|참여자')] for x in re.finditer(p,rolebefore)]
  roles=[(end,'population' if k=='selected' and re.search(r'전체\s*(?:조사|설문)?\s*대상$',rolebefore[:end]) else k) for end,k in roles]
  role=max(roles)[1] if roles else ('selected' if re.search(r'선정|설문\s*대상|조사\s*대상|참여자',roleafter) else 'unspecified')
  nearest=[(x.end(),k) for k,pat in PERIODS.items() for x in re.finditer(pat,before)]
  period=[max(nearest)[1]] if nearest else []
  result.append({'value':m[1],'unit':m[2],'item':item,'role':role,'period':period})
 return result

def condition_parts(t):
 # Only explicit restrictive conjunctive clauses are inspected; not all prose.
 match=re.search(r'([^.!?\n]{3,180}?)(?:때에만|경우에만|시에만)',t)
 if not match:return []
 prefix=match[1].strip()
 parts=re.split(r'\s*(?:되고|하고|이며|이고|AND|동시에|및)\s*',prefix)
 return parts if len(parts)>=2 else []
def condition_words(t):
 return [re.sub(r'(?:이|가|은|는|을|를|에|에서)$','',x) for x in re.findall(r'[가-힣]{2,}',t) if x not in ('있을','경우','때에','있고')]
def condition_missing(part,text):
 words=set(w for w in condition_words(part) if len(w)>=2)
 # A place noun alone cannot retain a multiword requirement (e.g. empty room).
 return sum(w in compact(text) for w in words)<min(2,len(words))
def condition_v2(parts,text):
 outcomes=[];completion_lost=[]
 for part in parts:
  words=set(condition_words(part));matched=sum(w in compact(text) for w in words)
  outcome='complete' if matched>=min(2,len(words)) else ('partial' if matched else 'missing')
  if '비어' in part:
   heads=condition_words(part.split('비어',1)[0]);head=heads[-1] if heads else None
   if head and re.search(r'빈\s*'+re.escape(head)+'|'+re.escape(head)+r'.{0,12}비어',text):outcome='complete'
   # Repeating the place noun alone does not preserve its required empty
   # state. Unknown paraphrases without that noun remain a review signal.
   elif head and outcome=='partial' and re.search(re.escape(head)+r'\s*에서',text):outcome='missing'
  if '완료' in part:
   before=condition_words(part.split('완료',1)[0]);head=before[-1] if before else None
   if head and head in compact(text):
    segments=[re.split(r'[,;]|하고|이며|이고|\bAND\b|및',text[m.start():m.start()+35],maxsplit=1,flags=re.I)[0] for m in re.finditer(re.escape(head),text)]
    negative=r'미완료|완료(?:하지|되지|하지는|되지는)|완료.{0,8}(?:아니|못|않)'
    if not any(re.search(r'완료|마치|마친|마쳤|끝내|끝낸|끝났|종료',seg) and not re.search(negative,seg) for seg in segments):completion_lost.append(part)
  outcomes.append(outcome)
 return outcomes,completion_lost
def observations(key,e):
 text=e['excerpt']
 return {'evidence':key,'member_id':e.get('member_id') or e.get('document_id'),
  'source_sha256':e.get('source_manifest_sha256'),'text_start':e.get('text_start'),'text_end':e.get('text_end'),
  'excerpt_sha256':digest(text),'periods':periods(text),'items':items(text),'polarity':polarity(text),
  'conditional_or_proposed':planned(text),'numeric_bindings':bindings(text),'explicit_and_parts':condition_parts(text),
  'method':'local_lexical_signals_not_semantic_parse'}
def supported_calculation(t,source_bindings):
 """Return narrowly typed derived bindings, never a blanket claim approval."""
 result=[]
 m=re.search(r'(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)\s*%',t)
 if m:
  vals={(b['value'],b['role']) for b in source_bindings if b['unit']=='명'}
  if (m[1],'respondents') in vals and (m[2],'selected') in vals and Decimal(m[2])!=0 and Decimal(m[1])/Decimal(m[2])*100==Decimal(m[3]) and not re.search(r'전체|모집단',t):
   result.append({'value':m[3],'unit':'%','item':'unspecified','role':'selected','period':[]})
 for i,a in enumerate(source_bindings):
  for b in source_bindings[i+1:]:
   if a['item'] not in ('maintenance','rental','installation','budget') or a['item']!=b['item'] or a['unit']!=b['unit'] or a['period']!=b['period']:continue
   av,bv=Decimal(a['value']),Decimal(b['value'])
   if re.search(r'차이|차액',t):result.append({**a,'value':str(abs(av-bv).normalize()),'derived':'difference'})
   if re.search(r'배',t):
    for x,y in ((av,bv),(bv,av)):
     if y:result.append({**a,'value':str((x/y).normalize()),'unit':'배','derived':'ratio'})
 return result

def review(result,evidence,version=VERSION):
 if version not in VERSIONS:raise ValueError('ANALYSIS_SCOPE_VERSION_UNSUPPORTED')
 if sum(len(s['claims']) for s in result['sections'])>60:raise ValueError('ANALYSIS_SCOPE_CLAIM_LIMIT')
 out=[]
 for si,section in enumerate(result['sections']):
  for qi,q in enumerate(section['claims']):
   ids=q['evidence']
   if any(k not in evidence or 'excerpt' not in evidence[k] for k in ids):raise ValueError('ANALYSIS_SCOPE_CITATION_INVALID')
   ann=validate_scope(q.get('scope',[]),set(ids));obs=[observations(k,evidence[k]) for k in ids]
   text=n(q['text']);sources=[n(evidence[k]['excerpt']) for k in ids];reasons=[]
   def add(code,keys=ids,detail=None):
    if code not in [r['code'] for r in reasons]:reasons.append({'code':code,'reason':LABELS[code],'evidence':list(keys),'detail':detail or '인용한 국소 발췌와 주장 범위를 대조하세요.'})
   question=q['kind']=='proposal' and bool(re.search(r'확인하|확인할|검토하|질문',text))
   exact=q['kind']=='fact' and len(ids)==1 and q['text']==evidence[ids[0]]['excerpt']
   if not exact:
    ps=[set(o['periods']) for o in obs if o['periods']];cp=set(periods(text))
    if re.search(r'모두|두\s*(?:자료|문서|안)|양쪽|공통',text) and len(ps)>1 and len(set(map(tuple,ps)))>1 and len(cp)==1:add('PERIOD_CONFLATION')
    if not question and cp and ps and not cp.issubset(set().union(*ps)):add('PERIOD_OR_ITEM_CHANGED')
    cis=set(items(text));sis=set().union(*(set(o['items']) for o in obs)) if obs else set()
    if not question and cis and not cis.issubset(sis):add('PERIOD_OR_ITEM_CHANGED')
    pol=polarity(text)
    if re.search(r'설문.*(?:실시했다|실시하였다|실시한|진행했다)',text) and any(o['polarity']=='not_performed' for o in obs) and not re.search(r'실시하지|미실시|실시.*않',text):add('POLARITY_CHANGED')
    if pol=='unmentioned' and any(o['polarity'] in ('not_performed','unknown') for o in obs):add('POLARITY_CHANGED')
    if not question and re.search(r'현재.*미확인|현재.*미확정',text) and all('current' not in o['periods'] for o in obs):add('PERIOD_OR_ITEM_CHANGED')
    if any(o['conditional_or_proposed'] for o in obs) and re.search(r'운영했다|실시했다|진행했다|운영하였다|실행했다|실행\s*완료',text):add('PLAN_TO_EXECUTION')
    if any('제안' in x and re.search(r'미확정|확정되지',x) for x in sources) and re.search(r'확정이다|확정되었다|확정됐다|확정된',text) and not re.search(r'미확정|확정되지',text):add('PROPOSAL_STATUS_CHANGED')
    for o,src in zip(obs,sources):
     parts=o['explicit_and_parts']
     condition_question=question and bool(re.search(r'조건|여부',text)) and not re.search(r'운영했다|실시했다|진행했다|실행.*완료',text)
     permission_assertion=bool(re.search(r'(?:실내|활동|대체|관찰).{0,35}(?:허용|운영한다|진행한다|진행|운영했다|가능|대체한다)',text))
     if parts and not condition_question and permission_assertion:
      if version==LEGACY_VERSION:
       missing=[p for p in parts if condition_missing(p,text)]
       if missing or re.search(r'또는|\bor\b',text):add('MANDATORY_AND_LOST',[o['evidence']], '필수 조건 원문: '+' AND '.join(parts))
      else:
       outcomes,lost=condition_v2(parts,text)
       if lost:add('MANDATORY_COMPLETION_LOST',[o['evidence']],'완료 요건 원문: '+' AND '.join(lost))
       if re.search(r'또는|\bor\b',text) or ('complete' in outcomes and 'missing' in outcomes):add('MANDATORY_AND_LOST',[o['evidence']], '필수 조건 원문: '+' AND '.join(parts))
       elif any(x!='complete' for x in outcomes):add('CONDITION_PARAPHRASE_REVIEW',[o['evidence']], '의역을 의미 오류로 확정하지 않습니다. 각 조건의 대상과 요건을 대조하세요: '+' AND '.join(parts))
    if version==VERSION:
     subjects=re.findall(r'([가-힣a-z][가-힣a-z0-9_-]{1,30})\s*관련\s*(?:비용|예산|설치비|유지비|대여비|수량)',text)
     absent=[subject for subject in subjects if compact(subject) not in compact(' '.join(sources))]
     if absent:add('SUBJECT_SCOPE_REVIEW',detail='주장/모델 구조의 대상 '+', '.join(dict.fromkeys(absent))+'은 인용한 국소 발췌에 직접 대응하지 않습니다. 의역·문서 맥락은 미확인이며 다른 근거를 자동 연결하지 않습니다.')
     costs=cis-{'equipment'}
     covered={k for p in ann for k in items(p['item']) if len(items(p['item']))==1 and p['quantity'] not in ('unknown','unspecified','') and p['unit'] not in ('unknown','unspecified','') and (not cp or p['period'] not in ('unknown','unspecified',''))}
     if len(costs)>1 and costs-covered:add('COST_SCOPE_MISSING',detail='주장에 포함된 비용 항목 중 별도 수량·단위 구조가 없는 항목: '+', '.join(sorted(costs-covered))+'. 복합 주장의 원문 관계를 항목별로 대조하세요.')
    sb=[b for o in obs for b in o['numeric_bindings']];cb=bindings(text)
    calculations=supported_calculation(text,sb)
    for b in cb:
     matches=[x for x in sb+calculations if Decimal(x['value'])==Decimal(b['value']) and x['unit']==b['unit'] and (b['item']=='unspecified' or x['item']==b['item']) and (not b['period'] or not x['period'] or x['period']==b['period']) and (b['role']=='unspecified' or x['role']==b['role'] or (x.get('unit')=='%' and x['role']=='selected' and b['role']=='respondents'))]
     if not matches:add('LOCAL_NUMBER_UNSUPPORTED')
    if re.search(r'총\s*예산|총비용',text) and re.search(r'합산|합계|더하|총예산',text) and {'budget','installation','maintenance'}.issubset(sis) and any(b['value'] not in {x['value'] for x in sb} for b in cb):add('BUDGET_DOUBLE_COUNT')
    if ((any(b['unit']=='%' and b['role']=='population' for b in cb)) or (re.search(r'전체\s*(?:학생|대상|모집단).{0,12}(?:원한다|만족했다)',text) and not re.search(r'응답자',text))) and any(x['role']=='respondents' for x in sb) and not re.search(r'일반화.*(?:불가|않|어렵)|일반화할\s*수\s*없',text):add('POPULATION_GENERALIZATION')
    # Unsupported asserted premises are held; explicit questions/assumptions remain review.
    same_dates=[re.findall(r'\d{4}년\s*\d{1,2}월(?:\s*\d{1,2}일)?',src) for src in sources]
    if len(sources)>1 and all(len(x)==1 for x in same_dates) and len({compact(x[0]) for x in same_dates})==1 and len({compact(src) for src in sources})==1 and re.search(r'(?:시점|시기|장소).{0,80}(?:다르|다름|차이)',text) and not re.search(r'(?:시점|시기|장소).{0,12}(?:같|동일)',text) and all('동일 장소' in src for src in sources) and not question:
     add('UNSUPPORTED_PREMISE',detail='인용한 모든 견적 구간은 같은 저장 시점과 동일 장소를 명시합니다. 차이를 주장하는 별도 근거는 연결되지 않았습니다.')
    premise_groups=[r'조사\s*시점.*차이',r'전략적?\s*의도|철학|최우선',r'긍정.*반응|만족했다',r'비용.*감수.*의사',r'원인|때문|초래|가능성[이은]?\s*높']
    if not re.search(r'확인하|확인할|검토하|질문|가정|가설|미확인|알\s*수\s*없|인과.*(?:아니|않)|원인.*(?:미언급|명시되지)',text):
     for pat in premise_groups:
      if re.search(pat,text) and not any(re.search(pat,x) for x in sources):add('UNSUPPORTED_PREMISE');break
    for proposal in ann:
     local=[evidence[k]['excerpt'] for k in proposal['evidence']]
     localobs=[observations(k,evidence[k]) for k in proposal['evidence']]
     subject=proposal['subject']
     if version==VERSION and n(subject) not in ('unknown','unspecified','n/a','') and not items(subject) and not re.search(r'자료|문서',subject) and compact(subject) not in compact(' '.join(local)):
      add('SUBJECT_SCOPE_REVIEW',proposal['evidence'],'모델 대상 '+subject+'은 이 구조가 지정한 국소 근거에 직접 대응하지 않습니다. 의역·문서 맥락은 미확인입니다.')
     quantity=proposal['quantity']
     if re.fullmatch(r'-?\d+(?:\.\d+)?',quantity):quantity+=' '+proposal['unit']
     typedtext=proposal['period']+' '+proposal['item']+' '+quantity
     qbindings=bindings(quantity)
     if proposal['unit'] not in ('unknown','unspecified','','N/A') and qbindings and any(b['unit']!=proposal['unit'] for b in qbindings):add('ANNOTATION_REVIEW',proposal['evidence'],'수량 문자열의 단위와 별도 단위 구조가 달라 표기/배율을 대조해야 합니다.')
     if re.search(r'확정',proposal['status']) and not re.search(r'미확정|확정되지|unknown',proposal['status']) and not any(re.search(r'확정',x) and not re.search(r'미확정|확정되지|어느.*확정',x) for x in local):add('ANNOTATION_REVIEW',proposal['evidence'],'확정 상태는 인용한 국소 문장에 명시되어 있지 않습니다. 값 제시와 확정도를 구분하세요.')
     ambiguous=len(items(proposal['item']))>1 or '/' in proposal['quantity']
     if ambiguous:add('ANNOTATION_REVIEW',proposal['evidence'],'여러 항목/수치를 한 범위에 적어 국소 대응을 확정할 수 없습니다.')
     for binding in ([] if ambiguous else bindings(typedtext)):
      if not any(x['value']==binding['value'] and x['unit']==binding['unit'] and (binding['item']=='unspecified' or x['item']==binding['item']) and (not binding['period'] or not x['period'] or x['period']==binding['period']) for o in localobs for x in o['numeric_bindings']) and not any(x['value']==binding['value'] and x['unit']==binding['unit'] for x in calculations):
       add('ANNOTATION_UNSUPPORTED',proposal['evidence'],'모델의 항목·수량·단위·기간 구조가 국소 숫자 관계와 다릅니다.')
     roles=[role for role,pat in [('respondents',r'응답'),('selected',r'선정|조사 대상|설문 대상'),('population',r'전체|모집단')] if re.search(pat,proposal['population_role'])]
     role=roles[0] if len(roles)==1 else None
     if len(roles)>1:add('ANNOTATION_REVIEW',proposal['evidence'],'여러 집단 역할을 한 구조에 적어 해당 수량의 역할을 확정할 수 없습니다.')
     typedbindings=bindings(typedtext)
     if role:
      for b in typedbindings:
       known=[x for o in localobs for x in o['numeric_bindings'] if x['value']==b['value'] and x['unit']==b['unit'] and x['role']!='unspecified']
       if known and not any(x['role']==role for x in known):add('POPULATION_GENERALIZATION',proposal['evidence'],'모델 범위 구조의 집단 역할이 해당 숫자의 국소 근거 역할과 다릅니다.')
     declared=proposal['conditions']
     if version==VERSION and any(o['explicit_and_parts'] for o in localobs) and permission_assertion and (not declared or proposal['condition_operator'].upper() not in ('AND','OR')):
      add('CONDITION_SCOPE_MISSING',proposal['evidence'],'인용에는 필수 AND 조건이 있지만 모델 조건 배열/연산자 대응이 없습니다. 본문 조건 보존과 구조 누락을 구분해 대조하세요.')
     if declared:
      for o in localobs:
       if version==LEGACY_VERSION and o['explicit_and_parts'] and (proposal['condition_operator'].upper()=='OR' or any(condition_missing(p,' '.join(declared)) for p in o['explicit_and_parts'])):
        add('MANDATORY_AND_LOST',[o['evidence']],'모델 범위 구조의 AND 조건이 국소 원문의 필수 조건과 다릅니다.')
       elif version==VERSION and o['explicit_and_parts']:
        outcomes,lost=condition_v2(o['explicit_and_parts'],' '.join(declared))
        if lost:add('MANDATORY_COMPLETION_LOST',[o['evidence']],'모델 조건 구조에서 완료 요건을 대조하세요: '+' AND '.join(lost))
        if proposal['condition_operator'].upper()=='OR':add('MANDATORY_AND_LOST',[o['evidence']])
        elif any(x!='complete' for x in outcomes):add('CONDITION_SCOPE_MISSING',[o['evidence']],'모델 조건 구조의 의역/누락이 국소 AND 조건과 대응하는지 미확인입니다.')
     pperiod=set(periods(proposal['period']));speriod=set().union(*(set(o['periods']) for o in localobs))
     if not question and pperiod and speriod and not pperiod.issubset(speriod):add('ANNOTATION_UNSUPPORTED',proposal['evidence'],'모델 기간 구조와 인용한 발췌의 기간이 다릅니다.')
     if polarity(proposal['polarity'])=='unmentioned' and any(o['polarity'] in ('not_performed','unknown') for o in localobs):add('POLARITY_CHANGED',proposal['evidence'],'모델 극성 구조가 명시적 부정/미확인을 미언급으로 바꿉니다.')
     if re.search(r'실행|실시|운영.*완료',proposal['status']) and any(o['conditional_or_proposed'] for o in localobs) and not re.search(r'미실시|미실행|미확인|unknown|않|제안|방침|계획',proposal['status']):add('PLAN_TO_EXECUTION',proposal['evidence'],'모델 상태 구조에서 조건부/제안 상태가 실행으로 승격됩니다.')
   status='source_candidate' if exact else ('held' if any(r['code'] not in (REVIEW_CODES if version==VERSION else {'ANNOTATION_REVIEW'}) for r in reasons) else 'review')
   if not reasons and not exact:add('SCOPE_NOT_ANNOTATED' if not ann else 'MEANING_UNVERIFIED')
   out.append({'section':si,'claim':qi,'status':status,'meaning_verified':False,'evidence':ids,
    'model_annotations':ann,'source_observations':obs,'reasons':reasons,'version':version,
    'claim_sha256':digest(q['text']),'kind':q['kind']})
 if len(json.dumps(out,ensure_ascii=False).encode())>256000:raise ValueError('ANALYSIS_SCOPE_OUTPUT_LIMIT')
 return {'version':version,'meaning_verified':False,'claims':out,
  'counts':{key:sum(q['status']==key for q in out) for key in ('source_candidate','review','held')},
  'limits':['한국어 국소 어휘·수치 관계 신호이며 완전 의미 분석이 아닙니다.','검출 없음은 승인·선택 완전성·원본 이미지 확인이 아닙니다.']}
