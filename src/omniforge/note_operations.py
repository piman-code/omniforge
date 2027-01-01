"""Explicit local note previews, copy publication and recoverable replacement.

Replacement requires reviewed confirmation and registered original backups.
Body edits use BatchWorkspace's pinned renderer;
private mapping/preview records never enter the shared result tree.
"""
from __future__ import annotations
from bisect import bisect_left
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sqlite3
import stat
import sys
import threading
import unicodedata
from urllib.parse import quote, unquote, urlsplit
import uuid

from . import markdown_batch as mb, name_spread
from .markdown_privacy import read_file, relative, directory_fd, held_directory
from .paths import _overlap

MAX_BYTES = 64 * 1024 * 1024
# Links-tab notes and copied attachments.
MAX_FILE = 8 * 1024 * 1024
# One note of a find/replace or privacy apply. Those read notes one at a time
# (converter output reaches 50 MB of repeated lines); a larger note is skipped
# and listed, never edited, so the rest of the folder still applies.
MAX_NOTE_FILE = 64 * 1024 * 1024
MAX_NOTES = 1000
MAX_CANDIDATES = 2000
# A path apply records the whole-folder inventory (85,000 files is 20+ MB with long names).
MAX_PREVIEW_RECORD = 128 * 1024 * 1024


def fail(reason): raise ValueError('NOTE_OPERATIONS_' + reason)
def digest(raw): return hashlib.sha256(raw).hexdigest()
def encoded(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
def normalized(name): return unicodedata.normalize('NFC', name).casefold()


def same_directory(left, right):
    """Unicode spelling equivalence is insufficient: require no-follow identity."""
    if unicodedata.normalize('NFC',str(left)) != unicodedata.normalize('NFC',str(right)):return False
    a=b=None
    try:
        a=directory_fd(left);b=directory_fd(right)
        x,y=os.fstat(a),os.fstat(b)
        return (x.st_dev,x.st_ino)==(y.st_dev,y.st_ino)
    except (OSError,ValueError):return False
    finally:
        if b is not None:os.close(b)
        if a is not None:os.close(a)


def canonical_relative_file(path, root):
    """Return NFC receipt lookup only when both spellings open the same file."""
    try:
        rel=Path(unicodedata.normalize('NFC',str(path))).relative_to(Path(unicodedata.normalize('NFC',str(root)))).as_posix()
        with mb._open(root,rel) as a, mb._open(path.parent,path.name) as b:
            x,y=os.fstat(a.fileno()),os.fstat(b.fileno())
            if (x.st_dev,x.st_ino)==(y.st_dev,y.st_ino):return rel
    except (OSError,ValueError):pass
    return None


def same_relative_file(left_root, left_name, right_root, right_name):
    try:
        with mb._open(left_root,left_name) as a, mb._open(right_root,right_name) as b:
            x,y=os.fstat(a.fileno()),os.fstat(b.fileno())
            return (x.st_dev,x.st_ino)==(y.st_dev,y.st_ino)
    except (OSError,ValueError):return False


def state_root(app):
    from . import convert as core
    root = core.safe_path(app.root / 'note-operations', app.root)
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def write(root, name, raw):
    with mb._write(root, name) as handle:
        handle.write(raw); handle.flush(); os.fsync(handle.fileno())


def pin(root, name, limit=None):
    if limit is None: limit = MAX_NOTE_FILE
    with mb._open(root, name) as handle:
        before = os.fstat(handle.fileno())
        if before.st_size > limit: fail('FILE_LIMIT')
        raw = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
    fields = lambda s: [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
    if fields(before) != fields(after) or len(raw) != before.st_size: fail('SOURCE_CHANGED')
    return raw, {'sha256': digest(raw), 'identity': fields(after)}


def pin_note(root, name, skipped):
    """pin() of one note to edit; a note over MAX_NOTE_FILE joins skipped and gives None."""
    try:return pin(root, name)
    except ValueError as exc:
        if str(exc) != 'NOTE_OPERATIONS_FILE_LIMIT':raise
    with mb._open(root, name) as handle:size = os.fstat(handle.fileno()).st_size
    skipped.append({'path': name, 'bytes': size})
    return None


def size_skipped_fields(record):
    """Notes left unedited for size: the screen and the apply record list them by name."""
    skipped = record.get('size_skipped') or []
    return {'size_skipped': {'count': len(skipped), 'limit_bytes': MAX_NOTE_FILE, 'files': skipped[:200]}} if skipped else {}


def valid_name(name):
    if not name.strip() or name.strip() in ('.', '..'): return 'EMPTY_NAME'
    if any(c in name for c in '/\\[]#|') or any(ord(c) < 32 or ord(c) == 127 for c in name): return 'PATH_CHARACTER'
    if len(name.encode()) > 250: return 'NAME_LIMIT'
    if name != name.strip() or name.startswith('.'): return 'HIDDEN_OR_SPACED_NAME'
    if name.endswith('.') or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',name): return 'RESERVED_NAME'
    return None


def changed_name_error(old, new):
    # An existing name such as "[강의] 자료" is not blocked; only characters a
    # rename newly introduces are checked.
    if new == old: return None
    return valid_name(''.join('_' if c in '[]#|' and c in old else c for c in new))


def path_rules(rules):
    return [{**r,**{k:unicodedata.normalize('NFC',r[k]) for k in ('query','needle') if k in r},**({'names':[unicodedata.normalize('NFC',n) for n in r['names']]} if 'names' in r else {})} for r in rules]


def path_match_kinds(stem, rules):
    text=unicodedata.normalize('NFC',stem)
    # A name spread from the body is reported as the detector's kind.
    return sorted({'name' if r.get('spread') else r.get('pattern_kind','literal') for r in path_rules(rules)
                   if next(mb._occurrences(text,r),None) is not None})


def rename(stem, rules):
    original_stem=stem;stem=unicodedata.normalize('NFC',stem)
    rules=path_rules(rules)
    masks=[(i,r) for i,r in enumerate(rules) if r['operation']=='mask']
    spans=[];hits=0
    if masks:
        # Mask rules merge where they meet (one union edit), as on the mask-only screen; in a mixed
        # set (4단위) this keeps a partly covered name whole before the typed rules are placed.
        rows=[dict(start=a,end=b,rule=i,replacement=mb._replacement(stem[a:b],rule))
              for i,rule in masks for a,b in mb._occurrences(stem,rule)]
        # The detector and the spread copy of its names can hit the same span;
        # one edit, so a single name keeps its style instead of a union marker.
        seen=set();rows=[r for r in rows if (r['start'],r['end'],r['replacement']) not in seen and not seen.add((r['start'],r['end'],r['replacement']))]
        hits+=len(rows)
        for edit in mb.mask_edit_groups(sorted(rows,key=lambda r:r['start']),rules):
            spans.append((edit['start'],edit['end'],mb.path_form(edit['replacement'])))
    ordered = sorted(((i,r) for i,r in enumerate(rules) if r['operation']!='mask'), key=lambda x: mb._rule_priority(x[1],x[0]))
    for _, rule in ordered:
        for start, end in mb._occurrences(stem, rule):
            hits += 1
            if rule['operation'] == 'find' or any(start < b and a < end for a, b, _ in spans): continue
            spans.append((start, end, mb._replacement(stem[start:end], rule)))
    result, cursor = '', 0
    for start, end, replacement in sorted(spans):
        result += stem[cursor:start] + replacement; cursor = end
    return (result+stem[cursor:] if hits else original_stem),hits


def attachment_renames(paths, rules):
    """Attachment files in the chosen folder whose names the same rules mask.

    The extension is kept. Markdown notes (their own option), files without an
    extension and hidden files are never attachments here.
    """
    found={}
    for path in paths:
        p=PurePosixPath(path)
        if p.suffix.lower() in ('','.md','.markdown') or any(part.startswith('.') for part in p.parts):continue
        stem,hits=rename(p.stem,rules)
        if hits and stem+p.suffix!=p.name:found[path]=(stem+p.suffix,hits)
    return found


def attachment_links(texts, inventory, rules):
    """Links to attachment files whose names hold a rule match.

    Returns (links per attachment inside the folder, outside-folder targets,
    total such links, attachments reached only through a differently
    normalized spelling). Purely lexical: an outside target is never opened.
    """
    files=set(inventory);by_name={};spelled={}
    for path in inventory:
        by_name.setdefault(PurePosixPath(path).name,[]).append(path)
        spelled.setdefault(unicodedata.normalize('NFC',path),[]).append(path)
    inside={};outside=set();total=0;unverified=set()
    def place(found,fallback):
        if found in files:inside[found]=inside.get(found,0)+1;return
        # Link rewriting matches exact bytes; an NFC/NFD twin would be renamed
        # while this link kept the old spelling, so that rename is held.
        twins=spelled.get(unicodedata.normalize('NFC',found or fallback),[])
        if twins:unverified.update(twins)
        else:outside.add(found or fallback)
    def matched(name):
        p=PurePosixPath(name)
        return bool(name) and p.suffix.lower() not in ('.md','.markdown','') and rename(p.stem,rules)[1]>0
    for current,text in texts.items():
        for ref in mb.BatchWorkspace._refs(text):
            value=urlsplit(ref)
            if value.scheme or value.netloc or not value.path:continue
            path=unquote(value.path)
            if not matched(PurePosixPath(path).name):continue
            total+=1
            target=posixpath.normpath(posixpath.join(posixpath.dirname(current),path))
            if external_reference(current,ref):outside.add(target)
            else:place(target,target)
        for target in wiki_targets(text):
            if not matched(PurePosixPath(target).name):continue
            total+=1
            if target.startswith(('./','../')):found=posixpath.normpath(posixpath.join(posixpath.dirname(current),target))
            elif '/' in target:found=target
            else:
                matches=by_name.get(target,[])
                found=matches[0] if len(matches)==1 else None
                if not matches:
                    twins=[p for p in inventory if unicodedata.normalize('NFC',PurePosixPath(p).name)==unicodedata.normalize('NFC',target)]
                    if twins:unverified.update(twins);continue
            place(found,target)
    return inside,outside,total,unverified


class Spelled(dict):
    """Path lookups that also accept the other Unicode spelling of a name.

    macOS keeps many Korean names decomposed (NFD) while typed links are
    composed (NFC). The stored key, and so the file's own spelling, is kept;
    a lookup falls back to NFC only when exactly one key has that spelling.
    """
    def __init__(self,values):
        super().__init__(values);self._nfc={}
        for key in self:self._nfc.setdefault(unicodedata.normalize('NFC',key),[]).append(key)
    def _key(self,key):
        if dict.__contains__(self,key):return key
        found=self._nfc.get(unicodedata.normalize('NFC',key),()) if isinstance(key,str) else ()
        return found[0] if len(found)==1 else None
    def __contains__(self,key):return self._key(key) is not None
    def __getitem__(self,key):
        found=self._key(key)
        if found is None:raise KeyError(key)
        return dict.__getitem__(self,found)
    def get(self,key,default=None):
        found=self._key(key)
        return default if found is None else dict.__getitem__(self,found)


def spelled(values):
    return values if isinstance(values,Spelled) else Spelled(dict.fromkeys(values) if not isinstance(values,dict) else values)


def wiki_targets(text):
    # No match is possible without "[[": skip the Markdown parse (a 50 MB converter note takes ~30 s).
    if '[[' not in text: return []
    from .obsidian_export import segments
    targets = []
    for code, part in segments(text):
        if not code:
            targets.extend(m.group(1).split('|', 1)[0].split('#', 1)[0] for m in re.finditer(r'\[\[([^\]\n]+)\]\]', part))
    return targets


def resolve_wiki(current, target, known, stem_index=None):
    target = target.removesuffix('.md')
    exact = target + '.md'
    local = posixpath.normpath(posixpath.join(posixpath.dirname(current), exact))
    # A Spelled index answers with the file's own spelling.
    actual = known._key if isinstance(known, Spelled) else (lambda key: key)
    if target.startswith(('./','../')):return actual(local) if local in known else None
    if '/' in target:return actual(exact) if exact in known else None
    if local in known: return actual(local)
    if exact in known: return actual(exact)
    if '/' not in target:
        found = stem_index.get(target, ()) if stem_index is not None else [name for name in known if PurePosixPath(name).stem == target]
        if len(found) == 1: return found[0]
    return None


def rewrite(text, current, names, known, record=None, stems=None):
    from .note_package import _rewrite
    from .obsidian_export import segments
    # Outside-folder links recorded in this preview keep their bytes.
    keep = (lambda ref: preserved_reference(record, current, ref)) if preserve_external_policy(record) else None
    names = spelled(names); known = spelled(known); stems = wiki_stems(known) if stems is None else stems
    updated = _rewrite(text, current, names, preserve_reference=keep)
    parts = []
    for code, part in segments(updated):
        if not code:
            def sub(match):
                value = match[1]; target, sep, alias = value.partition('|')
                path, anchor, fragment = target.partition('#')
                found = resolve_wiki(current, path, known, stems)
                if found not in names or names[found] == found: return match[0]
                mapped = str(PurePosixPath(names[found]).with_suffix(''))
                return '[[' + mapped + ('#' + fragment if anchor else '') + ('|' + alias if sep else '') + ']]'
            part = re.sub(r'\[\[([^\]\n]+)\]\]', sub, part)
        parts.append(part)
    return ''.join(parts)


def candidates_public(record):
    return [{k: value for k, value in item.items() if k not in ('payload', 'source_pin', 'addition')} for item in record['candidates']]


def preserve_external_policy(record):
    return bool(record and record.get('kind')=='rename' and record.get('save_mode') in ('copy','replace') and record.get('preserve_external_references') is True)


def external_reference(current,reference):
    # Pure lexical classification. Never resolve/stat/open the outside target.
    from html import unescape
    value=urlsplit(unescape(reference))
    if value.scheme or value.netloc or not value.path:return False
    path=unquote(value.path)
    if '\\' in path or any(ord(c)<32 for c in path):return False
    target=posixpath.normpath(posixpath.join(posixpath.dirname(current),path))
    return path.startswith('/') or target=='..' or target.startswith('../')


def collect_external_references(folder,record,selected_docs=None):
    if not preserve_external_policy(record):return
    values=[];seen=set()
    # Private state reads share one verified folder descriptor.
    with held_directory(folder) as state:return _collect_external_references(state,record,selected_docs,values,seen)


def _collect_external_references(folder,record,selected_docs,values,seen):
    for current in record['sources']:
        text=read_file(folder,'sources/'+current,MAX_NOTE_FILE).decode('utf-8-sig')
        for reference in list(mb.BatchWorkspace._refs(text))+wiki_targets(text):
            if (current,reference) not in seen and external_reference(current,reference):
                seen.add((current,reference))
                values.append({'document':current,'reference':reference,'reason':'EXTERNAL_REFERENCE_PRESERVED','target_verified':False})
    changes=[];changed=set()
    for current,item in (selected_docs or {}).items():
        text=read_file(folder,item['payload'],MAX_NOTE_FILE).decode('utf-8-sig')
        for reference in list(mb.BatchWorkspace._refs(text))+wiki_targets(text):
            if (current,reference) not in seen and (current,reference) not in changed and external_reference(current,reference):
                changed.add((current,reference))
                changes.append({'document':current,'reference':reference,'reason':'EXTERNAL_REFERENCE_SELECTED_EDIT','target_verified':False})
    record['preserved_external_references']=values
    record['selected_external_reference_changes']=changes


_PRESERVED_INDEX={}


def preserved_reference(record,current,reference):
    from html import unescape
    if not preserve_external_policy(record) or not external_reference(current,reference):return False
    values=record.get('preserved_external_references',[]);changes=record.get('selected_external_reference_changes',[])
    # The lists are replaced, never edited in place. The cache holds them strongly,
    # so identity checks cannot match a recycled object id.
    index=_PRESERVED_INDEX.get(id(record))
    if index is None or index[0] is not values or index[1] is not changes or index[2]!=(len(values),len(changes)):
        index=(values,changes,(len(values),len(changes)),{(item['document'],unescape(item['reference'])) for item in values+changes})
        if len(_PRESERVED_INDEX)>64:_PRESERVED_INDEX.clear()
        _PRESERVED_INDEX[id(record)]=index
    return (current,unescape(reference)) in index[3]


def preserved_reference_fields(record):
    values=record.get('preserved_external_references',[])
    changes=record.get('selected_external_reference_changes',[])
    return {'preserved_external_references':values,'preserved_external_reference_count':len(values),
            'selected_external_reference_changes':changes,'external_reference_selected_edits':len(changes),
            'external_files_untouched':True,'external_link_strings_preserved':not bool(changes)} if values or changes else {}


def external_policy(record):
    return bool(record and record.get('kind')=='structure' and record.get('save_mode','copy')=='copy' and record.get('skip_external_assets') is True)


def active_refs(text, record=None):
    if external_policy(record):
        from .obsidian_export import visible_markup
        text=visible_markup(text)
    return mb.BatchWorkspace._refs(text)


def asset_target(current, reference, record=None, excluded=None):
    # Preserved outside links are never resolved, opened or copied.
    if preserve_external_policy(record) and external_reference(current,reference):return None
    try:return mb.BatchWorkspace._asset_name(current,reference)
    except ValueError as exc:
        suffix=PurePosixPath(unquote(urlsplit(reference).path)).suffix.lower()
        if not (external_policy(record) and str(exc)=='MD_BATCH_ASSET_OUTSIDE_ROOT'):raise
        if excluded is not None:
            item={'document':current,'reference':reference,'reason':'OUTSIDE_DEPENDENCY_ROOT',
                  'kind':'markdown' if suffix in ('.md','.markdown') else 'attachment' if suffix else 'unknown'}
            if item not in excluded:excluded.append(item)
        return None


def excluded_fields(record, documents=None):
    values=[item for item in record.get('excluded_assets',[]) if documents is None or item['document'] in documents]
    return {'skip_external_assets':external_policy(record),'excluded_assets':values,'excluded_asset_count':len(values)}


def assets_for(text, current, sources, inventory=(), record=None, excluded=None):
    targets=set()
    for ref in active_refs(text,record):
        target=asset_target(current,ref,record,excluded)
        if target and target not in sources and PurePosixPath(target).suffix.lower()!='.md': targets.add(target)
    for target in wiki_targets(text):
        if external_policy(record) and target.startswith(('./','../')) and asset_target(current,target,record,excluded) is None:continue
        if PurePosixPath(target).suffix and PurePosixPath(target).suffix.lower()!='.md':
            if target.startswith(('./','../')):
                name=asset_target(current,target,record,excluded)
                if name is None:continue
            elif '/' in target:name=target if target in inventory else None
            else:
                found=[p for p in inventory if PurePosixPath(p).name==target]
                if len(found)>1:fail('REFERENCE_AMBIGUOUS')
                name=found[0] if found else None
            if not name:fail('REFERENCE_OUTSIDE_ANALYZED_SCOPE')
            if name:targets.add(name)
    return targets


def catalog_walk(root):
    """Every file of a note folder. Attachments count too (a vault holds tens of
    thousands), so the bound is the stat-only inventory's, not the workspace list's."""
    from . import workspace_tools as w, note_inplace as inplace
    return w._walk(root,limit=inplace.MAX_LIGHT_ENTRIES)


def save_preview(app, record):
    identifier = record['preview_id']
    folder = state_root(app) / identifier
    record['assets']={}
    record['excluded_assets']=[]
    record['payloads']={}
    # Only a copy reads the inventory (to pick referenced attachments). An original
    # apply checks the folder against tree_manifest, so it keeps no second file list.
    in_place=bool(record.get('path_transaction') or record.get('inplace'))
    record['inventory']=[] if in_place else [v['path'] for v in catalog_walk(Path(record['root']))]
    record['origins']=conversion_origins(app,Path(record['root']),record['sources'])
    asset_total=0
    with held_directory(folder) as state:return _save_preview(folder,state,record,asset_total)


def _save_preview(folder,state,record,asset_total):
    identifier=record['preview_id']
    for path in record['sources']:
        payload=folder/'payload'/path
        raw=read_file(state,'payload/'+path,MAX_NOTE_FILE) if payload.is_file() else None
        if raw is not None:record['payloads'][path]=digest(raw)
        # Only a copy looks for attachments; an original apply keeps one note in memory at a time.
        if record.get('path_transaction') or record.get('inplace'):continue
        content=read_file(state,'sources/'+path,MAX_NOTE_FILE).decode('utf-8-sig')
        if raw is not None:content+='\n'+raw.decode('utf-8-sig')
        for asset in assets_for(structure_text(content,path,record,record['sources']),path,record['sources'],record['inventory'],record,record['excluded_assets']):
            if asset not in record['assets']:
                raw,p=pin(Path(record['root']),asset,MAX_FILE);asset_total+=len(raw)
                if asset_total>MAX_BYTES:fail('ASSET_BYTES_LIMIT')
                record['assets'][asset]=p
    fingerprint = digest(encoded(record))
    write(folder, 'preview.json', encoded(record))
    return {'preview_id': identifier, 'fingerprint': fingerprint, 'candidates': candidates_public(record),
            'partial': record.get('partial', False), 'coverage': record.get('coverage', {}),
            'warnings': record.get('warnings', []), 'source_preserved': True, **excluded_fields(record), **preserved_reference_fields(record),
            'save_mode':record.get('save_mode','copy'),'backup_required':record.get('save_mode')=='replace' and record.get('create_backup',True),
            'create_backup':record.get('create_backup',True),
            'analysis_root':record.get('analysis_root',record['root']),
            'dependency_root':record.get('dependency_root',record['root']),
            'affected_files':len(record.get('tree_manifest',{}).get('files',{})),
            'affected_folders':len(record.get('tree_manifest',{}).get('directories',{})),
            **record.get('attachments_summary',{}),
            **({'unmasked_files':record['unmasked_files']} if 'unmasked_files' in record else {}),**size_skipped_fields(record),
            **({'leftover_names':record['leftover_names']} if 'leftover_names' in record else {}),
            **({'excluded_notes':record['excluded_notes'],'links_to_excluded':record.get('links_to_excluded',0)} if record.get('excluded_notes') else {}),
            **({'confirmed_names':{'count':len({re.sub(r'\s','',n) for n in record['confirmed_names']}),'body_spots':record.get('spread_spots',0)}} if 'confirmed_names' in record else {}),
            **({'apply_plan':record.get('apply_plan') or tree_plan(record,[c for c in record['candidates'] if c['selectable'] and not c['blocked']])} if record.get('save_mode')=='replace' and record.get('kind')=='rename' else {})}


def tree_plan(record,chosen):
    """Screen facts of a whole-tree or copy apply: one pass, sized by the notes that change."""
    if record.get('save_mode')!='replace':return None
    from .note_path_transaction import MAX_ENTRIES
    changed=sum(1 for c in chosen if c.get('kind') not in ('folder','attachment'))
    return {'mode':'tree' if record.get('path_transaction') else 'inplace','changed_documents':changed,'batch_count':1 if chosen else 0,
            'tree_files':len(record.get('tree_manifest',{}).get('files',{})),'tree_entry_limit':MAX_ENTRIES}


def conversion_origins(app, root, sources):
    """Explicit immutable export receipt linkage; never infer from a filename."""
    if not hasattr(app,'provenance_queues') or not hasattr(app,'libraries'):return {}
    from . import library
    found={}
    queues=app.provenance_queues()
    if len(queues)>1000:fail('PROVENANCE_QUEUE_LIMIT')
    for queue_row in queues:
        try:
            queue=app.queue(queue_row['id'])
            def select_output(output):
                selected={}
                ambiguous=set()
                for name in sources:
                    rel=canonical_relative_file(root/name,output)
                    if rel is None:continue
                    if rel in selected:ambiguous.add(rel)
                    selected[rel]=name
                for rel in ambiguous:selected.pop(rel,None)
                if not selected:return None
                def select(note_path):
                    name=selected.get(unicodedata.normalize('NFC',note_path))
                    if name and same_relative_file(output,note_path,root,name):return name
                    return None
                return select
            for name,origin in library.verified_output_provenance(queue,queue_row['id'],select_output,sources):
                found.setdefault(name,[]).append(origin)
        except (OSError,ValueError,KeyError,sqlite3.Error):continue
    return found


def origin_matches(app, entry, root, name):
    if (same_directory(Path(entry['source_root']),root) and
            unicodedata.normalize('NFC',name)==unicodedata.normalize('NFC',entry['source']) and
            same_relative_file(root,name,Path(entry['source_root']),entry['source'])):return True
    from . import library
    for origin in entry.get('origins',[]):
        if (not same_directory(Path(origin['root']),root) or
                unicodedata.normalize('NFC',name)!=unicodedata.normalize('NFC',origin['relative']) or
                not same_relative_file(root,name,Path(origin['root']),origin['relative'])):continue
        try:
            info=root.stat()
            if [info.st_dev,info.st_ino]!=origin['root_identity']:continue
            queue=app.queue(origin['queue_id'])
            if not library.verified_origin_pin(queue,origin['queue_id'],origin['job_id'],origin['export_pin_sha256']):continue
            if mb._hash_file(root,name)[0]==origin['sha256']:return True
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):continue
    return False


def begin(app, kind, root):
    identifier = uuid.uuid4().hex
    folder = state_root(app) / identifier
    folder.mkdir(mode=0o700)
    info = root.stat()
    return folder, {'preview_id': identifier, 'kind': kind, 'root': str(root),
                    'root_identity': [info.st_dev, info.st_ino], 'source_parent_identity':[root.parent.stat().st_dev,root.parent.stat().st_ino], 'created_at': datetime.now(timezone.utc).isoformat(),
                    'candidates': [], 'sources': {}, 'warnings': []}


def candidate(identifier, path, target, before, after, **extra):
    return dict(id=identifier, path=path, target=target, before=before[:4000], after=after[:4000],
                preview_truncated=len(before)>4000 or len(after)>4000, blocked=False, selectable=True,
                references_affected=[], body_changed=before != after, filename_changed=path != target, **extra)


# Section titles the converter writes into every note it makes (png_ocr, local_document_worker,
# note_package, review): shared by all converted notes, so never evidence that two notes belong together.
CONVERTER_HEADINGS=frozenset(('텍스트 원문','이미지 문서','OCR 추출 텍스트','OCR 후보와 원본 위치','원본 이미지 확인','자료와 확인할 점',
                              '검토와 품질 안내','검증 범위','위치별 확인 필요','형식 공통 제한 · 실제 검출 코드와 구분'))


def structure_pairs(docs,bodies,record,parent_guidance=False):
    """Index local evidence once; preserve original document-pair ordering."""
    parents={path:PurePosixPath(path).parent for path in docs}
    headings={path:set(doc['headings'])-CONVERTER_HEADINGS for path,doc in docs.items()}
    stems={}
    for path in docs:stems.setdefault(PurePosixPath(path).stem,[]).append(path)
    links={path:{resolve_wiki(path,target,docs,stems) for target in wiki_targets(structure_text(bodies[path],path,record,docs))} for path in docs}
    incoming={};by_heading={};guides={};order={path:index for index,path in enumerate(docs)}
    for path in docs:
        for target in links[path]:
            if target is not None:incoming.setdefault(target,set()).add(path)
        for heading in headings[path]:by_heading.setdefault((parents[path],heading),set()).add(path)
        if PurePosixPath(path).stem.casefold() in ('readme','index','안내','목차'):
            guides.setdefault(parents[path],set()).add(path)
    for path in docs:
        possible={target for target in incoming.get(path,()) if parents[target]==parents[path]}
        for heading in headings[path]:possible.update(by_heading.get((parents[path],heading),()))
        if parent_guidance and parents[path].parent!=parents[path]:possible.update(guides.get(parents[path].parent,()))
        for target in sorted(possible,key=order.__getitem__):
            if target==path or target in links[path]:continue
            same=parents[path]==parents[target]
            shared=sorted(headings[path]&headings[target])
            reciprocal=path in links[target]
            parent=parent_guidance and parents[path].parent==parents[target] and parents[path]!=parents[target] and PurePosixPath(target).stem.casefold() in ('readme','index','안내','목차')
            if (same and (shared or reciprocal)) or parent:yield path,target,shared,reciprocal,parent


def structure_preview(app, body):
    from . import workspace_tools as w
    w._keys(body, {'root', 'recursive', 'parent_guidance', 'dependency_root', 'skip_external_assets'})
    if type(body.get('parent_guidance', False)) is not bool or type(body.get('skip_external_assets',False)) is not bool: fail('OPTIONS_INVALID')
    analysis_root = w._path(app, body.get('root'))
    # A separate, explicitly selected common root permits sibling attachments.
    # Never infer or widen it from an untrusted Markdown reference.
    root = w._path(app, body['dependency_root']) if body.get('dependency_root') else analysis_root
    try: prefix = analysis_root.relative_to(root).as_posix()
    except ValueError: fail('DEPENDENCY_ROOT_NOT_ANCESTOR')
    if prefix == '.': prefix = ''
    if prefix:
        fd = directory_fd(root / prefix)
        try:
            if [os.fstat(fd).st_dev, os.fstat(fd).st_ino] != [analysis_root.stat().st_dev, analysis_root.stat().st_ino]:
                fail('ROOT_CHANGED')
        finally: os.close(fd)
    result = w.structure_operation(app, 'structure/analyze', {'root': str(analysis_root), 'recursive': body.get('recursive', True)})
    folder, record = begin(app, 'structure', root)
    record.update(partial=result['partial'], coverage=result['coverage'], warnings=result['warnings'],
                  analysis_root=str(analysis_root), dependency_root=str(root), analysis_prefix=prefix, skip_external_assets=body.get('skip_external_assets',False))
    docs = {(prefix + '/' if prefix else '') + d['path']: d for d in result['documents']}
    bodies = {}
    for path in docs:
        raw, source_pin = pin(root, path, MAX_FILE); record['sources'][path] = source_pin
        bodies[path] = raw.decode('utf-8-sig')
        write(folder, 'sources/' + path, raw)
    # Risk grades hold here too (this older synchronous path is still an API): no link to or from a 1등급 note, none from 3 to 2.
    from . import document_grades as grades
    folders = grades.read(app.root)
    grade = {path: grades.effective(folders, root/path, grades.front_matter(text)[0])['grade'] for path, text in bodies.items()}
    for path,target,headings,reciprocal,parent in structure_pairs(docs,bodies,record,body.get('parent_guidance',False)):
        if any(c in target for c in '[]|#\n\r'): continue
        if grades.link_rule(grade[path], grade.get(target, grades.DEFAULT)): continue
        addition = '\n\n- [[' + str(PurePosixPath(target).with_suffix('')) + ']]\n'
        cid = digest(encoded([path, target]))[:32]
        record['candidates'].append(candidate(cid, path, path, bodies[path], bodies[path]+addition,
            reason='parent_guidance' if parent else 'existing_link' if reciprocal else 'same_folder_heading',
            related_path=target, evidence=headings[:10], addition=addition))
        if len(record['candidates']) >= MAX_CANDIDATES: fail('CANDIDATE_LIMIT')
    if body.get('parent_guidance'):
        groups={}
        for path in docs:
            parent=PurePosixPath(path).parent
            if str(parent)=='.':continue
            guide=str(parent.parent/'안내.md')
            groups.setdefault(guide,[]).append(path)
        for guide,members in groups.items():
            if (root/guide).exists():continue
            guide_grade=grades.effective(folders,root/guide)['grade']
            safe=[name for name in sorted(members) if not any(c in name for c in '[]|#\n\r') and not grades.link_rule(guide_grade,grade[name])]
            if not safe:continue
            content='# 하위 폴더 노트 안내\n\n'+''.join('- [['+str(PurePosixPath(p).with_suffix(''))+']]\n' for p in safe)
            record['candidates'].append(candidate(digest(guide.encode())[:32],guide,guide,'',content,
                reason='parent_guidance_new',addition=content,new_file=True,related_paths=safe))
    # A successful, unchanged prior copy is retained; do not propose it again.
    for prior in state_root(app).iterdir():
        if prior==folder or not re.fullmatch('[a-f0-9]{32}',prior.name):continue
        try:
            done=json.loads(read_file(prior,'completed.json',1024*1024))
            old=json.loads(read_file(prior,'preview.json',MAX_PREVIEW_RECORD))
            if old.get('kind')!='structure' or old['root']!=record['root'] or old['sources']!=record['sources']:continue
            if not all(e['valid'] for e in mapping_entries(app,prior.name,Path(done['output_root']))):continue
            applied=set(done.get('selected_ids',[]))
            for item in record['candidates']:
                if item['id'] in applied:item.update(blocked=True,selectable=False,reason='ALREADY_APPLIED')
        except (OSError,ValueError,KeyError):continue
    return save_preview(app, record)


def left_out(record, paths):
    """The members of `paths` that are notes the masking preview was told to leave out.

    Only a copy keeps such a list: those notes were never checked, so a copy must not carry
    their unmasked text along. Compared without regard to Unicode spelling or case."""
    names={normalized(n) for n in record.get('unselected_notes') or ()}
    return {p for p in paths if normalized(p) in names} if names else set()


def left_out_links(folder, record):
    """How many links in the notes being saved point at a note left out of this copy."""
    left=left_out(record,record['sources'])
    if not left:return 0
    known=spelled(record['sources']);stems=wiki_stems(known);count=0
    for item in record['candidates']:
        if item.get('kind') in ('folder','attachment') or not item.get('payload'):continue
        text=read_file(folder,item['payload'],MAX_NOTE_FILE).decode('utf-8-sig')
        for target_text in wiki_targets(text):
            if not target_text or (PurePosixPath(target_text).suffix and PurePosixPath(target_text).suffix.lower()!='.md'):continue
            if resolve_wiki(item['path'],target_text,known,stems) in left:count+=1
        for ref in active_refs(text,record):
            try:target=asset_target(item['path'],ref,record)
            except ValueError:continue
            if target and target in known and known._key(target) in left:count+=1
    return count


def left_out_targets(record, where=None):
    """{left-out note: the path a link to it is written with}: its file name with the names masked.

    The note itself is not in the copy, so nothing is renamed; only the link text changes.
    where: the note's path in the result tree (a whole-tree copy may have renamed its folder)."""
    out={}
    for path,stem in (record.get('left_out_stems') or {}).items():
        base=PurePosixPath(where(path) if where else path)
        out[path]=str(base.parent/(stem+base.suffix))
    return out


def mask_left_link_text(text, current, left, known, stems, rules):
    """Masks the shown text of links that point at a left-out note ([[note|shown]], [shown](note.md)).

    Link syntax is protected from the body masking, and a name that only a left-out note holds was never
    confirmed in a body, so nothing else would reach these words."""
    if not left or ('[[' not in text and '](' not in text):return text
    from .obsidian_export import segments
    def wiki(hit):
        target,sep,shown=hit[1].partition('|')
        if not sep:return hit[0]
        path=target.split('#',1)[0]
        if not path or (PurePosixPath(path).suffix and PurePosixPath(path).suffix.lower()!='.md'):return hit[0]
        if resolve_wiki(current,path,known,stems) not in left:return hit[0]
        return '[['+target+'|'+rename(shown,rules)[0]+']]'
    def link(hit):
        try:target=mb.BatchWorkspace._asset_name(current,hit[2].strip().strip('<>').split(' ',1)[0])
        except ValueError:return hit[0]
        if not target or target not in known or known._key(target) not in left:return hit[0]
        return '['+rename(hit[1],rules)[0]+']('+hit[2]+')'
    parts=[]
    for code,part in segments(text):
        if not code:
            part=re.sub(r'\[\[([^\]\n]+)\]\]',wiki,part)
            part=re.sub(r'(?<!!)\[([^\]\n]*)\]\(([^)\n]+)\)',link,part)
        parts.append(part)
    return ''.join(parts)


def left_out_fields(folder, record):
    record['excluded_notes']=len(left_out(record,record['sources']))
    record['links_to_excluded']=left_out_links(folder,record)


def rename_preview(app, body):
    # The candidate list never shows body text (review does), so the reply leaves it out:
    # 600+ notes with 4,000-character before/after pairs made a 12-24 MB reply.
    value = _rename_preview(app, body)
    value['candidates'] = [{k: v for k, v in item.items() if k not in ('before', 'after')} for item in value.get('candidates', [])]
    return value


def _rename_preview(app, body):
    from . import workspace_tools as w
    w._keys(body, {'job_id', 'include_body', 'include_filenames', 'include_folders', 'include_attachments', 'save_mode', 'ack_partial', 'create_backup'})
    for key in ('include_body', 'include_filenames', 'include_folders', 'include_attachments', 'ack_partial', 'create_backup'):
        if type(body.get(key, False)) is not bool: fail('OPTIONS_INVALID')
    if not any(body.get(k) for k in ('include_body','include_filenames','include_folders','include_attachments')):fail('OPTIONS_INVALID')
    save_mode=body.get('save_mode','copy')
    if save_mode not in ('copy','replace'):fail('OPTIONS_INVALID')
    manager = app.markdown_batch
    with manager.lock:
        job = dict(manager._job(body.get('job_id')))
        paused_preview = manager._paused_mask_preview(job)
        if job['state'] not in ('preview_ready', 'preview_partial') and not paused_preview: fail('PREVIEW_NOT_READY')
        if (job['state'] == 'preview_partial' or paused_preview) and not body.get('ack_partial'): fail('PARTIAL_ACK_REQUIRED')
        from . import note_jobs
        if note_jobs.undone_batch(app, job['id']): fail('PREVIEW_UNDONE')
        scope = manager._scope(job['scope']); root = w._path(app, scope['root'])
        if save_mode == 'replace':
            # Said before anything is staged: the originals are untouched and the copy choice still works.
            from . import note_path_transaction as tx
            issue = tx.backup_issue(app, root, body.get('create_backup', True))
            if issue: fail(issue)
        manager._catalog_check(scope)
        rows = list(manager._iter_docs(job['id']))
        # A copy stages every note it reads; an original apply counts only the notes it changes.
        if save_mode == 'copy' and len(rows) > MAX_NOTES: fail('DOCUMENT_LIMIT')
        # Notes the preview was told to leave out were never checked: a copy leaves them out too.
        unselected=[]
        if save_mode == 'copy':
            with manager._db() as db:
                unselected=[r[0] for r in db.execute('SELECT name FROM documents WHERE scope=? AND id NOT IN (SELECT id FROM job_documents WHERE job=?) ORDER BY name',(job['scope'],job['id']))]
        rules = json.loads(job['rules'])
        # Names chosen in the body also mask paths, titles and link text (name_spread).
        spread_names,spread_rule=name_spread.confirmed_names(manager,job['id'],rules)
        # A variant of a listed name (하나, 김 하나) reaches a path only while it is still ticked in the body.
        names_rules,note_rules=manager.variants_for_paths(job['id'],rules+[spread_rule] if spread_rule else rules)
        inplace_mode=light=None
        if save_mode == 'replace':
            from . import note_inplace as inplace
            light=inplace.light_snapshot(root)
            # Only real path changes need the whole-tree transaction; it stages the
            # entire folder, so a folder too large for it renames in place instead.
            if not path_changes(rows,light,names_rules,body,note_rules):inplace_mode='body'
            elif not inplace.tree_fits(light):inplace_mode='paths'
            # The tree transaction holds every note under MAX_BYTES; a folder whose notes
            # pass that renames in place, bounded by MAX_CHANGED_BYTES like a larger folder.
            elif sum(v[2] for p,v in light['files'].items() if p.lower().endswith('.md'))>MAX_BYTES:inplace_mode='paths'
        folder, record = begin(app, 'rename', root)
        record.update(job_id=job['id'], job_fingerprint=manager._fingerprint(job['id']), rules=rules, size_skipped=[], size_skipped_links=[],
                      include_body=body.get('include_body', False), include_filenames=body.get('include_filenames', False),
                      include_folders=body.get('include_folders',False),include_attachments=body.get('include_attachments',False),save_mode=save_mode,
                      paused_preview=paused_preview, create_backup=body.get('create_backup',True),
                      preserve_external_references=True,confirmed_names=spread_names,
                      path_transaction=inplace_mode is None and (save_mode=='replace' or body.get('include_folders',False) or body.get('include_attachments',False)))
        if unselected:
            record['unselected_notes']=unselected
            # The names in a left-out note's file name are masked wherever a saved note links to it.
            record['left_out_stems']={p:stem for p in unselected for stem,hits in [rename(PurePosixPath(p).stem,names_rules)] if hits and stem!=PurePosixPath(p).stem and not changed_name_error(PurePosixPath(p).stem,stem)}
            link_known=spelled([r['name'] for r in rows]+unselected);link_stems=wiki_stems(link_known);link_left=set(unselected)
        if inplace_mode=='body':return _inplace_body_preview(app,manager,job,root,rows,folder,record,body,names_rules,spread_rule)
        if inplace_mode:record['inplace']={'paths':True}
        from . import note_path_transaction as tx
        if record['path_transaction']:
            record['tree_manifest']=tx.snapshot(root,tx.app_linked_files(app))
        elif inplace_mode:
            record['tree_manifest']=light
        tree=record['path_transaction'] or bool(inplace_mode)
        spelled_files={}
        for p in record.get('tree_manifest',{}).get('files',()):spelled_files.setdefault(normalized(p),[]).append(p)
        byte_limit=inplace.MAX_CHANGED_BYTES if inplace_mode else MAX_BYTES
        total = 0;spread_spots=0;leftover=Leftover(names_rules)
        for row in rows:
            doc = dict(row)
            if tree:
                actual=spelled_files.get(normalized(doc['name']),[])
                if len(actual)!=1 or not same_relative_file(root,doc['name'],root,actual[0]):fail('SOURCE_CHANGED')
                doc['name']=actual[0]
            if doc['state'] != 'checked':
                record['warnings'].append({'path': doc['name'], 'reason': 'DOCUMENT_NOT_CHECKED'}); continue
            pinned = pin_note(root, doc['name'], record['size_skipped'])
            if pinned is None: continue
            raw, source_pin = pinned; total += len(raw)
            if total > byte_limit: fail('TOTAL_BYTES_LIMIT')
            if source_pin['sha256'] != doc['sha']: fail('SOURCE_CHANGED')
            text = raw.decode('utf-8-sig')
            record['sources'][doc['name']] = source_pin
            write(folder, 'sources/' + doc['name'], raw)
            if body.get('include_body'):
                manager._render_document(job['id'], doc, root, folder, 'rendered/' + doc['name'], threading.Event())
                rendered = read_file(folder, 'rendered/' + doc['name'], MAX_NOTE_FILE).decode('utf-8-sig')
                rendered,spots=name_spread.spread(rendered,spread_rule);spread_spots+=spots
                if unselected:rendered=mask_left_link_text(rendered,doc['name'],link_left,link_known,link_stems,names_rules)
                leftover.note(doc['name'],rendered)
            else: rendered = text
            write(folder, 'payload/' + doc['name'], rendered.encode())
            stem, hits = rename(PurePosixPath(doc['name']).stem, note_rules(doc['id'])) if body.get('include_filenames') else (PurePosixPath(doc['name']).stem, 0)
            error = changed_name_error(PurePosixPath(doc['name']).stem, stem)
            target = str(PurePosixPath(doc['name']).parent / (stem + PurePosixPath(doc['name']).suffix))
            # In place, review reads the texts from private state; the record keeps none of them.
            item = candidate(doc['id'], doc['name'], target, '' if inplace_mode else text, '' if inplace_mode else rendered, reason='filename_matches' if hits else 'body_matches', payload='payload/'+doc['name'])
            item.update(filename_matches=hits, body_changed=text != rendered,
                        path_match_kinds=path_match_kinds(PurePosixPath(doc['name']).stem,note_rules(doc['id'])) if body.get('include_filenames') else [])
            if error: item.update(blocked=True, selectable=False, reason=error)
            elif target == doc['name'] and text == rendered: item.update(blocked=True, selectable=False, reason='NO_CHANGES')
            record['candidates'].append(item)
        record['spread_spots']=spread_spots
        if body.get('include_body'):record['leftover_names']=leftover.value()
        catalog = catalog_walk(root)
        record['unmasked_files']=unmasked_files(root,list(record['tree_manifest']['files']) if tree else [e['path'] for e in catalog],names_rules)
        # Include every catalog name, not just selected/checked documents.
        checked_count=len(record['sources']);skipped_rows={x['path'] for x in record['size_skipped']}
        for entry in catalog:
            path=entry['path']
            if path in record['sources'] or PurePosixPath(path).suffix.lower()!='.md' or path in skipped_rows: continue
            # The whole-tree limits already bound an original apply; a copy stays at MAX_NOTES.
            # A left-out note is read only to resolve links; it is not staged, so it does not count here.
            if save_mode=='copy' and len(record['sources'])>=MAX_NOTES and not left_out(record,[path]): fail('DOCUMENT_LIMIT')
            # A copy only resolves links against these notes; a whole-tree rename must read them all.
            pinned=pin_note(root,path,record['size_skipped'] if tree else record['size_skipped_links'])
            if pinned is None:continue
            raw,source_pin=pinned;total+=len(raw)
            if total>byte_limit: fail('TOTAL_BYTES_LIMIT')
            raw.decode('utf-8-sig')
            record['sources'][path]=source_pin
            write(folder,'sources/'+path,raw)
        # Its links to renamed notes, folders or attachments could not be rewritten.
        if tree and record['size_skipped']:fail('LARGE_NOTE_PATHS_UNVERIFIED')
        collect_external_references(folder,record,None if tree else {c['path']:c for c in record['candidates']})
        if tree:
            if record['include_folders']:
                for path in record['tree_manifest']['directories']:
                    if any(p.startswith('.') for p in PurePosixPath(path).parts):continue
                    stem,hits=rename(PurePosixPath(path).name,names_rules)
                    if not hits:continue
                    error=changed_name_error(PurePosixPath(path).name,stem)
                    record['candidates'].append(candidate(digest(('folder/'+path).encode())[:32],path,str(PurePosixPath(path).parent/stem),path,stem,
                        kind='folder',folder_changed=stem!=PurePosixPath(path).name,reason='folder_matches',folder_basename=stem,path_match_kinds=path_match_kinds(PurePosixPath(path).name,names_rules)))
                    if error:record['candidates'][-1].update(blocked=True,selectable=False,reason=error)
            attachment_preview(folder,record,names_rules,list(record['tree_manifest']['files']))
            record.update(partial=bool(record['warnings']),coverage={'total_documents':len(rows),'analyzed_documents':checked_count,'skipped_documents':len(rows)-checked_count,'reference_documents':len(record['sources'])-checked_count,'size_skipped_documents':len(record['size_skipped'])})
            if record['partial'] and save_mode=='replace' and not paused_preview:fail('REPLACE_REQUIRES_COMPLETE_SCAN')
            if inplace_mode:
                guard=change_guard(record)
                inplace.light_validate(root,record['tree_manifest'],lambda p,d:unrelated_change(root,guard,p,d))
            else:tx.validate(root,record['tree_manifest'])
            chosen=[c['id'] for c in record['candidates'] if c['selectable'] and not c['blocked']]
            # Masked names often meet (two students' folders both become "(이름) 기록").
            # Only the colliding renames are held; the rest of the folder goes ahead.
            for _ in range(len(chosen)+1):
                if not chosen:break
                try:
                    if inplace_mode:
                        tree_names(record,[c for c in record['candidates'] if c['id'] in chosen])
                        _,plan,proposed,_,_,_=prepare_inplace_selection(folder,record,chosen,texts=False)
                        inplace.single_links(app,root,list(plan))
                        record['apply_plan']=plan.summary
                    else:_,_,proposed,_,_,_=prepare_tree_selection(folder,record,chosen)
                    by_id={c['id']:c for c in proposed}
                    for c in record['candidates']:
                        if c['id'] in by_id:c.update({k:v for k,v in by_id[c['id']].items() if k in ('target','after','references_affected')})
                    break
                except ValueError as exc:
                    if str(exc)!='NOTE_OPERATIONS_NAME_COLLISION':raise
                    held=colliding_candidates(record,[c for c in record['candidates'] if c['id'] in chosen])
                    if not held:held=set(chosen)
                    for c in record['candidates']:
                        if c['id'] in held:c.update(blocked=True,selectable=False,reason='NAME_COLLISION')
                    chosen=[i for i in chosen if i not in held]
            if inplace_mode and not chosen:record['apply_plan']=inplace.summary([],[],[])
            left_out_fields(folder,record)
            return save_preview(app,record)
        originals = {normalized(e['path']): e['path'] for e in catalog}
        counts = {}
        for item in record['candidates']: counts.setdefault(normalized(item['target']), []).append(item)
        for item in record['candidates']:
            key = normalized(item['target'])
            # Only a rename is held: the note it would run into keeps its name and its body change.
            if item['target'] != item['path'] and (len(counts[key]) > 1 or key in originals and originals[key] != item['path']):
                item.update(blocked=True, selectable=False, reason='NAME_COLLISION')
        names = {item['path']:item['target'] for item in record['candidates'] if not item['blocked']}
        known = spelled(record['sources']); stems = wiki_stems(known)
        for item in record['candidates']:
            text = read_file(folder,item['payload'],MAX_NOTE_FILE).decode('utf-8-sig')
            proposed = rewrite(text,item['path'],{**names,item['path']:item['target']},known,record,stems)
            if proposed != text:
                item['references_affected'] = ['selected_copy_links_updated']
                if item['reason'] == 'NO_CHANGES': item.update(blocked=False,selectable=True,reason='REFERENCES_UPDATED')
        attachment_preview(folder,record,names_rules,[e['path'] for e in catalog])
        if manager._fingerprint(job['id']) != record['job_fingerprint']: fail('PREVIEW_STALE')
        record.update(partial=bool(record['warnings']), coverage={'total_documents': len(rows), 'analyzed_documents': checked_count, 'skipped_documents': len(rows)-checked_count,
                      'reference_documents':len(record['sources'])-checked_count,'size_skipped_documents':len(record['size_skipped'])})
        left_out_fields(folder,record)
        return save_preview(app, record)


def path_changes(rows, light, rules, body, note_rules=None):
    """Whether the selected scope would rename any note, folder or attachment.

    note_rules: the rules for one note's own file name (a name variant follows that note's body)."""
    if body.get('include_filenames'):
        for row in rows:
            stem=PurePosixPath(row['name']).stem
            if row['state']=='checked' and rename(stem,note_rules(row['id']) if note_rules else rules)[0]!=stem:return True
    if body.get('include_folders'):
        for path in light['directories']:
            name=PurePosixPath(path).name
            if not any(p.startswith('.') for p in PurePosixPath(path).parts) and rename(name,rules)[0]!=name:return True
    return bool(body.get('include_attachments') and attachment_renames(list(light['files']),rules))


class LiveTexts:
    """Markdown texts read one at a time from the folder, for counts only."""
    def __init__(self,root,names):self.root=root;self.names=names
    def items(self):
        for name in self.names:
            try:yield name,read_file(self.root,name,MAX_NOTE_FILE).decode('utf-8-sig')
            except (OSError,ValueError,UnicodeError):continue


class StateTexts:
    """Staged note texts read one at a time (an original apply stages up to 512 MB)."""
    def __init__(self,folder,names):self.folder=folder;self.names=names
    def items(self):
        with held_directory(self.folder) as state:
            for name in self.names:yield name,read_file(state,'sources/'+name,MAX_NOTE_FILE).decode('utf-8-sig')


def _inplace_body_preview(app,manager,job,root,rows,folder,record,body,rules,spread_rule):
    """Original apply with no path change: only the notes that change are kept.

    Every checked note is still read and compared with its scan digest, but an
    unchanged note is neither copied into private state nor held in memory, and
    no whole-folder snapshot is taken. The candidate list carries no body text.
    """
    from . import workspace_tools as w, note_inplace as inplace
    record['inplace']={'paths':False}
    total=0;spread_spots=0;checked=0;changed=[];leftover=Leftover(rules)
    with manager._db() as db:
        included={r[0] for r in db.execute('SELECT DISTINCT document FROM matches WHERE job=? AND excluded=0',(job['id'],))}
    for row in rows:
        doc=dict(row)
        if doc['state']!='checked':
            record['warnings'].append({'path':doc['name'],'reason':'DOCUMENT_NOT_CHECKED'});continue
        pinned=pin_note(root,doc['name'],record['size_skipped'])
        if pinned is None:continue
        checked+=1;raw,source_pin=pinned
        if source_pin['sha256']!=doc['sha']:fail('SOURCE_CHANGED')
        text=raw.decode('utf-8-sig');rendered=text
        if body.get('include_body'):
            if doc['id'] in included:
                manager._render_document(job['id'],doc,root,folder,'rendered/'+doc['name'],threading.Event())
                rendered=read_file(folder,'rendered/'+doc['name'],MAX_NOTE_FILE).decode('utf-8-sig')
            rendered,spots=name_spread.spread(rendered,spread_rule);spread_spots+=spots
            leftover.note(doc['name'],rendered)
        item=candidate(doc['id'],doc['name'],doc['name'],'','',reason='body_matches',payload='payload/'+doc['name'])
        item.update(filename_matches=0,body_changed=text!=rendered,path_match_kinds=[])
        if text==rendered:
            item.update(blocked=True,selectable=False,reason='NO_CHANGES');item.pop('payload')
        else:
            total+=len(raw)
            if total>inplace.MAX_CHANGED_BYTES:fail('TOTAL_BYTES_LIMIT')
            record['sources'][doc['name']]=source_pin
            write(folder,'sources/'+doc['name'],raw);write(folder,'payload/'+doc['name'],rendered.encode())
            changed.append(item['id'])
        record['candidates'].append(item)
    record['spread_spots']=spread_spots
    if body.get('include_body'):record['leftover_names']=leftover.value()
    inplace.single_links(app,root,list(record['sources']))
    inventory=[e['path'] for e in catalog_walk(root)]
    record['unmasked_files']=unmasked_files(root,inventory,rules)
    collect_external_references(folder,record,{c['path']:c for c in record['candidates'] if c['selectable']})
    attachment_preview(folder,record,rules,inventory,LiveTexts(root,[p for p in inventory if PurePosixPath(p).suffix.lower()=='.md']))
    if manager._fingerprint(job['id'])!=record['job_fingerprint']:fail('PREVIEW_STALE')
    record.update(partial=bool(record['warnings']),coverage={'total_documents':len(rows),'analyzed_documents':checked,'skipped_documents':len(rows)-checked,'reference_documents':0,'size_skipped_documents':len(record['size_skipped'])})
    if record['partial'] and not record['paused_preview']:fail('REPLACE_REQUIRES_COMPLETE_SCAN')
    record['apply_plan']=prepare_inplace_selection(folder,record,changed,texts=False)[1].summary if changed else inplace.summary([],[],[])
    return save_preview(app,record)


def attachment_preview(folder, record, rules, inventory, texts=None):
    """Attachment-name candidates (only when chosen) and the counts the screen shows.

    Renamed attachments join the same path transaction as notes, so every
    link in the folder is rewritten with them. Outside-folder attachments are
    only counted. A name that would collide with another file is held alone.
    """
    if texts is None:texts=StateTexts(folder,record['sources'])
    summary,plan=attachment_plan(texts,inventory,rules,bool(record.get('include_attachments')))
    for path,(target,hits,links,reason) in plan.items():
        item=candidate(digest(('attachment/'+path).encode())[:32],path,target,path,target,kind='attachment',reason=reason or 'attachment_matches',
                       filename_matches=hits,attachment_links=links,path_match_kinds=path_match_kinds(PurePosixPath(path).stem,rules))
        item['body_changed']=False
        if reason:item.update(blocked=True,selectable=False)
        record['candidates'].append(item)
    record['attachments_summary']=summary


def attachment_plan(texts,inventory,rules,include):
    """Shared by the preview and the read-only step-card check."""
    inside,outside,total,unverified=attachment_links(texts,inventory,rules)
    renames=attachment_renames(inventory,rules) if include else {}
    targets={}
    for path,(name,_) in renames.items():targets.setdefault(normalized(str(PurePosixPath(path).parent/name)),[]).append(path)
    existing={normalized(p) for p in inventory}
    plan={}
    for path,(name,hits) in renames.items():
        target=str(PurePosixPath(path).parent/name)
        # Any existing file or second attachment at the new name holds this rename;
        # the other notes and attachments still go ahead.
        reason=(changed_name_error(PurePosixPath(path).name,name) or ('NAME_COLLISION' if len(targets[normalized(target)])>1 or normalized(target) in existing else None)
                or ('ATTACHMENT_LINK_UNVERIFIED' if path in unverified else None))
        plan[path]=(target,hits,inside.get(path,0),reason)
    summary={'include_attachments':include,'attachment_name_matches':total,
             'attachment_renames':len([1 for v in plan.values() if not v[3]]),'attachment_held':len([1 for v in plan.values() if v[3]]),
             'attachment_links':sum(v[2] for v in plan.values() if not v[3]),'outside_attachment_count':len(outside)}
    return summary,plan


TEXT_LIKE=('.txt','.json','.csv','.tsv','.html','.htm','.xml','.yaml','.yml','.log')


def _json_strings(value):
    if isinstance(value,str):yield value
    elif isinstance(value,dict):
        for item in value.values():yield from _json_strings(item)
    elif isinstance(value,list):
        for item in value:yield from _json_strings(item)


# Front matter and $$ blocks are protected as whole blocks by the preview; a name there cannot be ticked.
_FRONT=re.compile(r'\A\ufeff?---[ \t]*\r?\n.*?^(?:---|\.\.\.)[ \t]*$',re.S|re.M)
_MATH=re.compile(r'(?ms)^[ \t]{0,3}\$\$.*?(?:\$\$[ \t]*$|\Z)')
_FENCE=re.compile(r'(?ms)^[ \t]{0,3}(```|~~~).*?(?:^[ \t]{0,3}\1[ \t]*$|\Z)')
LEFTOVER_FILES=50


def name_collisions(inventory, note_rules, rules):
    """How many notes and folders keep their name because the masked one is taken (신예린 상담 and 신하린 상담 both
    become 신○린 상담). A count for the step card; the preview of the save decides which ones are held."""
    wanted={};taken={};folders=set()
    for path in inventory:
        taken.setdefault(normalized(path),path)
        folders.update(str(p) for p in PurePosixPath(path).parents if p.name and not any(x.startswith('.') for x in p.parts))
    for path in folders:taken[normalized(path)]=path
    def want(path,name):
        if name!=PurePosixPath(path).name:wanted.setdefault(normalized(str(PurePosixPath(path).parent/name)),[]).append(path)
    for path,own in note_rules.items():
        p=PurePosixPath(path);want(path,rename(p.stem,own)[0]+p.suffix)
    for path in folders:want(path,rename(PurePosixPath(path).name,rules)[0])
    return sum(len(paths) for target,paths in wanted.items() if len(paths)>1 or taken.get(target,paths[0])!=paths[0])


def _touches(spans):
    """A function telling whether (a, b) overlaps any of spans; they are joined first, so each question is a bisect."""
    starts=[];ends=[]
    for a,b in sorted(spans):
        if a>=b:continue
        if ends and a<=ends[-1]:ends[-1]=max(ends[-1],b)
        else:starts.append(a);ends.append(b)
    def touches(a,b):
        i=bisect_left(starts,b)-1
        return i>=0 and ends[i]>a
    return touches


def leftover_names(text, rules):
    """(places in the body, places inside a link or code, spaced variants nobody ticked, other variants nobody
    ticked) where a name chosen for masking still stands in a note as it is about to be saved.

    Looked for: listed and typed names as fixed strings, and the name variants still ticked (the rules made
    for file names carry exactly those). The automatic search is not run again: it reads context, and a
    second pass would warn about words nobody chose. A place the teacher unticked counts as body; a link
    target, code or HTML is left alone on purpose and is counted apart. So is a variant that is not ticked
    (신 예린, 하나), also when the list did not ask for variants: it may be an everyday word, but the screen must not say that no name is left.
    Counts only: no name leaves here.
    """
    chosen=[r for r in rules if r.get('operation')=='mask' and r.get('pattern_kind') in ('name_list','literal')]
    if not chosen:return 0,0,0,0
    text=unicodedata.normalize('NFC',text)
    kept=_touches([(a,b) for a,b,_ in mb._protected(text,False)]+[m.span() for m in _FENCE.finditer(text)]+[m.span() for m in _MATH.finditer(text)]+[m.span() for m in _FRONT.finditer(text)])
    body=inside=0;seen=set();loose={}
    for rule in chosen:
        if rule['pattern_kind']=='name_list':
            allow={tuple(v) for v in rule.get('variant_allow') or ()};found=[]
            for a,b,why in mb._listed(text,rule,'',None):
                if not why or (why,mb.name_variants.key(text[a:b])) in allow:found.append((a,b))
                else:loose[a,b]=why
        else:found=mb._occurrences(text,rule)
        for a,b in found:
            if (a,b) in seen:continue
            seen.add((a,b))
            if kept(a,b):inside+=1
            else:body+=1
    spaced=short=0;chosen_place=_touches(seen)
    apart=[place for place,why in loose.items() if why=='v_spaced' and not chosen_place(*place)];held=_touches(apart)
    for a,b in apart:
        if kept(a,b):inside+=1
        else:spaced+=1
    for (a,b),why in loose.items():
        # 하나 in an address is a word far more often; 예린 inside 신 예린 is that place again (another list).
        if why!='v_spaced' and not chosen_place(a,b) and not held(a,b) and not kept(a,b):short+=1
    return body,inside,spaced,short


class Leftover:
    """Adds up leftover_names over the notes of one preview: totals and the first notes by path."""
    def __init__(self,rules):self.rules=rules;self.body=self.inside=self.spaced=self.short=self.notes=0;self.files=[]
    def note(self,path,text):return self.add(path,*leftover_names(text,self.rules))
    def add(self,path,body,inside,spaced,short):
        counts=body,inside,spaced,short
        if not any(counts):return counts
        self.body+=body;self.inside+=inside;self.spaced+=spaced;self.short+=short
        if body:self.notes+=1
        if len(self.files)<LEFTOVER_FILES:self.files.append({'path':path,'body':body,'protected':inside,'unticked':spaced+short})
        return counts
    def value(self):
        lists=[r for r in self.rules if r.get('operation')=='mask' and r.get('pattern_kind')=='name_list']
        # Where an unticked variant can be ticked: the variant list, the option that makes that list, or, for a
        # name the automatic search found (spread over the folder), the candidates, whose pick makes a list.
        typed=[r for r in lists if not r.get('spread')]
        ways=(['list'] if any(r.get('variants') for r in typed) else ['option'] if typed else [])+(['names'] if len(typed)<len(lists) else [])
        return {'ways':ways,'body':self.body,'protected':self.inside,'unticked_spaced':self.spaced,'unticked_short':self.short,'notes':self.notes,'files':self.files}


def unmasked_files(root, inventory, rules):
    """Text files the privacy step does not edit that still hold a candidate.

    Only Markdown notes are masked. Converter originals under "첨부/기록_"
    (the note's [보존한 원본] link and its text evidence) and other text files
    keep their bytes, so the screen names them instead of implying they are clean.
    """
    mask=[r for r in rules if r.get('operation')=='mask']
    files=[];spots=0;unchecked=0;total=0
    for path in inventory:
        p=PurePosixPath(path)
        if not mask or p.suffix.lower() not in TEXT_LIKE:continue
        try:raw=read_file(root,path,MAX_FILE)
        except (OSError,ValueError):unchecked+=1;continue
        total+=len(raw)
        if total>MAX_BYTES:unchecked+=1;continue
        text=raw.decode('utf-8','replace')
        if p.suffix.lower()=='.json':
            # JSON escapes Korean as \uXXXX; check the decoded string values.
            try:text='\n'.join(_json_strings(json.loads(text)))
            except ValueError:pass
        text=unicodedata.normalize('NFC',text)
        hits=sum(1 for rule in mask for _ in mb._occurrences(text,rule))
        if hits:
            spots+=hits
            files.append({'path':path,'candidates':hits,'reason':'CONVERSION_RECORD_ORIGINAL' if '기록_' in p.parts else 'NOT_MARKDOWN'})
    return {'count':len(files),'candidates':spots,'unchecked':unchecked,'files':files[:50]}


def attachment_check(app, body):
    """Read-only counts for the privacy step card; nothing is staged or renamed."""
    from . import workspace_tools as w
    w._keys(body,{'job_id','include_attachments'})
    if type(body.get('include_attachments',False)) is not bool:fail('OPTIONS_INVALID')
    manager=app.markdown_batch
    with manager.lock:
        job=dict(manager._job(body.get('job_id')))
        scope=manager._scope(job['scope']);root=w._path(app,scope['root'])
        rules=json.loads(job['rules'])
        spread_names,spread_rule=name_spread.confirmed_names(manager,job['id'],rules)
        if spread_rule:rules=rules+[spread_rule]
        rules,note_rules=manager.variants_for_paths(job['id'],rules)
        checked={normalized(row['name']):dict(row) for row in manager._iter_docs(job['id']) if row['state']=='checked'}
        chosen=set(checked)
    # Read-only counts: notes are read one at a time, so a large folder is not a limit here.
    inventory=[e['path'] for e in catalog_walk(root)]
    # Said before the apply: these notes are skipped for size and keep what they hold.
    skipped=[]
    class Texts:
        def items(self):
            for path in inventory:
                if PurePosixPath(path).suffix.lower()!='.md' or any(x['path']==path for x in skipped):continue
                pinned=pin_note(root,path,skipped)
                if pinned is not None:yield path,pinned[0].decode('utf-8-sig')
    summary,plan=attachment_plan(Texts(),inventory,rules,body.get('include_attachments',False))
    link_targets=sum(name_spread.link_target_hits(t,spread_rule) for _,t in Texts().items()) if spread_rule else 0
    collisions=name_collisions(inventory,{path:note_rules(doc['id']) for path in inventory if (doc:=checked.get(normalized(path)))},rules)
    # Said before the save: each checked note is masked in memory exactly as the save will write it and read
    # once more for the chosen names. A note that changed since the preview is left out (the save refuses it).
    leftover=Leftover(rules);unread=[]
    # Unticking one place asks again for the whole folder: a note whose bytes and ticks are as they were is not read twice.
    with manager.lock,manager._db() as db:
        ticks={r[0]:tuple(r)[1:] for r in db.execute('SELECT document,COUNT(*),TOTAL(excluded),TOTAL(id*excluded) FROM matches WHERE job=? GROUP BY document',(job['id'],))}
    stamp=(job['id'],json.dumps(rules,ensure_ascii=False,sort_keys=True,default=sorted))
    held=getattr(manager,'_leftover_held',None)
    if not held or held['stamp']!=stamp:held=manager._leftover_held={'stamp':stamp,'notes':{}}
    for path in inventory:
        doc=checked.get(normalized(path))
        if doc is None or PurePosixPath(path).suffix.lower()!='.md':continue
        pinned=pin_note(root,path,unread)
        if pinned is None:continue
        mark=(hashlib.sha256(pinned[0]).hexdigest(),ticks.get(doc['id']))
        known=held['notes'].get(doc['id'])
        if known and known[0]==mark:leftover.add(path,*known[1]);continue
        with manager.lock:masked=manager.masked_bytes(job['id'],doc,pinned[0])
        if masked is None:continue
        try:text=masked.decode('utf-8-sig')
        except UnicodeDecodeError:continue
        held['notes'][doc['id']]=(mark,leftover.note(path,name_spread.spread(text,spread_rule)[0]))
    return {**summary,'job_id':job['id'],'attachments':[{'path':p,'target':v[0],'links':v[2],'held':v[3]} for p,v in list(plan.items())[:50]],
            'confirmed_names':{'count':len({re.sub(r'\s','',n) for n in spread_names}),'link_targets':link_targets},
            'leftover_names':leftover.value(),'name_collisions':collisions,
            'unmasked_files':unmasked_files(root,inventory,rules),**size_skipped_fields({'size_skipped':[x for x in skipped if normalized(x['path']) in chosen]})}


def load(app, body):
    identifier = body.get('preview_id')
    if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier): fail('PREVIEW_INVALID')
    folder = state_root(app) / identifier
    raw = read_file(folder, 'preview.json', MAX_PREVIEW_RECORD)
    if digest(raw) != body.get('fingerprint'): fail('PREVIEW_STALE')
    record = json.loads(raw)
    from .workspace_tools import _path
    root = _path(app, record['root']); info = root.stat()
    if [info.st_dev, info.st_ino] != record['root_identity']: fail('ROOT_CHANGED')
    if record['kind'] == 'rename':
        # Said before the file checks: an undone apply also changed the notes' change times.
        from . import note_jobs
        if note_jobs.undone_batch(app, record['job_id']): fail('PREVIEW_UNDONE')
    # Notes a recorded batch of this run already holds are checked by that batch's own transaction.
    started=applied_children(app,folder) if record.get('inplace') else []
    skip={e['path'] for t in started for e in t['entries']}
    if any(t['renames'] for t in started):skip=set(record['sources'])
    # In place, only the notes the apply writes or renames must be as previewed (change_guard).
    guard=change_guard(record) if record['kind']=='rename' and record.get('inplace') else None
    with held_directory(folder) as state:
        for name, expected in record['sources'].items():
            if name in skip:pass
            elif guard is None:
                if pin(root, name)[1] != expected: fail('SOURCE_CHANGED')
            else:
                try:current=pin(root,name)[1]
                except FileNotFoundError:current=None
                # A note whose previewed text names a renamed path gets its links rewritten: it must be as previewed.
                if current!=expected and (not unrelated_change(root,guard,name) or
                                          mentions_renamed(read_file(state,'sources/'+name,MAX_NOTE_FILE),guard)):fail('SOURCE_CHANGED')
            if digest(read_file(state,'sources/'+name,MAX_NOTE_FILE))!=expected['sha256']:fail('PREVIEW_CHANGED')
        for name, expected in record.get('payloads',{}).items():
            if digest(read_file(state,'payload/'+name,MAX_NOTE_FILE))!=expected:fail('PREVIEW_CHANGED')
    if record.get('path_transaction'):
        from .note_path_transaction import validate
        validate(root,record['tree_manifest'])
        if [root.parent.stat().st_dev,root.parent.stat().st_ino]!=record['source_parent_identity']:fail('ROOT_CHANGED')
    elif record.get('inplace'):
        # The paths batch checks the whole folder again right before it renames anything.
        if record['inplace'].get('paths') and not started:
            from .note_inplace import light_validate
            light_validate(root,record['tree_manifest'],(lambda p,d:unrelated_change(root,guard,p,d)) if guard else None)
        if [root.parent.stat().st_dev,root.parent.stat().st_ino]!=record['source_parent_identity']:fail('ROOT_CHANGED')
    if record['kind'] == 'rename':
        job = app.markdown_batch._job(record['job_id'])
        paused_preview = app.markdown_batch._paused_mask_preview(job, record['preview_id'])
        if job['state'] not in ('preview_ready', 'preview_partial') and not paused_preview: fail('PREVIEW_STALE')
        if record.get('paused_preview') and not paused_preview: fail('PREVIEW_STALE')
        if app.markdown_batch._fingerprint(record['job_id']) != record['job_fingerprint']: fail('PREVIEW_STALE')
        from . import note_jobs
        if note_jobs.undone_batch(app, record['job_id']): fail('PREVIEW_UNDONE')
    return folder, record, root


def tree_names(record, chosen):
    names,directories=tree_mapping_names(record,chosen)
    seen={}
    for old,new in list(names.items())+list(directories.items()):
        key=normalized(new)
        if key in seen and seen[key]!=old:fail('NAME_COLLISION')
        seen[key]=old
    return names,directories


def colliding_candidates(record, chosen):
    """Ids of the chosen renames whose new paths meet another path."""
    names,directories=tree_mapping_names(record,chosen);groups={}
    for old,new in list(names.items())+list(directories.items()):groups.setdefault(normalized(new),set()).add(old)
    met={old for olds in groups.values() if len(olds)>1 for old in olds}
    # A folder rename is the cause when its own new name meets another; its
    # notes are only held when nothing above them explains the collision.
    folders={c['id'] for c in chosen if c.get('kind')=='folder' and c['path'] in met}
    if folders:return folders
    # A note that keeps its name is what a rename runs into, never the cause:
    # its body change goes ahead and only the rename is held.
    documents=[c for c in chosen if c.get('kind')!='folder' and c['path'] in met]
    return {c['id'] for c in documents if c['target']!=c['path']} or {c['id'] for c in documents}


def tree_mapping_names(record, chosen):
    manifest=record['tree_manifest']
    folder_changes={c['path']:c['folder_basename'] for c in chosen if c.get('kind')=='folder'}
    document_changes={c['path']:PurePosixPath(c['target']).name for c in chosen if c.get('kind')!='folder'}
    def mapped(path,is_directory=False):
        parts=PurePosixPath(path).parts;result=[]
        for index,part in enumerate(parts):
            old='/'.join(parts[:index+1])
            result.append(folder_changes.get(old,part) if index<len(parts)-1 or is_directory else document_changes.get(path,part))
        return '/'.join(result)
    names={p:mapped(p) for p in manifest['files']};directories={p:mapped(p,True) for p in manifest['directories']}
    return names,directories


def wiki_stems(paths):
    # Keyed by NFC stem: an NFC/NFD pair of notes is two matches, so ambiguous.
    stem_index={}
    for p in paths:
        if PurePosixPath(p).suffix.lower()=='.md':stem_index.setdefault(unicodedata.normalize('NFC',PurePosixPath(p).stem),[]).append(p)
    return Spelled(stem_index)


def wiki_index(inventory):
    known_md=Spelled({p:None for p in inventory if PurePosixPath(p).suffix.lower()=='.md'})
    return known_md,wiki_stems(known_md)


def rewrite_tree(text,current,names,sources,inventory,record=None,unresolved=None,index=None):
    from .note_package import _rewrite
    from .obsidian_export import segments
    # A reference to a file that does not exist in the full tree was already
    # broken before this operation; keep its bytes instead of blocking every note.
    for ref in mb.BatchWorkspace._refs(text):
        if preserved_reference(record,current,ref):continue
        target=mb.BatchWorkspace._asset_name(current,ref)
        if target and target not in names and unresolved is not None:unresolved.append(ref)
    # Callers rewriting a whole tree pass one index built from the same inventory.
    known_md,stem_index=index if index is not None else wiki_index(inventory)
    names=spelled(names)
    stays=names.get(current,current)==current
    def keep(ref):
        # Links whose document and target both keep their paths stay byte-exact.
        if preserved_reference(record,current,ref):return True
        if not stays:return False
        try:target=mb.BatchWorkspace._asset_name(current,ref)
        except ValueError:return False
        return target is not None and names.get(target)==target
    result=[]
    for code,part in segments(_rewrite(text,current,names,preserve_reference=keep)):
        if not code:
            def sub(m):
                value=m[1];target,sep,alias=value.partition('|');path,anchor,fragment=target.partition('#')
                if not path:return m[0]
                if preserved_reference(record,current,path):return m[0]
                if PurePosixPath(path).suffix and PurePosixPath(path).suffix.lower()!='.md':
                    if path.startswith(('./','../')):found=mb.BatchWorkspace._asset_name(current,path)
                    elif '/' in path:found=path if path in names else None
                    else:
                        matches=inventory_names(inventory).get(path,())
                        if len(matches)>1:fail('REFERENCE_AMBIGUOUS')
                        found=matches[0] if matches else None
                    suffix=True
                else:found=resolve_wiki(current,path,known_md,stem_index);suffix=False
                if found is None or found not in names:
                    if unresolved is not None:unresolved.append(path)
                    return m[0]
                if stays and names[found]==found:return m[0]
                mapped=names[found] if suffix else str(PurePosixPath(names[found]).with_suffix(''))
                # A bare attachment embed (![[그림.png]]) stays bare while the new name is unique.
                if suffix and '/' not in path and new_basename_unique(names,PurePosixPath(mapped).name):mapped=PurePosixPath(mapped).name
                return '[['+mapped+('#'+fragment if anchor else '')+('|'+alias if sep else '')+']]'
            part=re.sub(r'\[\[([^\]\n]+)\]\]',sub,part)
        result.append(part)
    return ''.join(result)


_BASENAMES={}
_INVENTORY_NAMES={}


def inventory_names(inventory):
    """Basename -> paths in inventory order; one index per inventory, not one scan per link."""
    index=_INVENTORY_NAMES.get(id(inventory))
    if index is None or index[0] is not inventory or index[1]!=len(inventory):
        names={}
        for path in inventory:names.setdefault(PurePosixPath(path).name,[]).append(path)
        index=(inventory,len(inventory),names)
        if len(_INVENTORY_NAMES)>8:_INVENTORY_NAMES.clear()
        _INVENTORY_NAMES[id(inventory)]=index
    return index[2]


def new_basename_unique(names,base):
    index=_BASENAMES.get(id(names))
    if index is None or index[0] is not names:
        counts={}
        for value in names.values():
            key=PurePosixPath(value).name;counts[key]=counts.get(key,0)+1
        index=(names,counts)
        if len(_BASENAMES)>8:_BASENAMES.clear()
        _BASENAMES[id(names)]=index
    return index[1].get(base,0)==1


# Obsidian keeps settings/plugin data and deleted notes here; it never resolves or
# rewrites links inside them, so their Markdown cannot hold a vault link to update.
NON_NOTE_HIDDEN_FOLDERS={'.obsidian','.trash'}


def unverified_hidden_md(files):
    """Hidden Markdown the scan skipped and a path rename could leave with stale links."""
    def unverified(path):
        parts=PurePosixPath(path).parts
        hidden=next((v for v in parts if v.startswith('.')),None)
        return PurePosixPath(path).suffix.lower()=='.md' and hidden is not None and hidden not in NON_NOTE_HIDDEN_FOLDERS
    return [p for p in files if unverified(p)]


def change_guard(record):
    """What an in-place apply writes or renames, and the old names a link to a renamed path carries.

    Notes the apply writes are also re-read right before they are swapped, so an edit
    elsewhere in the folder (Obsidian's workspace, a newly saved note) cannot change the
    result and need not stop it. A paused preview gives None (every change counts): its
    apply re-records the scan from the notes on disk."""
    if record.get('paused_preview'):return None
    chosen=[c for c in record['candidates'] if c['selectable'] and not c['blocked']]
    renamed=[c for c in chosen if c['path']!=c['target']]
    names=set()
    for c in renamed:
        name=unicodedata.normalize('NFC',PurePosixPath(c['path']).name)
        # Inside a renamed folder a note keeps its own name; a link through the folder names the folder.
        if name==unicodedata.normalize('NFC',PurePosixPath(c['target']).name):continue
        stem=name[:-3] if name.lower().endswith('.md') else name
        names.update(v for v in (name,stem) if v)
    claimed={normalized(c['path']) for c in chosen if c.get('body_changed') or c['path']!=c['target']}|{normalized(c['target']) for c in renamed}
    return {'claimed':claimed,
            'claimed_parents':{p for c in claimed for p in ('/'.join(c.split('/')[:i]) for i in range(1,c.count('/')+1))},
            'target_names':{normalized(PurePosixPath(c['target']).name) for c in renamed},
            'names':re.compile('|'.join(re.escape(n) for n in sorted(names,key=len,reverse=True))) if names else None}


def mentions_renamed(raw,guard):
    """Whether note bytes name a renamed path, as typed or %-encoded (any hex case, NFC or NFD)."""
    if guard['names'] is None:return False
    text=raw.decode('utf-8','replace')
    return any(guard['names'].search(unicodedata.normalize('NFC',v)) for v in (text,unquote(text)))


def unrelated_change(root,guard,path,directory=False):
    """Whether a path that changed since the preview leaves the in-place apply's result valid."""
    if guard is None:return False
    key=normalized(path)
    if key in guard['claimed'] or PurePosixPath(key).name in guard['target_names']:return False
    if directory and key in guard['claimed_parents']:return False
    hidden=next((v for v in PurePosixPath(path).parts if v.startswith('.')),None)
    if hidden in NON_NOTE_HIDDEN_FOLDERS:return True
    if directory or PurePosixPath(path).suffix.lower()!='.md' or guard['names'] is None:return True
    # A note that now names a renamed path would keep a link the apply never rewrites.
    try:raw,_=pin(root,path)
    except FileNotFoundError:return True
    except (OSError,ValueError):return False
    return not mentions_renamed(raw,guard)


def prepare_tree_selection(folder,record,ids):
    if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)):fail('SELECTION_INVALID')
    chosen=[c for c in record['candidates'] if c['id'] in ids]
    if len(chosen)!=len(ids) or any(c['blocked'] for c in chosen):fail('SELECTION_INVALID')
    names,directories=tree_names(record,chosen);names=Spelled(names)
    if any(k!=v for k,v in names.items()) and unverified_hidden_md(record['tree_manifest']['files']):
        fail('HIDDEN_MD_REFERENCE_UNVERIFIED')
    selected_docs={c['path']:c for c in chosen if c.get('kind') not in ('folder','attachment')}
    collect_external_references(folder,record,selected_docs)
    contents={};affected=[];unresolved=[];unresolved_docs=[];index=wiki_index(record['tree_manifest']['files'])
    # A note left out of the copy keeps its file name, but a link to it is written with the masked name.
    masked={names._key(p):t for p,t in left_out_targets(record,lambda p:names[p]).items() if p in names};link_names=Spelled({**names,**masked}) if masked else names
    with held_directory(folder) as state:texts={path:(read_file(state,'sources/'+path,MAX_NOTE_FILE).decode('utf-8-sig'),
        read_file(state,selected_docs[path]['payload'],MAX_NOTE_FILE).decode('utf-8-sig') if path in selected_docs else None) for path in record['sources']}
    for path in record['sources']:
        original,text=texts[path]
        if text is None:text=original
        before=len(unresolved)
        changed=rewrite_tree(text,path,link_names,record['sources'],record['tree_manifest']['files'],record,unresolved,index)
        if len(unresolved)>before:unresolved_docs.append(path)
        contents[path]=changed
        if changed!=text:affected.append(path)
    public=[]
    for c in chosen:
        value={k:v for k,v in c.items() if k not in ('payload','addition')}
        if c.get('kind')=='folder':value.update(target=directories[c['path']],after=directories[c['path']],before=c['path'],references_affected=['tree_paths_updated'])
        elif c.get('kind')=='attachment':value.update(target=names[c['path']],after=names[c['path']],before=c['path'],references_affected=['attachment_links_updated'] if c.get('attachment_links') else [])
        else:value.update(target=names[c['path']],after=contents[c['path']][:4000],references_affected=['selected_copy_links_updated'] if c['path'] in affected else [])
        public.append(value)
    fingerprint=digest(encoded({'ids':sorted(ids),'save_mode':record['save_mode'],'names':names,'directories':directories,
                               'contents':{p:digest(t.encode()) for p,t in contents.items()},'manifest':record['tree_manifest']}))
    gone=left_out(record,record['sources'])
    supporting=sorted(set(record['sources'])-set(selected_docs)-gone)
    warnings=[{'path':p,'reason':'TREE_REFERENCE_UPDATED'} for p in affected if p not in selected_docs and p not in gone]
    warnings+=[{'path':p,'reason':'UNRESOLVED_REFERENCE_PRESERVED'} for p in unresolved_docs]
    return names,contents,public,fingerprint,supporting,warnings


REVIEW_DIFF_LIMIT=200


class InplacePlan(dict):
    """Changed path -> change row. The new bytes stay in private blobs, not in memory."""
    batches=();renames=();summary=None


def blob_name(sha):return 'blobs/'+sha[:2]+'/'+sha


def write_blob(folder,sha,raw):
    try:existing=read_file(folder,blob_name(sha),MAX_NOTE_FILE)
    except FileNotFoundError:existing=None
    if existing is None:write(folder,blob_name(sha),raw)
    elif digest(existing)!=sha:fail('PREVIEW_CHANGED')


def read_blob(folder,sha):
    raw=read_file(folder,blob_name(sha),MAX_NOTE_FILE)
    if digest(raw)!=sha:fail('PREVIEW_CHANGED')
    return raw


class BlobTexts:
    """contents.get() for the scan rebase: new text of a changed note, else the given default."""
    def __init__(self,folder,plan):self.folder=folder;self.plan=plan
    def get(self,path,default=None):
        return read_blob(self.folder,self.plan[path]['sha256']).decode('utf-8-sig') if path in self.plan else default


def link_targets(text):
    return sorted(mb.BatchWorkspace._refs(text)),sorted(wiki_targets(text))


def prepare_inplace_selection(folder,record,ids,texts=True):
    """Review/apply plan of an in-place original apply, one note at a time.

    Only notes whose bytes change enter the plan; their new bytes go to private
    content-addressed blobs. With paths, every note is still rewritten against the
    whole-folder inventory so links to renamed notes, folders and attachments stay
    valid, exactly as the whole-tree transaction does.
    """
    from . import note_inplace as inplace
    if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)) or any(not isinstance(x,str) for x in ids):fail('SELECTION_INVALID')
    wanted=set(ids);chosen=[c for c in record['candidates'] if c['id'] in wanted]
    if len(chosen)!=len(ids) or any(c['blocked'] for c in chosen):fail('SELECTION_INVALID')
    with_paths=bool(record['inplace'].get('paths'))
    names=directories=None
    if with_paths:
        names,directories=tree_names(record,chosen);names=Spelled(names)
        if any(k!=v for k,v in names.items()) and unverified_hidden_md(record['tree_manifest']['files']):
            fail('HIDDEN_MD_REFERENCE_UNVERIFIED')
    selected_docs={c['path']:c for c in chosen if c.get('kind') not in ('folder','attachment')}
    collect_external_references(folder,record,selected_docs)
    index=wiki_index(record['tree_manifest']['files']) if with_paths else None
    plan=InplacePlan();unresolved=[];unresolved_docs=[];affected=set();shown={}
    with held_directory(folder) as state:
        for path in sorted(record['sources']):
            if not with_paths and path not in selected_docs:continue
            original=read_file(state,'sources/'+path,MAX_NOTE_FILE).decode('utf-8-sig')
            base=read_file(state,selected_docs[path]['payload'],MAX_NOTE_FILE).decode('utf-8-sig') if path in selected_docs else original
            text=base
            if with_paths:
                before=len(unresolved)
                text=rewrite_tree(base,path,names,record['sources'],record['tree_manifest']['files'],record,unresolved,index)
                if len(unresolved)>before:unresolved_docs.append(path)
                if text!=base:affected.add(path)
            if texts and path in selected_docs and len(shown)<REVIEW_DIFF_LIMIT:shown[path]=(original[:4000],text[:4000],len(original)>4000 or len(text)>4000)
            if text==original:continue
            raw=text.encode();sha=digest(raw);write_blob(folder,sha,raw)
            final=names[path] if with_paths else path
            # Notes whose links or own name change go with the renames, never ahead of them.
            linked=with_paths and (text!=base or PurePosixPath(final).name!=PurePosixPath(path).name or link_targets(original)!=link_targets(base))
            plan[path]={'path':path,'final':final,'sha256':sha,'bytes':len(raw),'source_sha256':record['sources'][path]['sha256'],'linked':bool(linked)}
    renames=[]
    if with_paths:
        light=record['tree_manifest']
        for path in sorted(light['files']):
            new=PurePosixPath(names[path]).name
            if new!=PurePosixPath(path).name:
                renames.append({'parent':posixpath.dirname(path),'old':PurePosixPath(path).name,'new':new,'kind':'file','identity':light['files'][path][:2]})
        for path in sorted(directories,key=lambda d:(-d.count('/'),d)):
            new=PurePosixPath(directories[path]).name
            if new!=PurePosixPath(path).name:
                renames.append({'parent':posixpath.dirname(path),'old':PurePosixPath(path).name,'new':new,'kind':'dir','identity':light['directories'][path]})
    plan.renames=renames;plan.batches=inplace.plan_batches(list(plan.values()),renames);plan.summary=inplace.summary(plan.batches,list(plan.values()),renames)
    moved={p:n for p,n in names.items() if p!=n} if with_paths else {}
    public=[]
    for c in chosen:
        value={k:v for k,v in c.items() if k not in ('payload','addition')}
        if c.get('kind')=='folder':value.update(target=directories[c['path']],after=directories[c['path']],before=c['path'],references_affected=['tree_paths_updated'])
        elif c.get('kind')=='attachment':value.update(target=names[c['path']],after=names[c['path']],before=c['path'],references_affected=['attachment_links_updated'] if c.get('attachment_links') else [])
        else:
            if texts and c['path'] not in shown:continue
            value.update(target=names[c['path']] if with_paths else c['path'],references_affected=['selected_copy_links_updated'] if c['path'] in affected else [])
            if texts:before,after,truncated=shown[c['path']];value.update(before=before,after=after,preview_truncated=truncated)
        public.append(value)
    fingerprint=digest(encoded({'ids':sorted(ids),'save_mode':record['save_mode'],'mode':'inplace','create_backup':record.get('create_backup',True),
                               'changes':[[c['path'],c['final'],c['sha256']] for c in plan.values()],
                               'renames':[[r['parent'],r['old'],r['new'],r['kind']] for r in renames]}))
    supporting=sorted(p for p in plan if p not in selected_docs)
    warnings=[{'path':p,'reason':'TREE_REFERENCE_UPDATED'} for p in sorted(affected) if p not in selected_docs]
    warnings+=[{'path':p,'reason':'UNRESOLVED_REFERENCE_PRESERVED'} for p in unresolved_docs]
    return moved,plan,public,fingerprint,supporting,warnings


def applied_children(app,folder):
    """Transactions this run already recorded: their notes are checked by the batch itself."""
    from . import note_path_transaction as tx
    if not (folder/'batches.json').exists():return []
    found=[]
    for key in tx.read_json(folder,'batches.json')['children']:
        child=state_root(app)/key
        if (child/'transaction.json').exists():found.append(tx.read_json(child,'transaction.json'))
    return found


def adjusted_light(record,transactions):
    """The whole-folder inventory expected after the body batches already applied."""
    expected=json.loads(json.dumps(record['tree_manifest']))
    for t in transactions:
        for e in t['entries']:
            f=e['staged']['fields'];expected['files'][e['path']]=[f[0],f[1],f[2],f[3],1]
    return expected


def apply_inplace(app,folder,record,source,moved,plan,fp,body):
    from . import note_inplace as inplace, note_jobs as jobs, note_path_transaction as tx, batch_note_reconcile as reconcile
    if body.get('confirm_replace') is not True:fail('REPLACE_CONFIRMATION_REQUIRED')
    if body.get('output_root'):fail('OPTIONS_INVALID')
    guard=change_guard(record)
    batches=plan.batches
    if not batches:fail('SELECTION_INVALID')
    children=[inplace.child_id(record['preview_id'],b['index'],len(batches)) for b in batches]
    plan_sha=digest(encoded([[b['kind'],[[c['path'],c['final'],c['sha256']] for c in b['changes']],b['renames']] for b in batches]))
    if (folder/'batches.json').exists():
        prior=tx.read_json(folder,'batches.json')
        if prior['selection_fingerprint']!=fp or prior['plan_sha256']!=plan_sha or prior['children']!=children:fail('SELECTION_STALE')
    reconcile.prepare(app,folder,record,moved,BlobTexts(folder,plan),body['selected_ids'])
    if not (folder/'batches.json').exists():
        tx.journal_write(folder,'batches.json',{'selection_fingerprint':fp,'plan_sha256':plan_sha,'children':children,'count':len(batches)})
    jobs.checkpoint('staging',sum(len(b['changes']) for b in batches))
    done=[]
    for batch,key in zip(batches,children):
        child=state_root(app)/key
        jobs.batch_progress(batch['index'],len(batches),len(done))
        if tx.receipt(child,'transaction-rolled-back.json','rolled_back') is not None or (child/'rollback-intent.json').exists():fail('RESUME_REBASE_REQUIRED')
        value=tx.receipt(child,'transaction-completed.json','completed')
        if value is None:
            if (child/'transaction.json').exists():
                t=tx.read_json(child,'transaction.json')
                if t.get('selection_fingerprint')!=fp:fail('SELECTION_STALE')
            else:
                expected=adjusted_light(record,[tx.read_json(state_root(app)/k,'transaction.json') for k in children[:batch['index']]]) if batch['kind']=='paths' else None
                t=inplace.stage_batch(app,child,record,source,lambda sha:read_blob(folder,sha),batch,fp,record['preview_id'],expected,
                                      lambda p,d:unrelated_change(source,guard,p,d))
            jobs.begin_commit()
            value=inplace.finish(app,child,t)
            if len(batches)>1 and not (child/'completed.json').exists():tx.save_receipt(child,'completed.json',value)
        done.append(value)
        # Between batches the run may stop; the next start continues at the next batch.
        jobs.checkpoint('staging')
    jobs.batch_progress(len(batches),len(batches),len(done))
    jobs.begin_commit()
    # One batch already rebased the scan inside its own finish (it is the preview's record).
    if len(batches)>1:reconcile.reconcile(app,folder,{'schema':'inplace-run','preview_id':record['preview_id'],'source_root':str(source),'children':children})
    backed=record.get('create_backup',True)
    result={'state':'completed','save_mode':'replace','output_root':str(source),'source_preserved':False,
            'create_backup':backed,'original_backed_up':backed,
            'backup':{'path':done[0]['backup']['path'],'registered':backed},'backups':[v['backup']['path'] for v in done],
            'recovery':{'id':children[-1],'status':'completed','rollback_available':backed},
            'documents':[d for v in done for d in v['documents']],'renames':sum(v.get('renames',0) for v in done),
            'batches':[{'index':b['index'],'count':b['count'],'kind':b['kind'],'documents':len(b['changes']),'renames':len(b['renames']),
                        'recovery_id':key,'backup':v['backup']['path']} for b,key,v in zip(batches,children,done)],
            'created_at':datetime.now(timezone.utc).isoformat(),'selected_ids':body['selected_ids'],**preserved_reference_fields(record),**size_skipped_fields(record)}
    tx.save_receipt(folder,'completed.json',result)
    return result


def finalize_tree(folder,result):
    from . import note_path_transaction as tx
    tx.save_receipt(folder,'completed.json',result)
    return {k:v for k,v in result.items() if k not in ('mapping_file','mapping_sha256')}


def apply_tree(app,folder,record,source,names,contents,public,fp,body):
    from . import note_path_transaction as tx
    from .workspace_tools import _path
    chosen=[c for c in record['candidates'] if c['id'] in body['selected_ids']]
    _,directories=tree_names(record,chosen)
    mode=record['save_mode']
    record['result_documents']=[{'id':digest(p.encode())[:32],'path':names[p]} for p in contents]
    if mode=='replace':
        if body.get('confirm_replace') is not True:fail('REPLACE_CONFIRMATION_REQUIRED')
        if body.get('output_root'):fail('OPTIONS_INVALID')
        # Mapping is prepared inside the transaction once staged output pins exist.
        from . import batch_note_reconcile as reconcile
        reconcile.prepare(app,folder,record,names,contents,body['selected_ids'])
        try:
            result=tx.apply_replace(app,folder,record,source,names,contents,directories,fp)
        except Exception:
            from . import note_jobs
            if not note_jobs.current() and not (folder/'transaction.json').exists():reconcile.abandon(app,record['preview_id'])
            raise
        return finalize_tree(folder,result)
    output=_path(app,body.get('output_root'),output=True)
    if _overlap(output,source):fail('OUTPUT_OVERLAP')
    fd=directory_fd(output,create=True);os.close(fd)
    if (folder/'tree-copy.json').exists():
        prior=tx.read_json(folder,'tree-copy.json')
        if prior.get('selection_fingerprint')!=fp or Path(prior['target']).parent!=output:fail('RECOVERY_REQUIRED')
        stage=Path(prior['stage']);target=Path(prior['target']);actual=target if target.exists() else stage
        tx.validate(actual,prior['manifest'],'PUBLICATION_UNCERTAIN')
        from . import note_jobs
        note_jobs.begin_commit()
        if actual==stage:publish(stage,target)
        return finalize_tree(folder,prior['result'])
    from . import note_jobs as jobs
    if jobs.current() and (folder/'copy-stage.json').exists():
        plan=tx.read_json(folder,'copy-stage.json')
        if plan['selection_fingerprint']!=fp or plan['output']!=str(output):fail('SELECTION_STALE')
        stage=Path(plan['stage']);target=Path(plan['target'])
        if stage.exists() and tx.identity(stage.stat())!=plan.get('identity',tx.identity(stage.stat())):fail('OUTPUT_CHANGED')
    else:
        identifier=uuid.uuid4().hex;stage=output/('.omniforge-stage-'+identifier);target=output/('노트-사본-'+identifier)
        if jobs.current():tx.journal_write(folder,'copy-stage.json',{'stage':str(stage),'target':str(target),'output':str(output),'selection_fingerprint':fp})
    manifest=record['tree_manifest'];left=left_out(record,manifest['files'])
    if left:
        # The copy holds the chosen notes and every attachment, but none of the notes left unchecked.
        # A folder that would then hold nothing is not made either: its name may be a student's.
        files={p:v for p,v in manifest['files'].items() if p not in left}
        # A folder that held a left-out note and now holds nothing but Finder's .DS_Store goes, with
        # everything under it (an empty subfolder would otherwise bring it back).
        real=[p for p in files if PurePosixPath(p).name!='.DS_Store']
        emptied={d for d in manifest['directories'] if any(p.startswith(d+'/') for p in left) and not any(p.startswith(d+'/') for p in real)}
        under=lambda p:any(p.startswith(d+'/') for d in emptied)
        files={p:v for p,v in files.items() if not under(p)}
        kept_dirs={d:v for d,v in manifest['directories'].items() if d not in emptied and not under(d)}
        manifest={**manifest,'files':files,'directories':kept_dirs}
        names=Spelled({p:names[p] for p in files});gone=left_out(record,contents);contents={p:t for p,t in contents.items() if p not in gone}
        directories={old:new for old,new in directories.items() if old in kept_dirs}
        staged_names=set(names.values());record['result_documents']=[d for d in record['result_documents'] if d['path'] in staged_names]
    staged=tx.stage_tree(source,stage,manifest,names,contents,directories)
    tx.validate(source,record['tree_manifest'])
    result=tree_mapping(folder,record,source,target,stage,names,contents,False)
    result.update(state='completed',save_mode='copy',source_preserved=True,documents=record['result_documents'],output_root=str(target))
    tx.journal_write(folder,'tree-copy.json',{'stage':str(stage),'target':str(target),'manifest':staged,'result':result,'selection_fingerprint':fp})
    jobs.begin_commit()
    publish(stage,target)
    return finalize_tree(folder,result)


def tree_mapping(folder,record,original_root,target,stage,names,contents,replaced):
    identifier=record['preview_id'];created=datetime.now(timezone.utc).isoformat()
    existing=folder/('mapping-'+identifier+'.json')
    if existing.exists():
        mapping=json.loads(read_file(folder,existing.name,32*1024*1024))
        if mapping['source_root']!=str(original_root) or mapping['output_root']!=str(target):fail('OUTPUT_CHANGED')
        for entry in mapping['entries']:
            if entry['renamed']!=names[entry['source']] or pin(stage,entry['renamed'])[1]!=entry['output_pin']:fail('OUTPUT_CHANGED')
        return {'mapping_id':identifier,'mapping_file':existing.name,'mapping_sha256':digest(encoded(mapping)),'created_at':mapping['created_at'],**preserved_reference_fields(record)}
    mapping={'id':identifier,'created_at':created,'source_root':str(original_root),'source_root_identity':record['root_identity'],
             'output_root':str(target),'output_identity':[stage.stat().st_dev,stage.stat().st_ino],'rules':record['rules'],
             'entries':[{'source':p,'renamed':names[p],'source_pin':record['sources'][p],
                         'origins':record.get('origins',{}).get(p,[]),'output_pin':pin(stage,names[p])[1]} for p in contents]}
    name='mapping-'+identifier+'.json';write(folder,name,encoded(mapping))
    return {'mapping_id':identifier,'mapping_file':name,'mapping_sha256':digest(encoded(mapping)),'created_at':created,**preserved_reference_fields(record)}


def recover_tree(app,body):
    from . import note_path_transaction as tx
    from .workspace_tools import _keys
    _keys(body,{'preview_id','recovery_action','confirm'})
    identifier=body.get('preview_id')
    if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier):fail('PREVIEW_INVALID')
    if body.get('confirm') is not True or body.get('recovery_action') not in ('finish','rollback'):fail('RECOVERY_CONFIRMATION_REQUIRED')
    folder=state_root(app)/identifier
    if (folder/'control.sqlite').exists():
        # A structure apply finishing in its own worker must not race a finish/rollback from the list.
        from . import structure_jobs
        if structure_jobs.lease_active(folder):fail('BUSY')
    t=tx.read_json(folder,'transaction.json')
    app._native_md_path(t['source_root'],output=False)
    with app.markdown_batch.lock:
        result=tx.finish(app,folder,t) if body['recovery_action']=='finish' else tx.rollback(app,folder,t)
    if result['state']=='completed':return finalize_tree(folder,result)
    return result


def recovery_check(app,body):
    """Read-only: whether finish and rollback of one stopped replacement would pass their checks now."""
    from . import note_path_transaction as tx
    from .workspace_tools import _keys
    _keys(body,{'preview_id'})
    identifier=body.get('preview_id')
    if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier):fail('PREVIEW_INVALID')
    folder=state_root(app)/identifier
    if not (folder/'transaction.json').is_file():fail('RECOVERY_NOT_FOUND')
    return {'preview_id':identifier,**tx.check_recovery(folder)}


def structure_text(text, current, record, known):
    """Rebase analysis-root wiki paths when an explicit common root is selected."""
    prefix=record.get('analysis_prefix','')
    if record.get('kind')!='structure' or not prefix:return text
    from .obsidian_export import segments
    scoped={p[len(prefix)+1:]:p for p in known if p.startswith(prefix+'/')}
    local=current[len(prefix)+1:]
    parts=[]
    for code,part in segments(text):
        if not code:
            def sub(hit):
                value=hit[1];target,sep,alias=value.partition('|');path,anchor,fragment=target.partition('#')
                found=resolve_wiki(local,path,scoped)
                if found is not None: mapped=str(PurePosixPath(scoped[found]).with_suffix(''))
                elif not path.startswith(('./','../')) and prefix+'/'+path in record.get('inventory',[]): mapped=prefix+'/'+path
                else:return hit[0]
                return '[['+mapped+('#'+fragment if anchor else '')+('|'+alias if sep else '')+']]'
            part=re.sub(r'\[\[([^\]\n]+)\]\]',sub,part)
        parts.append(part)
    return ''.join(parts)


def prepare_selection(folder, record, ids):
    if record.get('path_transaction'):return prepare_tree_selection(folder,record,ids)
    if record.get('inplace'):return prepare_inplace_selection(folder,record,ids)
    if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)) or any(not isinstance(x, str) for x in ids): fail('SELECTION_INVALID')
    chosen = [item for item in record['candidates'] if item['id'] in ids]
    if len(chosen) != len(ids) or any(item['blocked'] for item in chosen): fail('SELECTION_INVALID')
    names = {item['path']: item['target'] for item in chosen}
    if preserve_external_policy(record):collect_external_references(folder,record,{item['path']:item for item in chosen})
    contents = {}
    def source_content(path):
        raw=read_file(folder,'sources/'+path,MAX_NOTE_FILE).decode('utf-8-sig')
        return structure_text(raw,path,record,record['sources'])
    if record['kind'] == 'structure':
        for item in chosen:
            for target in item.get('related_paths',[item.get('related_path')]):
                if target:
                    names[target] = target
                    contents[target] = source_content(target)
    for item in chosen:
        path = item['path']
        if path not in contents:
            contents[path] = '' if item.get('new_file') else source_content(path) if record['kind']=='structure' else read_file(folder,item['payload'],MAX_NOTE_FILE).decode('utf-8-sig')
        if record['kind'] == 'structure': contents[path] += item['addition']
    # Copy reachable MD dependencies unchanged (then update selected references)
    # so the separate result tree does not introduce dangling local note links.
    supporting=[]
    pending=list(contents)
    known=spelled(record['sources']);stems=wiki_stems(known)
    # A link to a note skipped for size stays as written; that note is not copied (the screen lists it).
    too_large=spelled([x['path'] for x in record.get('size_skipped',[])+record.get('size_skipped_links',[])]);large_stems=wiki_stems(too_large)
    # A note left out of the masking preview is never copied: its text was not checked. The link to it stays as written.
    left=left_out(record,record['sources'])
    while pending:
        current=pending.pop()
        text=contents[current]
        targets=[]
        for target_text in wiki_targets(text):
            if not target_text or preserved_reference(record,current,target_text):continue
            if external_policy(record) and target_text.startswith(('./','../')) and asset_target(current,target_text,record) is None:continue
            if PurePosixPath(target_text).suffix and PurePosixPath(target_text).suffix.lower()!='.md':continue
            target=resolve_wiki(current,target_text,known,stems)
            if target is None and too_large and resolve_wiki(current,target_text,too_large,large_stems) is not None:continue
            if target is None:fail('REFERENCE_OUTSIDE_ANALYZED_SCOPE')
            targets.append(target)
        for ref in active_refs(text,record):
            target=asset_target(current,ref,record)
            if target and target in known:targets.append(known._key(target))
            elif target and target in too_large:continue
            elif target and PurePosixPath(target).suffix.lower() in ('.md','.markdown'):fail('REFERENCE_OUTSIDE_ANALYZED_SCOPE')
        for target in targets:
            if target and target not in contents and target not in left:
                contents[target]=source_content(target)
                names[target]=target;supporting.append(target);pending.append(target)
                if len(contents)>MAX_NOTES:fail('DOCUMENT_LIMIT')
    reference_warnings=[]
    for other in record['sources']:
        if other in contents:continue
        text=read_file(folder,'sources/'+other,MAX_NOTE_FILE).decode('utf-8-sig')
        refs={resolve_wiki(other,t,known,stems) for t in wiki_targets(text)}
        for ref in active_refs(text,record):refs.add(asset_target(other,ref,record))
        for target in sorted(t for t in refs if t in names and names[t]!=t):
            reference_warnings.append({'path':other,'target':target,'reason':'INBOUND_ORIGINAL_UNCHANGED'})
    affected = {}
    for path, text in contents.items():
        value = text if external_policy(record) and all(p==n for p,n in names.items()) else rewrite(text, path, {**names,**left_out_targets(record)} if record.get('left_out_stems') else names, known, record, stems)
        affected[path] = value != text
        contents[path] = value
    public = []
    for item in chosen:
        value = {k:v for k,v in item.items() if k not in ('payload','addition')}
        value.update(after=contents[item['path']][:4000],preview_truncated=value['preview_truncated'] or len(contents[item['path']])>4000,
                     references_affected=['selected_copy_links_updated'] if affected[item['path']] else [])
        public.append(value)
    fingerprint = digest(encoded({'ids': sorted(ids), 'outputs': {names[p]: digest(t.encode()) for p,t in contents.items()}, **({'external_assets':excluded_fields(record,contents)} if external_policy(record) else {})}))
    supporting=sorted(set(contents)-{item['path'] for item in chosen})
    return names, contents, public, fingerprint, supporting, reference_warnings


def review(app, body):
    identifier=body.get('preview_id')
    if isinstance(identifier,str) and re.fullmatch('[a-f0-9]{32}',identifier) and (state_root(app)/identifier/'control.sqlite').exists():
        from . import structure_jobs
        return structure_jobs.review(app,body)
    from .workspace_tools import _keys
    _keys(body, {'preview_id','fingerprint','selected_ids'})
    folder, record, root = load(app, body)
    names, contents, public, fp, supporting, warnings = prepare_selection(folder, record, body.get('selected_ids'))
    return {'preview_id': record['preview_id'], 'selection_fingerprint': fp, 'candidates': public,
            'documents': len(contents)-len(left_out(record,contents)), 'source_preserved': True, **excluded_fields(record,contents), **preserved_reference_fields(record), 'supporting_documents':supporting,
            'reference_warnings':warnings,'unselected_links': 'updated_in_tree' if record.get('path_transaction') else 'originals_unchanged',
            'save_mode':record.get('save_mode','copy'),'backup_required':record.get('save_mode')=='replace' and record.get('create_backup',True),
            'create_backup':record.get('create_backup',True),
            'analysis_root':record.get('analysis_root',record['root']),
            'dependency_root':record.get('dependency_root',record['root']),
            'affected_files':len(record.get('tree_manifest',{}).get('files',{})),
            'affected_folders':len(record.get('tree_manifest',{}).get('directories',{})),
            'hidden_non_md':'preserved_without_content_masking' if record.get('path_transaction') else None,
            'apply_plan':contents.summary if isinstance(contents,InplacePlan) else tree_plan(record,public),
            'selected_candidate_count':len(body.get('selected_ids') or []),'candidates_shown':len(public)}


def publish(stage, target):
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        fn = libc.renameatx_np; flag = 4
    elif hasattr(libc, 'renameat2'):
        fn = libc.renameat2; flag = 1
    else: fail('ATOMIC_PUBLICATION_UNAVAILABLE')
    fn.argtypes = [ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype = ctypes.c_int
    fd = directory_fd(stage.parent)
    try:
        if fn(fd,os.fsencode(stage.name),fd,os.fsencode(target.name),flag):
            code=ctypes.get_errno(); raise OSError(code,os.strerror(code))
        os.fsync(fd)
    finally: os.close(fd)


def apply(app, body):
    from .workspace_tools import _keys, _path
    _keys(body, {'preview_id','fingerprint','selected_ids','selection_fingerprint','output_root','confirm_references','confirm_replace','create_backup'})
    if body.get('confirm_references') is not True: fail('REFERENCE_REVIEW_REQUIRED')
    folder, record, source = load(app, body)
    if 'create_backup' in body and (type(body['create_backup']) is not bool or body['create_backup'] != record.get('create_backup',True)): fail('PREVIEW_STALE')
    if (folder/'completed.json').exists(): fail('ALREADY_APPLIED')
    names, contents, public, fp, supporting, warnings = prepare_selection(folder, record, body.get('selected_ids'))
    if fp != body.get('selection_fingerprint'): fail('SELECTION_STALE')
    if record.get('path_transaction'):
        return apply_tree(app,folder,record,source,names,contents,public,fp,body)
    if record.get('inplace'):
        return apply_inplace(app,folder,record,source,names,contents,fp,body)
    output = _path(app, body.get('output_root'), output=True)
    if _overlap(output, source): fail('OUTPUT_OVERLAP')
    output_fd = directory_fd(output, create=True); os.close(output_fd)
    output_identity = [output.stat().st_dev, output.stat().st_ino]
    if (folder/'publication.json').exists():
        prepared=json.loads(read_file(folder,'publication.json',4*1024*1024))
        if prepared['selection_fingerprint']!=fp or prepared['output_parent']!=str(output):fail('PUBLICATION_PENDING')
        target=output/prepared['target'];stage=output/prepared['stage']
        actual=target if target.exists() else stage
        if not actual.is_dir():fail('PUBLICATION_UNCERTAIN')
        info=actual.stat()
        if [info.st_dev,info.st_ino]!=prepared['identity']:fail('PUBLICATION_UNCERTAIN')
        for name,expected in prepared['files'].items():
            if pin(actual,name)[1]!=expected:fail('PUBLICATION_UNCERTAIN')
        from . import note_jobs
        note_jobs.begin_commit()
        if actual==stage:publish(stage,target)
        write(folder,'completed.json',encoded(prepared['result']))
        return {k:v for k,v in prepared['result'].items() if k!='mapping_file'}|{'recovered':True}
    from . import note_jobs as jobs, note_path_transaction as tx
    if jobs.current() and (folder/'copy-stage.json').exists():
        plan=tx.read_json(folder,'copy-stage.json')
        if plan['selection_fingerprint']!=fp or plan['output']!=str(output):fail('SELECTION_STALE')
        identifier=plan['identifier'];stage=Path(plan['stage']);target=Path(plan['target'])
        if tx.identity(stage.stat())!=plan['identity']:fail('OUTPUT_CHANGED')
    else:
        identifier = uuid.uuid4().hex
        stage = output / ('.omniforge-stage-' + identifier)
        target = output / ('노트-사본-' + identifier)
        stage.mkdir(mode=0o700)
        if jobs.current():tx.journal_write(folder,'copy-stage.json',{'identifier':identifier,'stage':str(stage),'target':str(target),'output':str(output),'identity':tx.identity(stage.stat()),'selection_fingerprint':fp})
    selected_assets=set()
    for path,text in contents.items():selected_assets.update(assets_for(text,names[path],names.values(),record['inventory'],record))
    exclusion=excluded_fields(record,contents)
    report=None
    if exclusion['excluded_assets']:
        occupied={normalized(name) for name in (*names.values(),*selected_assets)}
        base='외부첨부-제외내역-'+record['preview_id']
        for index in range(10000):
            candidate=base+('-'+str(index) if index else '')+'.json'
            if normalized(candidate) not in occupied and not any(normalized(name).startswith(normalized(candidate)+'/') for name in (*names.values(),*selected_assets)):
                report=candidate;break
        if report is None:fail('REPORT_NAME_COLLISION')
    jobs.checkpoint('staging',len(contents)+len(selected_assets)+bool(report))
    def staged_write(name,raw):
        if jobs.checked_file(stage/name,{'sha256':digest(raw)}):return
        if jobs.current():
            # Stage is potentially on another volume: create the temporary in
            # its own parent, then publish with no-replace rename.
            temp='.omniforge-pending-'+uuid.uuid4().hex;tx.write_file(stage.parent,temp,raw)
            a=directory_fd(stage.parent);b=directory_fd((stage/name).parent,create=True)
            try:tx.rename_file_exclusive(a,temp,b,Path(name).name)
            finally:os.close(b);os.close(a)
        else:write(stage,name,raw)
        jobs.completed_file(stage/name)

    asset_pins, written = {}, 0
    for path, text in contents.items():
        # Copy only referenced non-MD dependencies; preserve exact relative paths.
        for asset in assets_for(text,names[path],names.values(),record['inventory'],record):
            if asset not in asset_pins:
                raw, p = pin(source, asset, MAX_FILE); written += len(raw)
                if record['assets'].get(asset)!=p:fail('ASSET_CHANGED')
                if written > MAX_BYTES: fail('TOTAL_BYTES_LIMIT')
                staged_write(asset, raw); asset_pins[asset] = p
        raw = text.encode(); written += len(raw)
        if written > MAX_BYTES: fail('TOTAL_BYTES_LIMIT')
        staged_write(names[path], raw)
    if report:
        raw=encoded({'schema':'omniforge.excluded-external-assets.v1',**exclusion,'external_files_read':False,'original_references_preserved':True})
        written+=len(raw)
        if written>MAX_BYTES:fail('TOTAL_BYTES_LIMIT')
        staged_write(report,raw)
    # Revalidate before the directory becomes visible; no source/receipt mutation.
    load(app, body)
    for name, expected in asset_pins.items():
        if pin(source,name,MAX_FILE)[1] != expected: fail('ASSET_CHANGED')
    if [output.stat().st_dev,output.stat().st_ino] != output_identity: fail('OUTPUT_CHANGED')
    jobs.verify_files(stage)
    if set(tx.snapshot(stage)['files'])!=set(names.values())|set(asset_pins)|({report} if report else set()):fail('OUTPUT_CHANGED')
    jobs.begin_commit()
    mapping = {'id':identifier,'created_at':datetime.now(timezone.utc).isoformat(),'source_root':str(source),
        'source_root_identity':record['root_identity'],'output_root':str(target),'rules':record.get('rules',[]),
        'output_identity':[stage.stat().st_dev,stage.stat().st_ino],
        'entries':[{'source':p,'renamed':names[p],'source_pin':record['sources'][p],'origins':record.get('origins',{}).get(p,[]),
                    'output_pin':pin(stage,names[p])[1]} for p,t in contents.items() if p in record['sources']]}
    write(folder, 'mapping-'+identifier+'.json', encoded(mapping))
    result={'state':'completed','output_root':str(target),'mapping_id':record['preview_id'],
            'documents':[{'id':digest(p.encode())[:32],'path':names[p]} for p in contents],
            'source_preserved':True,'created_at':mapping['created_at'],'mapping_file':'mapping-'+identifier+'.json',
            'mapping_sha256':digest(encoded(mapping)),
            'selected_ids':body['selected_ids'],'reference_warning_count':len(warnings),**exclusion,'excluded_assets_report':report,
            **preserved_reference_fields(record),**size_skipped_fields(record)}
    prepared={'selection_fingerprint':fp,'output_parent':str(output),'target':target.name,'stage':stage.name,
              'identity':[stage.stat().st_dev,stage.stat().st_ino],
              'files':{name:pin(stage,name)[1] for name in list(names.values())+list(asset_pins)+([report] if report else [])},'result':result}
    write(folder,'publication.json',encoded(prepared))
    jobs.begin_commit()
    publish(stage,target)
    write(folder,'completed.json',encoded(result))
    return {k:v for k,v in result.items() if k!='mapping_file'}


def mappings(app):
    values=[]
    for folder in sorted(state_root(app).iterdir()):
        if not re.fullmatch('[a-f0-9]{32}',folder.name): continue
        try: value=json.loads(read_file(folder,'completed.json',4*1024*1024))
        except FileNotFoundError: continue
        if value.get('batch') or 'created_at' not in value: continue
        values.append({'id':folder.name,'output_root':value['output_root'],'created_at':value['created_at'],
                       'documents':len(value['documents']),'status':'recorded_unverified'})
    return {'mappings':values}


def mapping_entries(app, identifier, target):
    if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier): fail('MAPPING_INVALID')
    folder=state_root(app)/identifier
    done=json.loads(read_file(folder,'completed.json',1024*1024))
    raw=read_file(folder,done['mapping_file'],32*1024*1024)
    if digest(raw)!=done.get('mapping_sha256'):fail('MAPPING_CHANGED')
    mapping=json.loads(raw)
    if not same_directory(Path(mapping['output_root']),target): fail('MAPPING_ROOT_MISMATCH')
    try:
        original_root=Path(mapping['source_root']).stat()
        output_root=target.stat()
        roots_valid=([original_root.st_dev,original_root.st_ino]==mapping['source_root_identity'] and
                     [output_root.st_dev,output_root.st_ino]==mapping['output_identity'])
    except OSError:roots_valid=False
    result=[]
    for entry in mapping['entries']:
        try:
            original=pin(Path(mapping['source_root']),entry['source'])[1]
            raw,outpin=pin(target,entry['renamed'])
            valid=roots_valid and original==entry['source_pin'] and outpin==entry['output_pin']
        except (OSError,ValueError):valid=False
        result.append({**entry,'valid':valid,'source_root':mapping['source_root'],'source_root_identity':mapping['source_root_identity']})
    return result


def legacy_copy_links(app, body):
    """Find, and only on confirmation release, copies an earlier build left linked to app state.

    Those MD copies share their inode with a `.pending` stage in markdown-batch
    state, so path transactions refuse the folder. Releasing removes only that
    state-side name; the note file keeps its bytes, inode and metadata.
    """
    from . import workspace_tools as w, note_path_transaction as tx
    w._keys(body, {'root', 'job_id', 'release', 'confirm'})
    if type(body.get('release', False)) is not bool or type(body.get('confirm', False)) is not bool: fail('OPTIONS_INVALID')
    if ('root' in body) == ('job_id' in body): fail('OPTIONS_INVALID')
    manager = app.markdown_batch
    with manager.lock:
        if 'job_id' in body: root = w._path(app, manager._scope(manager._job(body['job_id'])['scope'])['root'])
        else: root = w._path(app, w._text(body.get('root'), 4096))
        links = tx.app_linked_files(app); linked = {}; other = 0; seen = 0
        def unreadable(exc): fail('TREE_FILE_UNSUPPORTED')
        for folder, dirs, files in os.walk(root, onerror=unreadable, followlinks=False):
            dirs.sort(); seen += len(dirs) + len(files)
            if seen > tx.MAX_ENTRIES: fail('TREE_ENTRY_LIMIT')
            for name in sorted(files):
                value = os.stat(os.path.join(folder, name), follow_symlinks=False)
                if not stat.S_ISREG(value.st_mode) or value.st_nlink == 1: continue
                key = (value.st_dev, value.st_ino)
                if key in links: linked[Path(folder, name).relative_to(root).as_posix()] = key
                else: other += 1
        if not body.get('release'):
            return {'root': str(root), 'app_linked': sorted(linked), 'other_linked': other}
        if body.get('confirm') is not True: fail('CONFIRMATION_REQUIRED')
        released = 0
        for path, key in sorted(linked.items()):
            journal, name = links[key]
            fd = directory_fd(Path(manager.root) / journal)
            try:
                value = os.stat(name, dir_fd=fd, follow_symlinks=False)
                note = os.stat(root / path, follow_symlinks=False)
                # Both names must still be the same inode with another name left,
                # so dropping the state-side one never removes the only copy.
                if not stat.S_ISREG(value.st_mode) or (value.st_dev, value.st_ino) != key or (note.st_dev, note.st_ino) != key or value.st_nlink < 2: fail('SOURCE_CHANGED')
                os.unlink(name, dir_fd=fd); os.fsync(fd); released += 1
            finally: os.close(fd)
        return {'root': str(root), 'released': released, 'app_linked': [], 'other_linked': other}


def operation(app, action, body):
    if action.startswith('notes/structure-') and action!='notes/structure-preview':
        from . import structure_jobs
        return structure_jobs.operation(app,action,body)
    if action in ('notes/start-apply','notes/job-status','notes/cancel','notes/resume','notes/jobs'):
        from . import note_jobs
        return note_jobs.operation(app,action,body)
    # Read-only counts for the step card: they read notes and the batch record but
    # write nothing, so they never wait for or delay a note-changing operation.
    if action=='notes/attachment-check': return attachment_check(app,body)
    # 볼트 정리(비MD 모으기): 미리보기는 읽기만 하고, 적용은 모듈 안에서 같은 잠금을 잡는다.
    if action.startswith('notes/vault-tidy-'):
        from . import vault_tidy
        return vault_tidy.operation(app,action,body)
    from . import note_lock
    note_lock.acquire(app,action)
    try:
        if action=='notes/recovery-list':
            if body:fail('FIELDS_INVALID')
            from .note_path_transaction import list_recovery
            return list_recovery(app,state_root(app))
        if action=='notes/recover':return recover_tree(app,body)
        if action=='notes/recovery-check':return recovery_check(app,body)
        if action=='notes/job-dismiss':
            from . import note_jobs
            return note_jobs.dismiss(app,body)
        if action=='notes/structure-preview': return structure_preview(app,body)
        if action=='notes/rename-preview': return rename_preview(app,body)
        if action=='notes/review': return review(app,body)
        if action=='notes/apply': return apply(app,body)
        if action=='notes/legacy-copy-links': return legacy_copy_links(app,body)
        if action=='notes/mappings':
            if body: fail('FIELDS_INVALID')
            return mappings(app)
        fail('ACTION_INVALID')
    finally: note_lock.release(app)
