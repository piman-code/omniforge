"""User-authored overlays over explicitly selected, registered local results.

No discovery outside a state's registry; no conversion, OCR or AI execution.
Immutable generations and result pins keep edits separate from source evidence.
"""
from __future__ import annotations
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import unicodedata
from urllib.parse import quote
from . import batch, bundles, convert as core, document_collections as c, flow, paths

SCHEMA = 'omniforge.project-collection.v1'
MAX_GROUPS = 20
MAX_TAGS = 20
MAX_METADATA_BYTES = 256 * 1024
MAX_QUEUES = 1000
MAX_QUEUE_DOCUMENTS = 1000
MAX_CANDIDATES = 5000
MAX_CANDIDATE_BYTES = 4 * 1024 * 1024
SHA = re.compile(r'[a-f0-9]{64}')


def _state(root):
    root = paths.directory_path(root)
    return core.safe_path(root, core.PROJECT / '.local-runs')


def _registry(root):
    root = _state(root)
    registry = core.safe_path(root / 'registry.sqlite', root)
    if not registry.is_file():
        raise ValueError('PROJECT_MANAGED_STATE_REQUIRED')
    if registry.stat().st_size>c.MAX_RECORD_BYTES:raise ValueError('PROJECT_REGISTRY_LIMIT')
    db = sqlite3.connect(registry.as_uri()+'?mode=ro', uri=True)
    try:
        rows = db.execute('SELECT id,path FROM queues WHERE path IS NOT NULL ORDER BY id LIMIT ?', (MAX_QUEUES+1,)).fetchall()
    finally:
        db.close()
    if len(rows)>MAX_QUEUES:
        raise ValueError('PROJECT_QUEUE_LIMIT')
    result={}
    for key, raw in rows:
        if not isinstance(key,str) or not c.ID.fullmatch(key):
            raise ValueError('PROJECT_INVALID_QUEUE')
        queue=core.safe_path(Path(raw),root/'queues')
        if queue.parent!=root/'queues' or not c.RUN.fullmatch(queue.name):
            raise ValueError('PROJECT_INVALID_QUEUE')
        result[key]=queue
    return result


def _rows(queue):
    queue=c._queue(queue)
    path=core.safe_path(queue/'queue.sqlite',queue)
    if path.stat().st_size>c.MAX_RECORD_BYTES:raise ValueError('PROJECT_QUEUE_RECORD_LIMIT')
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        rows=db.execute('SELECT * FROM jobs ORDER BY id LIMIT ?', (MAX_QUEUE_DOCUMENTS+1,)).fetchall()
        if len(rows)>MAX_QUEUE_DOCUMENTS:
            raise ValueError('PROJECT_QUEUE_DOCUMENT_LIMIT')
        return {r['id']:(dict(r),dict(a) if (a:=db.execute('SELECT * FROM attempts WHERE id=?',(r['last_attempt'],)).fetchone()) else None) for r in rows}
    finally:db.close()


def candidates(root):
    queues=[];total=0
    for key,queue in _registry(root).items():
        docs=[]
        try:
            marker=queue/'library.json';legacy=queue/'scope.json'
            if (marker.exists() or marker.is_symlink()) and (legacy.exists() or legacy.is_symlink()):
                raise ValueError('LIBRARY_LEGACY_SCOPE_CONFLICT')
            rows=_rows(queue)
            export_states={item['id']:item.get('bundle_exports',{}) for item in flow.status(queue)['items']}
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
            error='LIBRARY_LEGACY_SCOPE_CONFLICT' if str(exc)=='LIBRARY_LEGACY_SCOPE_CONFLICT' else 'PROJECT_QUEUE_UNAVAILABLE'
            queues.append({'id':key,'documents':[],'state':'unavailable','error':error})
            continue
        for job,(row,attempt) in rows.items():
            total+=1
            if total>MAX_CANDIDATES:raise ValueError('PROJECT_CANDIDATE_LIMIT')
            sha=None
            validation_error=None
            if row['state'] in ('completed','reused'):
                try:
                    from .result_sources import declared_run,resolve
                    run=declared_run(queue,row,attempt)
                    if run:c._budget(run,c._json(run/'results/manifest.json',run))
                    resolved=resolve(queue,row,attempt)
                    if resolved:
                        c._budget(resolved['run'],resolved['manifest'])
                        sha=core.digest(resolved['run']/'results/manifest.json')
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    validation_error=batch.safe_error(exc)
            docs.append({'job_id':job,'state':row['state'],'original_filename':c._public_text(Path(row['source_path']).name),
                         'result_sha256':sha,'selectable':sha is not None,
                         'validation_error':validation_error or ('PROJECT_RESULT_UNAVAILABLE' if row['state'] in ('completed','reused') and sha is None else None),
                         'conversion_error':batch.safe_error(row['error']) if row.get('error') else None,
                         'bundle_exports':{profile:{'status':receipt['status'] if receipt.get('status') in {'exported','failed','changed','pending','not_requested'} else 'changed',
                                                   **({'error':batch.safe_error(receipt['error'])} if receipt.get('error') else {})}
                                           for profile,receipt in export_states.get(job,{}).items()}})
        queues.append({'id':key,'documents':docs})
        if len(json.dumps(queues,ensure_ascii=False).encode())>MAX_CANDIDATE_BYTES:raise ValueError('PROJECT_CANDIDATE_LIMIT')
    return {'queues':queues}


def _text(value,maximum,*,empty=True,multiline=False):
    if not isinstance(value,str) or len(value)>maximum or (not empty and not value.strip()):
        raise ValueError('PROJECT_METADATA_INVALID')
    if any(unicodedata.category(ch).startswith('C') and not (multiline and ch=='\n') for ch in value):
        raise ValueError('PROJECT_METADATA_CONTROL_CHARACTER')
    if re.search(r'(?:/(?:Users|home|private|tmp)/|(?<![A-Za-z])[A-Za-z]:[\\/]|~/)',value) or str(Path.home()) in value:
        raise ValueError('PROJECT_PRIVATE_PATH_IN_METADATA')
    return unicodedata.normalize('NFC',value).strip()


def _member_id(queue_id,job):
    return hashlib.sha256((queue_id+'\0'+job).encode()).hexdigest()[:32]


def _overlay(title,description,groups,members):
    title=_text(title,120,empty=False);description=_text(description,1000,multiline=True)
    if not isinstance(groups,list) or len(groups)>MAX_GROUPS or not isinstance(members,list) or len(members)>c.MAX_DOCUMENTS:
        raise ValueError('PROJECT_STRUCTURE_LIMIT')
    clean_groups=[];ids=set()
    for group in groups:
        if not isinstance(group,dict) or set(group)!={'id','name'} or not isinstance(group['id'],str) or not c.ID.fullmatch(group['id']):
            raise ValueError('PROJECT_GROUP_INVALID')
        name=_text(group['name'],80,empty=False)
        if group['id'] in ids:raise ValueError('PROJECT_GROUP_DUPLICATE')
        ids.add(group['id']);clean_groups.append({'id':group['id'],'name':name})
    clean=[];seen=set()
    for member in members:
        if not isinstance(member,dict) or set(member)-{'id','queue_id','job_id','result_sha256','display_title','group_id','tags','note'}:
            raise ValueError('PROJECT_MEMBER_INVALID')
        qid=member.get('queue_id');job=member.get('job_id')
        if not isinstance(qid,str) or not c.ID.fullmatch(qid) or not isinstance(job,str) or not c.JOB.fullmatch(job):
            raise ValueError('PROJECT_MEMBER_INVALID')
        mid=_member_id(qid,job)
        if member.get('id',mid)!=mid:raise ValueError('PROJECT_MEMBER_INVALID')
        if mid in seen:raise ValueError('PROJECT_MEMBER_DUPLICATE')
        seen.add(mid)
        selected_sha=member.get('result_sha256')
        if selected_sha is not None and (not isinstance(selected_sha,str) or not SHA.fullmatch(selected_sha)):
            raise ValueError('PROJECT_SELECTION_RESULT_INVALID')
        group=member.get('group_id','');tags=member.get('tags',[])
        if not isinstance(group,str) or (group and group not in ids):raise ValueError('PROJECT_GROUP_NOT_FOUND')
        if not isinstance(tags,list) or len(tags)>MAX_TAGS:raise ValueError('PROJECT_TAG_LIMIT')
        tags=[_text(tag,40,empty=False) for tag in tags]
        if len({c._normalized(t) for t in tags})!=len(tags):raise ValueError('PROJECT_TAG_DUPLICATE')
        clean.append({'id':mid,'queue_id':qid,'job_id':job,'display_title':_text(member.get('display_title',''),120),
                      'group_id':group,'tags':tags,'note':_text(member.get('note',''),2000,multiline=True),
                      **({'result_sha256':selected_sha} if selected_sha else {})})
    overlay={'title':title,'description':description,'groups':clean_groups,'members':clean}
    if len(json.dumps(overlay,ensure_ascii=False).encode())>MAX_METADATA_BYTES:raise ValueError('PROJECT_STRUCTURE_LIMIT')
    return overlay


def _project(root,key):
    root=_state(root)
    if not isinstance(key,str) or not c.ID.fullmatch(key):raise ValueError('PROJECT_INVALID_ID')
    project=core.safe_path(root/'project-collections'/key,root)
    if not (project/'project.json').is_file():raise ValueError('PROJECT_NOT_FOUND')
    value=c._json(project/'project.json',project,8192)
    if value!={'schema':SCHEMA,'id':key}:raise ValueError('PROJECT_INVALID_ID')
    return project


def _implementation():
    return {**c._implementation(),'project_collections.py':core.digest(Path(__file__))}


def _snapshot(project):
    generations=core.safe_path(project/'generations',project)
    found=[]
    if generations.is_dir():
        for p in generations.iterdir():
            if c.RUN.fullmatch(p.name) and (p/'committed.json').is_file():found.append(p)
            if len(found)>10000:raise ValueError('PROJECT_GENERATION_LIMIT')
    if not found:raise ValueError('PROJECT_STRUCTURE_UNAVAILABLE')
    latest=max(found,key=lambda p:int(p.name[4:]));commit=c._json(latest/'committed.json',project,8192)
    names={'structure.json','catalog.json','sources.local.json','text.local.json'}
    if {r['path'] for r in commit['files']}!=names or len(commit['files'])!=4:raise ValueError('PROJECT_GENERATION_CHANGED')
    values={}
    for rec in commit['files']:
        p=core.safe_path(latest/rec['path'],project)
        if p.stat().st_size>c.MAX_RECORD_BYTES:raise ValueError('PROJECT_RECORD_LIMIT')
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=rec['sha256']:raise ValueError('PROJECT_GENERATION_CHANGED')
        values[rec['path']]=json.loads(raw)
    return latest,values['structure.json'],values['catalog.json'],values['sources.local.json'],values['text.local.json']


def _merge(entry,member):
    return {**entry,'original_title':entry['title'],'document_id':member['id'],'member_id':member['id'],'id':member['id'],
            **{k:member[k] for k in ('queue_id','job_id','display_title','group_id','tags','note')}}


def _member_budget(registry, members):
    """Check aggregate declared artifacts before hashing or loading bodies."""
    total = count = 0
    rows = {}
    for member in members:
        qid = member['queue_id']
        if qid not in registry:
            continue
        if qid not in rows:
            try:rows[qid] = _rows(registry[qid])
            except (OSError,ValueError,sqlite3.Error):rows[qid]={}
        row, attempt = rows[qid].get(member['job_id'], (None, None))
        from .result_sources import declared_run
        try:run=declared_run(registry[qid],row,attempt)
        except (OSError,ValueError,KeyError,TypeError):continue
        if not run or not (run/'results/manifest.json').is_file():
            continue
        manifest = c._json(run/'results/manifest.json', run)
        try:
            total += c._budget(run, manifest)
        except FileNotFoundError:
            continue  # Missing evidence is marked unavailable below.
        count += len(manifest.get('artifacts', []))
        if total > c.MAX_ARTIFACT_BYTES or count > c.MAX_FILES:
            raise ValueError('PROJECT_ARTIFACT_LIMIT')


def _limit_locations(entries, sources):
    total = 0
    for entry in entries:
        mapping = sources[entry['document_id']].get('locator_map', {})
        count = len(mapping.get('locators', []))
        if total + count > c.MAX_COLLECTION_LOCATORS:
            mapping.update(locators=[], reason='모음 위치 한도 초과: 문서 전체로 읽습니다.')
            entry.update(location_count=0, location_scope='document', location_reason=mapping['reason'])
        else:
            total += count


def _validate(root,key):
    project=_project(root,key);latest,structure,catalog,sources,bodies=_snapshot(project)
    if [d['document_id'] for d in catalog['documents']]!=[m['id'] for m in structure['members']]:raise ValueError('PROJECT_GENERATION_CHANGED')
    registry=_registry(root);_member_budget(registry,structure['members'])
    _limit_locations(catalog['documents'],sources)
    version_changed=catalog['implementation_sha256']!=_implementation()
    queue_rows={}
    for qid in {m['queue_id'] for m in structure['members']}:
        try:queue_rows[qid]=_rows(registry[qid])
        except (OSError,ValueError,KeyError,sqlite3.Error):queue_rows[qid]={}
    for entry in catalog['documents']:
        mid=entry['document_id'];saved=sources[mid];member=next(m for m in structure['members'] if m['id']==mid)
        unavailable=False;stale=False;entry['current_result_sha256']=None
        try:
            queue=registry[member['queue_id']];row,attempt=queue_rows[member['queue_id']][member['job_id']]
            from .result_sources import resolve
            resolved=resolve(queue,row,attempt)
            run=resolved['run'] if resolved else None
            unavailable=not run or not (run/'results/manifest.json').is_file()
            current_valid = bool(resolved)
            if current_valid:entry['current_result_sha256']=core.digest(run/'results/manifest.json')
            stale=(row['state'] not in ('completed','reused') or row['state']!=saved.get('job_state') or row['last_attempt']!=saved.get('attempt_id') or
                   not run or str(run)!=saved.get('run') or core.digest(run/'results/manifest.json')!=member['result_sha256'] or
                   c._name_info(row,run)[1]!=saved.get('name_signature') or not current_valid or resolved['identity']!=saved.get('result_binding'))
        except (OSError,ValueError,KeyError,TypeError):unavailable=True
        if unavailable or stale or version_changed or entry['index_state'] in {'stale','unavailable','index_error'}:
            entry.update(index_state='unavailable' if unavailable else ('stale' if stale else 'index_error'),location_count=0,
                         location_scope='document',location_reason='등록 결과/지문/색인이 변경되었습니다. 명시 갱신 또는 새 결과 재연결이 필요합니다.')
            bodies[mid]='';saved['locator_map']={'locators':[],'reason':entry['location_reason']}
    catalog.update(state='index_error' if version_changed else ('stale' if any(d['index_state'] in {'stale','unavailable'} for d in catalog['documents']) else 'ready'),
                   generation=latest.name,structure_sha256=core.digest(latest/'structure.json'),groups=structure['groups'],
                   members=structure['members'],description=structure['description'],warnings=c.WARNINGS)
    return project,structure,catalog,sources,bodies


def _commit(project,structure,entries,sources,bodies,operation,stopped=None,implementation=None):
    new=core.allocate_run(project/'generations')
    try:
        if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
        _limit_locations(entries,sources)
        total=sum(len(v.encode()) for v in bodies.values())
        if total>c.MAX_TOTAL_BODY_BYTES:raise ValueError('PROJECT_TOTAL_BODY_LIMIT')
        catalog={'schema':SCHEMA,'id':project.name,'title':structure['title'],'created_at':batch.now(),
                 'index_version':c.INDEX_VERSION,'implementation_sha256':implementation or _implementation(),'documents':entries,'operation':operation}
        for name,value in [('structure.json',structure),('catalog.json',catalog),('sources.local.json',sources),('text.local.json',bodies)]:
            data=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
            if len(data)>(MAX_METADATA_BYTES if name=='structure.json' else c.MAX_RECORD_BYTES):raise ValueError('PROJECT_RECORD_LIMIT')
            core.write_new(new/name,data)
        if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
        core.write_new(new/'committed.json',{'schema':SCHEMA,'files':[{'path':name,'sha256':core.digest(new/name)} for name in ('structure.json','catalog.json','sources.local.json','text.local.json')]})
    except Exception as exc:
        core.write_new(new/'failure.json',{'error':batch.safe_error(exc)});raise


def create(root,title,description=''):
    _registry(root);overlay=_overlay(title,description,[],[])
    parent=core.safe_path(_state(root)/'project-collections',_state(root));parent.mkdir(exist_ok=True,mode=0o700)
    project=parent/secrets.token_hex(16);project.mkdir(mode=0o700)
    core.write_new(project/'project.json',{'schema':SCHEMA,'id':project.name})
    with c._lock(project):_commit(project,overlay,[],{}, {},'create')
    return status(root,project.name)


def save(root,key,expected_generation,title,description,groups,members,rebind=None,stopped=None):
    project=_project(root,key);overlay=_overlay(title,description,groups,members)
    if rebind is None:rebind={}
    if not isinstance(rebind,dict) or any(not isinstance(k,str) or not c.ID.fullmatch(k) or not isinstance(v,str) or not SHA.fullmatch(v) for k,v in rebind.items()):raise ValueError('PROJECT_REBIND_INVALID')
    with c._lock(project),ExitStack() as stack:
        latest,prior,catalog,sources,bodies=_snapshot(project)
        if expected_generation!=latest.name:raise ValueError('PROJECT_GENERATION_CONFLICT')
        registry=_registry(root);before={m['id']:m for m in prior['members']};entries={d['document_id']:d for d in catalog['documents']}
        if set(rebind)-{m['id'] for m in overlay['members']}:raise ValueError('PROJECT_REBIND_INVALID')
        for qid in sorted({m['queue_id'] for m in overlay['members']}):
            if qid not in registry:raise ValueError('PROJECT_UNKNOWN_QUEUE')
            if (registry[qid]/'queue.sqlite').is_file():stack.enter_context(batch.worker_lock(registry[qid]))
        _member_budget(registry,overlay['members'])
        docs=[];new_sources={};new_bodies={}
        changes=[]
        for member in overlay['members']:
            if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
            mid=member['id'];old=before.get(mid)
            if old and mid not in rebind:
                member['result_sha256']=old['result_sha256'];entry=entries[mid];source=sources[mid];body=bodies[mid]
            else:
                queue=registry[member['queue_id']]
                try:row,attempt=_rows(queue)[member['job_id']]
                except (OSError,ValueError,KeyError,sqlite3.Error):raise ValueError('PROJECT_UNKNOWN_DOCUMENT') from None
                if row['state'] not in ('completed','reused'):raise ValueError('PROJECT_COMPLETED_DOCUMENT_REQUIRED')
                entry,source,body=c._entry(queue,row,attempt)
                sha=entry['source_manifest_sha256']
                if not sha or entry['index_state']=='stale':raise ValueError('PROJECT_RESULT_UNAVAILABLE')
                if not old and member.get('result_sha256')!=sha:raise ValueError('PROJECT_SELECTION_RESULT_CHANGED')
                if mid in rebind and rebind[mid]!=sha:raise ValueError('PROJECT_REBIND_RESULT_CHANGED')
                member['result_sha256']=sha
                if old:changes.append({'member_id':mid,'previous_result_sha256':old['result_sha256'],'result_sha256':sha})
            docs.append(_merge(entry,member));new_sources[mid]=source;new_bodies[mid]=body
            if sum(len(v.encode()) for v in new_bodies.values())>c.MAX_TOTAL_BODY_BYTES:raise ValueError('PROJECT_TOTAL_BODY_LIMIT')
        overlay['binding_changes']=changes
        implementation=catalog['implementation_sha256'] if prior['members'] else _implementation()
        _commit(project,overlay,docs,new_sources,new_bodies,'structure_save',stopped,implementation)
    return status(root,key)


def refresh(root,key,expected_generation,stopped=None):
    project=_project(root,key)
    with c._lock(project),ExitStack() as stack:
        latest,structure,old_catalog,old_sources,_=_snapshot(project)
        if expected_generation!=latest.name:raise ValueError('PROJECT_GENERATION_CONFLICT')
        registry=_registry(root)
        for qid in sorted({m['queue_id'] for m in structure['members']}):
            if qid in registry and (registry[qid]/'queue.sqlite').is_file():stack.enter_context(batch.worker_lock(registry[qid]))
        _member_budget(registry,structure['members'])
        entries=[];sources={};bodies={};locator_count=0;artifact_total=0
        for member in structure['members']:
            if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
            mid=member['id']
            try:
                queue=registry[member['queue_id']];row,attempt=_rows(queue)[member['job_id']];entry,source,body=c._entry(queue,row,attempt)
                if entry['source_manifest_sha256']!=member['result_sha256']:raise ValueError('PROJECT_PIN_CHANGED')
                if source.get('run'):artifact_total+=c._budget(Path(source['run']),c._json(Path(source['run'])/'results/manifest.json',Path(source['run'])))
                if artifact_total>c.MAX_ARTIFACT_BYTES:raise ValueError('PROJECT_ARTIFACT_LIMIT')
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
                if isinstance(exc,ValueError) and str(exc)=='PROJECT_ARTIFACT_LIMIT':raise
                entry=next(d for d in old_catalog['documents'] if d['document_id']==mid)
                source=old_sources[mid];body='';entry.update(index_state='stale' if str(exc)=='PROJECT_PIN_CHANGED' else 'unavailable',location_count=0,location_scope='document',location_reason='원결과를 확인하지 못했습니다. 새 결과는 명시 재연결해야 합니다.')
                source['locator_map']={'locators':[],'reason':entry['location_reason']}
            mapping=source.get('locator_map',{});count=len(mapping.get('locators',[]))
            if locator_count+count>c.MAX_COLLECTION_LOCATORS:
                mapping.update(locators=[],reason='모음 위치 한도 초과');entry.update(location_scope='document',location_count=0,location_reason=mapping['reason'])
            else:locator_count+=count
            entries.append(_merge(entry,member));sources[mid]=source;bodies[mid]=body
        _commit(project,structure,entries,sources,bodies,'index_refresh',stopped)
    return status(root,key)


def status(root,key):
    project=_project(root,key)
    try:_,_,catalog,_,_=_validate(root,key)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        latest,structure,_,_,_=_snapshot(project)
        catalog={'id':key,**structure,'generation':latest.name,'state':'index_error','documents':[],'error':batch.safe_error(exc),'warnings':c.WARNINGS}
    catalog['exports']=_exports(root,key)
    return catalog


def list_projects(root):
    parent=core.safe_path(_state(root)/'project-collections',_state(root));result=[]
    if parent.is_dir():
        for child in sorted(parent.iterdir()):
            if c.ID.fullmatch(child.name):
                value=status(root,child.name);result.append({k:value[k] for k in ('id','title','generation','state')})
            if len(result)>=1000:break
    return result


def search(root,key,query='',*,title='',format='',state='',group='',tag='',scope='all',limit=20,match='keyword',semantic_jobs=None,cancelled=None):
    if scope not in {'all','original','annotation'}:raise ValueError('PROJECT_SEARCH_SCOPE_INVALID')
    for text in (query,title,format,state,group,tag):
        if not isinstance(text,str) or len(text)>c.MAX_QUERY or any(unicodedata.category(ch).startswith('C') for ch in text):raise ValueError('PROJECT_QUERY_LIMIT')
    if type(limit) is not int or not 1<=limit<=c.MAX_RESULTS:raise ValueError('PROJECT_RESULT_LIMIT')
    _,_,catalog,sources,bodies=_validate(root,key)
    catalog['documents']=[d for d in catalog['documents'] if (not group or d['group_id']==group) and
        (not tag or c._normalized(tag) in {c._normalized(t) for t in d['tags']}) and
        (not title or c._normalized(title) in c._normalized(d['title']+'\n'+d['original_filename']+'\n'+d['display_title']))]
    if match == 'similar':
        if scope!='original':raise ValueError('PROJECT_SIMILAR_ORIGINAL_REQUIRED')
        from .retrieval_guardian import ManagedSearch,Control
        def load():
            _,_,value,current_sources,current_bodies=_validate(root,key)
            value['documents']=[d for d in value['documents'] if (not group or d['group_id']==group) and
                (not tag or c._normalized(tag) in {c._normalized(t) for t in d['tags']})]
            return value,current_sources,current_bodies
        request=ManagedSearch(_project(root,key),load,query,title=title,format=format,state=state,limit=limit,include_display_title=True)
        return semantic_jobs.start(request) if semantic_jobs is not None else request.run(cancelled or Control())
    if match == 'exact' and scope == 'annotation':raise ValueError('PROJECT_EXACT_ORIGINAL_REQUIRED')
    original=c.search_catalog(catalog,sources,bodies,query,format=format,state=state,limit=limit,match=match)
    if match == 'exact':return original
    if scope=='original':return original
    terms=c._normalized(query).split();annotation=[]
    for d in catalog['documents']:
        if format and d['detected_format']!=format:continue
        if state and state not in (d['conversion_state'],d['quality_status'],d['index_state']):continue
        values=[('display_title',d['display_title']),('user_note',d['note']),('user_structure',' '.join(d['tags']))]
        for kind,text in values:
            if terms and text and all(t in c._normalized(text) for t in terms):
                excerpt,ranges,_=c._excerpt(text,terms);annotation.append({**d,'locator':None,'location_label':'사용자 메모 일치' if kind=='user_note' else '사용자 구조 일치',
                    'excerpt':excerpt,'excerpt_ranges':ranges,'match_ranges':[],'match_scope':kind,'body_available':d['index_state'] in {'indexed','empty_text','body_limit'},
                    'fallback_reason':'사용자 입력이며 원문에서 추출한 사실/위치가 아닙니다.'});break
    results=annotation if scope=='annotation' else original['results']+annotation
    count=len(annotation) if scope=='annotation' else original['hit_count']+len(annotation)
    docs={d['document_id'] for d in annotation}
    if scope=='all':
        docs.update(original['matched_document_ids'])
    return {**original,'results':results[:limit],'document_count':len(docs),'matched_count':len(docs),'hit_count':count,
            'returned_hit_count':len(results[:limit]),'truncated':count>len(results[:limit]),
            'omitted_hit_count':max(0,count-len(results[:limit]))}


def resolve_member(root,key,member_id):
    _,_,catalog,sources,_=_validate(root,key)
    entry=next((d for d in catalog['documents'] if d['document_id']==member_id),None)
    if not entry:raise ValueError('PROJECT_UNKNOWN_MEMBER')
    if entry['index_state'] not in {'indexed','empty_text','body_limit'}:raise ValueError('PROJECT_MEMBER_STALE')
    return {'queue_id':entry['queue_id'],'job_id':entry['job_id'],'result_sha256':entry['source_manifest_sha256'],'queue':_registry(root)[entry['queue_id']]}


def resolve_location(root,key,member_id,locator_id,*,profile='default',assets=None,image_paths=None,result_sha256=None):
    from . import locators
    resolve_member(root,key,member_id)
    _,_,catalog,sources,bodies=_validate(root,key);entry=next(d for d in catalog['documents'] if d['document_id']==member_id)
    source=sources[member_id];run=Path(source['run']);manifest=c._json(run/'results/manifest.json',run)
    return locators.navigation(run,manifest,entry['job_id'],bodies[member_id],locator_id,profile=profile,
        assets=assets or {},image_paths=image_paths or set(),result_sha256=result_sha256)


def _output(root,destination):
    root=_state(root);path=paths.directory_path(destination)
    if paths._overlap(path,root):raise ValueError('OUTPUT_STATE_OVERLAP')
    for queue in _registry(root).values():
        scope=flow._queue_scope(queue)
        if scope and paths._overlap(path,Path(scope['input_root'])):raise ValueError('INPUT_OUTPUT_OVERLAP')
    path.mkdir(parents=True,exist_ok=True,mode=0o700);paths._writable(path)
    return path


def confirm_output(root,key,destination):
    project=_project(root,key);path=_output(root,destination)
    token=secrets.token_hex(16);folder=core.safe_path(project/'output-confirmations',project);folder.mkdir(exist_ok=True,mode=0o700)
    core.write_new(folder/(token+'.local.json'),{'id':token,'path':str(path),'identity':paths._identity(path)})
    return {'id':token,'output_root':str(path),'confirmed':True}


def _destination(root,key,token):
    project=_project(root,key)
    if not isinstance(token,str) or not c.ID.fullmatch(token):raise ValueError('PROJECT_OUTPUT_CONFIRMATION_REQUIRED')
    value=c._json(project/'output-confirmations'/(token+'.local.json'),project,8192)
    path=_output(root,value['path'])
    if value['id']!=token or value['identity']!=paths._identity(path):raise ValueError('PROJECT_OUTPUT_CHANGED')
    return core.allocate_run(path)


def _literal(text):
    # Validated user text is literal; no raw HTML or user-controlled hrefs.
    return re.sub(r'([\\`*_{}\[\]<>!#|()])',r'\\\1',text)


def export(root,key,output_confirmation_id,stopped=None,*,contents='full'):
    c.validate_contents(contents)
    project=_project(root,key)
    with c._lock(project),ExitStack() as stack:
        _,structure,catalog,sources,_=_validate(root,key)
        if catalog['state']!='ready':raise ValueError('PROJECT_STALE')
        registry=_registry(root)
        for qid in sorted({m['queue_id'] for m in structure['members']}):stack.enter_context(batch.worker_lock(registry[qid]))
        # Revalidate under all queue locks; nothing can retarget the result pin.
        _,structure,catalog,sources,_=_validate(root,key)
        if catalog['state']!='ready':raise ValueError('PROJECT_STALE')
        new=_destination(root,key,output_confirmation_id)
        try:
            files={};docs=[]
            for entry in catalog['documents']:
                if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
                doc,collected=c.export_document(entry,sources[entry['document_id']],contents=contents);files.update(collected);docs.append(doc)
                if len(files)>c.MAX_FILES or sum(map(len,files.values()))>c.MAX_ARTIFACT_BYTES:raise ValueError('PROJECT_EXPORT_LIMIT')
            def item(doc):
                label=_literal(doc['display_title'] or doc['title']);link=quote(doc['reading_note'],safe='/.-_')
                line='- ['+label+'](<'+link+'>) — 원본: '+_literal(doc['original_filename'])+' · '+_literal(doc['detected_format'])+' · 품질: '+_literal(doc['quality_status'])+'\n'
                line+='  [출처·품질](<'+quote(doc['provenance'],safe='/.-_')+'>)\n'
                if doc.get('location_provenance'):line+='  [검증된 위치](<'+quote(doc['location_provenance'],safe='/.-_')+'>)\n'
                if doc['tags']:line+='  사용자 태그: '+', '.join(_literal(t) for t in doc['tags'])+'\n'
                if doc['note']:line+='  사용자 메모 (원문 추출/자동 요약 아님): '+_literal(doc['note']).replace('\n','\n  ')+'\n'
                return line
            index='# '+_literal(structure['title'])+'\n\n사용자 지정 구조이며 원문 분류·요약이 아닙니다.\n\n'+_literal(structure['description'])+'\n\n[출처와 사용 안내](<출처와%20사용%20안내.md>)\n\n'
            for group in structure['groups']:
                name='groups/group-'+group['id']+'.md';selected=[d for d in docs if d['group_id']==group['id']]
                index+='## ['+_literal(group['name'])+'](<'+name+'>)\n\n'+''.join(item(d) for d in selected)+'\n'
                # Group links are relative to their own one-level directory.
                group_note='# '+_literal(group['name'])+'\n\n[프로젝트 목록](<../프로젝트%20목록.md>)\n\n'
                for doc in selected:
                    line=item(doc);line=line.replace('](<documents/','](<../documents/');group_note+=line
                files[name]=group_note.encode()
            index+='## 그룹 없음\n\n'+''.join(item(d) for d in docs if not d['group_id'])
            files['프로젝트 목록.md']=index.encode()
            files['출처와 사용 안내.md']=('# 출처와 사용 안내\n\n[프로젝트 목록](<프로젝트%20목록.md>) · [공개 구조](<CATALOG.json>)\n\n'
                '표시 제목·그룹·태그·메모·순서는 사용자 입력입니다. 원문 사실·AI 요약이 아닙니다. 원문 source.md와 독립 번들 근거는 제품 내부에 보존됩니다. ZIP에는 선택한 내보내기 범위의 자료만 담습니다.\n\n'+
                '\n'.join(c.WARNINGS)+'\n\nneeds_review는 승인으로 바뀌지 않습니다. 전체 ZIP을 함께 이동하세요. Obsidian 실제 앱/앵커와 사용자 수용성은 미검증입니다. 홈 경로·private 파일·로그는 공개 목록에서 제외합니다. 원본문 민감정보 자동 제거 기능은 아닙니다.\n').encode()
            public={'schema':SCHEMA,'id':key,'title':structure['title'],'description':structure['description'],'groups':structure['groups'],
                    'generation':catalog['generation'],'structure_sha256':catalog['structure_sha256'],'profile':'obsidian','contents':contents,'documents':docs,
                    'warnings':c.WARNINGS,'files':[{'path':n,'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()} for n,b in files.items()]}
            files['CATALOG.json']=(json.dumps(public,ensure_ascii=False,indent=2)+'\n').encode()
            if len(files)>c.MAX_FILES or sum(map(len,files.values()))>c.MAX_ARTIFACT_BYTES:raise ValueError('PROJECT_EXPORT_LIMIT')
            prefix=c.obsidian_export.safe_filename(structure['title'],key);folder=new/prefix;folder.mkdir(mode=0o700)
            for name,data in files.items():
                if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
                path=core.safe_path(folder/bundles.local_asset_path(name),folder);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);core.write_new(path,data)
            name,zipped=bundles._archive_files(prefix,files)
            if stopped and stopped():raise ValueError('PROJECT_CANCELLED')
            core.write_new(new/name,zipped)
            artifacts=[{'path':p.relative_to(new).as_posix(),'sha256':core.digest(p)} for p in sorted(new.rglob('*')) if p.is_file()]
            registry_dir=core.allocate_run(project/'exports')
            receipt={'schema':SCHEMA,'status':'exported','export_id':registry_dir.name,'project_id':key,'generation':catalog['generation'],
                     'contents':contents,
                     'structure_sha256':catalog['structure_sha256'],'folder':prefix,'zip':name,'artifacts':artifacts}
            core.write_new(new/'export.json',receipt)
            core.write_new(registry_dir/'receipt.local.json',{**receipt,'export_run':str(new),'output_confirmation_id':output_confirmation_id})
        except Exception as exc:
            core.write_new(new/'failure.json',{'status':'failed','error':batch.safe_error(exc)});raise
    return new


def verified_export(root,key,export_id):
    project=_project(root,key)
    if not isinstance(export_id,str) or not c.RUN.fullmatch(export_id):raise ValueError('PROJECT_INVALID_EXPORT_ID')
    value=c._json(project/'exports'/export_id/'receipt.local.json',project)
    token=value['output_confirmation_id']
    if not isinstance(token,str) or not c.ID.fullmatch(token):raise ValueError('PROJECT_EXPORT_CHANGED')
    confirmation=c._json(project/'output-confirmations'/(token+'.local.json'),project,8192)
    parent=paths.directory_path(confirmation['path'])
    if confirmation['identity']!=paths._identity(parent):raise ValueError('PROJECT_EXPORT_CHANGED')
    destination=core.safe_path(Path(value['export_run']),parent)
    receipt=c._json(destination/'export.json',destination)
    if receipt!={k:v for k,v in value.items() if k not in {'export_run','output_confirmation_id'}}:raise ValueError('PROJECT_EXPORT_CHANGED')
    expected={a['path'] for a in value['artifacts']}|{'export.json'}
    if len(expected)>c.MAX_FILES+4:raise ValueError('PROJECT_EXPORT_LIMIT')
    actual=set();total=0
    for directory,dirs,names in os.walk(destination,followlinks=False):
        if any((Path(directory)/d).is_symlink() for d in dirs):raise ValueError('PROJECT_EXPORT_CHANGED')
        for name in names:
            p=core.safe_path(Path(directory)/name,destination);actual.add(p.relative_to(destination).as_posix());total+=p.stat().st_size
            if len(actual)>c.MAX_FILES+4 or total>c.MAX_EXPORT_BYTES:raise ValueError('PROJECT_EXPORT_LIMIT')
    if actual!=expected:raise ValueError('PROJECT_EXPORT_CHANGED')
    for a in value['artifacts']:
        p=core.safe_path(destination/bundles.local_asset_path(a['path']),destination)
        if core.digest(p)!=a['sha256']:raise ValueError('PROJECT_EXPORT_CHANGED')
    path=core.safe_path(destination/bundles.local_asset_path(value['zip']),destination)
    return path.name,path


def _exports(root,key):
    project=_project(root,key);parent=core.safe_path(project/'exports',project);found=[]
    if parent.is_dir():
        for p in sorted(parent.iterdir()):
            if c.RUN.fullmatch(p.name) and (p/'receipt.local.json').is_file():
                value=c._json(p/'receipt.local.json',project);item={k:value[k] for k in ('export_id','folder','zip','generation')};item['status']='exported'
                try:verified_export(root,key,p.name)
                except (OSError,ValueError,KeyError,TypeError):item.update(status='changed',error='PROJECT_EXPORT_CHANGED')
                found.append(item)
            if len(found)>1000:raise ValueError('PROJECT_EXPORT_LIMIT')
    return found


def main():
    parser=argparse.ArgumentParser(description='User-defined multi-task local project collections; no conversion or AI')
    parser.add_argument('--state-root',type=Path,default=core.PROJECT/'.local-runs/web');commands=parser.add_subparsers(dest='action',required=True)
    for action in ('candidates','list','create','status','save','refresh','search','confirm-output','export'):
        p=commands.add_parser(action)
        if action not in {'candidates','list','create'}:p.add_argument('project_id')
        if action=='create':p.add_argument('--title',required=True);p.add_argument('--description',default='')
        if action in {'save','refresh'}:p.add_argument('--expected-generation',required=True)
        if action=='save':p.add_argument('--structure-file',type=Path,required=True)
        if action=='search':
            p.add_argument('query',nargs='?',default='')
            for field in ('title','format','state','group','tag'):p.add_argument('--'+field,default='')
            p.add_argument('--scope',choices=('all','original','annotation'),default='all');p.add_argument('--limit',type=int,default=20)
            p.add_argument('--match',choices=('keyword','exact','similar'),default='keyword')
        if action=='confirm-output':p.add_argument('--output-dir',type=Path,required=True)
        if action=='export':
            p.add_argument('--output-confirmation-id',required=True)
            p.add_argument('--contents',choices=('compact','reading','full'),default='compact')
    args=parser.parse_args();stopped=[False]
    from .retrieval_guardian import Control
    search_control=Control()
    def stop(*_):stopped[0]=True;search_control.set()
    signal.signal(signal.SIGINT,stop)
    try:
        root=args.state_root
        if args.action=='candidates':value=candidates(root)
        elif args.action=='list':value={'projects':list_projects(root)}
        elif args.action=='create':value=create(root,args.title,args.description)
        elif args.action=='status':value=status(root,args.project_id)
        elif args.action=='save':
            file=paths.directory_path(args.structure_file.parent)/args.structure_file.name
            if file.is_symlink() or file.stat().st_size>MAX_METADATA_BYTES:raise ValueError('PROJECT_STRUCTURE_LIMIT')
            value=json.loads(file.read_text());value=save(root,args.project_id,args.expected_generation,**value,stopped=lambda:stopped[0])
        elif args.action=='refresh':value=refresh(root,args.project_id,args.expected_generation,stopped=lambda:stopped[0])
        elif args.action=='search':value=search(root,args.project_id,args.query,**{k:getattr(args,k) for k in ('title','format','state','group','tag','scope','limit','match')},cancelled=search_control)
        elif args.action=='confirm-output':value=confirm_output(root,args.project_id,args.output_dir)
        else:
            result=export(root,args.project_id,args.output_confirmation_id,stopped=lambda:stopped[0],contents=args.contents);value={'export_run':str(result),**c._json(result/'export.json',result)}
        print(json.dumps(value,ensure_ascii=False,indent=2));return 130 if value.get('status')=='cancelled' else 2 if value.get('state') in {'stale','index_error'} or value.get('status')=='failed' else 0
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,sqlite3.Error) as exc:
        print(json.dumps({'error':batch.safe_error(exc)},ensure_ascii=False));return 130 if stopped[0] else 2

if __name__=='__main__':raise SystemExit(main())
