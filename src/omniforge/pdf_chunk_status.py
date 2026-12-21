"""Bounded progress observations, never completion or quality authorization."""
import json
from pathlib import Path
import re

def progress(item_root, *, conversion_key=None):
    from . import convert as core
    item_root=core.safe_path(Path(item_root),core.PROJECT)
    if not isinstance(conversion_key,str) or not re.fullmatch('[a-f0-9]{64}',conversion_key):return None
    ledger=core.safe_path(item_root/('chunk-ledger-'+conversion_key),item_root)
    if not ledger.is_dir():return None
    binding=core.safe_path(ledger/'binding.json',ledger)
    if binding.stat().st_size>65536:raise ValueError('PDF_CHUNK_PROGRESS_METADATA_LIMIT')
    record=json.loads(binding.read_text());pages=record.get('page_count')
    if record.get('conversion_key')!=conversion_key or type(pages) is not int or not 128<pages<=8192:raise ValueError('PDF_CHUNK_PROGRESS_BINDING_INVALID')
    events=sorted((ledger/'events').glob('event-*.json'))
    if len(events)>20000:raise ValueError('PDF_CHUNK_PROGRESS_EVENT_LIMIT')
    ranges={}
    for path in events:
        path=core.safe_path(path,ledger)
        if path.stat().st_size>4096:raise ValueError('PDF_CHUNK_PROGRESS_METADATA_LIMIT')
        row=json.loads(path.read_text());first,last=row.get('first_page'),row.get('last_page')
        if type(first) is not int or type(last) is not int or not 1<=first<=last<=pages or last-first+1>128:raise ValueError('PDF_CHUNK_PROGRESS_RANGE_INVALID')
        state=row.get('status')
        if state not in ('running','completed','failed','reused','interrupted','retry_smaller_ranges'):raise ValueError('PDF_CHUNK_PROGRESS_STATE_INVALID')
        if state!='retry_smaller_ranges':ranges[(first,last)]=state
    completed=set()
    for (first,last),state in ranges.items():
        if state in ('completed','reused'):completed.update(range(first,last+1))
    failed=set()
    for (first,last),state in ranges.items():
        if state=='failed':failed.update(range(first,last+1))
    return {'observational':True,'quality_verified':False,'source_pages':pages,
            'completed_pages':len(completed),'failed_pages':len(failed-completed),
            'parts':[{'first_page':f,'last_page':l,'state':s} for (f,l),s in sorted(ranges.items())],
            'merge_required':True,'successful_chunks_preserved':True}
