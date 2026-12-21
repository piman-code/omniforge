"""구조 맞추기 (vault follow): when source folders/files were renamed or moved, find where the notes
already converted from them should now be in the vault.

1단계 (this file, 2026-12-13): matching and a read-only preview. Nothing in the vault or the source is
written, moved or removed here; the preview only reads both trees, the app's own save records
(`vault-sync/<pair>/published/*.json`) and, for notes that might go to the bin, the note bytes.

Rules (user decisions 2026-12-13):
- The source is only read. Only notes this app converted (frontmatter 원본sha256) take part.
- A note the user moved by hand in the vault is left alone ('kept'). A note whose text was edited but
  that still is where the app saved it follows the source.
- Same fingerprint = the same document for sure. Same file name with another fingerprint counts only
  when exactly one unmatched source document and one note pair up; anything else is 'review'.
- A source folder that is gone and whose notes are mostly (RENAME_SHARE) found in one new source folder
  was renamed/moved: its vault folder is renamed as a whole when it holds nothing from other folders.
- Several notes of one document: one stays (hand-touched > already in the right place > newest), the
  others the app saved and nobody edited are bin candidates. Several source copies: the newest one says
  where the note belongs; equal times are not decided here.
"""
from __future__ import annotations
import hashlib
import json
import posixpath
import re
import threading
import uuid
from pathlib import Path

from .vault_sync import (PreviewCancelled, SyncError, apply_mask, folder_key, name_key, nfc,
                         proposed_folder_name, source_year, vault_base, _error, _keys, _now, _stop_if)

RENAME_SHARE = 0.8
ROW_LIMIT = 500
SETTLED = ('same', 'auto', 'saved')
REVIEW_REASONS = ('name_ambiguous', 'copies_same_time', 'no_record', 'duplicate_touched', 'name_taken')


def _parents(folder):
    """folder and every parent above it, deepest first ('' excluded)."""
    while folder:
        yield folder
        folder = posixpath.dirname(folder)


def _join(parent, name):
    return posixpath.join(parent, name) if parent else name


def load_published(store):
    """What the app wrote into the vault for this folder pair: [{'note' (vault-base relative), 'sha256',
    'note_sha256'}]. Later moves by 구조 맞추기 (follow/*.json, 2단계) replace the place of a note."""
    rows = []
    folder = store.folder / 'published'
    if folder.is_dir():
        for path in sorted(folder.glob('*.json')):
            try:
                value = json.loads(path.read_text())
                result = value['result']
                parts = [nfc(part) for part in result.get('notes') or [] if isinstance(part, str)]
                rows.append({'note': nfc(result['note']), 'sha256': str(value['sha256']).lower(), 'rel': nfc(str(value.get('rel', ''))),
                             'note_sha256': result.get('note_sha256'), 'parts': max(1, len(parts))})
            except (OSError, ValueError, KeyError, TypeError):
                continue
    moved = {}
    folder = store.folder / 'follow'
    if folder.is_dir():
        for path in sorted(folder.glob('*.json')):
            try:
                for old, new in json.loads(path.read_text())['notes'].items():
                    moved[nfc(old)] = nfc(new)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
    for row in rows:
        seen = set()
        while row['note'] in moved and row['note'] not in seen:
            seen.add(row['note'])
            row['note'] = moved[row['note']]
    return rows


def plan_follow(source_name, docs, hashes, index, folders, published, *, mask_names=(), target_rel='',
                year=None, note_sha=None, saved=None, cancelled=None):
    """Pure matching. docs: scan_source rows; hashes: rel -> sha256; index: index_vault result (note paths
    relative to the chosen vault folder); folders: propose_folders result; published: load_published rows;
    target_rel: the chosen vault folder below the vault base ('' when they are the same);
    note_sha(path) -> sha256 of the note's bytes now (None: unreadable), asked only for bin candidates;
    saved: the pair's confirmed folder links (source folder -> vault folder), so a vault folder the user
    chose stays where it is when its source folder is renamed; cancelled(): [그만두기] asked.

    Only notes of this folder pair take part: their 원본경로 starts with this source folder's name, or the
    app has a save record of them for this pair. Notes another pair saved below the same vault folder are
    never moved, binned or counted as gone; they only keep a vault folder from being renamed as a whole.

    Returns folders (whole vault folders to rename, in the order to do it), moves (single notes), trash,
    review, kept (moved by hand: left alone) and counts. Every path is relative to the chosen vault folder.
    """
    hide = lambda text: apply_mask(nfc(text), mask_names)
    prefix = hide(source_name) + '/'
    mtime = {row['rel']: row['stamp'][3] for row in docs}
    doc_by_sha, doc_by_origin, source_dirs, real_dir = {}, {}, set(), {}
    for row in docs:
        rel = row['rel']
        doc_by_sha.setdefault(hashes[rel], []).append(rel)
        doc_by_origin.setdefault(prefix + hide(rel), []).append(rel)
        for folder in _parents(nfc(posixpath.dirname(rel))):
            source_dirs.add(hide(folder))
            real_dir.setdefault(hide(folder), folder)
    # -- who put the note where it is
    placed, recorded = {}, set()
    for row in published:
        placed[(row['note'], row['sha256'])] = row
        recorded.add((row['sha256'], prefix + hide(row.get('rel', ''))))
    converted = [note for note in index['notes'] if 'sha256' in note]
    live = {(_join(target_rel, note['path']), note['sha256']) for note in converted}
    in_place = {(row['sha256'], prefix + hide(row.get('rel', ''))) for row in published if (row['note'], row['sha256']) in live}
    notes = [note for note in converted
             if note.get('origin', '').startswith(prefix) or (_join(target_rel, note['path']), note['sha256']) in placed]
    note_by_sha, origins = {}, set()
    for note in notes:
        note_by_sha.setdefault(note['sha256'], []).append(note)
        if 'origin' in note:
            origins.add(note['origin'])
    by_dir = {}
    for note in converted:
        by_dir.setdefault(note['dir'], []).append(note)
    saved_at = {hide(key): value for key, value in (saved or {}).items()}
    pinned = {}

    def picked(old):
        """The vault folder linked to source folder `old` is one the user picked. Every folder a save wrote
        into is remembered as a link too (vault_sync._remember_folders); a link that is just where the app
        itself would have put the folder (same name, the year-first name, or a sibling it matched) is not a choice."""
        vault = saved_at.get(old)
        if vault is None:
            return False
        parent, name = posixpath.dirname(old), posixpath.basename(old)
        # A parent with no link of its own (an old settings file) says nothing about where the folder should be.
        if (not parent or parent in saved_at) and posixpath.dirname(vault) != (saved_at[parent] if parent else ''):
            return True
        leaf = posixpath.basename(vault)
        own = hide(proposed_folder_name(name, posixpath.basename(parent) if parent else None, year))
        return not (leaf in (name, own) or folder_key(leaf) == folder_key(name))

    def record_of(note):
        return placed.get((_join(target_rel, note['path']), note['sha256']))

    def state(note):
        if record_of(note) is not None:
            return 'placed'
        # Moved by hand: the app has a record of this very document (fingerprint and source path) and the note
        # is no longer where the app put it. While that note is still there, another one is a copy, not a move.
        key = (note['sha256'], note.get('origin'))
        return 'moved' if key in recorded and key not in in_place else 'unknown'

    def old_dir(note):
        origin = note.get('origin')
        if not origin or not origin.startswith(prefix):
            return None
        return posixpath.dirname(origin[len(prefix):])

    # -- which source document each note stands for now
    match, basis, review, gone = {}, {}, [], []
    for sha, group in note_by_sha.items():
        found = doc_by_sha.get(sha, [])
        if found:
            newest = max(mtime[rel] for rel in found)
            latest = [rel for rel in found if mtime[rel] == newest]
            here = [rel for rel in latest if any(note.get('origin') == prefix + hide(rel) for note in group)]
            # User decision 2026-12-13: a note whose own source document is still where it was (same
            # fingerprint) stands for that document. Copies of one document in several source folders, each
            # with its note, are not duplicates; only a note whose document left its place follows the newest copy.
            own = {prefix + hide(rel): rel for rel in found}
            rest = []
            for note in group:
                if note.get('origin') in own:
                    match[note['path']], basis[note['path']] = own[note['origin']], 'hash'
                else:
                    rest.append(note)
            if rest and (len(latest) == 1 or len(here) == 1):
                chosen = latest[0] if len(latest) == 1 else here[0]
                for note in rest:
                    match[note['path']], basis[note['path']] = chosen, 'hash'
            else:
                # Several copies with the same time and no single one this note was made from: not decided here.
                for note in rest:
                    review.append({'note': note['path'], 'reason': 'copies_same_time',
                                   'candidates': sorted(hide(rel) for rel in latest)[:8]})
    # Same file name, other content: only source documents no note stands for yet.
    free = {}
    for row in docs:
        rel = row['rel']
        if hashes[rel] not in note_by_sha and prefix + hide(rel) not in origins:
            free.setdefault(name_key(hide(posixpath.basename(rel))), []).append(rel)
    wanted = {}
    for note in notes:
        if note['path'] in match or note['sha256'] in doc_by_sha:
            continue
        origin = note.get('origin')
        if origin and origin in doc_by_origin:
            continue  # still at its old place with new content: the usual 'changed', not a move
        key = name_key(posixpath.basename(origin)) if origin and origin.startswith(prefix) else None
        if key and free.get(key):
            wanted.setdefault(key, []).append(note)
        else:
            gone.append(note['path'])
    for key, group in wanted.items():
        if len(group) == 1 and len(free[key]) == 1:
            match[group[0]['path']], basis[group[0]['path']] = free[key][0], 'name'
        else:
            for note in group:
                review.append({'note': note['path'], 'reason': 'name_ambiguous',
                               'candidates': sorted(hide(rel) for rel in free[key])[:8]})

    # -- source folders that were renamed or moved, and the vault folder each one had
    votes, totals, vault_of = {}, {}, {}
    for note in notes:
        before = old_dir(note)
        if before is None:
            continue
        for folder in _parents(before):
            totals[folder] = totals.get(folder, 0) + 1
        rel = match.get(note['path'])
        # Only a same-fingerprint match says a folder moved; a same-name match moves that one note at most.
        if rel is None or not before or basis[note['path']] != 'hash':
            continue
        old, new, held = before, hide(posixpath.dirname(rel)), note['dir']
        while old and new:
            if old != new:
                votes.setdefault(old, {})
                votes[old][new] = votes[old].get(new, 0) + 1
                if state(note) == 'placed':
                    vault_of.setdefault(old, set()).add(held)
            if posixpath.basename(old) != posixpath.basename(new):
                break
            old, new, held = posixpath.dirname(old), posixpath.dirname(new), posixpath.dirname(held)
    renamed = {}
    for old, to in votes.items():
        new, count = max(to.items(), key=lambda item: (item[1], item[0]))
        if old not in source_dirs and new in source_dirs and count >= RENAME_SHARE * totals[old]:
            renamed[old] = new
    came_from = {}
    for old, new in sorted(renamed.items()):
        came_from.setdefault(new, []).append(old)

    def former(new):
        """(old source folder, its vault folder) when exactly one folder became `new` and its placed notes sit in one vault folder."""
        olds = came_from.get(new, [])
        if len(olds) != 1:
            return None
        held = vault_of.get(olds[0], set())
        return (olds[0], next(iter(held))) if len(held) == 1 and next(iter(held)) else None

    expected_cache = {}

    def settled(folder):
        """The source folder and every folder above it already have a vault folder (a child under an
        unconfirmed parent only looks settled: its place was derived from the parent's first guess)."""
        return all(folders.get(part, {}).get('status') in SETTLED for part in _parents(nfc(folder)))

    def expected(folder):
        """Vault folder for a source folder (real spelling) as the source is now."""
        folder = nfc(folder)
        if not folder:
            return ''
        if folder not in expected_cache:
            row = folders.get(folder)
            parent = posixpath.dirname(folder)
            name = posixpath.basename(folder)
            if row is not None and settled(folder):
                value = row['vault']
            elif len(came_from.get(hide(folder), [])) == 1 and picked(came_from[hide(folder)][0]):
                # The folder it was before had a vault folder the user picked: that folder stays where it is.
                value = saved_at[came_from[hide(folder)][0]]
                pinned[value] = hide(folder)
            else:
                was = former(hide(folder))
                if was is not None and posixpath.basename(was[0]) == hide(name):
                    leaf = posixpath.basename(was[1])      # only moved: the vault folder keeps its own name
                else:
                    leaf = hide(proposed_folder_name(name, posixpath.basename(parent) if parent else None, year))
                value = _join(expected(parent), leaf)
            expected_cache[folder] = value
        return expected_cache[folder]

    # -- whole vault folders
    existing = set(index['folders'])
    folder_moves = []

    def current(path):
        for old, new in folder_moves:
            if path == old or path.startswith(old + '/'):
                path = new + path[len(old):]
        return path

    def below(folder):
        """Converted notes (of any pair) in a vault folder and its subfolders."""
        return [note for held, group in by_dir.items() if held == folder or held.startswith(folder + '/') for note in group]

    for new_masked in sorted(came_from, key=lambda value: (value.count('/'), value)):
        was = former(new_masked)
        if was is None:
            continue
        old_source, old_vault = was
        if settled(real_dir[new_masked]):
            continue  # the new source folder already has a vault folder: notes go there one by one
        here, there = current(old_vault), expected(real_dir[new_masked])
        if here == there or there in existing or any(there == new for _, new in folder_moves):
            continue
        if there.startswith(here + '/') or here.startswith(there + '/'):
            continue
        _stop_if(cancelled)
        inside = below(old_vault)
        strangers = [note for note in inside
                     if (old_dir(note) is None or not (old_dir(note) == old_source or old_dir(note).startswith(old_source + '/')))]
        if strangers:
            continue  # notes of other source folders live here too: only the converted notes move
        folder_moves.append((here, there))
    now_dir = {held: current(held) for held in by_dir}  # after every whole-folder rename, once per folder
    moved_folders = [{'from': old, 'to': new,
                      'notes': sum(len(group) for held, group in by_dir.items()
                                   if now_dir[held] == new or now_dir[held].startswith(new + '/'))}
                     for old, new in folder_moves]

    # -- single notes, duplicates
    moves, kept, trash = [], [], []
    taken = {nfc(row[0]).casefold() for row in index['stamps']}  # every .md in the vault folder, hand-written ones too
    # Notes are duplicates only when they stand for the very same source document now.
    # A note the app has no record of (another pair with a like-named source folder, an old copy) is never
    # the reason another note goes to the bin; it is asked about only when it would move itself.
    same_document = {}
    covered = {(note['sha256'], match[note['path']]) for note in notes if note['path'] in match and state(note) != 'unknown'}
    for note in notes:
        rel = match.get(note['path'])
        if rel is not None and state(note) == 'unknown':
            if (note['sha256'], rel) not in covered:  # the document already has its own note: nothing to ask
                same_document.setdefault((note['sha256'], rel, note['path']), []).append(note)
        elif rel is not None:
            same_document.setdefault((note['sha256'], rel), []).append(note)

    def parts(note):
        row = record_of(note)
        return row['parts'] if row is not None else 1

    for (sha, rel, *_), group in same_document.items():
        _stop_if(cancelled)
        rows = []
        for note in group:
            before = old_dir(note)
            after = hide(posixpath.dirname(rel))
            want = expected(posixpath.dirname(rel))
            now = now_dir[note['dir']]
            rows.append({'note': note, 'rel': rel, 'state': state(note), 'want': want, 'now': now,
                         'source_moved': before is not None and before != after})
        if len(rows) > 1:
            for row in rows:
                row['touched'] = row['state'] != 'placed' or (
                    note_sha is not None and note_sha(row['note']['path']) != record_of(row['note']).get('note_sha256'))
            order = sorted(rows, key=lambda row: (not row['touched'], row['now'] != row['want'],
                                                  -_time_rank(row['note']), row['note']['path']))
            keep = order[0]
            for row in order[1:]:
                path = row['note']['path']
                if row['touched']:
                    review.append({'note': path, 'reason': 'duplicate_touched', 'candidates': [keep['note']['path']]})
                else:
                    trash.append({'note': path, 'keep': keep['note']['path'], 'source': hide(row['rel']),
                                  **({'parts': parts(row['note'])} if parts(row['note']) > 1 else {})})
            rows = [keep]
        row = rows[0]
        path = row['note']['path']
        if row['now'] == row['want'] or not row['source_moved']:
            continue
        if row['state'] == 'moved':
            kept.append({'note': path, 'source': hide(row['rel'])})
        elif row['state'] == 'unknown':
            review.append({'note': path, 'reason': 'no_record', 'candidates': [_join(row['want'], posixpath.basename(path))]})
        else:
            to = _join(row['want'], posixpath.basename(path))
            item = {'note': path, 'to': to, 'basis': basis[path], 'source': hide(row['rel'])}
            if parts(row['note']) > 1:
                item['parts'] = parts(row['note'])  # a document saved as several notes: they go together
            if to.casefold() in taken:
                item['name_taken'] = True
            taken.add(to.casefold())
            moves.append(item)
    for rows in (moves, trash, review, kept):
        rows.sort(key=lambda item: item['note'])
    unknown = {note['path'] for note in notes if state(note) == 'unknown'}
    gone = sorted(path for path in gone if path not in unknown)
    return {'pinned': [{'folder': vault, 'source': source} for vault, source in sorted(pinned.items())],
            'folders': moved_folders, 'moves': moves, 'trash': trash, 'review': review, 'kept': kept,
            'gone': gone, 'source_folders': [{'from': old, 'to': new} for old, new in sorted(renamed.items())]}


def _time_rank(note):
    """Sortable number for the note's 변환시각 (digits only); unknown times sort oldest."""
    digits = re.sub(r'\D', '', note.get('converted_at', ''))[:17]
    return int(digits) if digits else 0


def public(plan):
    """What the screen gets: counts and at most ROW_LIMIT rows of each list."""
    lists = ('folders', 'moves', 'trash', 'review', 'kept', 'gone', 'source_folders', 'pinned')
    view = {'counts': {name: len(plan[name]) for name in lists}}
    for name in lists:
        view[name] = plan[name][:ROW_LIMIT]
    view['nothing_to_do'] = not (plan['folders'] or plan['moves'] or plan['trash'] or plan['review'])
    return view


# ---------------------------------------------------------------- preview job (read-only)

def _note_sha(target):
    def read(path):
        try:
            return hashlib.sha256((Path(target) / path).read_bytes()).hexdigest()
        except OSError:
            return None
    return read


def _run(sync, record, store):
    try:
        source, target = record['source'], record['target']
        stop = record['cancel'].is_set
        record['phase'] = 'scan'
        version, settings, docs, excluded, index, folders = sync._scan(source, target, store, stop)
        record['phase'], record['total'] = 'hash', len(docs)
        _stop_if(stop)
        hashes = sync._document_hashes(source, docs, record)
        record['phase'] = 'plan'
        base = vault_base(target)
        target_rel = Path(target).relative_to(base).as_posix() if Path(target) != Path(base) else ''
        plan = plan_follow(nfc(source.name), docs, hashes, index, folders, load_published(store),
                           mask_names=settings['mask_names'], target_rel=target_rel, year=source_year(source),
                           note_sha=_note_sha(target), saved=settings['folders'], cancelled=stop)
        with sync.lock:
            _stop_if(stop)
            record['result'] = {**public(plan), 'settings_version': version, 'created_at': _now(),
                                'vault_base': str(base)}
            record['state'] = 'ready'
    except PreviewCancelled:
        record['result'], record['state'] = None, 'cancelled'
    except Exception as exc:  # A preview that cannot finish must not block the next one.
        record['state'], record['error'] = 'failed', _error(exc)


def _view(record):
    view = {k: record[k] for k in ('id', 'state', 'phase', 'done', 'total', 'pair_id', 'error')}
    if record['result'] is not None:
        view['result'] = record['result']
    return view


def _records(sync):
    if not hasattr(sync, 'follows'):
        sync.follows = {}
    return sync.follows


def _record(sync, body):
    _keys(body, {'follow_id'})
    key = body.get('follow_id')
    record = _records(sync).get(key) if isinstance(key, str) else None
    if record is None:
        raise SyncError('VAULT_FOLLOW_UNKNOWN')
    return record


def preview(sync, body):
    """Start the read-only 구조 맞추기 preview for a folder pair; the screen asks follow-status for progress."""
    _keys(body, {'source_root', 'target_root'})
    source, target, pair, store = sync._context(body)
    record = {'id': uuid.uuid4().hex, 'state': 'running', 'phase': 'scan', 'done': 0, 'total': 0, 'pair_id': pair,
              'source': source, 'target': target, 'result': None, 'error': None, 'cancel': threading.Event()}
    with sync.lock:
        records = _records(sync)
        if any(r['state'] == 'running' for r in records.values()):
            raise SyncError('VAULT_FOLLOW_ACTIVE')
        for key in [k for k, r in records.items() if r['state'] != 'running']:
            del records[key]
        records[record['id']] = record
    threading.Thread(target=_run, args=(sync, record, store), daemon=True).start()
    return _view(record)


def status(sync, body):
    return _view(_record(sync, body))


def cancel(sync, body):
    record = _record(sync, body)
    with sync.lock:
        if record['state'] == 'running':
            record['cancel'].set()
        return _view(record)


def operation(sync, action, body):
    return {'follow-preview': preview, 'follow-status': status, 'follow-cancel': cancel}[action](sync, body)
