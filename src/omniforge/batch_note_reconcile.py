"""Resume a reviewed scan after a verified, backed-up note replacement.

The original scan snapshot remains in private state. Only this parent job moves
onto a new catalog; other jobs retain their original pins and become stale.
"""
import difflib
import json
import uuid
from pathlib import Path
from . import markdown_batch as mb


def tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS note_scan_commits(preview TEXT PRIMARY KEY,job TEXT,before_json TEXT,plan_json TEXT,after_fingerprint TEXT,phase TEXT)')


def pending(manager, key, owner=None):
    with manager._db() as db:
        row=db.execute("SELECT preview FROM note_scan_commits WHERE job=? AND phase='pending'",(key,)).fetchone()
    return bool(row and row[0]!=owner)


def equal_ranges(old,new):
    """Link rewriting preserves lines; refuse ambiguous repeated-token moves."""
    if old==new:return [(0,len(old),0)]
    left=old.splitlines(keepends=True);right=new.splitlines(keepends=True)
    if len(left)!=len(right):return []
    ranges=[];a=b=0
    for source,target in zip(left,right):
        if source==target:ranges.append((a,a+len(source),b))
        elif len(source)+len(target)<=16384:
            for x,y,size in difflib.SequenceMatcher(None,source,target,autojunk=False).get_matching_blocks():
                if size:
                    chunk=source[x:x+size]
                    if source.count(chunk)==1 and target.count(chunk)==1:ranges.append((a+x,a+x+size,b+y))
        a+=len(source);b+=len(target)
    return ranges


def rendered_ranges(old,edits):
    result=[];ranges=[];cursor=0;offset=0
    for edit in edits:
        untouched=old[cursor:edit['start']]
        result.append(untouched);ranges.append((cursor,edit['start'],offset));offset+=len(untouched)
        replacement=edit['replacement'].encode();result.append(replacement);offset+=len(replacement);cursor=edit['end']
    result.append(old[cursor:]);ranges.append((cursor,len(old),offset))
    rendered=b''.join(result)
    if rendered.startswith(b'\xef\xbb\xbf'):
        rendered=rendered[3:];ranges=[(max(start,3),end,newstart+max(0,3-start)-3) for start,end,newstart in ranges if end>3]
    return rendered,ranges


def mapped(ranges,start,end):
    return next((newstart+start-oldstart for oldstart,oldend,newstart in ranges if oldstart<=start and end<=oldend),None)


def rebase_match(row,new,start,end,secret_enabled):
    value=dict(row);text=new.decode('utf-8-sig');bom=3 if new.startswith(b'\xef\xbb\xbf') else 0
    a=len(new[bom:start].decode());b=len(new[bom:end].decode())
    left=max(0,a-60);right=min(len(text),b+60);context=text[left:right]
    hits=list(mb.secret_patterns.finditer(context)) if secret_enabled else []
    prefix=mb.secret_patterns.redact_slice(context,0,a-left,hits) if hits else context[:a-left]
    match=mb.secret_patterns.redact_slice(context,a-left,b-left,hits) if hits else context[a-left:b-left]
    suffix=mb.secret_patterns.redact_slice(context,b-left,len(context),hits) if hits else context[b-left:]
    # 가명 뒤 조사: the place holds the name and its particle; `text` is the name alone.
    name=match[:-len(row['tail'])] if row.get('tail') and match.endswith(row['tail']) else match
    value.update(start=start,end=end,text=name[:1024],before_text=(prefix+match+suffix)[:1200],
        after_text=(prefix+row['replacement']+suffix)[:1200],line=1+text.count('\n',0,a),
        snippet_match_offset=len(prefix),snippet_match_length=min(len(match),1200-len(prefix)),
        after_snippet_match_length=min(len(row['replacement']),1200-len(prefix)),
        snippet_segments=json.dumps(mb._context_segments(context,bom+len(text[:left].encode()),[(h.a,h.b) for h in hits],(a-left,b-left)),ensure_ascii=False))
    return value


def prepare(app,folder,record,names,contents,selected_ids):
    if not record.get('paused_preview') or record.get('save_mode')!='replace':return
    from . import note_operations as notes
    manager=app.markdown_batch;key=record['job_id'];preview=record['preview_id']
    with manager.lock,manager._db() as db:
        tables(db)
        prior=db.execute('SELECT * FROM note_scan_commits WHERE preview=?',(preview,)).fetchone()
        if prior:
            if prior['phase']!='pending':notes.fail('ALREADY_APPLIED' if prior['phase']=='applied' else 'PREVIEW_STALE')
            if manager._fingerprint(key,db)!=record['job_fingerprint']:notes.fail('PREVIEW_STALE')
            return
        job=dict(manager._job(key))
        if not manager._paused_mask_preview(job) or manager._fingerprint(key,db)!=record['job_fingerprint']:notes.fail('PREVIEW_STALE')
        scope=dict(manager._scope(job['scope']))
        # Managed conversion snapshots require their own upstream pin contract.
        if scope['managed']:notes.fail('MANAGED_SCOPE_REOPEN_REQUIRED')
        before={'job':job,'scope':scope,
            'documents':[dict(r) for r in db.execute('SELECT * FROM documents WHERE scope=?',(job['scope'],))],
            'job_documents':[dict(r) for r in db.execute('SELECT * FROM job_documents WHERE job=?',(key,))],
            'matches':[dict(r) for r in db.execute('SELECT * FROM matches WHERE job=?',(key,))],
            'assets':[dict(r) for r in db.execute('SELECT * FROM preview_assets WHERE job=?',(key,))]}
        selected={c['id'] for c in record['candidates'] if c['id'] in selected_ids and c.get('kind')!='folder'}
        by_doc={d['id']:d for d in before['job_documents']};maps={};body_maps={};newbytes={};kept=[];archived=[]
        secret_enabled=any(r.get('pattern_kind')=='secret' for r in record['rules'])
        for row in before['matches']:
            path=by_doc[row['document']]['name']
            applied=record.get('include_body') and row['document'] in selected and not row['excluded']
            if applied:archived.append(row['id']);continue
            if path not in newbytes:
                if record.get('inplace') and path not in record['sources']:
                    # An in-place apply keeps no copy of a note it leaves unchanged: its rows stand as scanned.
                    kept.append(dict(row));continue
                # Rows come grouped by note: keep one note's bytes, not every changed note's (up to 512 MB).
                newbytes.clear()
                old=notes.read_file(folder,'sources/'+path,notes.MAX_NOTE_FILE)
                edits=[]
                if record.get('include_body') and row['document'] in selected:
                    chosen=sorted((m for m in before['matches'] if m['document']==row['document'] and not m['excluded']),key=lambda m:m['start'])
                    edits=list(mb.mask_edit_groups(chosen,record['rules'])) if job['overlap_selection'] else chosen
                rendered,body_maps[path]=rendered_ranges(old,edits)
                new=contents.get(path,old.decode('utf-8-sig')).encode()
                newbytes[path]=new;maps[path]=equal_ranges(rendered,new)
            body_position=mapped(body_maps[path],row['start'],row['end'])
            position=mapped(maps[path],body_position,body_position+row['end']-row['start']) if body_position is not None else None
            if position is None:
                # A formerly excluded/protected interval may disappear when an
                # overlapping approved edit or link rename changes those bytes.
                if row['excluded']:archived.append(row['id']);continue
                notes.fail('RESUME_REBASE_REQUIRED')
            kept.append(rebase_match(row,newbytes[path],position,position+row['end']-row['start'],secret_enabled))
        plan={'names':names,'matches':kept,'archived_match_ids':archived,'scope_id':uuid.uuid4().hex,'before_fingerprint':record['job_fingerprint']}
        db.execute('INSERT INTO note_scan_commits VALUES(?,?,?,?,?,?)',(preview,key,json.dumps(before,ensure_ascii=False),json.dumps(plan,ensure_ascii=False),'','pending'))


def reconcile(app,folder,transaction):
    manager=app.markdown_batch;preview=transaction['preview_id']
    from . import note_path_transaction as tx
    from . import note_operations as notes
    with manager.lock,manager._db() as db:
        tables(db)
        row=db.execute('SELECT * FROM note_scan_commits WHERE preview=?',(preview,)).fetchone()
        if not row:return
        if row['phase']=='applied':return
        if row['phase']!='pending':notes.fail('PREVIEW_STALE')
        before=json.loads(row['before_json']);plan=json.loads(row['plan_json']);key=row['job']
        if manager._fingerprint(key,db)!=plan['before_fingerprint']:
            notes.fail('PREVIEW_STALE')
        root=Path(transaction['source_root']);manifest=transaction.get('staged_manifest')
        if transaction.get('schema')=='inplace-run':
            from . import note_inplace
            note_inplace.verify_run(app,transaction);manifest=None
        elif transaction.get('schema')=='inplace-v1':
            from . import note_inplace
            note_inplace.verify_final(transaction);manifest=None
        else:tx.validate(root,manifest,'RECOVERY_SOURCE_CHANGED')
        scope=before['scope'];newscope=plan['scope_id'];names=plan['names']
        db.execute('INSERT INTO scopes VALUES(?,?,?,?,?,?,?,?)',(newscope,str(root),json.dumps(tx.identity(root.stat()),separators=(',',':')),scope['recursive'],scope['default_output'],0,'{}','{}'))
        for doc in before['documents']:
            name=names.get(doc['name'],doc['name']);size=(root/name).stat().st_size if manifest is None or 'bytes' not in manifest['files'][name] else manifest['files'][name]['bytes']
            db.execute('INSERT INTO documents VALUES(?,?,?,?,?)',(newscope,doc['id'],name,size,doc['ordinal']))
        for doc in before['job_documents']:
            name=names.get(doc['name'],doc['name']);sha,size=mb._hash_file(root,name)
            db.execute('UPDATE job_documents SET name=?,bytes=?,sha=? WHERE job=? AND id=?',(name,size,sha if doc['state']=='checked' else doc['sha'],key,doc['id']))
        db.execute('DELETE FROM matches WHERE job=?',(key,))
        for match in plan['matches']:
            columns=list(match);db.execute('INSERT INTO matches('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',[match[c] for c in columns])
        db.execute('DELETE FROM preview_assets WHERE job=?',(key,))
        for asset in before['assets']:
            name=names.get(asset['name'],asset['name']);sha=asset['sha']
            if not asset['error']:sha=mb._hash_file(root,name)[0]
            db.execute('INSERT INTO preview_assets VALUES(?,?,?,?)',(key,name,sha,asset['error']))
        db.execute('UPDATE jobs SET scope=? WHERE id=?',(newscope,key))
        fp=manager._fingerprint(key,db);db.execute('UPDATE jobs SET fingerprint=? WHERE id=?',(fp,key))
        db.execute("UPDATE note_scan_commits SET phase='applied',after_fingerprint=? WHERE preview=?",(fp,preview))


def rollback_guard(app,preview):
    manager=app.markdown_batch
    with manager.lock,manager._db() as db:
        tables(db);row=db.execute('SELECT * FROM note_scan_commits WHERE preview=?',(preview,)).fetchone()
        if not row:return
        job=manager._job(row['job'])
        if manager.threads.get(row['job']) and manager.threads[row['job']].is_alive():mb._fail('WORKER_ACTIVE')
        if row['phase']=='applied' and (manager._fingerprint(row['job'],db)!=row['after_fingerprint'] or job['state']!=json.loads(row['before_json'])['job']['state']):mb._fail('PREVIEW_STALE')


def restore(app,preview):
    manager=app.markdown_batch
    with manager.lock,manager._db() as db:
        tables(db);row=db.execute('SELECT * FROM note_scan_commits WHERE preview=?',(preview,)).fetchone()
        if not row or row['phase']=='rolled_back':return
        before=json.loads(row['before_json']);key=row['job']
        for table,entries in (('job_documents',before['job_documents']),('matches',before['matches']),('preview_assets',before['assets'])):
            db.execute('DELETE FROM '+table+' WHERE job=?',(key,))
            for entry in entries:
                columns=list(entry);db.execute('INSERT INTO '+table+'('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',[entry[c] for c in columns])
        job=before['job'];db.execute('UPDATE jobs SET scope=?,fingerprint=? WHERE id=?',(job['scope'],job['fingerprint'],key))
        db.execute("UPDATE note_scan_commits SET phase='rolled_back' WHERE preview=?",(preview,))


def abandon(app,preview):
    """A failed preparation never consumes the parent's remaining scan."""
    manager=app.markdown_batch
    with manager.lock,manager._db() as db:
        db.execute("UPDATE note_scan_commits SET phase='abandoned' WHERE preview=? AND phase='pending'",(preview,))
