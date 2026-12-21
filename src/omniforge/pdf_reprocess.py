"""Pinned PDF page candidates; originals and every prior result stay immutable.

Page-local engine observations never authorize a semantic quality claim. A
candidate may be inspected even when the protected-content adoption gate fails.
"""
from collections import Counter
import copy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time

VERSION = 'pdf-page-candidate-v1'
SCHEMA = 'omniforge.pdf-reprocess.v1'
MAX_BYTES = 64 * 1024**2
MAX_METADATA = 16 * 1024**2
MAX_PAGES = 4096


def _read(path):
    path = Path(path)
    if path.stat().st_size > MAX_METADATA:
        raise ValueError('PDF_REPROCESS_METADATA_LIMIT')
    return json.loads(path.read_text())


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def page_blocks(raw, count):
    from .quality import PAGE_PATTERN
    text = raw.decode('utf-8')
    matches = list(PAGE_PATTERN.finditer(text))
    if [int(m.group(1)) for m in matches] != list(range(1, count+1)):
        raise ValueError('PDF_REPROCESS_PAGE_MAPPING_UNRELIABLE')
    # Keep the complete original UTF-8 byte slices, including prefix/footer.
    starts = [len(text[:m.start()].encode()) for m in matches]
    return raw[:starts[0]], {i+1:raw[start:starts[i+1] if i+1<len(starts) else len(raw)]
                            for i,start in enumerate(starts)}


def page_structure(document, count):
    if (not isinstance(document,dict) or document.get('number of pages') != count
            or not isinstance(document.get('kids'),list)):
        raise ValueError('PDF_REPROCESS_STRUCTURE_UNAVAILABLE')
    groups = {i:[] for i in range(1,count+1)}
    ids=set()
    def visit(value, page, depth=0):
        if depth>128: raise ValueError('PDF_REPROCESS_STRUCTURE_LIMIT')
        if isinstance(value,dict):
            if 'page number' in value and value['page number'] != page:
                raise ValueError('PDF_REPROCESS_CROSS_PAGE_STRUCTURE')
            if 'id' in value:
                ident=value['id']
                if type(ident) is not int or ident<0 or ident in ids:
                    raise ValueError('PDF_REPROCESS_STRUCTURE_ID_INVALID')
                ids.add(ident)
            if any(k.lower() in ('parent id','ref id','next id','previous id') for k in value):
                raise ValueError('PDF_REPROCESS_CROSS_PAGE_STRUCTURE')
            for child in value.values():visit(child,page,depth+1)
        elif isinstance(value,list):
            for child in value:visit(child,page,depth+1)
    for item in document['kids']:
        page=item.get('page number') if isinstance(item,dict) else None
        if type(page) is not int or not 1<=page<=count:
            raise ValueError('PDF_REPROCESS_CROSS_PAGE_STRUCTURE')
        visit(item,page);groups[page].append(item)
    return groups,ids


def _ranges(selected):
    ranges=[]
    for page in selected:
        if ranges and page==ranges[-1]['last_page']+1 and page-ranges[-1]['first_page']<128:
            ranges[-1]['last_page']=page
        else:ranges.append({'first_page':page,'last_page':page})
    return ranges


def _baseline(manager, queue, job):
    from . import convert as core
    from .library import load_binding
    from .library_limits import MAX_SOURCE_BYTES
    resolved=manager.result_source(queue,job)
    manifest=resolved['manifest'];identity=resolved['identity']
    binding=load_binding(queue)
    source=core.safe_path(Path(binding['config']['input_root'])/resolved['receipt']['relative_path'],
                          Path(binding['config']['input_root']))
    if source.suffix.lower()!='.pdf' or manifest.get('source_format')!='pdf':
        raise ValueError('PDF_REPROCESS_PDF_REQUIRED')
    if source.stat().st_size>MAX_SOURCE_BYTES or core.digest(source)!=identity['source_hash']:
        raise ValueError('PDF_REPROCESS_SOURCE_CHANGED')
    return resolved,source


def plan(manager, queue, job, selected_pages=None, markdown_with_html=None):
    from . import convert as core
    resolved,source=_baseline(manager,queue,job)
    manifest=resolved['manifest'];root=resolved['run']/'results'
    quality=manifest.get('quality',{})
    count=manifest.get('reference',{}).get('pages') or _read(root/'source.json').get('number of pages')
    if type(count) is not int or not 0<count<=MAX_PAGES:
        raise ValueError('PDF_REPROCESS_PAGE_COUNT_INVALID')
    local=quality.get('localized_review',{})
    available=True;reason=None
    try:
        page_blocks((root/'source.md').read_bytes(),count)
        page_structure(_read(root/'source.json'),count)
    except ValueError as exc:available=False;reason=str(exc)
    if selected_pages is None:selected_pages=local.get('affected_pages',[])
    if (not isinstance(selected_pages,list) or not selected_pages or
            any(type(p) is not int or not 1<=p<=count for p in selected_pages) or
            len(set(selected_pages))!=len(selected_pages)):
        raise ValueError('PDF_REPROCESS_SELECTION_INVALID')
    selected=sorted(selected_pages)
    html=manifest.get('options',{}).get('markdown_with_html',False) if markdown_with_html is None else markdown_with_html
    if type(html) is not bool:raise ValueError('PDF_REPROCESS_OPTIONS_INVALID')
    baseline_pin={'identity':resolved['identity'],'run':str(resolved['run']),
        'manifest_sha256':core.digest(root/'manifest.json'),'markdown_sha256':core.digest(root/'source.md'),
        'json_sha256':core.digest(root/'source.json'),'receipt_version':resolved['receipt']['version']}
    from .engine_capabilities import _local_ocr
    ocr=_local_ocr();ocr_selected=len(selected)<=12
    ocr_available=bool(ocr.get('available')) and ocr_selected
    ocr_reason=(None if ocr_available else 'PDF_OCR_SELECTION_LIMIT' if not ocr_selected
                else ocr.get('reason') or 'PDF_OCR_RUNTIME_UNAVAILABLE')
    return {'schema':SCHEMA,'version':VERSION,'available':available,'reason':reason,
        'queue_id':resolved['identity']['queue_id'],'job_id':job,'source':str(source),
        'source_sha256':resolved['identity']['source_hash'],'source_pages':count,
        'selected_pages':selected,'ranges':_ranges(selected),'markdown_with_html':html,
        'baseline':baseline_pin,'localized_review':local,'quality_approved':False,
        'full_document_candidate_required':not available,
        'full_document_reason':reason,
        'alternatives':[{'id':'opendataloader-pdf','available':available,'options':{'markdown_with_html':html}},
            {'id':'kordoc-pdf','available':False,'reason':'installed_PDF_adapter_not_supported'},
            {'id':'pdf-ocr','available':ocr_available,'reason':ocr_reason,
             'operation':'pdf-ocr','engine':'local-tesseract','max_selected_pages':12,
             'runtime_version':ocr.get('version'),'source_sha256':resolved['identity']['source_hash'],
             'options':{'selected_pages':selected},'scope':'preserved_local_ocr_candidate',
             'merged_or_adopted_automatically':False}]}


def prepare(manager, queue, job, root, request_id, *, selected_pages=None, markdown_with_html=None):
    from . import convert as core
    if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request_id):
        raise ValueError('PDF_REPROCESS_REQUEST_INVALID')
    value=plan(manager,queue,job,selected_pages,markdown_with_html)
    if not value['available']:raise ValueError(value['reason'])
    folder=core.safe_path(Path(root)/request_id,Path(root))
    if folder.exists():
        old=_read(folder/'request.json')
        if old.get('plan')!=value:raise ValueError('PDF_REPROCESS_REQUEST_CONFLICT')
        return folder
    folder.mkdir(parents=True,mode=0o700)
    profile={'schema':'omniforge.result.v1','engine':{'name':'OpenDataLoader PDF page candidate'},
        'options':{'format':'pdf','pdf_reprocess':VERSION,'selected_pages':value['selected_pages'],
                   'markdown_with_html':value['markdown_with_html'],'baseline':value['baseline']},
        'implementation_sha256':{'pdf_reprocess.py':core.digest(Path(__file__))}}
    record={'schema':SCHEMA,'request_id':request_id,'state_root':str(manager.state),
        'queue':str(queue),'job':job,'plan':value,'profile':profile,
        'helper_sha256':core.digest(Path(__file__)),'state_project_root':str(core.STATE_PROJECT_ROOT)
         if getattr(core,'STATE_PROJECT_ROOT',None) else None}
    core.write_new(folder/'request.json',record)
    return folder


def _inventory(root):
    from . import convert as core
    values={};total=0
    for path in sorted(Path(root).rglob('*')):
        core.safe_path(path,Path(root))
        if path.is_file():
            total+=path.stat().st_size
            if total>MAX_BYTES:raise ValueError('PDF_REPROCESS_OUTPUT_LIMIT')
            values[path.relative_to(root).as_posix()]={'sha256':core.digest(path),'bytes':path.stat().st_size}
    return values


def _target_hash(root, reference):
    from . import convert as core
    from .note_package import _target
    target=_target('source.md',reference)
    if target is None:raise ValueError('PDF_REPROCESS_REFERENCE_UNVERIFIED')
    path=core.safe_path(Path(root)/target,Path(root))
    if not path.is_file():raise ValueError('PDF_REPROCESS_ASSET_MISSING')
    return core.digest(path)


def protected_content(raw, root):
    """Complete HTML table structure/content and local asset occurrences."""
    from markdown_it import MarkdownIt
    from . import obsidian_export
    from .pdf_page_recovery import _mask_inert_markup
    original=raw.decode('utf-8')
    text, inert, marker = _mask_inert_markup(original)
    for index, value in enumerate(inert):
        token=marker+str(index)+'END'+('\n'*value.count('\n'))
        text=text.replace(token,'PDF_REPROCESS_INERT_'+_sha(value.encode())+
                          '\n'*value.count('\n'))
    # Literal examples cannot own active assets. Their exact bytes still
    # enter a surrounding table's canonical content through a digest.
    text=''.join('PDF_REPROCESS_LITERAL_'+_sha(part.encode())+'\n'*part.count('\n')
                 if code else part for code,part in obsidian_export.segments(text))
    # Use the same proven presentation transform as exported notes. ODL's
    # Markdown images inside HTML must become real img tokens before parsing;
    # every destination is then bound to the actual safely resolved file SHA.
    text,_=obsidian_export.presentation(text,{})
    class Tables(HTMLParser):
        def __init__(self):super().__init__(convert_charrefs=False);self.depth=0;self.items=[];self.current=[]
        def handle_starttag(self,tag,attrs):
            if tag=='table':self.depth+=1
            if self.depth:
                normalized=[]
                for key,val in attrs:
                    if key in ('src','href') and val and not val.startswith('#'):
                        val='sha256:'+_target_hash(root,val)
                    normalized.append((key,val))
                self.current.append(('start',tag,tuple(sorted(normalized))))
        def handle_startendtag(self,tag,attrs):
            self.handle_starttag(tag,attrs);self.handle_endtag(tag)
        def handle_endtag(self,tag):
            if self.depth:self.current.append(('end',tag))
            if tag=='table':
                if self.depth<=0:raise ValueError('PDF_REPROCESS_TABLE_MAPPING_UNRELIABLE')
                self.depth-=1
                if not self.depth:self.items.append(self.current);self.current=[]
        def handle_data(self,data):
            if self.depth:self.current.append(('text',data))
        def handle_entityref(self,name):
            if self.depth:self.current.append(('entity',name))
        def handle_charref(self,name):
            if self.depth:self.current.append(('char',name))
    parser=Tables();parser.feed(text);parser.close()
    if parser.depth:raise ValueError('PDF_REPROCESS_TABLE_MAPPING_UNRELIABLE')
    table_order=tuple(_sha(json.dumps(v,ensure_ascii=False).encode()) for v in parser.items)
    tables=Counter(table_order)
    # Pipe rows are retained conservatively; no source relationship is guessed.
    pipes=Counter(line for line in original.splitlines() if '|' in line and line.strip().startswith('|'))
    refs=[]
    class Assets(HTMLParser):
        def handle_starttag(self,tag,attrs):
            for name,value in attrs:
                if (tag=='img' and name=='src') or (tag=='a' and name=='href'):
                    if value:refs.append(value)
    for token in MarkdownIt().parse(text):
        for child in token.children or []:
            if child.type=='image':refs.append(child.attrGet('src'))
            elif child.type=='link_open':refs.append(child.attrGet('href'))
            elif child.type=='html_inline':Assets().feed(child.content)
        if token.type=='html_block':Assets().feed(token.content)
    asset_order=tuple(_target_hash(root,ref) for ref in refs if ref and not ref.startswith('#'))
    assets=Counter(asset_order)
    return {'tables':tables,'pipe_rows':pipes,'assets':assets,
            'table_order':table_order,'asset_order':asset_order}


def adoption_gate(before, after, before_root, after_root, selected, baseline_quality=None, candidate_quality=None):
    reasons=[]
    for page in selected:
        old=protected_content(before[page],before_root);new=protected_content(after[page],after_root)
        for kind in ('tables','pipe_rows','assets'):
            if old[kind]-new[kind]:reasons.append({'page':page,'reason':kind+'_regression'})
        for kind in ('table_order','asset_order'):
            observed=iter(new[kind])
            if any(not any(value==wanted for value in observed) for wanted in old[kind]):
                reasons.append({'page':page,'reason':kind+'_regression'})
    previous={p.get('page'):p for p in (baseline_quality or {}).get('pages',[])}
    current={p.get('page'):p for p in (candidate_quality or {}).get('pages',[])}
    for page in selected:
        if page not in previous or page not in current:
            reasons.append({'page':page,'reason':'page_quality_comparison_unavailable'});continue
        for metric in ('missing_nonspace_unicode_occurrences','missing_character_occurrences'):
            old,new=previous[page].get(metric),current[page].get(metric)
            if not isinstance(old,(int,float)) or not isinstance(new,(int,float)):
                reasons.append({'page':page,'reason':'page_quality_comparison_unavailable'})
            elif new>old:reasons.append({'page':page,'reason':metric+'_regression'})
    return {'allowed':not reasons,'reasons':reasons,'meaning_verified':False,
            'scope':'source content omission, protected table structure and asset occurrence gate'}


def run(request, timeout=360, *, cancelled=None, lock_fd=None):
    from . import convert as core
    from .library import Libraries
    from .pdf_chunks import _worker_inspect
    from .pdf_page_recovery import rewrite_page_assets
    from .process import Cancelled
    folder=Path(request);record=_read(folder/'request.json');pin=core.digest(folder/'request.json')
    if type(timeout) not in (int,float) or not 0<timeout<=360:raise ValueError('PDF_REPROCESS_TIMEOUT_INVALID')
    manager=Libraries(record['state_root']);p=record['plan'];begun=time.monotonic()
    def check():
        if cancelled and cancelled():raise Cancelled('CANCELLED')
        if core.digest(folder/'request.json')!=pin or core.digest(Path(__file__))!=record['helper_sha256']:
            raise ValueError('PDF_REPROCESS_REQUEST_CHANGED')
        if time.monotonic()-begun>=timeout:raise TimeoutError('PDF_REPROCESS_TIMEOUT')
    resolved,source=_baseline(manager,record['queue'],record['job'])
    if plan(manager,record['queue'],record['job'],p['selected_pages'],p['markdown_with_html'])!=p:
        raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
    check();run_root=core.allocate_run(folder/'candidates')
    for name in ('input','staging','logs','tmp'):(run_root/name).mkdir(mode=0o700)
    core.copy_source(source,run_root/'input/source.pdf')
    if core.digest(run_root/'input/source.pdf')!=p['source_sha256']:raise ValueError('PDF_REPROCESS_SOURCE_CHANGED')
    output=run_root/'staging/output';output.mkdir(mode=0o700)
    baseline=resolved['run']/'results'
    old_md=(baseline/'source.md').read_bytes();prefix,before=page_blocks(old_md,p['source_pages'])
    base_json=_read(baseline/'source.json');groups,ids=page_structure(base_json,p['source_pages'])
    base_inventory=_inventory(baseline)
    for name,info in base_inventory.items():
        if name in ('manifest.json','source.md','source.json','quality.json','source-image-evidence.json'):continue
        target=output/name;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        core.copy_source(baseline/name,target)
        if core.digest(target)!=info['sha256']:raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
    rawbase=output/'reprocess-baseline';rawbase.mkdir(mode=0o700)
    core.write_new(rawbase/'source.md',old_md)
    core.copy_source(baseline/'source.json',rawbase/'source.json')
    core.copy_source(baseline/'manifest.json',rawbase/'manifest.json')
    inspections=_worker_inspect(source,run_root/'inspections',ranges=p['ranges'],
        timeout=max(.001,timeout-(time.monotonic()-begun)),cancelled=cancelled,lock_fd=lock_fd)
    if inspections['page_count']!=p['source_pages']:raise ValueError('PDF_REPROCESS_SOURCE_CHANGED')
    after=dict(before);next_id=max(ids,default=-1)+1;parts=[]
    metrics={x.get('page'):copy.deepcopy(x) for x in resolved['manifest'].get('quality',{}).get('pages',[])}
    input_chunks=run_root/'input/reprocess';input_chunks.mkdir(mode=0o700)
    for index,part in enumerate(inspections['parts']):
        check();first,last=part['first_page'],part['last_page'];working=Path(part['absolute_path'])
        # Release the converter's native/PDF/image caches by ending its fresh
        # bounded interpreter before final candidate verification begins.
        converted=_worker_inspect(working,run_root/'converter-workers',operation='convert',
            conversion_root=run_root/'children',markdown_with_html=p['markdown_with_html'],
            timeout=max(.001,timeout-(time.monotonic()-begun)),cancelled=cancelled,lock_fd=lock_fd)
        child=core.safe_path(Path(converted['run']),run_root/'children')
        if not core.is_complete(child) or core.digest(child/'results/manifest.json')!=converted['manifest_sha256']:
            raise ValueError('PDF_REPROCESS_CHILD_CHANGED')
        manifest=_read(child/'results/manifest.json')
        childroot=child/'results';child_prefix='reprocessed/pages-%06d-%06d/'%(first,last)
        inventory=_inventory(childroot)
        for name in inventory:
            dest=output/child_prefix/name;dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            core.copy_source(childroot/name,dest)
        workpath=input_chunks/('pages-%06d-%06d.pdf'%(first,last));core.copy_source(working,workpath)
        _,childblocks=page_blocks((childroot/'source.md').read_bytes(),last-first+1)
        childgroups,_=page_structure(_read(childroot/'source.json'),last-first+1)
        asset_map={}
        def asset(ref):
            from .note_package import _target
            name=_target('source.md',ref)
            if name not in inventory or name=='manifest.json':raise ValueError('PDF_REPROCESS_ASSET_MISSING')
            asset_map[name]=child_prefix+name;return asset_map[name]
        def remap(node):
            nonlocal next_id
            if isinstance(node,dict):
                if 'page number' in node:node['page number']+=first-1
                if 'id' in node:node['id']=next_id;next_id+=1
                if node.get('type')=='image':node['source']=asset(node.get('source'))
                for value in node.values():remap(value)
            elif isinstance(node,list):
                for value in node:remap(value)
        from .quality import PAGE_PATTERN
        for number in range(1,last-first+2):
            actual=first+number-1
            text=rewrite_page_assets(childblocks[number].decode(),asset)
            after[actual]=PAGE_PATTERN.sub('<!-- page: %d -->'%actual,text).encode()
            derived=copy.deepcopy(childgroups[number]);remap(derived);groups[actual]=derived
        observations=manifest.get('quality',{}).get('pages',[])
        if [v.get('page') for v in observations]!=list(range(1,last-first+2)):
            raise ValueError('PDF_REPROCESS_PAGE_QUALITY_UNAVAILABLE')
        for observation in observations:
            observation=copy.deepcopy(observation);observation['page']+=first-1;metrics[observation['page']]=observation
        parts.append({'first_page':first,'last_page':last,'prefix':child_prefix,'inventory':inventory,
            'input_path':workpath.relative_to(run_root).as_posix(),'copy_sha256':part['sha256'],
            'manifest_sha256':core.digest(childroot/'manifest.json'),'asset_map':asset_map})
    check();combined=prefix+b''.join(after[number] for number in range(1,p['source_pages']+1))
    document=copy.deepcopy(base_json);document['kids']=[node for number in range(1,p['source_pages']+1) for node in groups[number]]
    core.write_new(output/'source.md',combined);core.write_new(output/'source.json',document)
    quality=copy.deepcopy(resolved['manifest']['quality']);quality['pages']=[metrics[k] for k in sorted(metrics)]
    quality['status']='needs_review';quality['review_reasons']=sorted(set(quality.get('review_reasons',[]))|{'pdf_page_candidate_requires_original_review'})
    from .quality import localized_review,quality_dimensions,check_assets,check_structure
    quality['assets']=check_assets(combined.decode(),output)
    quality['structure']=check_structure(document,p['source_pages'],combined.decode())
    quality['dimensions']=quality_dimensions(quality['pages'],quality['assets'])
    # A baseline global alignment is not a new candidate measurement.
    quality.pop('overall',None)
    quality['comparison_method']='pinned unchanged-page observations plus selected child observations; global alignment not measured'
    quality['localized_review']=localized_review(quality['pages'],p['source_pages'],list(range(1,p['source_pages']+1)))
    gate=adoption_gate(before,after,baseline,output,p['selected_pages'],resolved['manifest']['quality'],quality)
    evidence={'schema':SCHEMA,'version':VERSION,'helper_sha256':record['helper_sha256'],
        'request_sha256':pin,'source_sha256':p['source_sha256'],'source_pages':p['source_pages'],
        'owner_run':str(run_root),'profile_key':core.conversion_key(p['source_sha256'],record['profile']),
        'baseline':p['baseline'],'selected_pages':p['selected_pages'],'parts':parts,
        'outside_page_sha256':{str(n):_sha(before[n]) for n in before if n not in p['selected_pages']},
        'baseline_inventory':base_inventory,'merged_markdown_sha256':_sha(combined),
        'merged_json_sha256':core.digest(output/'source.json'),'adoption_gate':gate,
        'quality_approved':False,'cross_page_relationships':'requires_original_review'}
    core.write_new(output/'quality.json',quality);core.write_new(output/'pdf-reprocess-evidence.json',evidence)
    core.write_new(output/'source-image-evidence.json',{'schema':SCHEMA,'source_format':'pdf',
        'source_sha256':p['source_sha256'],'evidence_sha256':core.digest(output/'pdf-reprocess-evidence.json'),
        'quality_approved':False,'assets':[]})
    inventory=_inventory(output)
    candidate=copy.deepcopy(resolved['manifest']);candidate.update(status='converted',run_id=run_root.name,
        source_id='sha256:'+p['source_sha256'],conversion_profile=record['profile'],
        conversion_key=core.conversion_key(p['source_sha256'],record['profile']),options=record['profile']['options'],
        quality=quality,processing={'actual_engine':'opendataloader-pdf','ocr_used':False,
            'pdf_reprocess':{'version':VERSION,'baseline':p['baseline'],'selected_pages':p['selected_pages'],
                             'adoption_allowed':gate['allowed']}},
        artifacts=[{'path':name,**info} for name,info in inventory.items()])
    core.write_new(run_root/'source-map.local.json',{'source_id':candidate['source_id'],'original_path':str(source)})
    core.write_new(output/'manifest.json',candidate)
    # The owned facade invokes one fresh native verifier. Its child-image
    # proofs run inside that leaf, without spawning another verifier tree.
    from .source_image import verify_evidence as verify_candidate
    verify_candidate(output,candidate,source=run_root/'input/source.pdf')
    core.publish(output,run_root/'results')
    core.write_new(run_root/'completed.json',{'status':'completed','manifest_sha256':core.digest(run_root/'results/manifest.json')})
    core.write_new(run_root/'comparison.json',{'schema':SCHEMA,'baseline':p['baseline'],
        'candidate_manifest_sha256':core.digest(run_root/'results/manifest.json'),'adoption_gate':gate,
        'selected_pages':p['selected_pages'],'outside_pages_unchanged':True,'meaning_verified':False,
        'baseline_quality':{'status':resolved['manifest']['quality'].get('status'),
            'dimensions':resolved['manifest']['quality'].get('dimensions'),
            'pages':[v for v in resolved['manifest']['quality'].get('pages',[]) if v.get('page') in p['selected_pages']]},
        'candidate_quality':{'status':'needs_review','dimensions':quality.get('dimensions'),
            'pages':[v for v in quality['pages'] if v.get('page') in p['selected_pages']]}})
    return run_root,candidate


def verify_working_inputs(root, manifest):
    from . import convert as core
    root=Path(root);evidence=_read(root/'pdf-reprocess-evidence.json');owner=root.parent
    if root.name=='output':owner=root.parent.parent
    if (evidence.get('owner_run')!=str(owner) or root not in (owner/'results',owner/'staging/output')):
        raise ValueError('PDF_REPROCESS_OWNER_CHANGED')
    if core.digest(owner/'input/source.pdf')!=evidence['source_sha256']:
        raise ValueError('PDF_REPROCESS_SOURCE_CHANGED')
    for part in evidence['parts']:
        expected='input/reprocess/pages-%06d-%06d.pdf'%(part['first_page'],part['last_page'])
        if part.get('input_path')!=expected:raise ValueError('PDF_REPROCESS_OWNER_CHANGED')
        path=core.safe_path(owner/part['input_path'],owner)
        if core.digest(path)!=part['copy_sha256']:raise ValueError('PDF_REPROCESS_COPY_CHANGED')
    return True


def verify_evidence(root, manifest, *, source=None):
    from . import convert as core
    root=Path(root);evidence=_read(root/'pdf-reprocess-evidence.json');marker=_read(root/'source-image-evidence.json')
    if (evidence.get('schema')!=SCHEMA or evidence.get('version')!=VERSION or
            evidence.get('helper_sha256')!=core.digest(Path(__file__)) or
            manifest.get('conversion_profile',{}).get('implementation_sha256',{}).get('pdf_reprocess.py')!=evidence['helper_sha256'] or
            marker.get('schema')!=SCHEMA or marker.get('evidence_sha256')!=core.digest(root/'pdf-reprocess-evidence.json') or
            manifest.get('source_id')!='sha256:'+evidence.get('source_sha256','') or
            marker.get('source_sha256')!=evidence.get('source_sha256') or evidence.get('quality_approved') is not False or
            marker.get('quality_approved') is not False or
            evidence.get('profile_key')!=manifest.get('conversion_key') or
            core.conversion_key(evidence['source_sha256'],manifest['conversion_profile'])!=manifest['conversion_key']):
        raise ValueError('PDF_REPROCESS_EVIDENCE_INVALID')
    if source is not None and core.digest(Path(source))!=evidence['source_sha256']:
        raise ValueError('PDF_REPROCESS_SOURCE_CHANGED')
    observed=_inventory(root);observed.pop('manifest.json',None)
    declared={v['path']:{'sha256':v['sha256'],'bytes':v['bytes']} for v in manifest.get('artifacts',[])}
    if len(declared)!=len(manifest.get('artifacts',[])) or observed!=declared:
        raise ValueError('PDF_REPROCESS_OUTPUT_CHANGED')
    if core.digest(root/'source.md')!=evidence['merged_markdown_sha256'] or core.digest(root/'source.json')!=evidence['merged_json_sha256']:
        raise ValueError('PDF_REPROCESS_OUTPUT_CHANGED')
    count=evidence['source_pages']
    if type(count) is not int or not 0<count<=MAX_PAGES:raise ValueError('PDF_REPROCESS_PAGE_COUNT_INVALID')
    _,before=page_blocks((root/'reprocess-baseline/source.md').read_bytes(),count)
    _,after=page_blocks((root/'source.md').read_bytes(),count)
    base=_read(root/'reprocess-baseline/manifest.json')
    owner=Path(evidence['owner_run'])
    request=_read(owner.parent.parent/'request.json')
    if (core.digest(owner.parent.parent/'request.json')!=evidence['request_sha256'] or
            request.get('helper_sha256')!=evidence['helper_sha256'] or
            request.get('profile')!=manifest['conversion_profile'] or
            request.get('plan',{}).get('baseline')!=evidence['baseline'] or
            request.get('plan',{}).get('selected_pages')!=evidence['selected_pages'] or
            request.get('plan',{}).get('source_sha256')!=evidence['source_sha256']):
        raise ValueError('PDF_REPROCESS_REQUEST_CHANGED')
    if core.digest(root/'reprocess-baseline/manifest.json')!=evidence['baseline']['manifest_sha256']:
        raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
    if core.digest(root/'reprocess-baseline/source.md')!=evidence['baseline']['markdown_sha256']:
        raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
    if core.digest(root/'reprocess-baseline/source.json')!=evidence['baseline']['json_sha256']:
        raise ValueError('PDF_REPROCESS_BASELINE_CHANGED')
    for number,sha in evidence['outside_page_sha256'].items():
        n=int(number)
        if n in evidence['selected_pages'] or _sha(before[n])!=sha or after[n]!=before[n]:
            raise ValueError('PDF_REPROCESS_OUTSIDE_PAGE_CHANGED')
    if set(map(int,evidence['outside_page_sha256'])) != set(range(1,count+1))-set(evidence['selected_pages']):
        raise ValueError('PDF_REPROCESS_OUTSIDE_PAGE_CHANGED')
    # All retained baseline assets, even unreferenced ones, remain byte-exact.
    replaced={'manifest.json','source.md','source.json','quality.json','source-image-evidence.json'}
    for name,info in evidence['baseline_inventory'].items():
        if name not in replaced and core.digest(core.safe_path(root/name,root))!=info['sha256']:
            raise ValueError('PDF_REPROCESS_BASELINE_ASSET_CHANGED')
    selected=evidence['selected_pages']
    if (not isinstance(selected,list) or not selected or sorted(set(selected))!=selected or
            any(type(p) is not int or not 1<=p<=count for p in selected) or
            manifest['options'].get('selected_pages')!=selected):
        raise ValueError('PDF_REPROCESS_SELECTION_INVALID')
    covered=[]
    baseline_groups,ids=page_structure(_read(root/'reprocess-baseline/source.json'),count)
    expected_groups=copy.deepcopy(baseline_groups);next_id=max(ids,default=-1)+1
    expected_metrics={v.get('page'):copy.deepcopy(v) for v in base.get('quality',{}).get('pages',[])}
    if sorted(expected_metrics)!=list(range(1,count+1)):
        raise ValueError('PDF_REPROCESS_PAGE_QUALITY_UNAVAILABLE')
    for part in evidence['parts']:
        first,last=part['first_page'],part['last_page'];covered.extend(range(first,last+1))
        expected_prefix='reprocessed/pages-%06d-%06d/'%(first,last)
        if part['prefix']!=expected_prefix or not 0<last-first+1<=128:
            raise ValueError('PDF_REPROCESS_CHILD_CHANGED')
        childroot=core.safe_path(root/part['prefix'],root)
        for name,info in part['inventory'].items():
            path=core.safe_path(childroot/name,childroot)
            if path.stat().st_size!=info['bytes'] or core.digest(path)!=info['sha256']:
                raise ValueError('PDF_REPROCESS_CHILD_CHANGED')
        child_manifest=_read(childroot/'manifest.json')
        if (core.digest(childroot/'manifest.json')!=part['manifest_sha256'] or
                child_manifest.get('source_id')!='sha256:'+part['copy_sha256'] or
                child_manifest.get('status')!='converted'):
            raise ValueError('PDF_REPROCESS_CHILD_CHANGED')
        for item in child_manifest.get('artifacts',[]):
            if part['inventory'].get(item['path'],{}).get('sha256')!=item['sha256']:
                raise ValueError('PDF_REPROCESS_CHILD_CHANGED')
        observations=child_manifest.get('quality',{}).get('pages',[])
        if [v.get('page') for v in observations]!=list(range(1,last-first+2)):
            raise ValueError('PDF_REPROCESS_PAGE_QUALITY_UNAVAILABLE')
        for value in observations:
            value=copy.deepcopy(value);value['page']+=first-1;expected_metrics[value['page']]=value
        from .pdf_page_recovery import rewrite_page_assets
        from .quality import PAGE_PATTERN
        _,childblocks=page_blocks((childroot/'source.md').read_bytes(),last-first+1)
        childgroups,_=page_structure(_read(childroot/'source.json'),last-first+1)
        asset_map={}
        def asset(ref):
            from .note_package import _target
            name=_target('source.md',ref)
            if name not in part['inventory'] or name=='manifest.json':raise ValueError('PDF_REPROCESS_ASSET_MISSING')
            asset_map[name]=expected_prefix+name;return asset_map[name]
        def remap(value):
            nonlocal next_id
            if isinstance(value,dict):
                if 'page number' in value:value['page number']+=first-1
                if 'id' in value:value['id']=next_id;next_id+=1
                if value.get('type')=='image':value['source']=asset(value.get('source'))
                for child in value.values():remap(child)
            elif isinstance(value,list):
                for child in value:remap(child)
        for index in range(1,last-first+2):
            number=first+index-1
            derived=PAGE_PATTERN.sub('<!-- page: %d -->'%number,
                rewrite_page_assets(childblocks[index].decode(),asset)).encode()
            if after[number]!=derived:raise ValueError('PDF_REPROCESS_DERIVED_PAGE_CHANGED')
            expected_groups[number]=copy.deepcopy(childgroups[index]);remap(expected_groups[number])
        if asset_map!=part.get('asset_map'):raise ValueError('PDF_REPROCESS_ASSET_MAP_CHANGED')
        if source is not None:
            # This branch is invoked in the bounded native evidence worker.
            import pymupdf
            owner=Path(evidence['owner_run']);working=core.safe_path(owner/part['input_path'],owner)
            from .source_image import verify_evidence as verify_child
            verify_child(childroot,child_manifest,source=working)
            with pymupdf.open(source) as original,pymupdf.open(working) as child_pdf:
                if len(original)!=count or len(child_pdf)!=last-first+1:
                    raise ValueError('PDF_REPROCESS_SOURCE_PAGE_CHANGED')
                for offset in range(len(child_pdf)):
                    a,b=original[first+offset-1],child_pdf[offset]
                    if a.get_text('dict')!=b.get_text('dict'):
                        raise ValueError('PDF_REPROCESS_SOURCE_PAGE_CHANGED')
                    ap=a.get_pixmap(matrix=pymupdf.Matrix(.5,.5),alpha=False)
                    bp=b.get_pixmap(matrix=pymupdf.Matrix(.5,.5),alpha=False)
                    if (ap.width,ap.height,ap.samples)!=(bp.width,bp.height,bp.samples):
                        raise ValueError('PDF_REPROCESS_SOURCE_PAGE_CHANGED')
    if covered!=selected:raise ValueError('PDF_REPROCESS_SELECTION_INVALID')
    derived_json=_read(root/'source.json')
    expected_json=_read(root/'reprocess-baseline/source.json')
    expected_json['kids']=[node for n in range(1,count+1) for node in expected_groups[n]]
    if derived_json!=expected_json:raise ValueError('PDF_REPROCESS_DERIVED_STRUCTURE_CHANGED')
    if manifest['quality'].get('pages') != [expected_metrics[n] for n in range(1,count+1)]:
        raise ValueError('PDF_REPROCESS_DERIVED_QUALITY_CHANGED')
    # Build a temporary logical baseline reference view through the original
    # unchanged root assets. Only protected table/link targets need that view.
    gate=adoption_gate(before,after,root,root,evidence['selected_pages'],base['quality'],manifest['quality'])
    if gate!=evidence['adoption_gate'] or manifest['processing']['pdf_reprocess']['adoption_allowed']!=gate['allowed']:
        raise ValueError('PDF_REPROCESS_ADOPTION_PROOF_CHANGED')
    page_structure(_read(root/'source.json'),count)
    _inventory(root)
    verify_working_inputs(root,manifest)
    return evidence


def select_version(root, candidate, *, expected_manifest_sha256, owner_identity):
    """Append a verified selection; never change any candidate or old version."""
    from . import convert as core
    candidate=core.safe_path(Path(candidate),Path(root))
    manifest=_read(candidate/'results/manifest.json')
    if core.digest(candidate/'results/manifest.json')!=expected_manifest_sha256:
        raise ValueError('PDF_REPROCESS_CANDIDATE_CHANGED')
    evidence=verify_evidence(candidate/'results',manifest)
    if evidence['baseline']['identity']!=owner_identity:raise ValueError('PDF_REPROCESS_VERSION_OWNER_MISMATCH')
    if not evidence['adoption_gate']['allowed']:raise ValueError('PDF_REPROCESS_REGRESSION_BLOCKED')
    if not core.is_complete(candidate):raise ValueError('PDF_REPROCESS_CANDIDATE_CHANGED')
    event=core.allocate_run(Path(root)/'selections')
    value={'schema':SCHEMA,'candidate':str(candidate),'manifest_sha256':expected_manifest_sha256,
           'owner_identity':owner_identity,'previous_versions_preserved':True,'quality_approved':False}
    core.write_new(event/'selection.json',value)
    return {**value,'selection_id':event.name}
