"""Create-only directory publication of one verified, bounded reading package.

Notes are published last, using exclusive moves on macOS and hard links elsewhere.
A failed attempt keeps its staging and any unpublished assets for diagnosis; it
never overwrites a note or changes an existing result bundle. Successful macOS
publication moves its generated staging payload rather than retaining duplicate aliases.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import os
import posixpath
from pathlib import Path, PurePosixPath
import re
import stat
import sqlite3
import sys
import ctypes
import unicodedata
import uuid
import zipfile
from . import bundles, convert as core, note_package, library_receipt
from .markdown_privacy import directory_fd, read_file, relative, write_file

SCHEMA = 'omniforge.library-export.v1'
HEX32 = re.compile(r'[0-9a-f]{32}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
MAX_PACKAGE_BYTES = 64 * 1024**2
MAX_RECEIPT_BYTES = 1024**2
STREAM_CHUNK = 64 * 1024


def authenticated_generated_assets(state_root, input_root):
    """Return NFC input-relative auxiliary names mapped to exact stat pins.

    Names alone are never evidence. Only overlapping output roots reach queue
    receipts, and only immutable pinned receipts authorize content checks.
    A missing, edited or unverifiable file remains an ordinary scan input.
    """
    from . import library
    source = Path(input_root).absolute()
    queues = Path(state_root) / 'queues'
    candidates = {}
    notes = set()
    observed = {}
    def normalized(value):
        return unicodedata.normalize('NFC', value)
    errors = (OSError, ValueError, KeyError, TypeError, sqlite3.Error)
    if not queues.is_dir() or queues.is_symlink():
        return {}
    for queue in queues.iterdir():
        if queue.is_symlink() or not queue.is_dir():
            continue
        try:
            # Queue directories are allocated run-NNN names; their UUID is
            # authenticated inside library.json and queue-created.json.
            binding = library.load_binding(queue)
            output = Path(binding['config']['output_root'])
            # Descendant generated roots are excluded by the scanner itself.
            # Here the user explicitly selected an output or a subtree of it.
            output_identity = library.identity(output)
            alias = next((parent for parent in (source, *source.parents)
                          if library.identity(parent) == output_identity), None)
            if alias is None:
                continue
            prefix = source.relative_to(alias).parts
            def input_relative(name):
                parts = PurePosixPath(name).parts
                if len(parts) <= len(prefix) or any(normalized(a) != normalized(b)
                                                   for a, b in zip(parts, prefix)):
                    raise ValueError('LIBRARY_ASSET_OUTSIDE_INPUT')
                return normalized('/'.join(parts[len(prefix):]))
            with library.provenance_database(queue) as db:
                rows = db.execute('SELECT job_id,export_json,run_path,profile_key FROM library_items WHERE export_json IS NOT NULL').fetchall()
        except errors:
            continue
        for row in rows:
            try:
                receipt = json.loads(row['export_json'])
                library.verified_export_pin(queue, row['job_id'], receipt, row['run_path'], row['profile_key'])
                if receipt.get('schema') != SCHEMA:
                    continue
                note = relative(receipt['note_path'])
                try:
                    notes.add(input_relative(note))
                except ValueError:
                    pass
                for item in receipt['files']:
                    name = relative(item['path'])
                    if name == note:
                        continue
                    try:
                        relative_input = input_relative(name)
                        # Content evidence is cached only for this scan; the
                        # reader checks inode/timestamps before and after hash.
                        key = (str(output), name)
                        if key not in observed:
                            checksum = hashlib.sha256()
                            with _reader(output, name, MAX_PACKAGE_BYTES) as (descriptor, info):
                                while chunk := os.read(descriptor, STREAM_CHUNK):
                                    checksum.update(chunk)
                                stamp = (info.st_dev, info.st_ino, info.st_size,
                                         info.st_mtime_ns, info.st_ctime_ns)
                            observed[key] = {'sha256': checksum.hexdigest(),
                                             'bytes': info.st_size, 'stamp': stamp}
                        pin = observed[key]
                        if pin['bytes'] == item['bytes'] and pin['sha256'] == item['sha256']:
                            candidates.setdefault(relative_input, set()).add(pin['stamp'])
                    except errors:
                        continue
            except errors:
                continue
    # A dependency in one package can be a primary note in another.
    return {name: pins for name, pins in candidates.items() if name not in notes}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    if isinstance(value,dict) and value.get('schema')==SCHEMA and ('files' in value or 'inventory' in value):
        value=library_receipt.pack(value)
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()



@contextmanager
def _reader(destination, name, limit):
    """Walk pinned directories without symlinks and bound every artifact read."""
    parts = relative(name).split('/')
    descriptors = []
    try:
        parent = directory_fd(destination); descriptors.append(parent)
        for component in parts[:-1]:
            parent = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            descriptors.append(parent)
        source = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        descriptors.append(source)
        before = os.fstat(source)
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise ValueError('LIBRARY_EXPORT_CHANGED')
        yield source, before
        after = os.fstat(source)
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('LIBRARY_EXPORT_CHANGED')
    finally:
        for descriptor in reversed(descriptors): os.close(descriptor)


def _fingerprint_file(destination, name, limit=MAX_PACKAGE_BYTES, sink=None):
    checksum, size = hashlib.sha256(), 0
    with _reader(destination, name, limit) as (source, before):
        while True:
            chunk = os.read(source, STREAM_CHUNK)
            if not chunk: break
            size += len(chunk)
            if size > limit: raise ValueError('LIBRARY_EXPORT_CHANGED')
            checksum.update(chunk)
            if sink is not None: sink.write(chunk)
        if size != before.st_size: raise ValueError('LIBRARY_EXPORT_CHANGED')
    return {'sha256': checksum.hexdigest(), 'bytes': size}


def _verify_file(destination, item, sink=None):
    observed = _fingerprint_file(destination, item['path'], sink=sink)
    if observed['sha256'] != item['sha256'] or observed['bytes'] != item['bytes']:
        raise ValueError('LIBRARY_EXPORT_CHANGED')
    return observed


def _directory_bounds(files, receipt=None):
    """Bound total payload and receipt bytes rather than truncating file count."""
    total, seen = 0, set()
    for item in files:
        if (not isinstance(item, dict) or not isinstance(item.get('bytes'), int)
                or isinstance(item['bytes'], bool) or item['bytes'] < 0
                or not HEX64.fullmatch(str(item.get('sha256', '')))):
            raise ValueError('LIBRARY_RECEIPT_INVALID')
        relative(item.get('path'))
        if item['path'] in seen: raise ValueError('LIBRARY_RECEIPT_INVALID')
        seen.add(item['path']); total += item['bytes']
        if total > MAX_PACKAGE_BYTES: raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
    if len(_json(files if receipt is None else receipt)) > MAX_RECEIPT_BYTES:
        raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
    return total


def _component(value, max_bytes=96):
    """Portable NFC spelling; changed/truncated components retain an identity suffix."""
    normalized = unicodedata.normalize('NFC', value)
    safe = re.sub(r'[<>:"/\\|?*]', '_', normalized).rstrip(' .')
    if not safe or safe.startswith('.'):
        safe = '문서' + safe.lstrip('.')
    if re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', safe):
        safe = '_' + safe
    while len(safe.encode()) > max_bytes:
        safe = safe[:-1]
    if safe != value:
        safe += '--' + _sha(value.encode())[:12]
    return safe


def _path(value):
    if (not isinstance(value, str) or len(value) > 2048 or '\\' in value or
            any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError('LIBRARY_RELATIVE_PATH_INVALID')
    relative(value)
    return PurePosixPath(value)


def _parent(fd, name):
    parts = relative(name).split('/')
    child = os.dup(fd)
    try:
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=child)
            except FileExistsError:
                pass
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=child)
            os.close(child)
            child = new
        return child, parts[-1]
    except BaseException:
        os.close(child)
        raise


def _publish(fd, staged, target):
    src_fd, src = _parent(fd, staged)
    dst_fd, dst = _parent(fd, target)
    try:
        source_stat = os.stat(src, dir_fd=src_fd, follow_symlinks=False)
        if not stat.S_ISREG(source_stat.st_mode):
            raise ValueError('LIBRARY_STAGING_FILE_INVALID')
        if sys.platform == 'darwin':
            # The installed SDK declares RENAME_EXCL=4: atomic, create-only.
            # Moving our own staging file avoids a retained second payload alias.
            rename = ctypes.CDLL(None, use_errno=True).renameatx_np
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(src_fd, os.fsencode(src), dst_fd, os.fsencode(dst), 4):
                code = ctypes.get_errno()
                raise OSError(code, os.strerror(code))
            os.fsync(src_fd)
        else:
            os.link(src, dst, src_dir_fd=src_fd, dst_dir_fd=dst_fd, follow_symlinks=False)
        os.fsync(dst_fd)
    finally:
        os.close(src_fd)
        os.close(dst_fd)


def _root_unchanged(fd, destination):
    current = directory_fd(destination)
    try:
        a, b = os.fstat(fd), os.fstat(current)
        if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
            raise ValueError('LIBRARY_OUTPUT_CHANGED')
    finally:
        os.close(current)


def _existing(destination, receipt_path, expected, expected_files, identity):
    try:
        receipt = library_receipt.expand(json.loads(read_file(destination, receipt_path, MAX_RECEIPT_BYTES)))
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        return False
    if (not isinstance(receipt, dict) or receipt.get('schema') != SCHEMA or receipt.get('package_sha256') != expected
            or receipt.get('files') != expected_files
            or any(receipt.get(k) != v for k, v in identity.items())):
        return False
    try:
        for item in receipt['files']:
            _verify_file(destination, item)
    except (KeyError, TypeError, OSError, ValueError):
        return False
    return receipt


def _recover_completed(fd, destination, asset_root, receipt_path, fingerprint, files, identity, run):
    """Complete a crashed commit only from exact expected outputs + staged receipt.

    A complete note already visible after a crash must not cause another note.
    Missing/changed dependencies still follow the normal preserved-version path.
    """
    stage_root = asset_root + '/보존작업'
    child = os.dup(fd)
    try:
        for component in relative(stage_root).split('/'):
            new = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=child)
            os.close(child)
            child = new
        stages = os.listdir(child)
        if len(stages) > 1000:
            raise ValueError('LIBRARY_RECOVERY_STAGE_LIMIT')
    except FileNotFoundError:
        return None
    finally:
        os.close(child)
    for token in sorted(stages):
        if not HEX32.fullmatch(token):
            continue
        staged = stage_root + '/' + token + '/receipt'
        receipt = _existing(destination, staged, fingerprint, files, identity)
        expected_keys = set(identity) | {'schema', 'package_sha256', 'files', 'generation'}
        if not isinstance(receipt, dict) or set(receipt) != expected_keys:
            continue
        # Re-read the durable receipt bytes themselves, not only their JSON fields.
        if read_file(destination, staged, 1024 * 1024) != _json(receipt):
            continue
        _root_unchanged(fd, destination)
        if core.digest(Path(run) / 'results/manifest.json') != identity['source_manifest_sha256']:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        try:
            _publish(fd, staged, receipt_path)
        except FileExistsError:
            concurrent = _existing(destination, receipt_path, fingerprint, files, identity)
            if not isinstance(concurrent, dict):
                raise ValueError('LIBRARY_RECOVERY_RECEIPT_CHANGED')
            receipt = concurrent
        return receipt
    # No valid durable receipt for an otherwise fully published expected package:
    # fail closed instead of manufacturing a second visible normal note.
    try:
        complete = all(_verify_file(destination, item) for item in files)
    except (OSError, ValueError):
        complete = False
    if complete:
        raise ValueError('LIBRARY_RECOVERY_RECEIPT_INVALID')
    return None


def _visible_component(value,max_bytes=255):
    # macOS commonly supplies decomposed Hangul. Canonically equal spelling
    # keeps its visible original name; no identity hash is added for NFC alone.
    if max_bytes<15:raise ValueError('LIBRARY_FILENAME_COMPONENT_LIMIT')
    normalized=unicodedata.normalize('NFC',value)
    result=_component(normalized,max_bytes=max_bytes)
    # _component adds a 14-byte identity suffix when it sanitizes or truncates.
    # Reserve that suffix only when necessary, keeping valid full names intact.
    return result if len(result.encode('utf-8'))<=max_bytes else _component(normalized,max_bytes=max_bytes-14)


def collision_suffixes(entries):
    """Plan portable same-folder collisions before either document is published."""
    groups={}
    for row in entries:
        path=_path(row['relative_path'])
        key=('/'.join(_visible_component(x).casefold() for x in path.parts[:-1]),_visible_component(path.stem).casefold())
        groups.setdefault(key,[]).append((row['document_id'],path.suffix.lower().lstrip('.') or 'file'))
    result={}
    for values in groups.values():
        if len(values)<2:continue
        counts={suffix:sum(s==suffix for _,s in values) for _,suffix in values}
        for identity,suffix in values:
            result[identity]='_'+_component(suffix,24)+('_'+identity[:8] if counts[suffix]>1 else '')
    return result


_queue_notes = {}

def queue_note_names(queue, db, binding):
    """Scope map of one queue; its items are frozen at creation, so it is built once."""
    key = str(queue)
    if key not in _queue_notes:
        _queue_notes[key] = note_stems(db.execute("SELECT i.document_id,i.relative_path FROM library_items i JOIN jobs j ON j.id=i.job_id"
                                                  " WHERE NOT (j.state='skipped' AND j.error IS 'USER_EXCLUDED')"),
            binding.get('naming','legacy'), binding.get('naming_date'), binding.get('naming_collisions',{}))
    return _queue_notes[key]


def note_stems(entries, naming, naming_date, collisions):
    """Published note names of in-scope Markdown entries, by source path, for wiki links."""
    if naming=='legacy':return {}
    suffix='_omniforge' if naming=='brand' else '_'+naming_date if naming=='date' else ''
    result={}
    for row in entries:
        path=_path(row['relative_path'])
        if path.suffix.lower() not in ('.md','.markdown'):continue
        ending=collisions.get(row['document_id'],'')+suffix
        result[path.as_posix()]=_visible_component(path.stem,max_bytes=255-len((ending+'.md').encode('utf-8')))+ending
    return result


def _output_names(selected, note, source_path, library_id, document_id, fingerprint, attempt,
                  naming, naming_date, collision_suffix, *,preserve_long_names=True, output_layout="notes", part=None):
    folder='/'.join(_component(x) for x in source_path.parts[:-1])
    stem=_component(source_path.stem)
    version=fingerprint[:24]+('--'+str(attempt) if attempt else '')
    if naming=='legacy':
        if part is not None:raise ValueError('LIBRARY_OUTPUT_PART_UNSUPPORTED')
        parents=library_id+('/'+folder if folder else '')
        basename=stem+'--'+_component(source_path.suffix.lower().lstrip('.') or 'file',24)+'--'+document_id
        assets='첨부/'+parents+'/'+document_id+'/'+version
        note_path='노트/'+parents+'/'+basename+'--'+version+'.md'
        names={name:note_path if name==note else assets+'/'+name for name in selected}
        return note_path,assets,names,version
    visible=_visible_component if preserve_long_names else lambda value,max_bytes=255:_component(unicodedata.normalize('NFC',value),max_bytes=180)
    folder='/'.join(visible(x) for x in source_path.parts[:-1])
    parents=folder+'/' if folder else ''
    suffix='_omniforge' if naming=='brand' else '_'+naming_date if naming=='date' else ''
    # One document published as several notes: "name (1)", "name (2)", ... in page order.
    ending=(' ('+str(part['index'])+')' if part is not None else '')+collision_suffix+suffix+('_'+str(attempt+1) if attempt else '')
    def basename_for(tail):
        return visible(source_path.stem,max_bytes=255-len((ending+tail).encode('utf-8')))+ending
    basename=basename_for('.md')
    note_path=('노트/' if output_layout=='notes' else '')+parents+basename+'.md'
    # Durable receipts/staging stay separate from the user-visible original tree.
    assets='첨부/'+parents+'기록_/'+document_id+'/'+version
    names={note:note_path};image_index=0;file_index=0
    for name in sorted(selected):
        if name==note:continue
        extension=PurePosixPath(name).suffix.lower()
        if extension in ('.png','.jpg','.jpeg','.webp','.gif','.bmp','.tif','.tiff','.svg'):
            image_index+=1;tail='('+str(image_index)+')'+extension
            names[name]='첨부/'+parents+'images_/'+basename_for(tail)+tail
        elif extension in ('.md','.json','.jsonl','.html','.txt'):
            names[name]=assets+'/'+name
        else:
            file_index+=1;tail='('+str(file_index)+')'+extension
            names[name]='첨부/'+parents+'files_/'+basename_for(tail)+tail
    return note_path,assets,names,version


def export_document(run, destination, *, library_id, document_id, relative_path,
                    profile='obsidian', generation=None, source_sha256=None, include_zip=False, source_owner=None,
                    naming='legacy', naming_date=None, collision_suffix='', output_layout='notes', note_names=None,
                    part=None):
    """Return only relative published paths; never infer an original input path.

    part (a row of export_parts.for_run): publish only that page range as its own package and note.
    Each part is a complete package with its own receipt, bounded like any other.

    Directory publication retains every dependency within 64 MiB and bounded
    receipts. Compact downloads keep their independent 200-entry policy.
    ZIP is opt-in for an individual document and streams to disk.
    """
    if not HEX32.fullmatch(str(library_id)) or not HEX32.fullmatch(str(document_id)):
        raise ValueError('LIBRARY_ID_INVALID')
    if output_layout not in ('notes','flat'):raise ValueError('LIBRARY_OUTPUT_LAYOUT_INVALID')
    if output_layout=='flat' and naming=='legacy':raise ValueError('LIBRARY_OUTPUT_LAYOUT_LEGACY')
    if naming not in ('legacy','plain','brand','date'):raise ValueError('LIBRARY_NAMING_INVALID')
    if naming=='date' and not re.fullmatch(r'\d{4}-\d{2}-\d{2}',str(naming_date)):raise ValueError('LIBRARY_NAMING_DATE_INVALID')
    if not isinstance(collision_suffix,str) or (collision_suffix and not re.fullmatch(r'_[A-Za-z0-9_]{1,40}',collision_suffix)):
        raise ValueError('LIBRARY_NAMING_COLLISION_INVALID')
    source_path = _path(relative_path)
    bundles.validate_profile(profile)
    _, verified, metadata = bundles.collect(run, profile=profile, byte_budget=MAX_PACKAGE_BYTES,
                                            metadata_budget=MAX_RECEIPT_BYTES, part=part)
    part_identity = metadata.get('part')
    manifest_sha = metadata['source_manifest_sha256']
    manifest = json.loads((Path(run) / 'results/manifest.json').read_text())
    actual_source = manifest.get('source_id', '').removeprefix('sha256:')
    if not HEX64.fullmatch(actual_source):
        raise ValueError('LIBRARY_SOURCE_ID_INVALID')
    if source_sha256 is not None and source_sha256 != actual_source:
        raise ValueError('LIBRARY_SOURCE_SHA_MISMATCH')
    projected, public = note_package.project(verified, {**metadata, 'profile': profile}, policy='directory')
    note = public['reading_note']
    # NOTE.json was specific to compact bundle names; the new receipt below
    # describes the directory mapping and does not expose private local paths.
    selected = {name: data for name, data in projected.items() if name != 'NOTE.json'}
    evidence_names = {item['original']:item['output'] for item in public['asset_mapping']
                      if item['original'] in ('source-image-evidence.json','pdf-embedded-image-evidence.json')}
    if evidence_names:
        if (not isinstance(source_owner, dict) or set(source_owner) != {'queue_id','job_id'}
                or not HEX32.fullmatch(str(source_owner['queue_id']))
                or not re.fullmatch(r'(?:PDF|DOC)[0-9]{6}',str(source_owner['job_id']))):
            raise ValueError('LIBRARY_SOURCE_IMAGE_OWNER_REQUIRED')
    # Wiki links to notes stay name links; only a note published under a
    # different name (suffix or collision) is renamed. Out-of-scope notes keep
    # the name as written.
    renames = {}
    copied_notes = (metadata.get('markdown_passthrough') is True
                    and json.loads(selected['markdown-evidence.json']).get('note_wiki_links') != 'name')
    if metadata.get('markdown_passthrough') is True and naming!='legacy':
        evidence = json.loads(selected['markdown-evidence.json'])
        for path, links in evidence.get('note_links', {}).items():
            changed = {key: note_names[target] for key, target in links.items() if target in (note_names or {})
                       and posixpath.basename(key) != note_names[target] + ('.md' if PurePosixPath(key).suffix else '')}
            if changed:renames[evidence['mapping'][path]] = changed
    def projected_outputs(names, version):
        rewrite = note_package._rewrite
        if metadata.get('markdown_passthrough') is True:
            from .markdown_passthrough import rewrite as passthrough
            rewrite = lambda text, name, names: passthrough(text, name, names, renames.get(name),
                                                            copied_notes=copied_notes)
        values = {names[name]: rewrite(data.decode(), name, names).encode()
                  if (Path(name).suffix.lower() in ('.md', '.markdown')
                      if metadata.get('markdown_passthrough') is True else name.endswith('.md'))
                  else data for name, data in selected.items()}
        aliases = {item['original']:item['output'] for item in public['asset_mapping']}
        for logical,evidence_name in evidence_names.items():
            evidence = json.loads(selected[evidence_name])
            if evidence.get('source_sha256') != actual_source:
                raise ValueError('LIBRARY_SOURCE_IMAGE_SOURCE_MISMATCH')
            for asset in evidence.get('assets', []) + evidence.get('embedded_assets', []):
                compact = aliases.get(asset['image'])
                if part is not None and compact is None:
                    # A picture of another page range: it is published with that part, not here.
                    asset['portable_image'] = None
                    continue
                if compact not in names or _sha(values[names[compact]]) != asset['image_sha256']:
                    raise ValueError('LIBRARY_SOURCE_IMAGE_ASSET_MISSING_OR_CHANGED')
                asset['portable_image'] = posixpath.relpath(names[compact],posixpath.dirname(names[evidence_name]))
            original_pdf=evidence.get('original_source_pdf')
            if original_pdf:
                compact=aliases.get(original_pdf.get('path'))
                if compact not in names or _sha(values[names[compact]]) != actual_source or original_pdf.get('sha256') != actual_source:
                    raise ValueError('LIBRARY_ORIGINAL_PDF_MISSING_OR_CHANGED')
                original_pdf['portable_original_source_pdf']=posixpath.relpath(names[compact],posixpath.dirname(names[evidence_name]))
            evidence['artifact_namespace'] = 'conversion_result_logical_paths'
            evidence['portable_binding'] = {'library_id':library_id,'document_id':document_id,
                'version':version,'profile':profile,'source_sha256':actual_source,
                'source_manifest_sha256':manifest_sha,'conversion_owner':source_owner,
                'original_evidence_sha256':_sha(verified[logical]),
                'image_reference_namespace':'relative_to_this_evidence_file'}
            if output_layout!='notes':evidence['portable_binding']['output_layout']=output_layout
            if part_identity:evidence['portable_binding']['part']=part_identity
            values[names[evidence_name]] = _json(evidence)
        return values
    fingerprint_payload={'files': [(n, _sha(b)) for n, b in sorted(selected.items())],
                         'manifest': manifest_sha, 'profile': profile,
                         'relative_path': relative_path, 'document_id': document_id}
    # Preserve every historical notes package identity; only the new layout
    # adds a dimension to its package fingerprint and immutable receipt.
    if output_layout!='notes':fingerprint_payload['output_layout']=output_layout
    if part_identity:fingerprint_payload['part']=part_identity
    if renames:fingerprint_payload['note_renames']=renames
    if naming!='legacy':fingerprint_payload.update(naming=naming,naming_date=naming_date if naming=='date' else None,
                                                   collision_suffix=collision_suffix)
    if naming!='legacy':
        args=(selected,note,source_path,library_id,document_id,'0'*64,0,naming,naming_date,collision_suffix)
        if _output_names(*args,output_layout=output_layout,part=part)[2]!=_output_names(*args,preserve_long_names=False,output_layout=output_layout,part=part)[2]:
            # Only altered long-name layouts get a new receipt identity. Short
            # existing packages retain their fingerprints and are reused.
            fingerprint_payload['filename_policy']='utf8-component-255-v1'
    fingerprint = _sha(_json(fingerprint_payload))
    folder = '/'.join(_component(x) for x in source_path.parts[:-1])
    suffix = source_path.suffix.lower().lstrip('.') or 'file'
    stem = _component(source_path.stem)
    # All stems include format + full stable document ID, avoiding case/NFC and
    # same-stem collisions without renaming earlier published notes.
    basename = stem + '--' + _component(suffix, 24) + '--' + document_id
    parents = library_id + ('/' + folder if folder else '')
    destination = Path(destination).absolute()
    fd = directory_fd(destination, create=True)
    try:
        for attempt in range(1000):
            note_path,asset_root,names,version=_output_names(selected,note,source_path,library_id,document_id,
                fingerprint,attempt,naming,naming_date,collision_suffix,output_layout=output_layout,part=part)
            receipt_path = asset_root + '/EXPORT.json'
            outputs = projected_outputs(names,version)
            expected_files = [{'path': name, 'sha256': _sha(data), 'bytes': len(data)}
                              for name, data in sorted(outputs.items())]
            identity = {'library_id': library_id, 'document_id': document_id, 'profile': profile,
                        'relative_path': relative_path, 'source_sha256': actual_source,
                        'source_manifest_sha256': manifest_sha, 'version': version,
                        'note_path': note_path, 'asset_root': asset_root, 'receipt_path': receipt_path,
                        'download': {'md_path': note_path, 'zip_path': None},
                        'quality': metadata.get('quality', {}), 'quality_approved': False}
            if output_layout!='notes':identity['output_layout']=output_layout
            if part_identity:identity['part']=part_identity
            mapping = [{'original': name, 'output': names[name], 'sha256': _sha(outputs[names[name]])}
                       for name in sorted(selected)]
            _directory_bounds(expected_files, {**identity, 'schema':SCHEMA, 'status':'exported',
                                             'source_preserved':True, 'files':expected_files, 'mapping':mapping,
                                             'package_sha256':fingerprint, 'generation':generation})
            old = _existing(destination, receipt_path, fingerprint, expected_files, identity)
            recovered = False
            if old is None:
                recovery_identity = {**identity, 'status': 'exported', 'source_preserved': True, 'mapping': mapping}
                old = _recover_completed(fd, destination, asset_root, receipt_path, fingerprint,
                                         expected_files, recovery_identity, run)
                recovered = isinstance(old, dict)
            if isinstance(old, dict):
                _root_unchanged(fd, destination)
                if core.digest(Path(run) / 'results/manifest.json') != manifest_sha:
                    raise ValueError('LIBRARY_RESULT_CHANGED')
                if include_zip:
                    old['download']['zip_path'] = archive_document(destination, old)
                return {**old, 'status': 'reused', 'generation': generation, **({'recovered': True} if recovered else {})}
            if naming!='legacy' and old is None:
                # A prior different package/user file is preserved. No assets are
                # written until every planned published path is available.
                occupied=False
                for planned in names.values():
                    try:
                        with _reader(destination,planned,MAX_PACKAGE_BYTES):occupied=True
                    except FileNotFoundError:continue
                    except (OSError,ValueError):occupied=True
                    if occupied:break
                if occupied:continue
            # Reserve each version exclusively; edited/incomplete prior versions
            # remain intact, and competing workers move to the next version.
            reserve_fd, reserve_name = _parent(fd, asset_root + '/RESERVED.json')
            try:
                if old is False:
                    continue
                reservation = os.open(reserve_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                      0o600, dir_fd=reserve_fd)
                with os.fdopen(reservation, 'wb') as handle:
                    handle.write(_json({'status': 'preparing', 'package_sha256': fingerprint}))
                    handle.flush(); os.fsync(handle.fileno())
                break
            except FileExistsError:
                continue
            finally:
                os.close(reserve_fd)
        else:
            raise ValueError('LIBRARY_VERSION_LIMIT')
        # Keep the exact mapping used for this reserved attempt.
        # Existing parser-aware rewrite supports Markdown, references and HTML;
        # links between the two output trees are deliberately relative.
        outputs = projected_outputs(names,version)
        if sum(map(len, outputs.values())) > MAX_PACKAGE_BYTES:
            raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        mapping = [{'original': name, 'output': names[name], 'sha256': _sha(outputs[names[name]])}
                   for name in sorted(selected)]
        files = [{'path': name, 'sha256': _sha(data), 'bytes': len(data)}
                 for name, data in sorted(outputs.items())]
        receipt = {'schema': SCHEMA, 'status': 'exported', 'profile': profile,
                   'library_id': library_id, 'document_id': document_id,
                   'generation': generation, 'relative_path': relative_path,
                   'source_sha256': actual_source, 'source_manifest_sha256': manifest_sha,
                   'package_sha256': fingerprint, 'version': version, 'note_path': note_path,
                   'asset_root': asset_root, 'receipt_path': receipt_path, 'files': files,
                   'mapping': mapping, 'quality': metadata.get('quality', {}),
                   'quality_approved': False, 'source_preserved': True,
                   'download': {'md_path': note_path, 'zip_path': None}}
        if output_layout!='notes':receipt['output_layout']=output_layout
        if part_identity:receipt['part']=part_identity
        _directory_bounds(files, receipt)
        stage = asset_root + '/보존작업/' + uuid.uuid4().hex
        for index, (name, data) in enumerate(sorted(outputs.items())):
            write_file(fd, stage + '/' + str(index), data)
        write_file(fd, stage + '/receipt', _json(receipt))
        _root_unchanged(fd, destination)
        if core.digest(Path(run) / 'results/manifest.json') != manifest_sha:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        # Validate durable staging before any normal note is visible.
        for index, (_, data) in enumerate(sorted(outputs.items())):
            if _fingerprint_file(destination, stage + '/' + str(index)) != {'sha256':_sha(data), 'bytes':len(data)}:
                raise ValueError('LIBRARY_STAGING_SHA_MISMATCH')
        # Publish dependencies before the note, then the completion receipt.
        indexed = list(enumerate(sorted(outputs.items())))
        for index, (name, data) in sorted(indexed, key=lambda x: x[1][0] == note_path):
            _publish(fd, stage + '/' + str(index), name)
            if _fingerprint_file(destination, name) != {'sha256':_sha(data), 'bytes':len(data)}:
                raise ValueError('LIBRARY_PUBLISHED_SHA_MISMATCH')
        _publish(fd, stage + '/receipt', receipt_path)
        _root_unchanged(fd, destination)
        if include_zip:
            receipt['download']['zip_path'] = archive_document(destination, receipt)
        return receipt
    finally:
        os.close(fd)


PARTS_MARKER = 'output-parts.json'
# A part's own failure (one page too heavy, too many parts) is that document's failure, like the package limit.
PART_FAILURES = ('LIBRARY_OUTPUT_PAGE_LIMIT', 'LIBRARY_OUTPUT_PART_LIMIT', 'LIBRARY_OUTPUT_PART_UNSUPPORTED')


def allow_parts(queue):
    """Let this queue publish a document that exceeds the package limit as several page-range notes."""
    core.write_new(core.safe_path(Path(queue) / PARTS_MARKER, Path(queue)),
                   {'schema': 'omniforge.library-output-parts.v1', 'allowed': True})


def parts_allowed(queue):
    try:
        data = json.loads(core.safe_path(Path(queue) / PARTS_MARKER, Path(queue)).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get('allowed') is True


def export_in_parts(run, destination, **options):
    """export_document; a result over the package limit is published as one package per page range.

    Every part is an ordinary, separately bounded package with its own note and durable receipt.
    Returns the first part's receipt; 'parts' names the other parts' receipts (path and SHA-256 of
    the receipt file), so a reader authorises them through the one pinned receipt.
    """
    try:
        return export_document(run, destination, **options)
    except Exception as exc:
        # The publish-isolation wrapper reports the child's failure as RuntimeError with the same code.
        if str(exc) != 'LIBRARY_OUTPUT_PACKAGE_LIMIT' or options.get('naming', 'legacy') == 'legacy':
            raise
        from . import export_parts
        planned = export_parts.for_run(run, profile=options.get('profile', 'obsidian'), budget=MAX_PACKAGE_BYTES)
        if planned is None:
            raise
    receipts = [export_document(run, destination, **{**options, 'include_zip': False}, part=part) for part in planned]
    first = dict(receipts[0])
    first['parts'] = []
    for receipt in receipts[1:]:
        stored = read_file(Path(destination).absolute(), receipt['receipt_path'], MAX_RECEIPT_BYTES)
        first['parts'].append({**receipt['part'], 'note_path': receipt['note_path'],
                               'receipt_path': receipt['receipt_path'], 'receipt_sha256': _sha(stored)})
    return first


def part_receipt(destination, row, first):
    """The receipt of one later part, read back from its durable file and bound to the first part's receipt."""
    stored = read_file(Path(destination).absolute(), row['receipt_path'], MAX_RECEIPT_BYTES)
    if _sha(stored) != row.get('receipt_sha256'):
        raise ValueError('LIBRARY_EXPORT_PART_CHANGED')
    receipt = library_receipt.expand(json.loads(stored))
    expected = {key: row.get(key) for key in ('index', 'count', 'first_page', 'last_page')}
    if (receipt.get('schema') != SCHEMA or receipt.get('part') != expected or receipt.get('note_path') != row.get('note_path')
            or any(receipt.get(key) != first.get(key) for key in
                   ('library_id', 'document_id', 'source_sha256', 'source_manifest_sha256', 'relative_path', 'profile'))
            or receipt['part']['count'] != (first.get('part') or {}).get('count')):
        raise ValueError('LIBRARY_EXPORT_PART_CHANGED')
    return receipt


def archive_document(destination, receipt):
    """Bounded selected-document ZIP; no whole-library bytes dictionary/ZIP."""
    receipt=library_receipt.expand(receipt)
    if receipt.get('schema') != SCHEMA or not HEX32.fullmatch(str(receipt.get('document_id'))):
        raise ValueError('LIBRARY_RECEIPT_INVALID')
    files = receipt.get('files', [])
    _directory_bounds(files, receipt)
    name = '다운로드/' + receipt['document_id'] + '--' + receipt['version'] + '.zip'
    fd = directory_fd(destination)
    stage = receipt['asset_root'] + '/보존작업/' + uuid.uuid4().hex + '/download.zip'
    out_fd, leaf = _parent(fd, stage)
    try:
        archive_fd = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=out_fd)
        with os.fdopen(archive_fd, 'wb') as handle:
            with zipfile.ZipFile(handle, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
                for item in files:
                    entry = zipfile.ZipInfo(item['path'], date_time=(1980, 1, 1, 0, 0, 0))
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    entry.external_attr = 0o600 << 16
                    with zipped.open(entry, 'w') as member:
                        _verify_file(destination, item, sink=member)
            handle.flush(); os.fsync(handle.fileno())
        _root_unchanged(fd, destination)
        try:
            _publish(fd, stage, name)
        except FileExistsError:
            if _fingerprint_file(destination, name, MAX_PACKAGE_BYTES + MAX_RECEIPT_BYTES) != _fingerprint_file(destination, stage, MAX_PACKAGE_BYTES + MAX_RECEIPT_BYTES):
                raise ValueError('LIBRARY_ARCHIVE_CHANGED')
        return name
    finally:
        os.close(out_fd)
        os.close(fd)


def download_receipt(destination, receipt):
    """Publish a separate, deterministic SHA-pinned selected-download receipt.

    The caller must pin the original export receipt in its trusted library job.
    This function rechecks those expected file hashes, not mutable current bytes
    as an authority. Existing EXPORT.json and notes are never updated.
    """
    receipt=library_receipt.expand(receipt)
    archive = archive_document(destination, receipt)
    archive_info = _fingerprint_file(destination, archive, MAX_PACKAGE_BYTES + MAX_RECEIPT_BYTES)
    note = next((item for item in receipt['files'] if item['path'] == receipt['note_path']), None)
    if note is None:
        raise ValueError('LIBRARY_READING_NOTE_MISSING')
    payload = {'schema': 'omniforge.library-download.v1',
               **{key: receipt[key] for key in ('library_id', 'document_id', 'source_sha256',
                   'source_manifest_sha256', 'package_sha256')},
               'markdown': dict(note),
               'archive': {'path': archive, **archive_info},
               'quality_approved': False}
    payload['artifact_pin_sha256'] = _sha(_json(payload))
    name = archive.removesuffix('.zip') + '.json'
    payload['receipt_path'] = name
    data = _json(payload)
    fd = directory_fd(destination)
    try:
        stage = receipt['asset_root'] + '/보존작업/' + uuid.uuid4().hex + '/download-receipt.json'
        write_file(fd, stage, data)
        _root_unchanged(fd, destination)
        try:
            _publish(fd, stage, name)
        except FileExistsError:
            if read_file(destination, name, 1024 * 1024) != data:
                raise ValueError('LIBRARY_DOWNLOAD_RECEIPT_CHANGED')
        return payload
    finally:
        os.close(fd)
