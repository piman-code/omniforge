"""Metadata-only recommendations and immutable queue scheduling.

Estimates are deliberately unverified ranges; reuse candidates still require
the existing source hash, profile, ownership and artifact proofs at execution.
"""
import json
from pathlib import Path
from . import convert as core

ORDERS = ('auto', 'list', 'engine', 'small', 'large', 'folder')
SCHEMA = 'omniforge.library-order.v1'
ENGINES = {'pdf': 'opendataloader-pdf', 'hwp': 'kordoc', 'hwpx': 'kordoc',
           'xls': 'kordoc', 'doc': 'anydoc', 'docx': 'anydoc', 'pptx': 'anydoc',
           'xlsx': 'anydoc', 'ppt': 'legacy-ppt-records', 'txt': 'local-txt', 'md':'local-md', 'markdown':'local-md', 'html':'local-html', 'htm':'local-html', 'png': 'tesseract'}

ENGINES.update({kind:'anydoc' for kind in ('rtf','odt','ods','odp','epub','csv')})

def order_config(order):
    if not isinstance(order, str) or order not in ORDERS:
        raise ValueError('LIBRARY_ORDER_INVALID')
    return {'schema': SCHEMA, 'requested': order, 'effective': 'small' if order == 'auto' else order}


def from_binding(binding):
    value = binding.get('processing_order')
    if value is None:
        # Historical jobs were scheduled by their exact IDs. Do not retrofit
        # their order when resuming or accessing a preserved result.
        return None
    if not isinstance(value, dict) or value != order_config(value.get('requested')):
        raise ValueError('LIBRARY_ORDER_INVALID')
    return value


def analysis(db, generation, ignored):
    formats = [dict(row) for row in db.execute('''SELECT format,COUNT(*) AS files,
      SUM(bytes) AS bytes FROM entries WHERE generation=? GROUP BY format ORDER BY format''', (generation,))]
    for row in formats:
        row['engine'] = ENGINES.get(row['format'], 'unsupported')
    summary = db.execute('''SELECT COUNT(*) AS files,COALESCE(SUM(bytes),0) AS bytes,
      COALESCE(SUM(CASE WHEN bytes=0 THEN 1 ELSE 0 END),0) AS empty_files,
      COALESCE(MIN(bytes),0) AS min_bytes,COALESCE(MAX(bytes),0) AS max_bytes
      FROM entries WHERE generation=?''', (generation,)).fetchone()
    reuse = db.execute('''SELECT COUNT(*) FROM entries e JOIN documents d ON d.id=e.document_id
      WHERE e.generation=? AND d.run_path IS NOT NULL AND e.snapshot_json=(SELECT prior.snapshot_json
      FROM entries prior WHERE prior.document_id=e.document_id AND prior.generation=json_extract(d.export_json,'$.generation')
      ORDER BY prior.generation DESC LIMIT 1)''', (generation,)).fetchone()[0]
    failure_count = db.execute('''SELECT COUNT(*) FROM entries e WHERE e.generation=?
      AND EXISTS(SELECT 1 FROM failures f WHERE f.document_id=e.document_id)''', (generation,)).fetchone()[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name='failures'").fetchone() else 0
    totals = dict(summary)
    totals['runnable_files'] = totals['files'] - totals['empty_files']
    totals.update(new_candidates=totals['files']-reuse, reuse_candidates=reuse,
                  prior_failure_documents=failure_count, unsupported_files=sum(ignored.values()))
    count, size = totals['runnable_files'], totals['bytes']
    reasons = ['SMALL_FILES_FIRST'] if count else ['NO_RUNNABLE_FILES' if totals['files'] else 'NO_SUPPORTED_FILES']
    if totals['empty_files']: reasons.append('EMPTY_SOURCE_FILES')
    if totals['max_bytes'] > 32*1024**2: reasons.append('LARGE_DOCUMENTS_PRESENT')
    if len(formats) > 1: reasons.append('MIXED_FORMATS')
    if failure_count: reasons.append('PRIOR_FAILURES_NEED_REVIEW')
    return {'schema': 'omniforge.library-analysis.v1', 'metadata_only': True,
            'quality_verified': False,
            'recommendation': {'order': 'small', 'default_order': 'auto', 'reasons': reasons},
            'totals': totals, 'formats': formats, 'unsupported_formats': dict(ignored),
            'estimate': {'heuristic': True, 'verified': False,
                         'seconds_range': [count*2 + size//(4*1024**2), count*120 + size//(128*1024)],
                         'output_bytes_range': [size//10, size*4],
                         'notes': ['METADATA_ONLY_NOT_A_DEADLINE', 'OCR_AND_LAYOUT_NOT_ANALYZED',
                                   'REUSE_CANDIDATES_REQUIRE_FULL_VERIFICATION', 'DISK_GUARDS_UNCHANGED']}}


def plan_page(db, generation, order='auto', offset=0, limit=100):
    config=order_config(order)
    if type(generation) is not int or generation<1: raise ValueError('LIBRARY_GENERATION_INVALID')
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=200:
        raise ValueError('LIBRARY_PAGE_INVALID')
    scan=db.execute("SELECT count FROM scans WHERE generation=? AND state='completed'",(generation,)).fetchone()
    latest=db.execute("SELECT MAX(generation) FROM scans WHERE state='completed'").fetchone()[0]
    if not scan or latest!=generation: raise ValueError('LIBRARY_SCAN_STALE')
    db.create_function('plan_folder',1,lambda value:str(Path(value).parent) if '/' in value else '',deterministic=True)
    db.create_function('plan_name',1,lambda value:Path(value).name,deterministic=True)
    ranks={name:index for index,name in enumerate(('opendataloader-pdf','kordoc','anydoc','legacy-ppt-records','local-txt','local-md','local-html','tesseract','unsupported'))}
    db.create_function('plan_engine_rank',1,lambda value:ranks[ENGINES.get(value,'unsupported')],deterministic=True)
    sorting={'list':'relative_path','small':'bytes,relative_path','large':'bytes DESC,relative_path',
             'folder':'plan_folder(relative_path),plan_name(relative_path),relative_path',
             'engine':'plan_engine_rank(format),bytes,relative_path'}[config['effective']]
    if config['requested'] == 'auto': sorting = '(bytes=0),' + sorting
    rows=[dict(row) for row in db.execute(f'''SELECT document_id AS id,relative_path AS name,bytes,format
      FROM entries WHERE generation=? ORDER BY {sorting} LIMIT ? OFFSET ?''',(generation,limit,offset))]
    for row in rows:
        row['engine']=ENGINES.get(row['format'],'unsupported')
        row['admission_error']='SOURCE_EMPTY' if row['bytes']==0 else None
    return {'generation':generation,'total':scan['count'],'offset':offset,'limit':limit,'order':config,'documents':rows}


def freeze(db, queue, config):
    rows = [dict(row) for row in db.execute('''SELECT i.job_id,i.document_id,i.relative_path,i.snapshot_json
      FROM library_items i ORDER BY i.relative_path''')]
    for row in rows:
        row['bytes'] = json.loads(row.pop('snapshot_json'))[2]
        row['format'] = Path(row['relative_path']).suffix.lower().lstrip('.')
    effective = config['effective']
    ranks = {name: index for index, name in enumerate(('opendataloader-pdf', 'kordoc', 'anydoc', 'legacy-ppt-records', 'local-txt', 'local-md', 'local-html', 'tesseract', 'unsupported'))}
    def sort_key(row):
        path, size = row['relative_path'], row['bytes']
        if effective == 'small': return (size, path)
        if effective == 'large': return (-size, path)
        if effective == 'engine': return (ranks[ENGINES.get(row['format'], 'unsupported')], size, path)
        if effective == 'folder': return (str(Path(path).parent) if '/' in path else '', Path(path).name, path)
        return (path,)
    rows.sort(key=lambda row: (row['bytes']==0, sort_key(row)) if config['requested']=='auto' else sort_key(row))
    db.execute('CREATE TABLE processing_schedule(ordinal INTEGER PRIMARY KEY CHECK(ordinal>0),job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id))')
    for ordinal, row in enumerate(rows, 1):
        row['ordinal'] = ordinal
        db.execute('INSERT INTO processing_schedule VALUES(?,?)', (ordinal, row['job_id']))
    core.write_new(Path(queue)/'processing-schedule.json', rows)


def verify_schedule(queue, binding, db):
    config = from_binding(binding)
    if config is None: return False
    queue = Path(queue)
    created = json.loads(core.safe_path(queue/'queue-created.json', queue).read_text())
    path = core.safe_path(queue/'processing-schedule.json', queue)
    if core.digest(path) != created.get('schedule_sha256'):
        raise ValueError('LIBRARY_SCHEDULE_CHANGED')
    values = json.loads(path.read_text())
    if not isinstance(values, list): raise ValueError('LIBRARY_SCHEDULE_CHANGED')
    rows = db.execute('''SELECT s.ordinal,s.job_id,i.document_id,i.relative_path,i.snapshot_json
      FROM processing_schedule s JOIN library_items i ON i.job_id=s.job_id
      JOIN jobs j ON j.id=s.job_id ORDER BY s.ordinal''')
    for ordinal, expected in enumerate(values, 1):
        row = rows.fetchone()
        if row is None or expected != {'ordinal': ordinal, 'job_id': row['job_id'],
                'document_id': row['document_id'], 'relative_path': row['relative_path'],
                'bytes': json.loads(row['snapshot_json'])[2],
                'format': Path(row['relative_path']).suffix.lower().lstrip('.')} or row['ordinal'] != ordinal:
            raise ValueError('LIBRARY_SCHEDULE_CHANGED')
    if (rows.fetchone() or db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] != len(values)
            or db.execute('SELECT COUNT(*) FROM processing_schedule').fetchone()[0] != len(values)):
        raise ValueError('LIBRARY_SCHEDULE_CHANGED')
    return True


def next_job(db, last, ordered):
    if not ordered:
        return db.execute('SELECT * FROM jobs WHERE id>? ORDER BY id LIMIT 1', (last,)).fetchone()
    return db.execute('''SELECT j.*,s.ordinal AS schedule_ordinal FROM jobs j
      JOIN processing_schedule s ON s.job_id=j.id WHERE s.ordinal>?
      ORDER BY s.ordinal LIMIT 1''', (last,)).fetchone()


def cursor(job, ordered):
    return job['schedule_ordinal'] if ordered else job['id']


def has_schedule(binding, db):
    """Bounded status-page routing. Full pins are checked before execution.

    Status ordering never grants artifact access or reuse authorization.
    """
    if from_binding(binding) is None: return False
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='processing_schedule'").fetchone():
        raise ValueError('LIBRARY_SCHEDULE_CHANGED')
    return True
