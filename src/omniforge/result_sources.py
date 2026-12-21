"""Verified result reads, including logical library selections of reused runs.

Never change job/attempt state or infer ownership from a filename or job ID.
"""
from pathlib import Path
from . import batch


def declared_run(queue,row,attempt=None):
    """Pointer only for declared budgets; no source ownership/read approval."""
    if not row or row['state'] not in ('completed','reused'):
        return None
    if (Path(queue)/'library.json').is_file():
        from .library import Libraries,load_binding
        binding=load_binding(queue)
        return Libraries(binding['state_root']).result_source(queue,row['id'],budget_only=True)['run']
    if row['state']=='completed' and attempt and attempt['job_id']==row['id']:
        return batch.attempt_run(queue,attempt)
    return None


def resolve(queue,row,attempt=None):
    """Return the exact run/manifest owner, or None for an unfinished job."""
    if not row or row['state'] not in ('completed','reused'):
        return None
    if (Path(queue)/'library.json').is_file():
        from .library import Libraries,load_binding
        binding=load_binding(queue)
        return Libraries(binding['state_root']).result_source(queue,row['id'])
    # A bare reused flag outside the registered library path is no proof.
    if row['state']!='completed' or not attempt or attempt['job_id']!=row['id']:
        return None
    manifest=batch.completed_manifest(queue,attempt)
    if manifest is None:
        return None
    return {'run':batch.attempt_run(queue,attempt),'manifest':manifest,
            'attempt':attempt,'owner_queue':Path(queue),'identity':None}
