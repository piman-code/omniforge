"""Owned optional Office renderer; no engine install or security fallback."""
import errno
import json
import os
from pathlib import Path
import signal
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def failure_result(exc, *, phase):
    """Keep diagnostic identity, never raw parser/source exception messages."""
    from omniforge.library_limits import MemoryBudgetExceeded
    from omniforge.process import Cancelled, offline_orchestration
    kind=type(exc).__name__
    metadata={'error_type':kind if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',kind) else 'Exception',
              'phase':phase}
    number=getattr(exc,'errno',None)
    if type(number) is int: metadata['errno']=number
    code=str(exc).partition(':')[0]
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,100}',code): code=None
    if isinstance(exc,MemoryBudgetExceeded):
        reason='SOURCE_RENDER_MEMORY_BUDGET_EXCEEDED' if code=='DOCUMENT_MEMORY_BUDGET_EXCEEDED' else (code or 'LIBRARY_RSS_MONITOR_UNAVAILABLE')
    elif isinstance(exc,Cancelled): reason='PROCESS_SOURCE_RENDER_CANCELLED'
    elif number in (errno.ENOSPC,errno.EDQUOT,errno.EIO,errno.EROFS): reason='PROCESS_SOURCE_RENDER_STORAGE_FAILED'
    elif code and code.startswith(('PROCESS_','LIBRARY_')): reason=code
    elif code in {'SOURCE_RENDER_SOURCE_CHANGED','SOURCE_IMAGE_SOURCE_CHANGED'}: reason='PROCESS_SOURCE_RENDER_SOURCE_CHANGED'
    elif code and code.startswith(('PORTABLE_','CANDIDATE_','PATH_','SYMLINK_','CONVERTER_','ENGINE_')):
        reason='PROCESS_SOURCE_RENDER_VALIDATION_FAILED'
    elif phase!='render': reason='PROCESS_SOURCE_RENDER_VALIDATION_FAILED'
    elif isinstance(exc,subprocess.TimeoutExpired): reason='SOURCE_RENDER_TIMEOUT'
    elif code and code.startswith('SOURCE_RENDER_'): reason=code
    elif isinstance(exc,ImportError): reason='SOURCE_RENDER_INSPECTION_UNAVAILABLE'
    elif isinstance(exc,OSError): reason='PROCESS_SOURCE_RENDER_ACCESS_FAILED'
    elif isinstance(exc,ValueError) or kind in {'ParseError','BadZipFile','FileDataError','EmptyFileError'}:
        reason='SOURCE_RENDER_INSPECTION_UNAVAILABLE'
    else: reason='PROCESS_SOURCE_RENDER_FAILED'
    return {'status':'blocked','reason':reason,**metadata}


def main(supervisor):
    from omniforge import source_image as image
    from omniforge.library_limits import memory_budget, MemoryBudgetExceeded
    from omniforge.process import Cancelled, offline_orchestration
    supervisor = Path(supervisor)
    request = json.loads((supervisor/'request.json').read_text())
    source, work = Path(request['source']), Path(request['work'])
    cancelled = [False]
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: cancelled.__setitem__(0, True))
    result = None
    phase='validation'
    try:
        if (image.sha(source)!=request['source_sha256']
                or image.sha(Path(image.__file__))!=request['helper_sha256']
                or image.sha(Path(__file__))!=request['worker_sha256']
                or work.parent!=supervisor.parent or work.exists()
                or request['rss_budget_bytes']!=image.OFFICE_RENDER_RSS_BYTES):
            raise RuntimeError('PROCESS_SOURCE_RENDER_REQUEST_CHANGED')
        image.LO_APP = Path(request['renderer_app'])
        image.LO_BIN = image.LO_APP/'Contents/MacOS/soffice'
        if not image.LO_BIN.is_file(): raise ValueError('SOURCE_RENDER_EXISTING_ENGINE_MISSING')
        if image.sha(image.LO_BIN)!=request['renderer_sha256']:
            raise RuntimeError('PROCESS_SOURCE_RENDER_ENGINE_CHANGED')
        from run_omniforge import project_scope
        with project_scope(request.get('state_project_root')):
            with memory_budget(supervisor, threshold=request['rss_budget_bytes'], sample_seconds=.1, scope='document'), offline_orchestration():
                ownership={'worker_pid':os.getpid(), 'request_sha256':image.sha(supervisor/'request.json'),
                           'worker_sha256':request['worker_sha256']}
                image._new(supervisor/'ready.json',ownership)
                image._new(supervisor/'ready.marker',b'')
                begun=time.monotonic()
                while not (supervisor/'owned.marker').is_file():
                    if cancelled[0]: raise Cancelled('SOURCE_IMAGE_CANCELLED')
                    if time.monotonic()-begun>3: raise RuntimeError('PROCESS_SOURCE_RENDER_OWNERSHIP_UNAVAILABLE')
                    time.sleep(.02)
                if json.loads((supervisor/'owned.json').read_text())!=ownership:
                    raise RuntimeError('PROCESS_SOURCE_RENDER_OWNER_CHANGED')
                phase='render'
                render, receipt = image._render_document_direct(source, work, cancelled=lambda:cancelled[0])
                result = {'status':'completed', 'render':str(render), 'receipt':receipt}
    except Exception as exc:
        result=failure_result(exc,phase=phase)
    image._new(supervisor/'outcome.json', result)
    return 0 if result['status']=='completed' else 2


if __name__=='__main__':
    raise SystemExit(main(sys.argv[1]))
