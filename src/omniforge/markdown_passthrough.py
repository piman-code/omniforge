"""Local Markdown preservation with a bounded, pinned dependency graph.

No document markup or remote URL is executed. Only parser-confirmed links,
wiki targets and HTML attributes outside code are relocated; source bytes are
retained independently from the portable reading copy. A [[wiki]] link to
another note stays a name link: the note is neither copied nor relocated, and
only its resolved vault path is recorded so publication can follow renames.
"""
from __future__ import annotations
import html
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from . import convert as core

SCHEMA='omniforge.markdown-passthrough.v1'
MAX_FILES=512
MAX_BYTES=64*1024*1024
MD_EXTENSIONS={'.md','.markdown'}

class NoteLink(str):
    """A renamed note target; non-embed wiki links keep their old text as alias."""

def _note(name):return Path(name).suffix.lower() in MD_EXTENSIONS

def _text(data):
    try:text=data.decode('utf-8')
    except UnicodeError:raise ValueError('MD_SOURCE_ENCODING_INVALID') from None
    # Converted notes keep stray NUL characters in table cells: ordinary text here, not a failure.
    return text

def _code_ranges(text):
    from markdown_it import MarkdownIt
    offsets=[0]
    for line in text.splitlines(keepends=True):offsets.append(offsets[-1]+len(line))
    spans=[]
    for token in MarkdownIt('commonmark',{'html':True}).parse(text):
        if token.type in {'fence','code_block'} and token.map:
            spans.append((offsets[token.map[0]],offsets[min(token.map[1],len(offsets)-1)]))
    spans.extend(m.span() for m in re.finditer(r'(`+)(?!`)[\s\S]*?(?<!`)\1(?!`)',text))
    spans.extend(m.span() for m in re.finditer(r'<!--[\s\S]*?-->',text))
    spans.extend(m.span() for m in re.finditer(r'<(?:pre|code)\b[^>]*>[\s\S]*?</(?:pre|code)\s*>',text,re.I))
    return spans

def transform(text, destination):
    from .markdown_links import transform as commonmark
    text,_=commonmark(text,destination)
    code=_code_ranges(text);edits=[]
    def allowed(a,b):return not any(a<q and p<b for p,q in code)
    for hit in re.finditer(r'!?\[\[([^\]\r\n]+)\]\]',text):
        if not allowed(*hit.span()) or (len(text[:hit.start()])-len(text[:hit.start()].rstrip('\\')))%2:continue
        inner=hit.group(1);target,sep,alias=inner.partition('|')
        changed=destination(target, wiki=True)
        if changed!=target:
            shown=sep+alias if sep else '|'+target if isinstance(changed,NoteLink) and not hit.group().startswith('!') else ''
            edits.append((hit.start(1),hit.end(1),changed+shown))
    # Attribute spans are replaced in the original source, preserving tag/text.
    for tag in re.finditer(r'<[A-Za-z][^<>]*>',text):
        if not allowed(*tag.span()):continue
        if re.search(r'\bsrcset\s*=',tag.group(),re.I):raise ValueError('MD_SOURCE_LINK_UNSUPPORTED')
        for attr in re.finditer(r"\b(?:src|href)\s*=\s*(?:([\"'])(.*?)\1|([^\s>]+))",tag.group(),re.I):
            group=2 if attr.group(1) else 3
            a=tag.start()+attr.start(group);b=tag.start()+attr.end(group)
            original=attr.group(group);changed=destination(html.unescape(original))
            if changed!=html.unescape(original):edits.append((a,b,html.escape(changed,quote=True)))
    for a,b,value in sorted(edits,reverse=True):text=text[:a]+value+text[b:]
    return text

def _local(value):
    url=urlsplit(value)
    if url.scheme or url.netloc:
        if url.scheme.lower()=='file':raise ValueError('MD_SOURCE_LINK_OUTSIDE_ROOT')
        return None
    if not url.path:return None
    path=unquote(url.path)
    if path.startswith('/') or '\\' in path or any(ord(c)<32 for c in path):raise ValueError('MD_SOURCE_LINK_UNSUPPORTED')
    return url,path

def _target(current,value,wiki=False,known=None):
    parsed=_local(value)
    if parsed is None:return None
    url,path=parsed;name=posixpath.normpath(posixpath.join(posixpath.dirname(current),path))
    if name=='..' or name.startswith('../'):raise ValueError('MD_SOURCE_LINK_OUTSIDE_ROOT')
    if wiki:
        known=set(known or ())
        def choices(value):return [value] if Path(value).suffix else [value+'.md',value+'.markdown']
        candidates=choices(name)
        if not path.startswith(('./','../')):
            if '/' in path:candidates=choices(path)
            else:candidates+=choices(path)
        for candidate in candidates:
            if candidate in known:return candidate,url
        if '/' not in path and not path.startswith('.'):
            found=[n for n in known if (Path(n).name==path if Path(path).suffix else Path(n).stem==path and Path(n).suffix.lower() in MD_EXTENSIONS)]
            if len(found)>1:
                # Same-name notes stay a name link for Obsidian to resolve; attachments must be unique.
                if all(_note(n) for n in found):return None
                raise ValueError('MD_SOURCE_LINK_AMBIGUOUS')
            if len(found)==1:return found[0],url
        # A [[note]] with no such file is an ordinary unresolved link in Obsidian: kept as written, not a failure.
        return None
    return name,url


def _read(root,name,limit):
    from .markdown_privacy import read_file,PrivacyError
    try:return read_file(root,name,limit)
    except PrivacyError as exc:
        code=str(exc)
        if 'LIMIT' in code:raise ValueError('MD_SOURCE_GRAPH_LIMIT') from None
        if 'CHANGED' in code:raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED') from None
        raise ValueError('MD_SOURCE_LINK_UNSUPPORTED') from None
    except OSError:raise ValueError('MD_SOURCE_LINK_MISSING') from None


def rewrite(text,current,names,renames=None,*,copied_notes=False):
    """Relocate portable links without adding headers, footers or wrappers.

    Wiki links to notes are kept by name; ``renames`` maps a link's path text
    to the published name of that note when the two differ. ``copied_notes``
    publishes older results whose linked notes were copied as dependencies."""
    def destination(value,wiki=False):
        if wiki and renames:
            parsed=_local(value)
            if parsed and unquote(parsed[0].path) in renames:
                url,path=parsed;renamed=renames[path]
                base=renamed+'.md' if Path(path).suffix else renamed
                changed=posixpath.join(posixpath.dirname(path),base)
                if changed!=path:return NoteLink(urlunsplit(('','',changed,url.query,url.fragment)))
        target=_target(current,value,wiki,names)
        if target is None:return value
        name,url=target
        if wiki and _note(name) and not copied_notes:return value
        if name not in names:raise ValueError('MD_SOURCE_LINK_MISSING')
        relative=posixpath.relpath(names[name],posixpath.dirname(names[current]))
        from .link_paths import destination as link_destination
        path=relative if wiki else link_destination(relative,safe='/._-~')
        return urlunsplit(('', '',path,url.query,url.fragment))
    return transform(text,destination)

def inventory(source,source_root=None):
    source=Path(source).absolute();root=Path(source_root or source.parent).absolute()
    # safe_path checks scope and every component's symlink status.
    source=core.safe_path(source,root)
    main=source.relative_to(root).as_posix();pending=[main];records={};total=0;known=None;note_links={}
    def wiki_files():
        nonlocal known
        if known is None:
            known=set();seen=0
            for directory,dirs,files in os.walk(root,followlinks=False):
                dirs[:]=[d for d in dirs if not d.startswith('.') and not (Path(directory)/d).is_symlink()]
                for filename in files:
                    seen+=1
                    if seen>50000:raise ValueError('MD_SOURCE_GRAPH_LIMIT')
                    path=Path(directory)/filename
                    if not path.is_symlink():known.add(path.relative_to(root).as_posix())
        return known
    while pending:
        name=pending.pop()
        if name in records:continue
        path=root/name
        try:
            if any(p.is_symlink() for p in (path,*path.parents)):raise ValueError('MD_SOURCE_LINK_SYMLINK')
            path=core.safe_path(path,root)
            if not path.is_file():raise ValueError('MD_SOURCE_LINK_MISSING')
            if len(records)>=MAX_FILES:raise ValueError('MD_SOURCE_GRAPH_LIMIT')
            data=_read(root,name,MAX_BYTES-total);total+=len(data)
        except OSError:raise ValueError('MD_SOURCE_LINK_MISSING') from None
        record={'path':name,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'markdown':path.suffix.lower() in MD_EXTENSIONS}
        records[name]=record
        if record['markdown']:
            def discover(value,wiki=False):
                target=_target(name,value,wiki,wiki_files() if wiki else None)
                if target is None:return value
                if wiki and _note(target[0]):note_links.setdefault(name,{})[unquote(target[1].path)]=target[0]
                else:pending.append(target[0])
                return value
            transform(_text(data),discover)
    entries=[records[n] for n in sorted(records)]
    # Graphs without note links keep their historical signature.
    pinned={'files':entries,'note_links':note_links} if note_links else entries
    signature=hashlib.sha256(json.dumps(pinned,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'schema':SCHEMA,'main':main,'files':entries,'sha256':signature,'bytes':total,**({'note_links':note_links} if note_links else {})}

def preserve(copy,output,source,source_root,expected_graph):
    source=Path(source);output=Path(output);root=Path(source_root)
    graph=inventory(source,root)
    if graph['sha256']!=expected_graph:raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED')
    if core.digest(copy)!=next(r['sha256'] for r in graph['files'] if r['path']==graph['main']):raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED')
    names={r['path']:('source.md' if r['path']==graph['main'] else 'markdown-assets/'+hashlib.sha256(r['path'].encode()).hexdigest()[:24]+Path(r['path']).suffix.lower()) for r in graph['files']}
    for record in graph['files']:
        data=_read(root,record['path'],record['bytes'])
        if hashlib.sha256(data).hexdigest()!=record['sha256']:raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED')
        portable=rewrite(_text(data),record['path'],names).encode() if record['markdown'] else data
        destination=output/names[record['path']];destination.parent.mkdir(parents=True,exist_ok=True)
        core.write_new(destination,portable)
    core.write_new(output/'original.md.txt',_read(Path(copy).parent,Path(copy).name,MAX_BYTES))
    # Local filenames are expected document content; no absolute source roots.
    core.write_new(output/'markdown-evidence.json',{**graph,'mapping':names,'note_wiki_links':'name','source_bytes_preserved':True,'markup_wrapped':False,'external_fetches':False})
    core.write_new(output/'source.json',{'engine':'local-md','format':'md','blocks':[],
        'adapter_metadata':{'actual_engine':'local-md','adapter':'markdown-passthrough','ocr_used':False,'intermediate_conversion':False,
            'original_asset':'original.md.txt','source_evidence':'markdown-evidence.json','support_limits':{'content':'original Markdown syntax preserved; only local link destinations relocated; note wiki links kept by name','references':'bounded selected-root dependency graph; no remote fetch'}}})
    if inventory(source,root)['sha256']!=expected_graph:raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED')
