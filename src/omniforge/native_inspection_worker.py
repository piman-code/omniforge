"""Read-only native inspection. No converter, DB writer or network client."""
import errno
import ctypes
import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))


def deny_network(policy):
    """Apply the OS deny-network profile after the ps-only monitor is spawned."""
    try:
        library=ctypes.CDLL('/usr/lib/libsandbox.1.dylib')
        initialise=library.sandbox_init
        initialise.argtypes=[ctypes.c_char_p,ctypes.c_uint64,ctypes.POINTER(ctypes.c_char_p)]
        initialise.restype=ctypes.c_int
        error=ctypes.c_char_p()
        code=initialise(policy.encode(),0,ctypes.byref(error))
        if error.value:
            free=library.sandbox_free_error;free.argtypes=[ctypes.c_char_p];free(error)
        if code: raise RuntimeError('PROCESS_NATIVE_INSPECTION_SANDBOX_UNAVAILABLE')
    except (OSError,AttributeError):
        raise RuntimeError('PROCESS_NATIVE_INSPECTION_SANDBOX_UNAVAILABLE') from None


def error_record(exc, operation):
    from omniforge.library_limits import MemoryBudgetExceeded
    from omniforge.process import Cancelled
    code=str(exc).partition(':')[0]
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,100}',code): code=None
    number=getattr(exc,'errno',None)
    kind=type(exc).__name__
    if isinstance(exc,MemoryBudgetExceeded): error=code or 'LIBRARY_RSS_MONITOR_UNAVAILABLE';kind='RuntimeError'
    elif isinstance(exc,Cancelled): error='LIBRARY_FILE_CANCELLED';kind='Cancelled'
    elif isinstance(exc,TimeoutError): error='LIBRARY_FILE_TIMEOUT';kind='TimeoutError'
    elif number in (errno.ENOSPC,errno.EDQUOT,errno.EIO,errno.EROFS): error='PROCESS_NATIVE_INSPECTION_STORAGE_FAILED'
    elif code and code.startswith(('PROCESS_','LIBRARY_')): error=code
    elif operation in ('pdf_admission','read_reference') and code in {'PASSWORD_REQUIRED','PDF_SOURCE_ADMISSION_PAGE_LIMIT'}:
        error=code;kind='ValueError'
    elif operation=='verify_evidence' and type(exc) is ValueError and code=='PDF_CHUNK_SOURCE_PAGE_CHANGED':
        # All source/code/manifest pins are rechecked after this exception.
        # A stable derived page that differs from its original is a document
        # rejection, not evidence that the inspector or queue lost ownership.
        error=code;kind='ValueError'
    elif operation in ('profile','image_dimensions'):error='PROCESS_NATIVE_INSPECTION_PROFILE_FAILED' if operation=='profile' else 'PROCESS_NATIVE_INSPECTION_DIMENSIONS_FAILED';kind='RuntimeError'
    elif operation=='verify_evidence' or code and code.startswith(('SOURCE_IMAGE_','SOURCE_HANCOM_','PORTABLE_','PATH_','SYMLINK_','CANDIDATE_')):
        error='PROCESS_NATIVE_INSPECTION_INTEGRITY_FAILED';kind='RuntimeError'
    elif isinstance(exc,OSError): error='PROCESS_NATIVE_INSPECTION_ACCESS_FAILED'
    else: error='NATIVE_INSPECTION_DOCUMENT_FAILED';kind='ValueError'
    result={'status':'error','kind':kind,'error':error,'error_type':type(exc).__name__}
    context=getattr(exc,'document_context',None)
    if error=='PDF_CHUNK_SOURCE_PAGE_CHANGED' and isinstance(context,dict):
        first,last,page=(context.get(key) for key in ('first_page','last_page','page'))
        if (all(type(value) is int for value in (first,last,page))
                and 1<=first<=page<=last<=8192 and last-first+1<=128
                and context.get('check') in ('text','pixels')):
            result['document_context']={'first_page':first,'last_page':last,'page':page,'check':context['check']}
    if type(number) is int: result['errno']=number
    return result


def bounded_outcome(outcome, request_hash, operation):
    """Bound terminal metadata while keeping expected source limits scoped."""
    from omniforge.native_inspection import MAX_METADATA_BYTES
    outcome={**outcome,'request_sha256':request_hash}
    encoded=json.dumps(outcome,ensure_ascii=False).encode()
    if len(encoded)>MAX_METADATA_BYTES:
        document_limit=(operation in ('read_reference','word_boundary_plan') and outcome.get('status')=='completed')
        outcome={'status':'error','kind':'ValueError' if document_limit else 'RuntimeError',
            'error':('DOCUMENT_WORD_BOUNDARY_RESOURCE_LIMIT' if operation=='word_boundary_plan' else 'DOCUMENT_REFERENCE_RESOURCE_LIMIT') if document_limit else 'PROCESS_NATIVE_INSPECTION_METADATA_LIMIT',
            'request_sha256':request_hash}
        encoded=json.dumps(outcome).encode()
    return outcome,encoded


def main(work):
    from omniforge import convert as core, source_image, tools, documents
    from omniforge.native_inspection import SCHEMA,MAX_METADATA_BYTES,RSS_BYTES,NETWORK_POLICY
    from omniforge.library_limits import memory_budget,file_deadline
    from omniforge.process import Cancelled
    from run_omniforge import project_scope
    work=Path(work).absolute()
    path=core.safe_path(work/'request.json',work)
    if path.stat().st_size>MAX_METADATA_BYTES: raise RuntimeError('PROCESS_NATIVE_INSPECTION_METADATA_LIMIT')
    request=json.loads(path.read_text());request_hash=core.digest(path)
    operation=request.get('operation')
    stopped=[False]
    pins=None
    for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,lambda *_:stopped.__setitem__(0,True))
    try:
        deadline=request.get('deadline_seconds')
        if (request.get('schema')!=SCHEMA or operation not in ('pdf_admission','verify_evidence','read_reference','profile','image_dimensions','word_boundary_plan')
                or type(request.get('owner_pid')) is not int or request['owner_pid']<=0
                or not isinstance(deadline,(int,float)) or isinstance(deadline,bool)
                or not math.isfinite(deadline) or not 0<deadline<=3600
                or core.digest(Path(__file__))!=request.get('worker_sha256')
                or core.digest(Path(source_image.__file__))!=request.get('helper_sha256')
                or operation=='read_reference' and (not request.get('source')
                    or core.digest(Path(core.__file__))!=request.get('reference_helper_sha256'))
                or operation=='image_dimensions' and (not request.get('source')
                    or core.digest(Path(documents.__file__))!=request.get('dimensions_helper_sha256'))
                or request.get('network_policy')!=NETWORK_POLICY):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_REQUEST_CHANGED')
        if operation=='word_boundary_plan':
            from omniforge import word_boundaries
            if not request.get('source') or core.digest(Path(word_boundaries.__file__))!=request.get('boundary_helper_sha256'):
                raise RuntimeError('PROCESS_NATIVE_INSPECTION_REQUEST_CHANGED')
        if operation=='verify_evidence' and core.digest(Path(__file__).with_name('pdf_chunks.py'))!=request.get('chunk_helper_sha256'):
            raise RuntimeError('PROCESS_NATIVE_INSPECTION_REQUEST_CHANGED')
        with project_scope(request.get('state_project_root')):
            project=Path(getattr(core,'STATE_PROJECT_ROOT',core.PROJECT))
            core.safe_path(work,project)
            tools.REGISTRY=Path(request['engine_registry'])
            with memory_budget(work/'supervision',threshold=RSS_BYTES,sample_seconds=.1,scope='document'), file_deadline(deadline,lambda:stopped[0]):
                # The monitor receives only PID/RSS data. Native source reads
                # begin after the inspector itself is network denied.
                deny_network(NETWORK_POLICY)
                source=Path(request['source']) if request.get('source') is not None else None
                root=Path(request['root']) if request.get('root') is not None else None
                def pins():
                    if operation=='read_reference':
                        core.safe_path(Path(core.__file__),Path(core.__file__).parent)
                        if core.digest(Path(core.__file__))!=request['reference_helper_sha256']:
                            raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
                    if (core.digest(path)!=request_hash or core.digest(Path(source_image.__file__))!=request['helper_sha256']
                            or core.digest(Path(__file__))!=request['worker_sha256']):
                        raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
                    if operation=='image_dimensions':
                        from omniforge.native_inspection import verify_image_inventory
                        core.safe_path(Path(documents.__file__),Path(documents.__file__).parent)
                        if core.digest(Path(documents.__file__))!=request['dimensions_helper_sha256']:
                            raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
                        verify_image_inventory(root,request.get('assets'),project)
                    if operation=='word_boundary_plan':
                        from omniforge.native_inspection import verify_image_inventory
                        core.safe_path(Path(word_boundaries.__file__),Path(word_boundaries.__file__).parent)
                        if core.digest(Path(word_boundaries.__file__))!=request['boundary_helper_sha256']:
                            raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
                        inventory=request.get('assets')
                        if (not isinstance(inventory,list) or len(inventory)!=1 or not isinstance(inventory[0],dict) or inventory[0].get('path')!='source.json'
                                or type(inventory[0].get('bytes')) is not int or not 0<inventory[0]['bytes']<=MAX_METADATA_BYTES):
                            raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_INPUT_INVALID')
                        verify_image_inventory(root,inventory,project)
                    if source is not None:
                        core.safe_path(source,source.parent)
                        if core.digest(source)!=request['source_sha256']: raise RuntimeError('PROCESS_NATIVE_INSPECTION_SOURCE_CHANGED')
                    if operation=='verify_evidence':
                        chunk_helper=core.safe_path(Path(__file__).with_name('pdf_chunks.py'),Path(__file__).parent)
                        if core.digest(chunk_helper)!=request['chunk_helper_sha256']:
                            raise RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED')
                        core.safe_path(root,project);actual=core.safe_path(root/'manifest.json',root)
                        if (actual.stat().st_size>MAX_METADATA_BYTES or core.digest(actual)!=request['manifest_sha256']
                                or json.loads(actual.read_text())!=request['manifest']):
                            raise RuntimeError('PROCESS_NATIVE_INSPECTION_MANIFEST_CHANGED')
                pins()
                owned=dict(worker_pid=os.getpid(),owner_pid=request['owner_pid'],request_sha256=request_hash,
                           helper_sha256=request['helper_sha256'],worker_sha256=request['worker_sha256'],network_denied=True)
                if operation=='read_reference': owned['reference_helper_sha256']=request['reference_helper_sha256']
                if operation=='image_dimensions': owned['dimensions_helper_sha256']=request['dimensions_helper_sha256']
                if operation=='word_boundary_plan': owned['boundary_helper_sha256']=request['boundary_helper_sha256']
                if operation=='verify_evidence': owned['chunk_helper_sha256']=request['chunk_helper_sha256']
                core.write_new(work/'ready.json',owned);core.write_new(work/'ready.marker',b'')
                begun=time.monotonic()
                while not (work/'owned.marker').is_file():
                    if stopped[0]: raise Cancelled('LIBRARY_FILE_CANCELLED')
                    if time.monotonic()-begun>3: raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNERSHIP_UNAVAILABLE')
                    time.sleep(.02)
                if json.loads((work/'owned.json').read_text())!=owned: raise RuntimeError('PROCESS_NATIVE_INSPECTION_OWNER_CHANGED')
                if operation=='word_boundary_plan':
                    import pymupdf
                    with pymupdf.open(source) as pdf:
                        result=word_boundaries.collect(json.loads((root/'source.json').read_text()),pdf)
                elif operation=='image_dimensions': result=documents.image_dimensions(request['assets'],root,source=source)
                elif operation=='profile': result=source_image.profile()
                elif operation=='read_reference': result=core.read_reference(source)
                elif operation=='pdf_admission': result=source_image.pdf_admission(source)
                else: result=source_image.verify_evidence(root,request['manifest'],source=source)
                pins()
                outcome={'status':'completed','result':result}
    except Exception as exc:
        outcome=error_record(exc,operation)
    if pins is not None:
        try: pins()
        except Exception: outcome=error_record(RuntimeError('PROCESS_NATIVE_INSPECTION_PIN_CHANGED'),operation)
    outcome,encoded=bounded_outcome(outcome,request_hash,operation)
    # The monitor and deadline are closed before this terminal receipt exists.
    core.write_new(work/'outcome.json',encoded)
    return 0 if outcome['status']=='completed' else 2


if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
