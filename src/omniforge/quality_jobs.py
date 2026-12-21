"""Bounded local workers and append-only PDF candidate selections."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading


class Jobs:
    def __init__(self, root, manager):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.manager=manager;self.workers={};self.lock=threading.RLock()

    def _request(self, request_id):
        from . import convert as core
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request_id):
            raise ValueError('PDF_REPROCESS_REQUEST_INVALID')
        path=core.safe_path(self.root/request_id,self.root)
        if not (path/'request.json').is_file():raise ValueError('PDF_REPROCESS_REQUEST_UNKNOWN')
        return path

    def _locked(self,path):
        """Observe the durable worker lock after an app restart; never remove it."""
        lock=Path(path)/'worker.lock'
        if not lock.exists():return False
        descriptor=os.open(lock,os.O_RDWR|os.O_NOFOLLOW)
        try:
            try:fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return True
            return False
        finally:os.close(descriptor)

    def plan(self, queue, job, selected_pages=None, markdown_with_html=None):
        from .pdf_reprocess import plan
        return plan(self.manager,queue,job,selected_pages,markdown_with_html)

    def prepare(self, queue, job, request_id, *, selected_pages=None, markdown_with_html=None, full_document=False):
        from .pdf_reprocess import prepare
        from . import convert as core
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request_id):
            raise ValueError('PDF_REPROCESS_REQUEST_INVALID')
        if type(full_document) is not bool:raise ValueError('PDF_REPROCESS_OPTIONS_INVALID')
        with self.lock:
            fresh=not (self.root/request_id).exists()
            if full_document:
                from .pdf_full_candidate import prepare as prepare_full
                path=prepare_full(self.manager,queue,job,self.root,request_id,markdown_with_html=markdown_with_html)
            else:
                path=prepare(self.manager,queue,job,self.root,request_id,selected_pages=selected_pages,
                        markdown_with_html=markdown_with_html)
                if fresh:core.write_new(path/'request-pin.json',{'sha256':core.digest(path/'request.json')})
        return self.status(request_id)

    def prepare_full(self, queue, job, request_id, *, markdown_with_html=None):
        return self.prepare(queue,job,request_id,markdown_with_html=markdown_with_html,full_document=True)

    def history(self, queue_id=None, job_id=None, offset=0, limit=100, source_sha256=None):
        from . import convert as core
        from .pdf_reprocess import _read
        from .engine_tool_jobs import _history_paths, _history_state
        paths=_history_paths(self.root,queue_id,job_id,offset,limit,source_sha256);rows=[]
        for path in paths:
            try:
                request=_read(path/'request.json');pin=core.digest(path/'request.json')
                proofs=[]
                if (path/'request-pin.json').is_file():proofs.append(_read(path/'request-pin.json').get('sha256'))
                else:
                    commands=list((path/'invocations').glob('run-*/command.json'))
                    evidences=list((path/'candidates').glob('run-*/results/pdf-reprocess-evidence.json'))
                    if len(commands)+len(evidences)>1000:raise ValueError('PDF_REPROCESS_HISTORY_RESOURCE_LIMIT')
                    proofs.extend(_read(proof).get('request_sha256') for proof in commands+evidences)
                if pin not in proofs:raise ValueError('PDF_REPROCESS_REQUEST_PIN_UNAVAILABLE')
                plan=request['plan'];owner={'queue_id':plan['queue_id'],'job_id':plan['job_id'],
                    'source_sha256':plan['source_sha256']}
                if ((queue_id is not None and owner['queue_id']!=queue_id) or
                    (job_id is not None and owner['job_id']!=job_id) or
                    (source_sha256 is not None and owner['source_sha256']!=source_sha256)):continue
                selections=sorted((path/'selections').glob('run-*/selection.json'))
                if len(selections)>1000:raise ValueError('PDF_REPROCESS_HISTORY_RESOURCE_LIMIT')
                chosen=_read(selections[-1]) if selections else {'version_id':'baseline'}
                version=chosen.get('version_id') or Path(chosen.get('candidate','')).name
                if version!='baseline' and not re.fullmatch(r'run-[0-9]+',str(version)):
                    raise ValueError('PDF_REPROCESS_SELECTION_INVALID')
                with self.lock:worker=self.workers.get(path.name)
                active=self._locked(path) or bool(worker and worker['thread'].is_alive())
                rows.append({'request_id':path.name,'created_ns':(path/'request.json').stat().st_mtime_ns,
                    'owner':owner,'owners':[owner],'available':True,'retained':True,
                    'selected_pages':plan['selected_pages'],'markdown_with_html':plan['markdown_with_html'],
                    'current_version_id':version,'quality_approved':False,
                    'whole_document':plan.get('whole_document',False),
                    **_history_state(path,active)})
            except (OSError,ValueError,KeyError,TypeError):
                if any(value is not None for value in (queue_id,job_id,source_sha256)):continue
                rows.append({'request_id':path.name,'created_ns':path.stat().st_mtime_ns,
                    'state':'unavailable','available':False,'retained':True,
                    'reason':'PDF_REPROCESS_REQUEST_PROOF_UNAVAILABLE','owners':[]})
        rows.sort(key=lambda row:(row['created_ns'],row['request_id']),reverse=True)
        return {'total':len(rows),'offset':offset,'limit':limit,'requests':rows[offset:offset+limit]}

    def status(self, request_id):
        from .pdf_reprocess import _read
        path=self._request(request_id);request=_read(path/'request.json')
        events=sorted((path/'invocations').glob('run-*/finished.json')) if (path/'invocations').exists() else []
        with self.lock:active=self.workers.get(request_id)
        current=_read(events[-1]) if events else {'state':'ready'}
        locked=self._locked(path)
        if active and active['thread'].is_alive():current={'state':'running'}
        elif locked:current={'state':'running','reason':'preserved_owned_worker_lock_active'}
        elif (path/'invocations').exists():
            folders=sorted((path/'invocations').glob('run-*'))
            if folders and not (folders[-1]/'finished.json').exists():current={'state':'interrupted','reason':'owned_worker_not_active'}
        if not locked and (not active or not active['thread'].is_alive()) and (path/'invocations').exists():
            folders=sorted((path/'invocations').glob('run-*'))
            supervision=(active['invocation'] if active else folders[-1])/'supervised.json' if folders else None
            confirmed=supervision is not None and supervision.is_file() and _read(supervision).get('cleanup_confirmed') is True
            current={**current,'cleanup_confirmed':confirmed}
            if not confirmed:current.update(state='failed',reason='PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        versions=self.list_versions(request_id)
        comparison=None
        candidate_id=current.get('candidate_id')
        if candidate_id and re.fullmatch(r'run-[0-9]+',candidate_id):
            record=path/'candidates'/candidate_id/'comparison.json'
            if record.is_file():comparison=_read(record)
        selections=sorted((path/'selections').glob('run-*/selection.json')) if (path/'selections').exists() else []
        selected=_read(selections[-1]) if selections else {'version_id':'baseline'}
        if selected.get('candidate'):
            selected['version_id']=Path(selected['candidate']).name
        return {'request_id':request_id,**current,'plan':request['plan'],
                'versions':versions,'comparison':comparison,'current_selection':selected,
                'worker_active':bool(locked or active and active['thread'].is_alive())}

    def start(self, request_id, timeout=360):
        from . import convert as core, tools
        from .pdf_reprocess import _read
        from .process import run_process
        if type(timeout) not in (int,float) or not 0<timeout<=360:raise ValueError('PDF_REPROCESS_TIMEOUT_INVALID')
        path=self._request(request_id)
        with self.lock:
            if self.is_active():raise ValueError('WORKER_ALREADY_ACTIVE')
            invocation=core.allocate_run(path/'invocations');stop=threading.Event()
            command=[sys.executable,'-I','-B',str(Path(__file__)),'--request',str(path),
                     '--timeout',str(timeout),'--engine-registry',str(tools.REGISTRY),'--invocation',str(invocation)]
            core.write_new(invocation/'command.json',{'command':command,'request_sha256':core.digest(path/'request.json')})
            def supervise():
                cleanup_confirmed=False
                try:
                    with (invocation/'stdout.txt').open('xb') as out,(invocation/'stderr.txt').open('xb') as err:
                        code=run_process(command,cwd=core.PROJECT,env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'},
                            stdout=out,stderr=err,timeout=timeout+30,cancelled=stop.is_set)
                    cleanup_confirmed=True
                    if not (invocation/'finished.json').exists():
                        core.write_new(invocation/'finished.json',{'state':'interrupted' if stop.is_set() else 'failed',
                            'reason':'PDF_REPROCESS_WORKER_EXIT','exit_code':code})
                except BaseException as exc:
                    from .process import Cancelled
                    # These exceptions propagate only after run_process's
                    # finally block verified the owned guardian cleanup ACK.
                    cleanup_confirmed=isinstance(exc,(Cancelled,subprocess.TimeoutExpired))
                    if not (invocation/'finished.json').exists():
                        core.write_new(invocation/'finished.json',{'state':'interrupted' if stop.is_set() else 'failed',
                            'reason':'PDF_REPROCESS_SUPERVISION_FAILED'})
                finally:
                    core.write_new(invocation/'supervised.json',{'cleanup_confirmed':cleanup_confirmed})
            thread=threading.Thread(target=supervise,name='pdf-quality-'+request_id,daemon=True)
            self.workers[request_id]={'thread':thread,'stop':stop,'invocation':invocation};thread.start()
        return self.status(request_id)

    def cancel(self, request_id):
        self._request(request_id)
        with self.lock:
            worker=self.workers.get(request_id)
            if worker:worker['stop'].set()
        return self.status(request_id)

    def is_active(self):
        with self.lock:
            return (any(w['thread'].is_alive() for w in self.workers.values()) or
                    any(self._locked(path) for path in self.root.iterdir() if path.is_dir() and (path/'request.json').is_file()))

    def close(self):
        from .pdf_reprocess import _read
        with self.lock:workers=list(self.workers.values())
        for worker in workers:worker['stop'].set()
        for worker in workers:worker['thread'].join(timeout=15)
        for worker in workers:
            proof=worker['invocation']/'supervised.json'
            if worker['thread'].is_alive() or not proof.is_file() or _read(proof).get('cleanup_confirmed') is not True:
                raise RuntimeError('PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        if self.is_active():raise RuntimeError('PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        return {'workers_stopped':len(workers),'cleanup_confirmed':True}

    def list_versions(self, request_id):
        from . import convert as core
        from .pdf_reprocess import _read, verify_evidence
        path=self._request(request_id);versions=[]
        request=_read(path/'request.json')
        try:
            from .pdf_reprocess import _baseline
            resolved,_=_baseline(self.manager,request['queue'],request['job'])
            if resolved['identity']!=request['plan']['baseline']['identity']:
                raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
            versions.append({'id':'baseline','state':'verified','version':resolved['receipt']['version'],
                'manifest_sha256':request['plan']['baseline']['manifest_sha256'],
                'selected_pages':[],'adoption_gate':{'allowed':True,'reasons':[]},
                'quality_status':resolved['manifest']['quality']['status'],'meaning_verified':False})
        except (OSError,ValueError,KeyError,TypeError):
            versions.append({'id':'baseline','state':'unavailable','reason':'baseline_proof_changed'})
        for candidate in sorted((path/'candidates').glob('run-*')):
            if not (candidate/'completed.json').is_file():continue
            try:
                if request.get('schema')=='omniforge.pdf-full-candidate.v1':
                    from .pdf_full_candidate import verify_candidate
                    verified=verify_candidate(path,candidate,manager=self.manager)
                    result=verified['run']/'results';evidence={'selected_pages':[],'adoption_gate':verified['adoption_gate']}
                else:
                    result=candidate/'results';manifest=_read(result/'manifest.json')
                    evidence=verify_evidence(result,manifest)
                    if not core.is_complete(candidate):raise ValueError('PDF_REPROCESS_CANDIDATE_CHANGED')
                versions.append({'id':candidate.name,'manifest_sha256':core.digest(result/'manifest.json'),
                    'selected_pages':evidence['selected_pages'],'adoption_gate':evidence['adoption_gate'],
                    'whole_document':request.get('schema')=='omniforge.pdf-full-candidate.v1',
                    'state':'verified','quality_status':'needs_review','meaning_verified':False})
            except (OSError,ValueError,KeyError,TypeError):
                versions.append({'id':candidate.name,'state':'unavailable','reason':'candidate_proof_changed'})
        return versions

    def select(self, request_id, version_id, expected_manifest_sha256):
        from .pdf_reprocess import _read,_baseline,select_version
        from . import convert as core
        path=self._request(request_id);request=_read(path/'request.json')
        if not isinstance(version_id,str) or (version_id!='baseline' and not re.fullmatch(r'run-[0-9]+',version_id)):
            raise ValueError('PDF_REPROCESS_VERSION_INVALID')
        resolved,_=_baseline(self.manager,request['queue'],request['job'])
        if resolved['identity']!=request['plan']['baseline']['identity']:
            raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
        if version_id=='baseline':
            if expected_manifest_sha256!=request['plan']['baseline']['manifest_sha256']:
                raise ValueError('PDF_REPROCESS_CANDIDATE_CHANGED')
            event=core.allocate_run(path/'selections')
            value={'version_id':'baseline','manifest_sha256':expected_manifest_sha256,
                'owner_identity':resolved['identity'],'previous_versions_preserved':True,'quality_approved':False}
            core.write_new(event/'selection.json',value)
            return {**value,'selection_id':event.name}
        if request.get('schema')=='omniforge.pdf-full-candidate.v1':
            from .pdf_full_candidate import select
            return select(path,core.safe_path(path/'candidates'/version_id,path),manager=self.manager,
                          expected_manifest_sha256=expected_manifest_sha256)
        return select_version(path,core.safe_path(path/'candidates'/version_id,path),
            expected_manifest_sha256=expected_manifest_sha256,owner_identity=resolved['identity'])

    def candidate_view(self, request_id, version_id):
        from . import convert as core
        from .pdf_reprocess import _read,_baseline,verify_evidence
        path=self._request(request_id);request=_read(path/'request.json')
        if version_id=='baseline':
            resolved,_=_baseline(self.manager,request['queue'],request['job'])
            if (resolved['identity']!=request['plan']['baseline']['identity'] or
                    core.digest(resolved['run']/'results/manifest.json')!=request['plan']['baseline']['manifest_sha256']):
                raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
            return {'run':resolved['run'],'manifest':resolved['manifest'],'comparison':None,
                    'adoption_gate':{'allowed':True,'reasons':[]}}
        if not isinstance(version_id,str) or not re.fullmatch(r'run-[0-9]+',version_id):
            raise ValueError('PDF_REPROCESS_VERSION_INVALID')
        candidate=core.safe_path(path/'candidates'/version_id,path)
        if request.get('schema')=='omniforge.pdf-full-candidate.v1':
            from .pdf_full_candidate import verify_candidate
            return verify_candidate(path,candidate,manager=self.manager)
        manifest=_read(candidate/'results/manifest.json');evidence=verify_evidence(candidate/'results',manifest)
        if not core.is_complete(candidate):raise ValueError('PDF_REPROCESS_CANDIDATE_CHANGED')
        return {'run':candidate,'manifest':manifest,'comparison':_read(candidate/'comparison.json'),
                'adoption_gate':evidence['adoption_gate']}

    def candidate_result_root(self, request_id, version_id):
        return self.candidate_view(request_id,version_id)['run']/'results'


def _main():
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    from omniforge import convert as core,tools,batch
    from omniforge.pdf_reprocess import run,_read
    from omniforge.library_limits import memory_budget,file_deadline,DOCUMENT_RSS_BUDGET_BYTES,verify_monitor_health
    from omniforge.library_parallel import _isolated_native_inspections
    from omniforge.process import offline_orchestration
    from run_omniforge import project_scope
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path,required=True)
    parser.add_argument('--invocation',type=Path,required=True);parser.add_argument('--engine-registry',type=Path,required=True)
    parser.add_argument('--timeout',type=float,default=360);args=parser.parse_args()
    record=_read(args.request/'request.json');stop=[False]
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.__setitem__(0,True))
    try:
        tools.REGISTRY=args.engine_registry;core.load_installed_runtime()
        with project_scope(record.get('state_project_root')):
            core.safe_path(args.request,core.PROJECT);core.safe_path(args.invocation,args.request)
            with batch.worker_lock(args.request) as lock_fd, memory_budget(args.invocation/'supervision',
                    threshold=DOCUMENT_RSS_BUDGET_BYTES,sample_seconds=.1,scope='document'),\
                    file_deadline(args.timeout,lambda:stop[0]),\
                    _isolated_native_inspections(args.request,args.timeout,lock_fd,lambda:stop[0]),\
                    offline_orchestration():
                if record.get('schema')=='omniforge.pdf-full-candidate.v1':
                    from omniforge.pdf_full_candidate import run as full_run,verify_candidate
                    candidate,manifest=full_run(args.request,args.timeout,cancelled=lambda:stop[0],lock_fd=lock_fd)
                    verified=verify_candidate(args.request,candidate)
                    result=verified['run']/'results';allowed=verified['adoption_gate']['allowed']
                else:
                    candidate,manifest=run(args.request,args.timeout,cancelled=lambda:stop[0],lock_fd=lock_fd)
                    result=candidate/'results';allowed=manifest['processing']['pdf_reprocess']['adoption_allowed']
                verify_monitor_health()
                value={'state':'completed','candidate_id':candidate.name,
                       'manifest_sha256':core.digest(result/'manifest.json'),'adoption_allowed':allowed}
    except BaseException as exc:
        code=str(exc)
        value={'state':'interrupted' if stop[0] else 'failed',
               'reason':code if re.fullmatch('[A-Z][A-Z0-9_]*',code) else 'PDF_REPROCESS_WORKER_FAILED'}
    core.write_new(args.invocation/'finished.json',value)
    return 0 if value['state']=='completed' else 2


if __name__=='__main__':raise SystemExit(_main())
