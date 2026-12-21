"""Own a fresh, network-denied native inspector without changing profiles."""
import json
import errno
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import copy
import hashlib
import time

SCHEMA='omniforge.native-inspection.v1'
MAX_METADATA_BYTES=16*1024**2
RSS_BYTES=640*1024**2
NETWORK_POLICY='(version 1)(allow default)(deny network*)'


def _profile_pin_paths(core, source_image):
    resources=core.PROJECT.parent
    paths=[Path(__file__),Path(__file__).with_name('native_inspection_worker.py'),
           Path(source_image.__file__),Path(source_image.__file__).with_name('source_render_worker.py'),
           Path(core.__file__),Path(__file__).with_name('library_parallel.py'),
           Path(__file__).with_name('process.py'),Path(__file__).with_name('library_limits.py'),
           resources/'native-config.json',resources/'portable-payload.json',resources.parent/'Info.plist',
           source_image.LO_BIN,source_image.LO_APP/'Contents/Info.plist',resources/'preserved-state.json']
    return paths


def _profile_optional_paths(core,source_image):
    resources=core.PROJECT.parent
    # An absent standard-candidate configuration is a pinned state, not a file
    # silently omitted from verification. Appearance invalidates a cache hit.
    return {resources/'native-config.json',resources/'portable-payload.json',resources.parent/'Info.plist',
            resources/'preserved-state.json',source_image.LO_BIN,source_image.LO_APP/'Contents/Info.plist'}


def _verify_profile_pin(core,path,pin):
    core.safe_path(path,path.parent)
    if pin is None:
        if path.exists() or path.is_symlink():raise ValueError('absent profile input appeared')
    elif not path.is_file() or core.digest(path)!=pin:
        raise ValueError('profile input changed')


def verify_image_inventory(root, assets, project_root):
    """Bind read-only image probes to approved payload files and exact bytes."""
    from . import convert as core
    if root is None or not isinstance(assets,list):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_ASSETS_INVALID')
    root=core.safe_path(Path(root),Path(project_root))
    for asset in assets:
        if (not isinstance(asset,dict) or set(asset)!={'path','bytes','sha256'}
                or not isinstance(asset['path'],str) or not asset['path']
                or Path(asset['path']).is_absolute() or '..' in Path(asset['path']).parts
                or type(asset['bytes']) is not int or asset['bytes']<=0
                or not isinstance(asset['sha256'],str) or not re.fullmatch('[a-f0-9]{64}',asset['sha256'])):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_ASSETS_INVALID')
        file=core.safe_path(root/asset['path'],root)
        if not file.is_file() or file.stat().st_size!=asset['bytes'] or core.digest(file)!=asset['sha256']:
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_ASSET_CHANGED')


def valid_image_dimensions(result, assets):
    if not isinstance(result,list) or len(result)!=len(assets): return False
    allowed={'path','bytes','sha256','decoded','width','height','decode_status','file_structure_verified'}
    for original,item in zip(assets,result):
        if (not isinstance(item,dict) or not set(item)<=allowed
                or any(item.get(key)!=value for key,value in original.items())
                or type(item.get('decoded')) is not bool): return False
        if item['decoded'] or item.get('decode_status')=='large_image_pixels_not_verified':
            if any(type(item.get(key)) is not int or item[key]<0 for key in ('width','height')): return False
        if not item['decoded'] and item.get('decode_status') not in ('large_image_pixels_not_verified','unsupported_or_invalid_image'):
            return False
        if item.get('decode_status')=='large_image_pixels_not_verified' and item.get('file_structure_verified') is not True:
            return False
    return True


def inspect(operation, *, source=None, root=None, manifest=None, assets=None, work_root,
            deadline_seconds=300, cancelled=None, lock_fd=None, _completion_trace=None):
    from . import convert as core, library_limits, process, source_image, tools
    if (not isinstance(deadline_seconds,(int,float)) or isinstance(deadline_seconds,bool)
            or not math.isfinite(deadline_seconds) or not 0<deadline_seconds<=3600):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_DEADLINE_INVALID')
    if operation not in ('pdf_admission','verify_evidence','read_reference','profile','image_dimensions','word_boundary_plan'):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_OPERATION_INVALID')
    if _completion_trace is not None and (operation!='profile' or not isinstance(_completion_trace,dict)):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_TRACE_INVALID')
    if operation in ('read_reference','image_dimensions','word_boundary_plan') and source is None:
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_SOURCE_UNAVAILABLE')
    work=core.allocate_run(Path(work_root))
    first_pins={}
    if _completion_trace is not None:
        try:
            for path in _profile_pin_paths(core,source_image):
                core.safe_path(path,path.parent)
                if not path.exists() and path in _profile_optional_paths(core,source_image):
                    first_pins[path]=None
                else:first_pins[path]=core.digest(path)
        except (TimeoutError,process.Cancelled,library_limits.MemoryBudgetExceeded):raise
        except (OSError,ValueError,RuntimeError):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED') from None
    worker=Path(__file__).with_name('native_inspection_worker.py')
    source=Path(source).absolute() if source is not None else None
    if source is not None: core.safe_path(source,source.parent)
    root=Path(root).absolute() if root is not None else None
    project_root=Path(getattr(core,'STATE_PROJECT_ROOT',core.PROJECT))
    manifest_hash=None
    if operation in ('image_dimensions','word_boundary_plan'):
        verify_image_inventory(root,assets,project_root)
        # Keep request/result binding independent of mutable caller dictionaries.
        assets=[dict(asset) for asset in assets]
    if operation=='verify_evidence':
        if root is None or not isinstance(manifest,dict):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_MANIFEST_INVALID')
        core.safe_path(root,project_root)
        actual=core.safe_path(root/'manifest.json',root)
        if not actual.is_file() or actual.stat().st_size>MAX_METADATA_BYTES or json.loads(actual.read_text())!=manifest:
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_MANIFEST_CHANGED')
        manifest_hash=core.digest(actual)
    request=dict(schema=SCHEMA,operation=operation,state_project_root=str(getattr(core,'STATE_PROJECT_ROOT','')) or None,
        engine_registry=str(tools.REGISTRY),source=str(source) if source is not None else None,
        source_sha256=core.digest(source) if source is not None else None,root=str(root) if root is not None else None,
        manifest_sha256=manifest_hash,manifest=manifest,helper_sha256=core.digest(Path(source_image.__file__)),
        worker_sha256=core.digest(worker),deadline_seconds=deadline_seconds,owner_pid=os.getpid(),network_policy=NETWORK_POLICY)
    if operation=='verify_evidence':
        request['chunk_helper_sha256']=core.digest(Path(__file__).with_name('pdf_chunks.py'))
    if operation=='image_dimensions':
        from . import documents
        request['assets']=assets
        request['dimensions_helper_sha256']=core.digest(Path(documents.__file__))
    if operation=='word_boundary_plan':
        from . import word_boundaries
        if len(assets)!=1 or assets[0]['path']!='source.json' or assets[0]['bytes']>MAX_METADATA_BYTES:
            raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_INPUT_INVALID')
        request['assets']=assets
        request['boundary_helper_sha256']=core.digest(Path(word_boundaries.__file__))
    if operation=='read_reference':
        request['reference_helper_sha256']=core.digest(Path(core.__file__))
    encoded=json.dumps(request,ensure_ascii=False).encode()
    if len(encoded)>MAX_METADATA_BYTES: raise RuntimeError('PROCESS_NATIVE_INSPECTION_METADATA_LIMIT')
    core.write_new(work/'request.json',encoded)
    request_hash=hashlib.sha256(encoded).hexdigest()
    if _completion_trace is not None:first_pins[work/'request.json']=request_hash
    command=[sys.executable,'-I','-B',str(worker),str(work)]
    def pins():
        try:
            core.safe_path(work/'request.json',work)
            core.safe_path(Path(source_image.__file__),Path(source_image.__file__).parent)
            core.safe_path(worker,worker.parent)
            if operation=='read_reference': core.safe_path(Path(core.__file__),Path(core.__file__).parent)
            if operation=='image_dimensions':
                core.safe_path(Path(documents.__file__),Path(documents.__file__).parent)
                verify_image_inventory(root,assets,project_root)
            if operation=='word_boundary_plan':
                core.safe_path(Path(word_boundaries.__file__),Path(word_boundaries.__file__).parent)
                verify_image_inventory(root,assets,project_root)
            if source is not None: core.safe_path(source,source.parent)
            if operation=='verify_evidence':
                core.safe_path(root/'manifest.json',project_root)
                chunk_helper=core.safe_path(Path(__file__).with_name('pdf_chunks.py'),Path(__file__).parent)
                if core.digest(chunk_helper)!=request['chunk_helper_sha256']:
                    raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
            for path,pin in first_pins.items():
                _verify_profile_pin(core,path,pin)
            changed=(core.digest(work/'request.json')!=request_hash
                or core.digest(Path(source_image.__file__))!=request['helper_sha256']
                or core.digest(worker)!=request['worker_sha256']
                or operation=='read_reference' and core.digest(Path(core.__file__))!=request['reference_helper_sha256']
                or source is not None and core.digest(source)!=request['source_sha256']
                or operation=='image_dimensions' and core.digest(Path(documents.__file__))!=request['dimensions_helper_sha256']
                or operation=='word_boundary_plan' and core.digest(Path(word_boundaries.__file__))!=request['boundary_helper_sha256']
                or operation=='verify_evidence' and core.digest(root/'manifest.json')!=manifest_hash)
        except (OSError,ValueError,RuntimeError): changed=True
        if changed: raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
    registered=[None]
    owned_processes=[]
    def observe():
        if registered[0] is None and (work/'ready.marker').is_file():
            ready=work/'ready.json'
            if ready.is_symlink() or not ready.is_file() or ready.stat().st_size>4096:
                raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNER_CHANGED')
            raw=ready.read_bytes();owned=json.loads(raw);pid=owned.get('worker_pid')
            if (type(pid) is not int or pid<=0 or owned.get('owner_pid')!=os.getpid()
                    or owned.get('request_sha256')!=request_hash or core.digest(work/'request.json')!=request_hash
                    or owned.get('helper_sha256')!=request['helper_sha256']
                    or operation=='verify_evidence' and owned.get('chunk_helper_sha256')!=request['chunk_helper_sha256']
                    or operation=='read_reference' and owned.get('reference_helper_sha256')!=request['reference_helper_sha256']
                    or operation=='image_dimensions' and owned.get('dimensions_helper_sha256')!=request['dimensions_helper_sha256']
                    or operation=='word_boundary_plan' and owned.get('boundary_helper_sha256')!=request['boundary_helper_sha256']
                    or owned.get('worker_sha256')!=request['worker_sha256'] or owned.get('network_denied') is not True):
                raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNER_CHANGED')
            if _completion_trace is not None:
                first_pins[ready]=hashlib.sha256(raw).hexdigest()
                marker=core.safe_path(work/'ready.marker',work)
                if marker.read_bytes()!=b'':raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNER_CHANGED')
                first_pins[marker]=hashlib.sha256(b'').hexdigest()
            library_limits.register_document(pid,RSS_BYTES)
            registered[0]=pid
            if _completion_trace is not None:
                sample={};library_limits.owned_rss(os.getpid(),sample)
                rows={row['pid']:row for row in sample.get('contributors',[])}
                anchor=rows.get(pid,{}).get('ppid')
                guardian=rows.get(anchor,{}).get('ppid')
                if (sample.get('contributors_truncated') or anchor not in rows or guardian not in rows
                        or rows[guardian]['ppid']!=os.getpid()
                        or len({os.getpid(),pid,anchor,guardian})!=4):
                    raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNERSHIP_UNAVAILABLE')
                owned_processes.extend([pid,anchor,guardian])
            owned_raw=(json.dumps(owned,ensure_ascii=False,indent=2)+'\n').encode()
            core.write_new(work/'owned.json',owned_raw)
            if _completion_trace is not None:first_pins[work/'owned.json']=hashlib.sha256(owned_raw).hexdigest()
            core.write_new(work/'owned.marker',b'')
            if _completion_trace is not None:first_pins[work/'owned.marker']=hashlib.sha256(b'').hexdigest()
        return bool(cancelled and cancelled())
    try:
        with (work/'stdout.txt').open('xb') as stdout,(work/'stderr.txt').open('xb') as stderr:
            code=process.run_process(command,cwd=work,
                env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','PYTHONDONTWRITEBYTECODE':'1'},
                stdout=stdout,stderr=stderr,timeout=float(deadline_seconds)+15,
                cancelled=observe,lock_fd=lock_fd)
    except subprocess.TimeoutExpired:
        # The existing guardian verifies cleanup before raising this timeout.
        raise TimeoutError('LIBRARY_FILE_TIMEOUT') from None
    finally:
        try:
            if registered[0] is not None: library_limits.unregister_document(registered[0])
        finally: pins()
    path=work/'outcome.json'
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_METADATA_BYTES:
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_OUTCOME_UNAVAILABLE')
    raw=path.read_bytes();outcome=json.loads(raw)
    if outcome.get('request_sha256')!=request_hash:
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_OUTCOME_CHANGED')
    if code or outcome.get('status')!='completed':
        error=outcome.get('error','PROCESS_NATIVE_INSPECTION_FAILED')
        if type(outcome.get('errno')) is int:
            if error.startswith('PROCESS_') and outcome['errno'] not in (errno.ENOSPC,errno.EDQUOT,errno.EIO,errno.EROFS):
                raise RuntimeError(error)
            raise OSError(outcome['errno'],error)
        if outcome.get('kind')=='TimeoutError': raise TimeoutError(error)
        if outcome.get('kind')=='Cancelled': raise process.Cancelled(error)
        if outcome.get('kind')=='ValueError': raise ValueError(error)
        raise RuntimeError(error)
    if registered[0] is None: raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNERSHIP_UNAVAILABLE')
    result=outcome.get('result')
    if operation=='read_reference':
        if (not isinstance(result,list) or len(result)!=2 or not isinstance(result[0],list)
                or not all(isinstance(page,str) for page in result[0]) or not isinstance(result[1],dict)
                or type(result[1].get('pages')) is not int or result[1]['pages']!=len(result[0])):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_REFERENCE_INVALID')
    if operation=='profile' and not isinstance(result,dict):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_PROFILE_INVALID')
    if operation=='image_dimensions' and not valid_image_dimensions(result,assets):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_DIMENSIONS_INVALID')
    if operation=='word_boundary_plan' and not word_boundaries.valid(result):
        raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_PLAN_INVALID')
    if _completion_trace is not None:
        first_pins[path]=hashlib.sha256(raw).hexdigest()
        pins()
        _completion_trace.update(work=work,request_sha256=request_hash,owned_processes=tuple(owned_processes),
                                 first_pins=dict(first_pins))
    return result


class DocumentProfileCache:
    """Reuse a single document's exact, confirmed owned native profile.

    Cache hits still verify the entire portable payload and original trace,
    source, owner, renderer and implementation pins. No native version is
    approximated and no cache crosses a document or interpreter boundary.
    """
    def __init__(self, source, *, work_root, deadline_seconds, cancelled=None, lock_fd=None):
        from . import convert as core
        self.source=Path(source).absolute()
        self.work_root=Path(work_root)
        self.deadline_seconds=deadline_seconds
        self.deadline=time.monotonic()+deadline_seconds
        self.cancelled,self.lock_fd=cancelled,lock_fd
        self.owner_pid=os.getpid()
        self.portable_mode=(core.PROJECT.parent/'native-config.json').is_file()
        self.enabled=True
        self.snapshot=None

    def clear(self):
        self.snapshot=None

    @staticmethod
    def _json_sha(value):
        encoded=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        if len(encoded)>MAX_METADATA_BYTES:raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_METADATA_LIMIT')
        return hashlib.sha256(encoded).hexdigest()

    def _health(self):
        from . import library_limits
        from .process import Cancelled
        library_limits.verify_monitor_health()
        if os.getpid()!=self.owner_pid:raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_OWNER_CHANGED')
        if self.cancelled and self.cancelled():raise Cancelled('LIBRARY_FILE_CANCELLED')
        if time.monotonic()>=self.deadline:raise TimeoutError('LIBRARY_FILE_TIMEOUT')

    def _binding(self):
        from . import convert as core,source_image,tools
        return dict(project=str(core.PROJECT),state_project_root=str(getattr(core,'STATE_PROJECT_ROOT',core.PROJECT)),registry=str(tools.REGISTRY),
            portable_mode=(core.PROJECT.parent/'native-config.json').is_file(),
            source=str(self.source),renderer_app=str(source_image.LO_APP),renderer_binary=str(source_image.LO_BIN),
            portable_renderer=tools.PORTABLE_RENDERER,portable_receipts_sha256=self._json_sha(tools.PORTABLE_RECEIPTS),
            python=str(Path(sys.executable).absolute()))

    def _validate(self):
        from . import convert as core,source_image,portable,library_limits
        from .process import Cancelled
        self._health()
        try:
            snapshot=self.snapshot
            if snapshot is None or snapshot['binding']!=self._binding():raise ValueError('binding')
            if self.portable_mode:
                resources,manifest=portable.load(core.PROJECT,core.STATE_PROJECT_ROOT)
                portable.verify_files(resources,manifest)
            core.safe_path(self.source,self.source.parent)
            if any(path.is_symlink() for path in (self.source,*self.source.parents)):raise ValueError('source symlink')
            if core.digest(self.source)!=snapshot['source_sha256']:raise ValueError('source')
            for path,pin in snapshot['pins'].items():
                _verify_profile_pin(core,path,pin)
            if self._json_sha(snapshot['result'])!=snapshot['result_sha256']:raise ValueError('result')
            ready=snapshot['ready'];owned=snapshot['owned'];request=snapshot['request'];outcome=snapshot['outcome']
            if (ready['owner_pid']!=os.getpid() or request['owner_pid']!=os.getpid()
                    or ready['request_sha256']!=snapshot['request_sha256']
                    or outcome['request_sha256']!=snapshot['request_sha256']
                    or request['source']!=str(self.source) or request['source_sha256']!=snapshot['source_sha256']
                    or ready!=owned or ready['helper_sha256']!=request['helper_sha256']
                    or ready['worker_sha256']!=request['worker_sha256']
                    or request['helper_sha256']!=snapshot['pins'][Path(source_image.__file__)]
                    or request['worker_sha256']!=snapshot['pins'][Path(__file__).with_name('native_inspection_worker.py')]
                    or ready['network_denied'] is not True or outcome.get('status')!='completed'
                    or outcome.get('result')!=snapshot['result']):raise ValueError('trace')
            pids=snapshot['owned_processes']
            if (len(pids)!=3 or len(set(pids))!=3 or any(type(pid) is not int or pid<=0 for pid in pids)
                    or ready['worker_pid']!=pids[0] or self.owner_pid in pids):raise ValueError('owned processes')
            for pid in snapshot['owned_processes']:
                try:os.kill(pid,0)
                except ProcessLookupError:continue
                raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_CLEANUP_UNCONFIRMED')
            native=sys.modules.get('pymupdf')
            if native is not None and native.VersionBind!=snapshot['result']['pymupdf_version']:raise ValueError('version')
        except (TimeoutError,Cancelled,library_limits.MemoryBudgetExceeded):raise
        except RuntimeError as exc:
            if str(exc).startswith(('PROCESS_','LIBRARY_')):raise
            raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_PIN_CHANGED') from None
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_PIN_CHANGED') from None
        self._health()

    def profile(self):
        from . import convert as core,source_image,library_limits
        from .process import Cancelled
        self._health()
        if not self.enabled:
            return inspect('profile',work_root=self.work_root,deadline_seconds=self.deadline_seconds,
                           cancelled=self.cancelled,lock_fd=self.lock_fd)
        if self.snapshot is None:
            source_sha=core.digest(core.safe_path(self.source,self.source.parent))
            binding=self._binding()
            trace={}
            result=inspect('profile',source=self.source,work_root=self.work_root,deadline_seconds=self.deadline_seconds,
                           cancelled=self.cancelled,lock_fd=self.lock_fd,_completion_trace=trace)
            work=trace['work']
            try:
                first_pins=trace['first_pins']
                required=_profile_pin_paths(core,source_image)+[work/name for name in
                    ('request.json','ready.json','owned.json','outcome.json','ready.marker','owned.marker')]
                if set(first_pins)!=set(required):raise ValueError('trace pins')
                parsed={}
                for path in required:
                    core.safe_path(path,path.parent)
                    # Parse only the bytes whose first validated pin is fixed.
                    if path.parent==work:
                        raw=path.read_bytes()
                        if hashlib.sha256(raw).hexdigest()!=first_pins[path]:raise ValueError('trace changed')
                        if path.suffix=='.json':parsed[path.name]=json.loads(raw)
                    else:_verify_profile_pin(core,path,first_pins[path])
            except (TimeoutError,Cancelled,library_limits.MemoryBudgetExceeded):raise
            except (OSError,ValueError,KeyError,TypeError):
                raise RuntimeError('PROCESS_NATIVE_PROFILE_CACHE_PIN_CHANGED') from None
            self.snapshot=dict(binding=binding,source_sha256=source_sha,result=copy.deepcopy(result),
                result_sha256=self._json_sha(result),pins=dict(first_pins),
                ready=parsed['ready.json'],owned=parsed['owned.json'],request=parsed['request.json'],
                outcome=parsed['outcome.json'],request_sha256=trace['request_sha256'],
                owned_processes=trace['owned_processes'])
        self._validate()
        return copy.deepcopy(self.snapshot['result'])
