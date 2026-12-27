"""Owned library worker budgets; no persistent OS settings or other processes."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import select
import subprocess
import sys
import threading
import time

MAX_SOURCE_BYTES = 256 * 1024**2
# One document's whole process tree. Measured for a scanned PDF read in page ranges: the processes around the
# recognizing one hold about 340 MiB (document worker, range worker, their monitors and guardians) and the
# recognizing process itself about 430 MiB for A4 pages and 485 MiB for A3, whatever the number of pages.
# 640 MiB, set before scans were read, stopped every such document; smaller ranges could not help.
DOCUMENT_RSS_BUDGET_BYTES = 1024 * 1024**2
# The whole queue. A heavy document runs alone, so the sum is that document plus the queue's own processes
# (about 125 MiB measured): one heavy document inside its budget does not stop the queue. Two light text
# documents may run together, each registered with the document budget; the gap is the same as before.
LIBRARY_HEADROOM_BYTES = 384 * 1024**2
RSS_BUDGET_BYTES = DOCUMENT_RSS_BUDGET_BYTES + LIBRARY_HEADROOM_BYTES
DOCUMENT_SAMPLE_SECONDS = .1
DOCUMENT_CLEANUP_SECONDS = 10.0
SAMPLE_SECONDS = 1.0
# A loaded Mac delays ps past its one-second deadline now and then. One failed
# census is retried quickly; only an unbroken run of failures this long stops
# the worker. The stop itself, and its reason code, are unchanged.
COLLECTOR_GRACE_SECONDS = 10.0
COLLECTOR_RETRY_SECONDS = .25
# Interpreter startup under load plus the one-second deadline of the last ps
# attempt inside the grace window.
MONITOR_SPAWN_SECONDS = 4.0
_ACTIVE_MONITOR = None

class MemoryBudgetExceeded(RuntimeError):
    pass

class RssMonitorUnavailable(RuntimeError):
    def __init__(self, phase, **metadata):
        super().__init__('RSS_MONITOR_UNAVAILABLE')
        self.metadata={'phase':phase,**metadata}

def owned_rss(pid, details=None):
    """Select the owned tree from one pid/ppid/rss snapshot, never argv.

    Process exit between independent pgrep/ps calls cannot invalidate this
    snapshot. ps itself is not an atomic OS census: children born after its
    snapshot are observed on the next sample, as with any sampled threshold.
    """
    try:
        measured=subprocess.run(['/bin/ps','-axo','pid=,ppid=,rss='],
                                capture_output=True,text=True,timeout=1,check=False)
    except subprocess.TimeoutExpired:
        raise RssMonitorUnavailable('collect',error_type='TimeoutExpired',timeout_seconds=1) from None
    except OSError as exc:
        raise RssMonitorUnavailable('collect',error_type=type(exc).__name__,errno=exc.errno) from None
    if measured.returncode!=0:
        raise RssMonitorUnavailable('collect',returncode=measured.returncode)
    if len(measured.stdout)>4*1024**2:
        raise RssMonitorUnavailable('parse',error_type='PROCESS_METADATA_LIMIT')
    rows={};children={}
    try:
        for line in measured.stdout.splitlines():
            if not line.strip():continue
            child,parent,rss=(int(value) for value in line.split())
            if child<=0 or parent<0 or rss<0 or child in rows:raise ValueError()
            rows[child]=(parent,rss*1024)
            children.setdefault(parent,[]).append(child)
    except (ValueError,TypeError):
        raise RssMonitorUnavailable('parse',error_type='INVALID_PROCESS_METADATA') from None
    if pid not in rows:
        raise RssMonitorUnavailable('classify',error_type='WORKER_PID_MISSING')
    pending=[pid];owned=set()
    while pending:
        child=pending.pop()
        if child in owned:continue
        owned.add(child);pending.extend(children.get(child,()))
    contributors=[{'pid':child,'ppid':rows[child][0],'rss_bytes':rows[child][1]}
                  for child in sorted(owned)]
    if details is not None:
        details.update(owned_process_count=len(owned),contributors=contributors[:100],
                       contributors_truncated=len(owned)>100)
    return sum(rows[child][1] for child in owned)

def _initial_record(pid, threshold=None, sample_seconds=None, scope='library'):
    return {'worker_pid':pid,'rss_stop_threshold_bytes':threshold if threshold is not None else RSS_BUDGET_BYTES,
            'sample_seconds':sample_seconds if sample_seconds is not None else SAMPLE_SECONDS,'source_limit_bytes':MAX_SOURCE_BYTES,
            'scope':scope,
            'peak_sampled_owned_tree_rss_bytes':0,'samples':0,'collector_retries':0,'reason':None,
            'hard_rss_cap':False,'collector_mode':'independent_owned_process'}


def _read_record(fd):
    data=os.pread(fd,65536,0)
    if len(data)==65536:raise ValueError('RSS_RECORD_LIMIT')
    value=json.loads(data)
    if not isinstance(value,dict):raise ValueError('RSS_RECORD_INVALID')
    return value


def verify_monitor_health():
    """Fail before a completion commit if this context's owned monitor died."""
    active=_ACTIVE_MONITOR
    if active is None or active['worker_pid']!=os.getpid():return
    process=active['process'];record=active['record'];returncode=process.poll()
    raw=os.pread(active['fd'],65536,0)
    if raw:
        try:
            saved=_read_record(active['fd'])
            if saved.get('worker_pid')!=active['worker_pid'] or saved.get('monitor_pid')!=process.pid:
                raise ValueError('RSS_RECORD_OWNER_CHANGED')
            if not saved.get('reason') and saved.get('samples',0)<1:
                raise ValueError('RSS_FIRST_SAMPLE_MISSING')
            record.update(saved)
        except (OSError,ValueError) as exc:
            record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
            record['collector_error']={'phase':'record','error_type':type(exc).__name__}
    if returncode is not None and not record['reason']:
        record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
        record['collector_error']={'phase':'monitor_exit','returncode':returncode,
                                   'error_type':'UNEXPECTED_MONITOR_EXIT'}
    if record['reason']:raise MemoryBudgetExceeded(record['reason'])


def _attributable_document(rss, details, documents, threshold=RSS_BUDGET_BYTES):
    """Only one registered document may explain an aggregate overrun.

    A complete single census proves the parent/sibling tree remains below its
    unchanged budget. Truncated/ambiguous ownership is a global stop.
    """
    if details.get('contributors_truncated'): return None
    rows={row['pid']:row for row in details.get('contributors',[])}
    offenders=[]
    for child, budget in documents.items():
        if child not in rows: continue
        owned={child}
        while True:
            more={row['pid'] for row in rows.values() if row['ppid'] in owned}
            if more <= owned: break
            owned |= more
        used=sum(rows[member]['rss_bytes'] for member in owned)
        if used > budget: offenders.append((child,used))
    if len(offenders)!=1: return None
    child,used=offenders[0]
    return child if rss-used <= threshold else None


def register_document(pid, budget=DOCUMENT_RSS_BUDGET_BYTES):
    active=_ACTIVE_MONITOR
    if active is not None:
        try:os.write(active['control_fd'],(json.dumps({'add':pid,'budget':budget})+'\n').encode())
        except BrokenPipeError:_closed_control(active)


def unregister_document(pid):
    active=_ACTIVE_MONITOR
    if active is not None:
        try:os.write(active['control_fd'],(json.dumps({'remove':pid})+'\n').encode())
        except BrokenPipeError:_closed_control(active,cleanup=True)


def _closed_control(active, *, cleanup=False):
    """A recorded document stop closes its control pipe during owned cleanup.

    Native inspector cleanup must retain that scoped memory failure instead
    of replacing it with a false collector failure. Only a normal exit with
    this monitor's verified final record permits an unregister to finish.
    Missing records, changed ownership and collector/exit failures still stop
    the whole queue; registration can never proceed after a stopped monitor.
    """
    try:active['process'].wait(timeout=3)
    except subprocess.TimeoutExpired:
        raise MemoryBudgetExceeded('LIBRARY_RSS_MONITOR_UNAVAILABLE') from None
    if active['process'].returncode!=0:
        raise MemoryBudgetExceeded('LIBRARY_RSS_MONITOR_UNAVAILABLE') from None
    try:verify_monitor_health()
    except MemoryBudgetExceeded:
        if (cleanup and active.get('scope')=='document'
                and active['process'].returncode==0
                and active['record'].get('scope')=='document'
                and active['record'].get('reason')=='DOCUMENT_MEMORY_BUDGET_EXCEEDED'):
            return
        raise
    raise MemoryBudgetExceeded('LIBRARY_RSS_MONITOR_UNAVAILABLE') from None


def _monitor_worker(pid, stop_fd, record_fd, ready_fd=None, collector=owned_rss,
                    threshold=None, sample_seconds=None, scope='library', control_fd=None):
    """No package/converter imports, threads or source contents in this process."""
    record=_initial_record(pid,threshold,sample_seconds,scope);record['monitor_pid']=os.getpid()
    memory_reason='DOCUMENT_MEMORY_BUDGET_EXCEEDED' if scope=='document' else 'LIBRARY_MEMORY_BUDGET_EXCEEDED'
    documents={};commands=b'';recovering=None;failing_since=None
    def registrations():
        nonlocal commands
        if control_fd is None:return
        while select.select([control_fd],[],[],0)[0]:
            chunk=os.read(control_fd,4096)
            if not chunk:break
            commands+=chunk
            if len(commands)>8192:raise ValueError('RSS_DOCUMENT_REGISTRATION_LIMIT')
            while b'\n' in commands:
                line,commands=commands.split(b'\n',1);command=json.loads(line)
                if 'add' in command:
                    child=int(command['add']);budget=int(command['budget'])
                    if child<=0 or budget<=0:raise ValueError('RSS_DOCUMENT_REGISTRATION_INVALID')
                    documents[child]=budget
                elif 'remove' in command:documents.pop(int(command['remove']),None)
                else:raise ValueError('RSS_DOCUMENT_REGISTRATION_INVALID')
    requested=[False]
    previous=signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM,lambda *_:requested.__setitem__(0,True))
    def stopping(wait=0):
        if requested[0] or os.getppid()!=pid:return True
        ready,_,_=select.select([stop_fd],[],[],wait)
        if ready:
            os.read(stop_fd,1)  # A stop byte or EOF both terminate ownership.
            return True
        return False
    try:
        while not stopping():
            registrations()
            started=time.monotonic();details={};error=None
            try:rss=collector(pid,details)
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                error=getattr(exc,'metadata',{'phase':'collect','error_type':type(exc).__name__,
                                              'errno':getattr(exc,'errno',None)})
            elapsed=time.monotonic()-started
            record['last_collector_seconds']=elapsed
            record['max_collector_seconds']=max(record.get('max_collector_seconds',0),elapsed)
            if error:
                # A failed census is not a sample: no budget decision rests on
                # it. Keep retrying until the grace window has passed without
                # one success, then stop as before. Until the first success
                # the parent is still waiting, so no work runs unobserved.
                # Accepted trade-off: a budget or document-cleanup verdict can
                # arrive up to the grace window late while ps keeps failing.
                failing_since=started if failing_since is None else failing_since
                record['collector_retries']+=1;record['last_collector_error']=error
                if time.monotonic()-failing_since>=COLLECTOR_GRACE_SECONDS:
                    record['collector_error']=error;record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
            else:
                failing_since=None
                record['samples']+=1;record['last_owned_process_sample']=details
                if rss>=record['peak_sampled_owned_tree_rss_bytes']:
                    record['peak_sampled_owned_tree_rss_bytes']=rss
                    record['peak_owned_process_sample']=details
                if rss>record['rss_stop_threshold_bytes']:
                    # The library registers complete documents; a document
                    # may register its optional render worker. Each layer uses
                    # its own unchanged threshold when attributing the spike.
                    child=_attributable_document(rss,details,documents,record['rss_stop_threshold_bytes'])
                    if child is not None and recovering is None:
                        os.kill(child,signal.SIGUSR2)
                        event={'document_pid':child,'aggregate_rss_bytes':rss,'cleanup_confirmed':False}
                        recovering=(child,time.monotonic(),event)
                        events=record.setdefault('document_cleanup_events',[])
                        if len(events)<32:events.append(event)
                        else:record['document_cleanup_events_truncated']=True
                    elif recovering is None or child!=recovering[0] or time.monotonic()-recovering[1]>=DOCUMENT_CLEANUP_SECONDS:
                        record['reason']=memory_reason
                elif recovering is not None:
                    rows=details.get('contributors',[])
                    # Falling RSS alone is not proof that the owned child and
                    # its guardian exited. Wait for disappearance from the
                    # complete census; the publisher independently joins it.
                    if not details.get('contributors_truncated') and not any(row['pid']==recovering[0] for row in rows):
                        recovering[2]['cleanup_confirmed']=True
                        recovering=None
                    elif time.monotonic()-recovering[1]>=DOCUMENT_CLEANUP_SECONDS:
                        record['reason']=memory_reason
                elif ready_fd is not None:
                    os.write(ready_fd,b'r');os.close(ready_fd);ready_fd=None
            if error:wait=min(record['sample_seconds'],COLLECTOR_RETRY_SECONDS)
            elif recovering:wait=min(record['sample_seconds'],DOCUMENT_SAMPLE_SECONDS)
            else:wait=record['sample_seconds']
            if record['reason'] or stopping(wait):break
    except BaseException as exc:
        record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
        record['collector_error']={'phase':'monitor','error_type':type(exc).__name__,
                                   'errno':getattr(exc,'errno',None)}
    finally:
        signal.signal(signal.SIGTERM,previous)
        if ready_fd is not None:os.close(ready_fd)
        payload=json.dumps(record,ensure_ascii=False).encode()
        if len(payload)>=65536:
            record={**_initial_record(pid,threshold,sample_seconds,scope),'monitor_pid':os.getpid(),
                'reason':'LIBRARY_RSS_MONITOR_UNAVAILABLE',
                'collector_error':{'phase':'record','error_type':'RSS_RECORD_LIMIT'}}
            payload=json.dumps(record).encode()
        pending=memoryview(payload)
        try:
            while pending:
                written=os.write(record_fd,pending)
                if not written:raise OSError('RSS_RECORD_WRITE_FAILED')
                pending=pending[written:]
            os.fsync(record_fd)
        except OSError:
            if os.getppid()==pid:os.kill(pid,signal.SIGUSR2)
            raise
    # Persist the reason before signaling. A parent stopped or replaced since
    # the sample must never receive this owned worker's signal.
    if record['reason'] and not stopping():os.kill(pid,signal.SIGUSR2)


@contextmanager
def memory_budget(queue, *, threshold=None, sample_seconds=None, scope='library', cancelled=None):
    # A separate interpreter owns collection: a C regex holding the converter's
    # GIL cannot delay ps communication/deadlines. The sampled stop threshold
    # still is not a hard RSS cap or an immediate interrupt of arbitrary C code.
    global _ACTIVE_MONITOR
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError('LIBRARY_MAIN_THREAD_REQUIRED')
    if _ACTIVE_MONITOR is not None:raise RuntimeError('LIBRARY_MONITOR_ALREADY_ACTIVE')
    from . import convert as core
    observation=core.allocate_run(Path(queue)/'resource-observations')
    path=observation/'limits.json'
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    stop_read,stop_write=os.pipe();ready_read,ready_write=os.pipe();control_read,control_write=os.pipe();process=None
    old=signal.getsignal(signal.SIGUSR2);record=_initial_record(os.getpid(),threshold,sample_seconds,scope)
    memory_reason='DOCUMENT_MEMORY_BUDGET_EXCEEDED' if scope=='document' else 'LIBRARY_MEMORY_BUDGET_EXCEEDED'
    def exceeded(_sig,_frame):
        # The child and aggregate monitors may observe the same spike. Unwind
        # once, retaining the guardian/monitor cleanup even if both signal.
        signal.signal(signal.SIGUSR2,signal.SIG_IGN)
        signal.setitimer(signal.ITIMER_REAL,0)
        try:
            if os.pread(fd,65536,0):record.update(_read_record(fd))
        except (OSError,ValueError):record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
        record['reason']=record['reason'] or memory_reason
        raise MemoryBudgetExceeded(record['reason'])
    signal.signal(signal.SIGUSR2,exceeded)
    try:
        process=subprocess.Popen([sys.executable,'-B',str(Path(__file__).absolute()),
            '--owned-rss-monitor',str(os.getpid()),str(stop_read),str(fd),str(ready_write),
            json.dumps({'threshold':record['rss_stop_threshold_bytes'],'sample_seconds':record['sample_seconds'],'scope':scope,'control_fd':control_read})],
            pass_fds=(stop_read,fd,ready_write,control_read),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        os.close(stop_read);stop_read=None
        os.close(ready_write);ready_write=None
        os.close(control_read);control_read=None
        _ACTIVE_MONITOR={'process':process,'fd':fd,'record':record,'worker_pid':os.getpid(),'control_fd':control_write,'scope':scope}
        # A short job cannot finish unobserved: the body waits for the first
        # successful census. The bound covers interpreter startup plus the
        # monitor's own retry grace; each ps command keeps its one-second
        # deadline. A stop request ends the wait early, as inside the body.
        deadline=time.monotonic()+MONITOR_SPAWN_SECONDS+COLLECTOR_GRACE_SECONDS
        while True:
            ready,_,_=select.select([ready_read],[],[],max(0,min(COLLECTOR_RETRY_SECONDS,deadline-time.monotonic())))
            if ready or time.monotonic()>=deadline:break
            if cancelled is not None and cancelled():
                from .process import Cancelled
                raise Cancelled('LIBRARY_FILE_CANCELLED')
        if not ready or os.read(ready_read,1)!=b'r':
            verify_monitor_health()
            record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
            record['collector_error']={'phase':'startup','error_type':'FIRST_SAMPLE_MISSING'}
            raise MemoryBudgetExceeded(record['reason'])
        verify_monitor_health()
        yield record
    finally:
        # A confirmed document memory observation must not erase the body
        # exception's cleanup, integrity, storage, cancellation or deadline
        # meaning. Unknown monitor/cleanup evidence below remains fatal.
        body_error=sys.exc_info()[1]
        _ACTIVE_MONITOR=None
        try:
            if process is not None:
                try:os.write(stop_write,b's')
                except BrokenPipeError:pass
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.terminate();process.wait(timeout=3)
                parent_reason=record.get('reason');parent_error=record.get('collector_error')
                try:
                    record.update(_read_record(fd))
                    if parent_reason and not record.get('reason'):
                        record['reason']=parent_reason
                        if parent_error:record['collector_error']=parent_error
                        core.write_new(observation/'limits-error.json',record)
                except (OSError,ValueError) as exc:
                    record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
                    record['collector_error']={'phase':'record','error_type':type(exc).__name__,
                                                'returncode':process.returncode}
                    core.write_new(observation/'limits-error.json',record)
                    raise MemoryBudgetExceeded(record['reason']) from None
                if process.returncode!=0:
                    record['reason']='LIBRARY_RSS_MONITOR_UNAVAILABLE'
                    record['collector_error']={'phase':'monitor_exit','returncode':process.returncode}
                    core.write_new(observation/'limits-error.json',record)
                    raise MemoryBudgetExceeded('LIBRARY_RSS_MONITOR_UNAVAILABLE')
                if record['reason'] and not (scope=='document' and record['reason']==memory_reason and body_error is not None):
                    raise MemoryBudgetExceeded(record['reason'])
            else:
                core.write_new(observation/'limits-error.json',
                    {**record,'reason':'LIBRARY_RSS_MONITOR_UNAVAILABLE','collector_error':{'phase':'spawn'}})
        finally:
            signal.signal(signal.SIGUSR2,old)
            if stop_read is not None:os.close(stop_read)
            if ready_write is not None:os.close(ready_write)
            if control_read is not None:os.close(control_read)
            os.close(control_write)
            os.close(ready_read)
            os.close(stop_write);os.close(fd)

@contextmanager
def file_deadline(seconds,cancelled=None):
    """Bound source hash/copy, parser and publication together, per file."""
    if threading.current_thread() is not threading.main_thread():raise RuntimeError('LIBRARY_MAIN_THREAD_REQUIRED')
    old=signal.getsignal(signal.SIGALRM)
    previous=signal.getitimer(signal.ITIMER_REAL)
    if previous[0]:raise RuntimeError('LIBRARY_TIMER_ALREADY_OWNED')
    deadline=time.monotonic()+seconds
    def expired(_sig,_frame):
        # One-shot polling prevents reentry while a DB cancellation read waits.
        signal.setitimer(signal.ITIMER_REAL,0)
        if cancelled is not None and cancelled():
            from .process import Cancelled
            signal.setitimer(signal.ITIMER_REAL,0)
            raise Cancelled('LIBRARY_FILE_CANCELLED')
        if time.monotonic()>=deadline:
            signal.setitimer(signal.ITIMER_REAL,0)
            raise TimeoutError('LIBRARY_FILE_TIMEOUT')
        signal.setitimer(signal.ITIMER_REAL,min(.25,deadline-time.monotonic()))
    signal.signal(signal.SIGALRM,expired)
    signal.setitimer(signal.ITIMER_REAL,min(seconds,.25))
    try:yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)


if __name__=='__main__':
    if len(sys.argv) not in (6,7) or sys.argv[1]!='--owned-rss-monitor':raise SystemExit(2)
    _monitor_worker(*(int(value) for value in sys.argv[2:6]),**(json.loads(sys.argv[6]) if len(sys.argv)==7 else {}))
