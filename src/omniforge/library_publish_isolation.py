"""Run each document's note export in a short-lived process of the library worker.

The export reads the whole result package and parses its Markdown several times.
Inside the long-lived worker that memory stayed with the worker (hundreds of MiB
after a few long documents), so a document within its own budget still pushed the
whole tree over the library budget. The worker now only waits for the receipt.

Kept out of library_parallel.py: that file is part of pinned conversion profiles
(split PDFs, native inspection), so changing it would make earlier results unusable.
The export itself, its receipt and every published byte are unchanged.

The export process is registered with the worker's memory monitor like a converting
document. Without that, an export over the budget could not be put down to its
document and stopped the whole queue (2026-11-13: one spreadsheet, 891 MiB in its
export after a conversion within budget). Now that document alone fails.
"""
from contextlib import contextmanager
import multiprocessing
import os
import signal
import sys

STOP_SECONDS = 10.0
MEMORY_REASON = 'DOCUMENT_MEMORY_BUDGET_EXCEEDED'
EXPORT_RSS_BUDGET_BYTES = None  # None: the per-document budget of library_limits


class _OverBudget(BaseException):
    """Raised by the monitor's signal inside the export; BaseException so no export handler swallows it."""


def _run_export(request):
    from run_omniforge import project_scope
    from pathlib import Path
    from . import convert as core, tools
    tools.REGISTRY = Path(request['engine_registry'])
    core.load_installed_runtime()
    with project_scope(request['state_project_root']):
        from .library_export import export_document
        return export_document(*request['args'], **request['kwargs'])


def _export_child(connection, request, run=_run_export):
    """Fresh interpreter: the unchanged export, then one message and exit."""
    # The worker owns cancellation and deadlines and stops this process itself.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    def over_budget(_signal, _frame):
        signal.signal(signal.SIGUSR2, signal.SIG_IGN)  # the monitor may signal the same spike twice
        raise _OverBudget()
    signal.signal(signal.SIGUSR2, over_budget)
    try:
        connection.send(('completed', run(request)))
    except _OverBudget:
        connection.send(('error', 'MemoryBudgetExceeded', MEMORY_REASON, None))
    except BaseException as exc:
        try:
            from . import batch
            error = batch.safe_error(exc)
        except Exception:
            error = str(exc)
        connection.send(('error', type(exc).__name__, error, getattr(exc, 'errno', None)))
    finally:
        connection.close()


def _isolated(original, target=_export_child):
    def export_document(*args, **kwargs):
        from . import convert as core, tools, library_limits as limits
        from .library_parallel import _remote_error
        context = multiprocessing.get_context('spawn')
        parent, child = context.Pipe(duplex=False)
        root = getattr(core, 'STATE_PROJECT_ROOT', None)
        request = dict(args=args, kwargs=kwargs, engine_registry=str(tools.REGISTRY),
                       state_project_root=str(root) if root else None)
        process = context.Process(target=target, args=(child, request), name='omniforge-publish')
        process.start()
        child.close()
        # From here the monitor can name this document when the export alone explains an overrun.
        limits.register_document(process.pid, EXPORT_RSS_BUDGET_BYTES or limits.DOCUMENT_RSS_BUDGET_BYTES)
        try:
            # The caller's per-file deadline, cancellation and memory stop arrive
            # here as exceptions in the waiting worker, exactly as before.
            def gone():
                # The monitor's signal can arrive before the export installed its handler
                # (interpreter start, imports): the process then dies of that signal.
                process.join(STOP_SECONDS)
                if process.exitcode == -signal.SIGUSR2: return limits.MemoryBudgetExceeded(MEMORY_REASON)
                return RuntimeError('PROCESS_LIBRARY_PUBLISH_EXIT')
            while not parent.poll(.05):
                if not process.is_alive() and not parent.poll(0): raise gone()
            try: message = parent.recv()
            except EOFError: raise gone() from None
            process.join(STOP_SECONDS)
        finally:
            parent.close()
            if process.is_alive():
                # Cooperative TERM only; an interrupted publication is resumed by
                # the export's own reservation and staging records.
                process.terminate()
                process.join(STOP_SECONDS)
            if process.is_alive(): raise RuntimeError('PROCESS_LIBRARY_PUBLISH_STOP_PENDING')
            try: limits.unregister_document(process.pid)
            except limits.MemoryBudgetExceeded:
                # A stop already on its way out keeps its own reason.
                if sys.exc_info()[0] is None: raise
        if message[0] == 'completed': return message[1]
        if message[0] == 'error': raise _remote_error(message)
        raise RuntimeError('PROCESS_LIBRARY_PUBLISH_PROTOCOL_INVALID')
    export_document._isolated_export_owner_pid = os.getpid()
    export_document._original = original
    return export_document


@contextmanager
def isolated_export():
    """Scope of one library worker run; other callers keep the direct export."""
    from . import library_export
    original = library_export.export_document
    if getattr(original, '_isolated_export_owner_pid', None) is not None:
        raise RuntimeError('LIBRARY_PUBLISH_ISOLATION_ALREADY_ACTIVE')
    library_export.export_document = _isolated(original)
    try: yield
    finally: library_export.export_document = original
