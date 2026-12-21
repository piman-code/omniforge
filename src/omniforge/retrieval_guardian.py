"""Owned subprocess guardian for explicit, local text-only embedding execution.

Only the fixed installed interpreter/model are used by execute(). The private
monitor accepts argv for isolated regression workers; no web/CLI command input.
Model outputs stay unpublished until exit, cleanup, pins and hashes validate.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import threading
import time
from . import retrieval_embedding_trial as e, retrieval_trial as t

VERSION='embedding-owned-guardian-v1'
MAX_SECONDS=600
MAX_RSS=e.MAX_RSS
MAX_BYTES=e.MAX_BYTES
MAX_INPUT_BYTES=16*1024**2


def _snapshot():
    try:
        p=subprocess.run(['/bin/ps','-axo','pid=,ppid=,pgid=,rss=,stat=,lstart='],
                         stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=.5,check=True)
        if len(p.stdout)>2*1024**2:raise ValueError()
        rows={}
        for line in p.stdout.decode('ascii',errors='strict').splitlines():
            fields=line.split(None,5)
            if len(fields)!=6:continue
            pid,ppid,pgid,rss=map(int,fields[:4])
            rows[pid]={'ppid':ppid,'pgid':pgid,'rss':rss*1024,
                       'live':not fields[4].startswith('Z'),'start':fields[5]}
        return rows
    except (OSError,ValueError,subprocess.SubprocessError,UnicodeError):
        raise ValueError('EMBEDDING_PROCESS_OBSERVATION_FAILED') from None


def _owned(rows,pid,known):
    # A reaped PID can be reused. Never overwrite the recorded birth identity.
    root=rows.get(pid)
    reused=bool(root and pid in known and root['start']!=known[pid])
    owned={k for k,birth in known.items() if k in rows and rows[k]['start']==birth}
    if not reused:
        owned.update(k for k,v in rows.items() if v['pgid']==pid and
                     (k not in known or known[k]==v['start']))
        if root and (pid not in known or known[pid]==root['start']):owned.add(pid)
    while True:
        more={k for k,v in rows.items() if v['ppid'] in owned and
              (k not in known or known[k]==v['start'])}
        if more<=owned:break
        owned.update(more)
    for k in owned:known.setdefault(k,rows[k]['start'])
    return {k:rows[k] for k in owned if rows[k]['live']}


def _stop(proc,known,deadline):
    """Signal only an observed owned group or birth-matched descendants."""
    def send(sig):
        try:rows=_snapshot()
        except ValueError:
            # Popen retains the unreaped child identity. No group signal without observation.
            if proc.poll() is None:
                try:proc.send_signal(sig)
                except OSError:pass
            return
        owned=_owned(rows,proc.pid,known)
        if any(v['pgid']==proc.pid for v in owned.values()):
            try:os.killpg(proc.pid,sig)
            except OSError:pass
        for pid,row in owned.items():
            if row['pgid']!=proc.pid:
                try:os.kill(pid,sig)
                except OSError:pass
    send(signal.SIGTERM)
    grace=min(.4,max(0,deadline-time.monotonic()-.15))
    end=time.monotonic()+grace
    while time.monotonic()<end:
        proc.poll()
        try:
            if not _owned(_snapshot(),proc.pid,known):return True
        except ValueError:break
        time.sleep(.02)
    send(signal.SIGKILL)
    try:proc.wait(timeout=max(.01,deadline-time.monotonic()))
    except subprocess.TimeoutExpired:return False
    try:return not _owned(_snapshot(),proc.pid,known)
    except ValueError:return False


class Control:
    """One execution token: cancellation and final publication share a lock."""
    def __init__(self):
        self.lock=threading.RLock();self.event=threading.Event();self.committed=False
    def set(self):
        with self.lock:
            if self.committed:return False
            self.event.set();return True
    def is_set(self):return self.event.is_set()


def _supervise(argv,root,*,seconds=MAX_SECONDS,rss_limit=MAX_RSS,
               output_limit=MAX_BYTES,cancelled=None):
    if (type(seconds) not in (int,float) or not 0<seconds<=MAX_SECONDS or
        type(rss_limit) is not int or not 0<rss_limit<=MAX_RSS or
        type(output_limit) is not int or not 0<output_limit<=MAX_BYTES):
        raise ValueError('EMBEDDING_GUARDIAN_LIMIT')
    root=Path(root)
    if any(p.is_symlink() for p in (root,*root.parents)) or not root.is_dir():
        raise ValueError('EMBEDDING_UNSAFE_OUTPUT')
    if cancelled and cancelled.is_set():
        return {'status':'cancelled','reason':'EMBEDDING_CANCELLED','pid':None,
                'returncode':None,'cleanup_verified':True,'elapsed_seconds':0,'peak_rss_bytes':0}
    start=time.monotonic();deadline=start+seconds
    run_deadline=deadline-min(.75,seconds/4)
    result={'version':VERSION,'status':'failed','pid':None,'peak_rss_bytes':0,
            'output_bytes':0,'limits':{'seconds':seconds,'rss_bytes':rss_limit,'output_bytes':output_limit}}
    known={};proc=None;streams=selectors.DefaultSelector();written=0;logs=[]
    reason=None;cleanup=False
    try:
        for name in ('stdout.log','stderr.log'):logs.append((root/name).open('xb'))
        # Credentials, provider configuration and user command environment are not inherited.
        env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','PYTHONUTF8':'1',
             'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(Path(__file__).resolve().parents[1]),
             'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1',
             'HF_HUB_DISABLE_PROGRESS_BARS':'1','TOKENIZERS_PARALLELISM':'false'}
        proc=subprocess.Popen(argv,cwd=Path(__file__).resolve().parents[1],env=env,
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              start_new_session=True,shell=False,bufsize=0)
        result['pid']=proc.pid
        for stream,log in zip((proc.stdout,proc.stderr),logs):
            os.set_blocking(stream.fileno(),False);streams.register(stream,selectors.EVENT_READ,log)
        while True:
            rows=_snapshot();owned=_owned(rows,proc.pid,known)
            result['peak_rss_bytes']=max(result['peak_rss_bytes'],sum(x['rss'] for x in owned.values()))
            # Poll before cancel: an already terminal response cannot be relabelled by a late click.
            code=proc.poll()
            if result['peak_rss_bytes']>rss_limit:reason='EMBEDDING_RSS_LIMIT';break
            artifact=root/'WORKER-RESULT.json'
            if artifact.exists():
                if artifact.is_symlink() or not artifact.is_file():reason='EMBEDDING_UNSAFE_OUTPUT';break
                if artifact.stat().st_size+written>output_limit:reason='EMBEDDING_OUTPUT_LIMIT';break
            for key,_ in streams.select(.02):
                try:block=os.read(key.fileobj.fileno(),65536)
                except BlockingIOError:continue
                if not block:streams.unregister(key.fileobj);continue
                remaining=output_limit-written
                key.data.write(block[:remaining]);written+=min(remaining,len(block))
                if len(block)>remaining:reason='EMBEDDING_OUTPUT_LIMIT';break
            if reason:break
            if code is not None:
                if any(k!=proc.pid for k in owned):reason='EMBEDDING_CHILDREN_LEFT_RUNNING';break
                if not streams.get_map():
                    result.update(status='completed' if code==0 else 'failed',returncode=code)
                    if code:reason='EMBEDDING_WORKER_FAILED'
                    cleanup=True;break
            if cancelled and cancelled.is_set():reason='EMBEDDING_CANCELLED';break
            if time.monotonic()>=run_deadline:reason='EMBEDDING_TIMEOUT';break
    except KeyboardInterrupt:
        reason='EMBEDDING_CANCELLED'
    except ValueError as exc:
        reason=str(exc) if re.fullmatch(r'EMBEDDING_[A-Z_]+',str(exc)) else 'EMBEDDING_GUARDIAN_FAILED'
    except FileExistsError:raise
    except (OSError,subprocess.SubprocessError):reason='EMBEDDING_GUARDIAN_FAILED'
    finally:
        if proc is not None and not cleanup:cleanup=_stop(proc,known,deadline)
        if proc is not None:
            result['returncode']=proc.poll()
            for pipe in (proc.stdout,proc.stderr):pipe.close()
        streams.close()
        for log in logs:log.flush();log.close()
    result.update(reason=reason,cleanup_verified=cleanup,elapsed_seconds=time.monotonic()-start,
                  output_bytes=written,owned_processes_observed=len(known))
    if reason:result['status']='cancelled' if reason=='EMBEDDING_CANCELLED' else 'failed'
    if not cleanup:result.update(status='failed',reason=reason or 'EMBEDDING_CLEANUP_UNVERIFIED',cleanup_reason='EMBEDDING_CLEANUP_UNVERIFIED')
    if result['elapsed_seconds']>seconds and result['status']=='completed':
        result.update(status='failed',reason='EMBEDDING_TIMEOUT')
    return result


def validate_request(documents,queries,seconds):
    e.namespace(documents)
    if type(seconds) not in (int,float) or not 0<seconds<=MAX_SECONDS:
        raise ValueError('EMBEDDING_TIME_LIMIT')
    if not isinstance(queries,list) or not 1<=len(queries)<=e.MAX_QUERIES:
        raise ValueError('EMBEDDING_QUERY_LIMIT')
    seen=set()
    for q in queries:
        if not isinstance(q,dict) or set(q)!={'query_id','query','canonical_only'}:
            raise ValueError('EMBEDDING_QUERY_CONTRACT')
        if (not isinstance(q['query_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',q['query_id']) or
            q['query_id'] in seen or not isinstance(q['query'],str) or not q['query'].strip() or
            len(q['query'])>256 or type(q['canonical_only']) is not bool):
            raise ValueError('EMBEDDING_QUERY_LIMIT')
        seen.add(q['query_id'])
    if len(t.encoded({'documents':documents,'queries':queries}))>MAX_INPUT_BYTES:
        raise ValueError('EMBEDDING_INPUT_LIMIT')


def prepared_paths():
    code=Path(__file__).resolve().parents[1]
    project=code
    if code.name=='candidate' and code.parent.name.startswith('run-') and code.parents[2].name=='.local-runs':
        project=code.parents[3]
    prepared=project/'.local-runs/technical-completion-20261008/run-001'
    python=prepared/'.venv-embedding-trial/bin/python'
    model=prepared/'model-cache/embeddinggemma-2-914f7f89'
    if not python.is_file() or not model.is_dir():raise ValueError('EMBEDDING_RUNTIME_NOT_PREPARED')
    if any(p.is_symlink() for p in (prepared,*prepared.parents,model,*model.parents)):
        raise ValueError('EMBEDDING_UNSAFE_MODEL_PATH')
    return python,model


def _commit(root,value,revalidate,*,control=None):
    control=control or Control()
    data=t.encoded(value)
    if len(data)>MAX_BYTES:raise ValueError('EMBEDDING_OUTPUT_LIMIT')
    with control.lock:
        if control.is_set():raise ValueError('EMBEDDING_CANCELLED')
        if not revalidate():raise ValueError('EMBEDDING_SCOPE_CHANGED')
        if control.is_set():raise ValueError('EMBEDDING_CANCELLED')
        t._write(root,'RESULT.json',data)
        if not revalidate():raise ValueError('EMBEDDING_SCOPE_CHANGED')
        if control.is_set():raise ValueError('EMBEDDING_CANCELLED')
        t._write(root,'COMMITTED.json',t.encoded({'version':VERSION,'result_sha256':t.sha(data)}))
        control.committed=True


def read_result(root):
    data=t._read(root,'RESULT.json',MAX_BYTES)
    receipt=json.loads(t._read(root,'COMMITTED.json',65536))
    if receipt.get('version')!=VERSION or receipt.get('result_sha256')!=t.sha(data):
        raise ValueError('EMBEDDING_RESULT_CHANGED')
    return json.loads(data)


def execute(documents,queries,destination,*,seconds=MAX_SECONDS,cancelled=None,revalidate=lambda:True):
    """Blocking common entry point. No automatic retry, download or daemon."""
    validate_request(documents,queries,seconds)
    if cancelled is not None and not isinstance(cancelled,Control):raise ValueError('EMBEDDING_CANCEL_CONTRACT')
    cancelled=cancelled or Control()
    python,model=prepared_paths()
    root=t._new(destination)
    request={'version':VERSION,'documents':documents,'queries':queries,'seconds':seconds,
             'input_sha256':t.sha(t.encoded({'documents':documents,'queries':queries})),
             'model_id':e.MODEL_ID,'revision':e.REVISION,
             'guardian_sha256':t.sha(Path(__file__).read_bytes())}
    t._write(root,'REQUEST.json',t.encoded(request))
    sandbox=Path('/usr/bin/sandbox-exec')
    if not sandbox.is_file():raise ValueError('EMBEDDING_OFFLINE_SANDBOX_UNAVAILABLE')
    # ps is a set-id system utility that macOS cannot exec inside sandbox-exec.
    # Keep the observer outside; every model worker inherits network denial.
    argv=[str(sandbox),'-p','(version 1)(allow default)(deny network*)',
          str(python),'-B','-m','omniforge.retrieval_guardian','--worker',str(root)]
    outcome=_supervise(argv,root,seconds=seconds,cancelled=cancelled)
    t._write(root,'PROCESS.json',t.encoded(outcome))
    if outcome['status']!='completed':return {'status':outcome['status'],'process':outcome,'committed':False}
    value=json.loads(t._read(root,'WORKER-RESULT.json',MAX_BYTES))
    if value.get('status')!='completed':
        return {'status':'failed','error':value.get('error','EMBEDDING_WORKER_FAILED'),'process':outcome,'committed':False}
    e.validate_index(value['index'],documents)
    if [q.get('query_id') for q in value['queries']]!=[q['query_id'] for q in queries]:
        raise ValueError('EMBEDDING_QUERY_BINDING_INVALID')
    for q in value['queries']:e.validate_vector(q['vector'])
    if value.get('input_sha256')!=request['input_sha256']:raise ValueError('EMBEDDING_INPUT_CHANGED')
    if cancelled and cancelled.is_set():return {'status':'cancelled','process':outcome,'committed':False}
    value['process']=outcome
    try:_commit(root,value,revalidate,control=cancelled)
    except ValueError as exc:
        if str(exc)!='EMBEDDING_CANCELLED':raise
        return {'status':'cancelled','process':outcome,'committed':False}
    return {'status':'completed','process':outcome,'committed':True,'result_sha256':t.sha(t.encoded(value))}



class ManagedSearch:
    """One explicit query over verified selected results; no annotation encoding.

    A separate immutable sidecar binds the existing IDs/attempts/result hashes.
    Similarity is a document candidate, never an exact hit or physical locator.
    """
    def __init__(self,owner,loader,query,*,title='',format='',state='',limit=20,include_display_title=False):
        from . import document_collections as c
        if (not isinstance(query,str) or not query.strip() or len(query)>c.MAX_QUERY or
            any(ord(ch)<32 and not ch.isspace() for ch in query)):
            raise ValueError('EMBEDDING_QUERY_LIMIT')
        for text in (title,format,state):
            if not isinstance(text,str) or len(text)>c.MAX_QUERY or any(ord(ch)<32 and not ch.isspace() for ch in text):
                raise ValueError('COLLECTION_QUERY_LIMIT')
        if type(limit) is not int or not 1<=limit<=20:raise ValueError('EMBEDDING_SEARCH_LIMIT')
        if type(include_display_title) is not bool:raise ValueError('EMBEDDING_SEARCH_LIMIT')
        self.include_display_title=include_display_title
        self.owner=Path(owner)
        if any(p.is_symlink() for p in (self.owner,*self.owner.parents)) or not self.owner.is_dir():
            raise ValueError('EMBEDDING_UNSAFE_PATH')
        self.loader=loader;self.query=query;self.filters=dict(title=title,format=format,state=state,limit=limit)
        self.catalog,self.sources,self.bodies=loader()
        self.documents,self.scope_sha,self.excluded=self._documents(self.catalog,self.sources,self.bodies)
        self.queries=[{'query_id':'product-query','query':query,'canonical_only':False}]
        self.input_sha=t.sha(t.encoded({'documents':self.documents,'queries':self.queries}))
        validate_request(self.documents,self.queries,MAX_SECONDS)
        self.signature=t.sha(t.encoded({'namespace':e.namespace(self.documents),'input_sha256':self.input_sha,'guardian_version':VERSION,'guardian_sha256':t.sha(Path(__file__).read_bytes())}))
        self.view_signature=t.sha(t.encoded({'index':self.signature,'filters':self.filters,'display_title_filter':include_display_title}))
        self.parent=self.owner/'semantic-search'/self.signature

    def _documents(self,catalog,sources,bodies):
        pins=[];included=[];excluded=[]
        for row in catalog['documents']:
            key=row['document_id'];source=sources[key]
            pins.append({'id':key,'queue_id':row.get('queue_id'),'job_id':row.get('job_id'),
                'state':row['conversion_state'],'index_state':row['index_state'],
                'result_sha256':row.get('source_manifest_sha256'),'attempt_id':source.get('attempt_id')})
            if row['index_state'] in {'stale','unavailable','index_error'}:
                raise ValueError('EMBEDDING_SCOPE_STALE')
            if row['conversion_state']!='completed':
                excluded.append({'document_id':key,'reason':'NO_COMPLETED_BODY','state':row['conversion_state']});continue
            if row['index_state'] in {'stale','unavailable','index_error','no_body'}:
                raise ValueError('EMBEDDING_SCOPE_STALE')
            if row['index_state']=='body_limit':raise ValueError('EMBEDDING_BODY_LIMIT')
            if not bodies.get(key):
                excluded.append({'document_id':key,'reason':'EMPTY_SEARCHABLE_TEXT','state':'completed'});continue
            if source.get('manifest_sha256')!=row.get('source_manifest_sha256'):
                raise ValueError('EMBEDDING_SCOPE_CHANGED')
            included.append((row,source))
        scope=t.sha(t.encoded({'owner_sha256':t.sha(str(self.owner).encode()),'id':catalog['id'],
            'generation':catalog.get('index_generation',catalog.get('generation')),
            'structure_sha256':catalog.get('structure_sha256'),'pins':pins}))
        documents=[{'document_id':row['document_id'],'title':row.get('original_title',row['title']),
            'body':bodies[row['document_id']],'canonical':None,'record_state':'unknown','source_path':'',
            'source_binding':{'result_sha256':source['manifest_sha256'],
                              'attempt_id':source['attempt_id'],'scope_sha256':scope}} for row,source in included]
        if not documents:raise ValueError('EMBEDDING_NO_SEARCHABLE_DOCUMENTS')
        e.namespace(documents)
        return documents,scope,excluded

    def current(self):
        try:
            catalog,sources,bodies=self.loader();documents,scope,_=self._documents(catalog,sources,bodies)
            return scope==self.scope_sha and e.namespace(documents)==e.namespace(self.documents)
        except (ValueError,OSError,KeyError,TypeError):return False

    def _checked(self,value):
        if not self.current():raise ValueError('EMBEDDING_SCOPE_CHANGED')
        e.validate_index(value['index'],self.documents)
        if value.get('input_sha256')!=self.input_sha or len(value.get('queries',[]))!=1 or value['queries'][0].get('query_id')!='product-query':
            raise ValueError('EMBEDDING_QUERY_BINDING_INVALID')
        e.validate_vector(value['queries'][0].get('vector'))
        return value

    def cached(self):
        if not self.parent.exists():return None
        if any(p.is_symlink() for p in (self.parent,self.parent.parent)) or not self.parent.is_dir():
            raise ValueError('EMBEDDING_UNSAFE_PATH')
        runs=list(self.parent.iterdir())
        if len(runs)>64:raise ValueError('EMBEDDING_SAVED_RUN_LIMIT')
        for root in sorted(runs,reverse=True):
            if root.is_symlink():raise ValueError('EMBEDDING_UNSAFE_PATH')
            if re.fullmatch(r'run-[0-9]{3,6}',root.name) and (root/'COMMITTED.json').exists():
                return self._checked(read_result(root))
        return None

    def _destination(self):
        parent=self.owner/'semantic-search'
        if parent.is_symlink():raise ValueError('EMBEDDING_UNSAFE_PATH')
        parent.mkdir(exist_ok=True,mode=0o700)
        if len(list(parent.iterdir()))>=64 and not self.parent.exists():raise ValueError('EMBEDDING_SAVED_RUN_LIMIT')
        self.parent.mkdir(exist_ok=True,mode=0o700)
        for number in range(1,65):
            destination=self.parent/f'run-{number:03d}'
            if not destination.exists():return destination
        raise ValueError('EMBEDDING_SAVED_RUN_LIMIT')

    def present(self,value):
        from . import document_collections as c
        self._checked(value)
        # Metadata filters retain the existing normalized comparison. They do
        # not enter embeddings or infer current/approved status from similarity.
        eligible=c.search_catalog(self.catalog,self.sources,self.bodies,'',
            title='' if self.include_display_title else self.filters['title'],format=self.filters['format'],state=self.filters['state'],limit=c.MAX_RESULTS)
        allowed=set(eligible['matched_document_ids']);rows={d['document_id']:d for d in self.catalog['documents']}
        if self.include_display_title and self.filters['title']:
            allowed={key for key in allowed if c._normalized(self.filters['title']) in c._normalized(
                rows[key]['title']+'\n'+rows[key]['original_filename']+'\n'+rows[key].get('display_title',''))}
        # rank()'s experiment bound is 20. Rank all verified rows locally so a
        # metadata filter cannot silently discard candidates before filtering.
        scores={r['document_id']:sum(a*b for a,b in zip(value['queries'][0]['vector'],r['vector'])) for r in value['index']['vectors']}
        ranked=sorted(self.documents,key=lambda d:(-scores[d['document_id']],d['document_id']))
        matches=[d for d in ranked if d['document_id'] in allowed]
        results=[]
        for d in matches[:self.filters['limit']]:
            row=rows[d['document_id']]
            results.append({**row,'locator':None,'location_label':'유사 문서 후보 · 본문 앞부분',
                'excerpt':d['body'][:c.MAX_EXCERPT],'excerpt_ranges':[],'match_ranges':[],
                'match_scope':'semantic_candidate','body_available':True,'similarity':scores[d['document_id']],
                'fallback_reason':'표현이 비슷한 문서 후보입니다. 일치 위치·정본·내용 정확성을 확인한 결과는 아닙니다. 문서 전체를 열어 대조하세요.'})
        return {'id':self.catalog['id'],'title':self.catalog.get('title',''),'state':self.catalog.get('state','ready'),
            'status':'completed','match':'similar','query':self.query,'results':results,'document_count':len(matches),
            'matched_count':len(matches),'hit_count':len(matches),'returned_hit_count':len(results),
            'matched_document_ids':[d['document_id'] for d in matches],
            'omitted_hit_count':len(matches)-len(results),'truncated':len(matches)>len(results),
            'selected_document_count':len(self.catalog['documents']),'encoded_document_count':len(self.documents),
            'excluded_document_count':len(self.excluded),'excluded_documents':self.excluded,
            'warnings':['유사도는 의미 정확성·승인·최신성의 보증이 아닙니다. 이미지 속 미추출 내용은 검색하지 않습니다.'],
            'model_id':e.MODEL_ID,'model_revision':e.REVISION,'input_sha256':self.input_sha,
            'index_namespace_sha256':value['index']['namespace_sha256'],'process':value.get('process',{})}

    def publish_cached(self,value,control):
        """Cache-only publication: missing/changed commits never start a model.

        Jobs may call this while coordinating other attempts. Revalidate the
        immutable snapshot without falling back to a slow owned worker.
        """
        with control.lock:
            if control.is_set():return {'status':'cancelled','results':[],'match':'similar','committed':False,'process':{'pid':None,'cleanup_verified':True}}
            current=self.cached()
            if current is None:raise ValueError('EMBEDDING_RESULT_UNCOMMITTED')
            if t.sha(t.encoded(current))!=t.sha(t.encoded(value)):raise ValueError('EMBEDDING_RESULT_CHANGED')
            result=self.present(current)
            if control.is_set():return {'status':'cancelled','results':[],'match':'similar','committed':False,'process':{'pid':None,'cleanup_verified':True}}
            control.committed=True
            return result

    def run(self,control):
        if control.is_set():return {'status':'cancelled','results':[],'match':'similar','committed':False,'process':{'pid':None,'cleanup_verified':True}}
        value=self.cached()
        if value is None:
            outcome=execute(self.documents,self.queries,self._destination(),cancelled=control,revalidate=self.current)
            if outcome['status']!='completed':return {**outcome,'results':[],'match':'similar'}
            # Only a committed and currently pinned result is public.
            value=self.cached()
            if value is None:raise ValueError('EMBEDDING_RESULT_UNCOMMITTED')
        return self.publish_cached(value,control)


class Jobs:
    """Bounded application-owned search attempts; cancellation never touches conversion."""
    def __init__(self):
        self.lock=threading.RLock();self.records={};self.closing=False

    @staticmethod
    def _safe_error(exc):
        code=str(exc)
        return code if re.fullmatch(r'(?:EMBEDDING|COLLECTION|PROJECT)_[A-Z0-9_]+',code) else 'EMBEDDING_EXECUTION_FAILED'

    def start(self,request):
        import uuid
        with self.lock:
            if self.closing:raise ValueError('EMBEDDING_SHUTTING_DOWN')
            existing=next((r for r in self.records.values() if r['view_signature']==request.view_signature and r['status'] in {'running','cancelling','completed'}),None)
            if existing:return self.status(existing['id'])
            cached=request.cached()
            if cached is None and any(r['status'] in {'running','cancelling'} for r in self.records.values()):raise ValueError('EMBEDDING_SEARCH_BUSY')
            if len(self.records)>=64:raise ValueError('EMBEDDING_JOB_LIMIT')
            record={'id':uuid.uuid4().hex,'signature':request.signature,'view_signature':request.view_signature,'request':request,'control':Control(),
                    'status':'running','started':time.monotonic(),'result':None,'error':None,'thread':None}
            self.records[record['id']]=record
            def work(cached_value=None):
                try:
                    result=(request.publish_cached(cached_value,record['control'])
                            if cached_value is not None else request.run(record['control']))
                    with self.lock:record.update(status=result['status'],result=result)
                except Exception as exc:
                    with self.lock:record.update(status='failed',error=self._safe_error(exc))
            if cached is not None:work(cached)
            else:
                thread=threading.Thread(target=work,daemon=True);record['thread']=thread;thread.start()
            return self.status(record['id'])

    def status(self,key):
        with self.lock:
            record=self.records.get(key)
            if record is None:raise ValueError('EMBEDDING_UNKNOWN_JOB')
            if record['status']=='completed':
                if not record['request'].current():return {'id':key,'status':'stale','error':'EMBEDDING_SCOPE_CHANGED','results':[]}
                try:
                    value=record['request'].cached()
                    if value is None:raise ValueError('EMBEDDING_RESULT_UNCOMMITTED')
                    return {**record['request'].present(value),'id':key,'search_id':key}
                except (ValueError,OSError,KeyError,TypeError) as exc:
                    return {'id':key,'status':'failed','error':self._safe_error(exc),'results':[]}
            return {'id':key,'status':record['status'],'elapsed_seconds':time.monotonic()-record['started'],
                'error':record['error'] or (record.get('result') or {}).get('error'),'results':[],'match':'similar',
                'process':(record.get('result') or {}).get('process',{})}

    def cancel(self,key):
        with self.lock:
            record=self.records.get(key)
            if record is None:raise ValueError('EMBEDDING_UNKNOWN_JOB')
            accepted=record['status'] in {'running','cancelling'} and record['control'].set()
            if accepted:record['status']='cancelling'
            return {**self.status(key),'cancel_accepted':accepted}

    def close(self):
        with self.lock:
            self.closing=True;records=list(self.records.values())
            for r in records:
                if r['status'] in {'running','cancelling'}:r['control'].set()
        deadline=time.monotonic()+5
        for r in records:
            if r['thread'] is None:continue
            r['thread'].join(max(0,deadline-time.monotonic()))
            if r['thread'].is_alive():raise RuntimeError('EMBEDDING_SHUTDOWN_NOT_CONFIRMED')

def _worker(root):
    request=json.loads(t._read(root,'REQUEST.json',MAX_INPUT_BYTES))
    documents=request['documents'];queries=request['queries'];seconds=request['seconds']
    validate_request(documents,queries,seconds)
    if request['version']!=VERSION or request['model_id']!=e.MODEL_ID or request['revision']!=e.REVISION:
        raise ValueError('EMBEDDING_REQUEST_CHANGED')
    if request.get('guardian_sha256')!=t.sha(Path(__file__).read_bytes()):raise ValueError('EMBEDDING_WORKER_VERSION_CHANGED')
    expected=t.sha(t.encoded({'documents':documents,'queries':queries}))
    if request['input_sha256']!=expected:raise ValueError('EMBEDDING_INPUT_CHANGED')
    import socket
    sock=socket.socket()
    try:
        try:
            sock.connect(('127.0.0.1',9))
            raise ValueError('EMBEDDING_NETWORK_DENY_UNVERIFIED')
        except PermissionError as exc:
            network={'denied':True,'errno':exc.errno,'scope':'model_worker_and_descendants'}
    finally:sock.close()
    _,model=prepared_paths();start=time.monotonic()
    value={'status':'failed','input_sha256':expected,'network_probe':network}
    try:
        encoder=e.Encoder(model,seconds=seconds)
        index=encoder.index(documents)
        query_vectors=[{'query_id':q['query_id'],'vector':encoder.encode(query=q['query'])} for q in queries]
        value.update(status='completed',index=index,queries=query_vectors,actual_tokens=encoder.tokens,
                     encoding_calls=encoder.calls,load_seconds=encoder.load_seconds,
                     peak_worker_rss_bytes=encoder.check(),runtime={'torch':encoder.torch.__version__,
                     'transformers':'5.19.0'},elapsed_seconds=time.monotonic()-start)
    except Exception as exc:
        code=str(exc)
        value['error']=code if re.fullmatch(r'EMBEDDING_[A-Z_]+',code) else 'EMBEDDING_WORKER_FAILED'
    data=t.encoded(value)
    if len(data)>MAX_BYTES:raise ValueError('EMBEDDING_OUTPUT_LIMIT')
    t._write(root,'WORKER-RESULT.json',data)
    return 0 if value['status']=='completed' else 2


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',type=Path,required=True)
    args=parser.parse_args()
    raise SystemExit(_worker(args.worker))
