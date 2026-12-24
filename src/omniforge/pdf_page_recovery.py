"""All-or-nothing ODL retry on verified single-page working PDF copies.

This is the same installed parser, sequentially invoked with the same heap and
RSS guard. No substitute text, partial successful export, or source rewrite.
"""
import copy
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import quote, unquote, urlsplit

from .quality import PAGE_PATTERN, markdown_body

VERSION = 'odl-single-page-all-or-nothing-v1'
MAX_COPY_BYTES = 64 * 1024**2
MAX_OUTPUT_BYTES = 64 * 1024**2
MAX_OUTPUT_FILES = 200
MAX_NODES = 100000


def jvm_memory_exhausted(stderr):
    with Path(stderr).open('rb') as f:
        return b'java.lang.OutOfMemoryError: Java heap space' in f.read(128 * 1024)


def _mask_inert_markup(markdown):
    """Preserve HTML pre/code and comments while inspecting active markup."""
    from html.parser import HTMLParser
    from . import obsidian_export, bundles
    offsets=[0]+[m.end() for m in re.finditer(r'\n',markdown)]
    ranges=[]
    class Inert(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.stack=[];self.start=None
        def source_offset(self):
            line,column=self.getpos()
            return offsets[line-1]+column
        def handle_starttag(self,tag,attrs):
            # Raw HTML images/anchors inside pre/code can still render active
            # in a browser. Only entity-escaped code examples are inert.
            if self.stack and (tag=='img' or tag=='a' and any(k=='href' for k,v in attrs)):
                raise ValueError('PAGE_RECOVERY_ACTIVE_ASSET_INSIDE_CODE')
            if tag in ('pre','code'):
                if not self.stack:self.start=self.source_offset()
                self.stack.append(tag)
        def handle_endtag(self,tag):
            if tag in self.stack:
                del self.stack[len(self.stack)-1-self.stack[::-1].index(tag):]
                if not self.stack:
                    start=self.source_offset();end=markdown.find('>',start)
                    ranges.append((self.start,len(markdown) if end<0 else end+1))
                    self.start=None
        def handle_comment(self,data):
            if not self.stack:
                start=self.source_offset();end=markdown.find('-->',start)
                ranges.append((start,len(markdown) if end<0 else end+3))
    parser=Inert();parser.feed(obsidian_export.visible_markup(markdown));parser.close()
    if parser.stack:ranges.append((parser.start,len(markdown)))
    offset=0
    for code,part in obsidian_export.segments(markdown):
        if code:ranges.append((offset,offset+len(part)))
        offset+=len(part)
    for match in bundles.INLINE_IMAGE.finditer(markdown):
        if obsidian_export._escaped(markdown,match.start()):
            ranges.append((match.start(),match.end()))
    marker='PAGE_RECOVERY_INERT_TOKEN'
    while marker in markdown:marker+='X'
    originals=[];pieces=[];cursor=0
    for start,end in sorted(ranges):
        if start<cursor:continue
        pieces.append(markdown[cursor:start]);originals.append(markdown[start:end])
        pieces.append(marker+str(len(originals)-1)+'END'+('\n'*(markdown[start:end].count('\n'))))
        cursor=end
    pieces.append(markdown[cursor:]);masked=''.join(pieces)
    return masked, originals, marker


def rewrite_page_assets(markdown, asset):
    """Rewrite verified active links, including Markdown images in HTML tables.

    Markdown code, HTML pre/code and comments remain byte-exact examples.
    External destinations are held; this recovery path never fetches them.
    """
    from . import bundles, note_package, obsidian_export
    from .markdown_privacy import references
    masked, originals, marker = _mask_inert_markup(markdown)
    def active_references(value):
        # MarkdownIt deliberately leaves Markdown syntax in HTML blocks inert.
        # ODL emits it there; the portable-image parser discovers those exact
        # destinations so the raw-preserving rewriter can namespace them too.
        return set(references(value)) | set(bundles.image_references(value))
    names={'page.md':'page.md'}
    for reference in sorted(active_references(masked)):
        if reference.startswith('#'):continue
        parsed=urlsplit(reference)
        if parsed.scheme or parsed.netloc:
            raise ValueError('PAGE_RECOVERY_ASSET_INVALID')
        try:target=note_package._target('page.md',reference)
        except ValueError:raise ValueError('PAGE_RECOVERY_ASSET_INVALID') from None
        if target is None:raise ValueError('PAGE_RECOVERY_ASSET_INVALID')
        names[target]=asset(target)
    # The generic link rewriter conservatively holds labels with an escaped
    # closing bracket. The image parser has already proved the exact image
    # boundary, so replace only its destination span, keeping alt bytes exact.
    rewritten_parts=[]
    for code,part in obsidian_export.segments(masked):
        if code:rewritten_parts.append(part);continue
        patches=[]
        for match in bundles.INLINE_IMAGE.finditer(obsidian_export.visible_markup(part)):
            group=1 if match.group(1) is not None else 2
            reference=match.group(group)
            if reference.startswith('#'):continue
            target=note_package._target('page.md',reference)
            if target not in names:raise ValueError('PAGE_RECOVERY_ASSET_REWRITE_UNVERIFIED')
            fragment=urlsplit(reference).fragment
            from .link_paths import destination as link_destination
            destination=link_destination(names[target])+('#'+fragment if fragment else '')
            patches.append((match.start(group),match.end(group),destination))
        for start,end,destination in reversed(patches):
            part=part[:start]+destination+part[end:]
        rewritten_parts.append(part)
    rewritten=note_package._rewrite(''.join(rewritten_parts),'page.md',names)
    # A quoted/escaped or unsupported attribute form must never leave an
    # active reference pointing at the removed per-page output namespace.
    for reference in sorted(active_references(rewritten)):
        if reference.startswith('#'):continue
        try:target=note_package._target('page.md',reference)
        except ValueError:raise ValueError('PAGE_RECOVERY_ASSET_INVALID') from None
        if target not in set(names.values())-{'page.md'}:
            raise ValueError('PAGE_RECOVERY_ASSET_REWRITE_UNVERIFIED')
    for index,original in enumerate(originals):
        token=marker+str(index)+'END'+('\n'*original.count('\n'))
        if rewritten.count(token)!=1:raise ValueError('PAGE_RECOVERY_INERT_REWRITE_INVALID')
        rewritten=rewritten.replace(token,original,1)
    return rewritten


def merge_pages(parts, payload, source_sha256, source_index, source_index_sha256):
    """Validate each raw page before deriving new IDs and asset namespaces."""
    from . import convert as core
    if not re.fullmatch(r'[a-f0-9]{64}',source_sha256) or not re.fullmatch(r'[a-f0-9]{64}',source_index_sha256):
        raise ValueError('PAGE_RECOVERY_SOURCE_INVALID')
    source_index=Path(source_index)
    if core.digest(source_index)!=source_index_sha256:raise ValueError('PAGE_RECOVERY_INDEX_CHANGED')
    index=json.loads(source_index.read_text())
    count=index.get('page_count');entries=index.get('entries')
    if (index.get('version')!=VERSION or index.get('source_sha256')!=source_sha256 or
        type(count) is not int or count<1 or not isinstance(entries,list) or len(entries)!=count or
        [p.get('original_page') for p in entries]!=list(range(1,count+1))):
        raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
    source_copy=core.safe_path(Path(index['source_copy']),source_index.parent.parent)
    if core.digest(source_copy)!=source_sha256:raise ValueError('PAGE_RECOVERY_COPY_CHANGED')
    if index.get('helper_sha256')!=core.digest(Path(__file__)) or index.get('jvm_options')!=list(core.JVM_OPTIONS):
        raise ValueError('PAGE_RECOVERY_IMPLEMENTATION_CHANGED')
    if not parts or len(parts)!=count or [p.get('original_page') for p in parts] != list(range(1,count+1)):
        raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
    payload=Path(payload)
    combined=None;blocks=[];provenance=[];next_id=0;total_bytes=0;total_files=0;nodes=0
    for part,entry in zip(parts,entries):
        if any(part.get(k)!=v for k,v in entry.items()):raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
        number=part['original_page'];root=core.safe_path(Path(part['output']),source_index.parent)
        if root!=source_index.parent/f'page-{number:06d}/output':raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
        if part.get('source_sha256')!=source_sha256 or part.get('source_index_sha256')!=source_index_sha256:
            raise ValueError('PAGE_RECOVERY_SOURCE_INVALID')
        command_path=core.safe_path(root.parent/'command.json',source_index.parent)
        if core.digest(command_path)!=part['command_sha256']:raise ValueError('PAGE_RECOVERY_COMMAND_CHANGED')
        command=json.loads(command_path.read_text())
        if command.get('recovery_version')!=VERSION or command.get('helper_sha256')!=index['helper_sha256'] or command.get('source_index_sha256')!=source_index_sha256:
            raise ValueError('PAGE_RECOVERY_COMMAND_CHANGED')
        copy_path=core.safe_path(Path(part['copy']),source_index.parent)
        if core.digest(copy_path)!=part['copy_sha256']:
            raise ValueError('PAGE_RECOVERY_COPY_CHANGED')
        raw_md=core.safe_path(root/'page.md',root);raw_json=core.safe_path(root/'page.json',root)
        md_bytes=raw_md.read_bytes();json_bytes=raw_json.read_bytes()
        if hashlib.sha256(md_bytes).hexdigest()!=part['markdown_sha256'] or hashlib.sha256(json_bytes).hexdigest()!=part['json_sha256']:
            raise ValueError('PAGE_RECOVERY_OUTPUT_CHANGED')
        markdown=md_bytes.decode('utf-8');document=json.loads(json_bytes)
        if not isinstance(document,dict) or document.get('number of pages')!=1 or not isinstance(document.get('kids'),list):
            raise ValueError('PAGE_RECOVERY_PAGE_INVALID')
        if [int(m.group(1)) for m in PAGE_PATTERN.finditer(markdown)]!=[1]:
            raise ValueError('PAGE_RECOVERY_PAGE_INVALID')
        if part.get('source_text_present') and not markdown_body(markdown).strip():
            raise ValueError('PAGE_RECOVERY_PAGE_INVALID')
        assets={};files=[]
        for path in sorted(root.rglob('*')):
            core.safe_path(path,root)
            if path.is_file() and path not in (raw_md,raw_json):
                relative=path.relative_to(root).as_posix()
                if not path.stat().st_size:raise ValueError('PAGE_RECOVERY_ASSET_INVALID')
                files.append((path,relative))
        observed_assets={rel:core.digest(path) for path,rel in files}
        if observed_assets!=part.get('asset_sha256',{}):raise ValueError('PAGE_RECOVERY_ASSET_CHANGED')
        def asset(value):
            if not isinstance(value,str):raise ValueError('PAGE_RECOVERY_ASSET_INVALID')
            parsed=urlsplit(value.strip().strip('<>'));rel=unquote(parsed.path)
            path=Path(rel)
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or not rel or path.is_absolute() or '..' in path.parts:
                raise ValueError('PAGE_RECOVERY_ASSET_INVALID')
            source=core.safe_path(root/path,root)
            if not source.is_file() or rel not in observed_assets:raise ValueError('PAGE_RECOVERY_ASSET_MISSING')
            mapped=f'pages/page-{number:06d}/'+rel
            assets[rel]=mapped
            return mapped
        id_map={}
        def visit(value,depth=0):
            nonlocal next_id,nodes
            if depth>128:raise ValueError('PAGE_RECOVERY_STRUCTURE_LIMIT')
            if isinstance(value,dict):
                nodes+=1
                if nodes>MAX_NODES:raise ValueError('PAGE_RECOVERY_STRUCTURE_LIMIT')
                if 'page number' in value:
                    page=value['page number']
                    if type(page) is not int or page!=1:raise ValueError('PAGE_RECOVERY_PAGE_INVALID')
                    value['page number']=number
                if 'id' in value:
                    original=value['id']
                    if type(original) is not int or original<0 or original in id_map:
                        raise ValueError('PAGE_RECOVERY_ID_INVALID')
                    id_map[original]=next_id;value['id']=next_id;next_id+=1
                if value.get('type')=='image':value['source']=asset(value.get('source'))
                for v in value.values():visit(v,depth+1)
            elif isinstance(value,list):
                for v in value:visit(v,depth+1)
        derived=copy.deepcopy(document)
        visit(derived['kids'])
        if combined is None:combined={k:v for k,v in derived.items() if k!='kids'};combined['kids']=[]
        combined['kids'].extend(derived['kids'])
        markdown=rewrite_page_assets(markdown,asset)
        markdown=PAGE_PATTERN.sub(f'<!-- page: {number} -->',markdown)
        for path,relative in files:
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=observed_assets[relative]:raise ValueError('PAGE_RECOVERY_ASSET_CHANGED')
            total_files+=1;total_bytes+=len(data)
            if total_files>MAX_OUTPUT_FILES or total_bytes>MAX_OUTPUT_BYTES:raise ValueError('PAGE_RECOVERY_PACKAGE_LIMIT')
            dest=payload/f'pages/page-{number:06d}'/relative
            dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            core.write_new(dest,data)
        blocks.append(markdown)
        provenance.append({'original_page':number,'copy_sha256':part['copy_sha256'],
            'source_page_text_sha256':part['source_page_text_sha256'],
            'markdown_sha256':part['markdown_sha256'],'json_sha256':part['json_sha256'],
            'asset_sha256':observed_assets,'asset_map':assets,
            'id_map':[{'original_id':old,'derived_id':new} for old,new in id_map.items()],
            'command_sha256':part['command_sha256']})
    combined['file name']='source.pdf';combined['number of pages']=len(parts)
    report={'schema':'omniforge.pdf-page-recovery.v1','version':VERSION,'status':'all_pages_validated',
        'source_sha256':source_sha256,'source_index_sha256':source_index_sha256,'pages':provenance,
        'parser':'existing OpenDataLoader PDF','same_heap_and_rss_guards':True,
        'cross_page_relationships':'not_verified','quality_approved':False}
    return '\n\n'.join(blocks),combined,report


def recover(source,run,command,env,timeout,source_sha256,pages,*,cancelled=None,lock_fd=None):
    """Return a new staging payload only if every page parses and validates."""
    from . import convert as core
    from .process import Cancelled,run_process
    import pymupdf
    source=core.safe_path(Path(source),Path(run))
    root=Path(run)/'page-recovery';root.mkdir(mode=0o700)
    payload=Path(run)/'staging/page-output';payload.mkdir(mode=0o700)
    begun=time.monotonic();parts=[];entries=[];copy_bytes=0
    def checkpoint():
        if cancelled and cancelled():raise Cancelled('CANCELLED')
        if core.digest(Path(source))!=source_sha256:raise ValueError('SOURCE_COPY_MISMATCH')
        if time.monotonic()-begun>=timeout:raise TimeoutError('PAGE_RECOVERY_TIMEOUT')
    try:
        checkpoint()
        with pymupdf.open(source) as original:
            if len(original)!=len(pages):raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
            for number,text in enumerate(pages,1):
                checkpoint();folder=root/f'page-{number:06d}';folder.mkdir(mode=0o700)
                with pymupdf.open() as single:
                    single.insert_pdf(original,from_page=number-1,to_page=number-1)
                    single.set_metadata(original.metadata)
                    if len(single)!=1 or single[0].get_text('text',sort=True)!=text:
                        raise ValueError('PAGE_RECOVERY_COPY_TEXT_CHANGED')
                    data=single.tobytes(garbage=4,deflate=True)
                copy_bytes+=len(data)
                if copy_bytes>MAX_COPY_BYTES:raise ValueError('PAGE_RECOVERY_PACKAGE_LIMIT')
                core.write_new(folder/'page.pdf',data)
                with pymupdf.open(folder/'page.pdf') as checked:
                    if len(checked)!=1 or checked[0].get_text('text',sort=True)!=text:
                        raise ValueError('PAGE_RECOVERY_COPY_TEXT_CHANGED')
                entries.append({'original_page':number,'copy':str(folder/'page.pdf'),
                    'copy_sha256':core.digest(folder/'page.pdf'),
                    'source_page_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                    'source_text_present':bool(text.strip())})
        index={'schema':'omniforge.pdf-page-source-index.v1','version':VERSION,
            'source_sha256':source_sha256,'source_copy':str(source),'page_count':len(pages),
            'helper_sha256':core.digest(Path(__file__)),'jvm_options':list(core.JVM_OPTIONS),'entries':entries}
        core.write_new(root/'source-index.json',index);index_sha=core.digest(root/'source-index.json')
        for entry in entries:
            checkpoint();folder=Path(entry['copy']).parent;output=folder/'output';output.mkdir(mode=0o700)
            cmd=list(command);cmd[cmd.index('--output-dir')+1]=str(output);cmd[-1]=entry['copy']
            # Per-page temporary data also remains inside this owned attempt.
            cmd=[('-Djava.io.tmpdir='+str(folder)) if s.startswith('-Djava.io.tmpdir=') else s for s in cmd]
            core.write_new(folder/'command.json',{'command':cmd,'recovery_version':VERSION,
                'helper_sha256':index['helper_sha256'],'source_index_sha256':index_sha})
            with (folder/'stdout.txt').open('xb') as stdout,(folder/'stderr.txt').open('xb') as stderr:
                code=run_process(cmd,cwd=folder,env=env,stdout=stdout,stderr=stderr,
                    timeout=max(.001,timeout-(time.monotonic()-begun)),cancelled=cancelled,lock_fd=lock_fd,deny_network=True)
            checkpoint()
            if code!=0:
                reason='PDF_JVM_MEMORY_LIMIT' if jvm_memory_exhausted(folder/'stderr.txt') else 'PAGE_RECOVERY_FAILED'
                core.write_new(folder/'failure.json',{'status':'failed','original_page':entry['original_page'],'reason':reason,'exit_code':code})
                raise RuntimeError(reason)
            md=core.safe_path(output/'page.md',output);structured=core.safe_path(output/'page.json',output)
            if not md.is_file() or not structured.is_file():raise RuntimeError('PAGE_RECOVERY_FAILED')
            assets={p.relative_to(output).as_posix():core.digest(p) for p in sorted(output.rglob('*'))
                if p.is_file() and p not in (md,structured)}
            part={**entry,'output':str(output),'source_sha256':source_sha256,
                'source_index_sha256':index_sha,'markdown_sha256':core.digest(md),
                'json_sha256':core.digest(structured),'asset_sha256':assets,
                'command_sha256':core.digest(folder/'command.json')}
            core.write_new(folder/'finished.json',part);parts.append(part)
        checkpoint()
        if core.digest(root/'source-index.json')!=index_sha:raise ValueError('PAGE_RECOVERY_INDEX_CHANGED')
        markdown,document,report=merge_pages(parts,payload,source_sha256,root/'source-index.json',index_sha)
        if len(parts)!=len(pages):raise ValueError('PAGE_RECOVERY_INDEX_INVALID')
        report['helper_sha256']=index['helper_sha256'];report['jvm_options']=index['jvm_options']
        core.write_new(payload/'source.md',markdown);core.write_new(payload/'source.json',document)
        core.write_new(payload/'page-recovery.json',report)
        core.write_new(root/'recovery.json',report)
        return payload,report
    except BaseException as exc:
        core.write_new(root/'recovery-failure.json',{'status':'failed','reason':str(exc) if re.fullmatch(r'[A-Z_]+',str(exc)) else type(exc).__name__,
            'version':VERSION,'source_sha256':source_sha256,'completed_page_attempts':len(parts),'expected_pages':len(pages),
            'partial_export':False,'helper_sha256':core.digest(Path(__file__))})
        raise
