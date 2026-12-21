"""Short-lived installed-engine child. Fixed local APIs; no hosted fallback."""
from __future__ import annotations

import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from omniforge.engine_extensions import MAX_INPUT_BYTES, MAX_OUTPUT_BYTES, MAX_GROUP_JOBS, _output_budget, detect_format
from omniforge.bounded_output import write_json_new


def write_new(path, data):
    data = data.encode('utf-8') if isinstance(data, str) else data
    if len(data) > MAX_OUTPUT_BYTES:
        raise ValueError('ENGINE_EXTENSION_OUTPUT_RESOURCE_LIMIT')
    with Path(path).open('xb') as stream:
        stream.write(data)


def anydoc_payload(runtime, source, output, kind):
    """The native document/Markdown APIs cannot enter hosted OCR."""
    sys.path.insert(0, str(runtime))
    import anydoc
    from anydoc import _anydoc as native
    from omniforge.document_worker import serialize, render_document, main as baseline
    if Path(source).stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('ENGINE_EXTENSION_INPUT_RESOURCE_LIMIT')
    if kind in {'doc', 'docx', 'ppt', 'pptx', 'xlsx'}:
        previous = sys.argv
        try:
            sys.argv = [str(PROJECT / 'omniforge/document_worker.py'), str(runtime), str(source), str(output), kind]
            baseline()
        finally:
            sys.argv = previous
        _output_budget(output)
        return
    if kind not in {'rtf', 'odt', 'ods', 'odp', 'epub', 'csv'}:
        raise ValueError('ANYDOC_EXTENSION_FORMAT_UNSUPPORTED')
    data = Path(source).read_bytes()
    if detect_format(source) != kind:
        raise ValueError('SOURCE_FORMAT_MISMATCH')
    actual = anydoc.format_from_bytes(data)
    if actual is not None and actual != kind:
        raise ValueError('SOURCE_FORMAT_MISMATCH')
    if kind == 'csv':
        # Native CSV expects UTF-8; preserve an explicit strict decoding record.
        from omniforge.source_formats import decode_text_source
        text, encoding = decode_text_source(data)
        data = text.encode('utf-8')
        write_json_new(output / 'source-encoding.local.json', encoding)
    document = native.to_document(data, kind)
    structured = serialize(document)
    paths = {}
    extensions = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif',
                  'image/bmp': '.bmp', 'image/tiff': '.tiff', 'image/svg+xml': '.svg',
                  'image/x-wmf': '.wmf', 'image/x-emf': '.emf'}
    if document.assets:
        (output / 'source_images').mkdir(mode=0o700)
    total = 0
    for index, (asset, info) in enumerate(zip(document.assets, structured['assets'])):
        raw = asset.data
        total += len(raw)
        if total > MAX_OUTPUT_BYTES:
            raise ValueError('ENGINE_EXTENSION_OUTPUT_RESOURCE_LIMIT')
        relative = 'source_images/asset-' + str(index).zfill(4) + extensions.get(asset.media_type, '.bin')
        write_new(output / relative, raw)
        info.update(path=relative, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        paths[info['id']] = relative
    markdown, held = render_document(structured, paths)
    write_new(output / 'source.md', markdown)
    write_new(output / 'source.anydoc.md', native.to_markdown_bytes(data, kind))
    write_json_new(output / 'source.json', {'engine': 'anydoc', 'format': kind, 'document': structured,
                                          'held': held, 'hosted_ocr': False, 'macros_executed': False})
    _output_budget(output)


NODE_SCRIPT = r'''
import fs from 'node:fs';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';
const [operation,modulePath,requestFile,output,workerFile] = process.argv.slice(1);
const engine = await import(pathToFileURL(modulePath).href);
const req = JSON.parse(fs.readFileSync(requestFile,'utf8'));
const LIMIT = 64*1024*1024;
const write=(path,data)=>{if(Buffer.byteLength(data)>LIMIT)throw Error('OUTPUT_LIMIT');fs.writeFileSync(path,data,{flag:'wx',mode:0o600});};
const json=(path,value)=>write(path,JSON.stringify(value,(_k,v)=>v instanceof Uint8Array?{binaryOmitted:true,bytes:v.length}:v,2));
const opts={ocr:false,formulaOcr:false,removeHeaderFooter:false,keepTrailingEmptyCols:true,layoutTables:'keep',htmlTables:true,includeFieldPlaceholders:true};
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
const topology=blocks=>(blocks||[]).map(b=>({type:b.type,rows:b.rows,cols:b.cols,rowSpan:b.rowSpan,colSpan:b.colSpan,
  children:topology(b.children||b.blocks),cells:(b.cells||[]).map(row=>Array.isArray(row)?row.map(c=>({rowSpan:c.rowSpan,colSpan:c.colSpan})):null)}));
try {
 if(operation==='group') {
  const results=[];
  for(const job of req.jobs){
   let ok=false;
   try {
    if(hash(fs.readFileSync(job.source))!==job.source_sha256)throw Error('SOURCE_COPY_MISMATCH');
    process.exitCode=0;
    process.argv=[process.argv[0],workerFile,modulePath,job.source,job.output,job.kind];
    await import(pathToFileURL(workerFile).href+'?boundedJob='+job.id);
    ok=process.exitCode===0&&fs.existsSync(job.output+'/source.md')&&fs.existsSync(job.output+'/source.json');
   }catch(e){ok=false;}
   const row={id:job.id,status:ok?'candidate_created':'failed',source_sha256:job.source_sha256,worker_pid:process.pid,
    quality_status:'needs_review',engine:'kordoc',model_download:false,hosted_ocr:false};
   json(job.output+'/extension-outcome.json',row);results.push(row);process.exitCode=0;
  }
  json(output+'/group-outcome.json',{schema:'omniforge.engine-group.v1',engine:'kordoc',worker_pid:process.pid,
    jobs:results,process_count:1,worker_reused:results.length>1,preservation_adapter:'existing_kordoc_worker_unmodified',max_jobs:8});
 } else if(operation==='pptx') {
  const bytes=fs.readFileSync(req.source);
  const result=await engine.parse(bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength),opts);
  if(!result.success||result.fileType!=='pptx')throw Error('PARSE_FAILED');
  let markdown=result.markdown;const images=[];
  if((result.images||[]).length)fs.mkdirSync(output+'/source_images',{mode:0o700});
  let total=0;
  for(const [i,img]of(result.images||[]).entries()){
   total+=img.data.length;if(total>LIMIT)throw Error('OUTPUT_LIMIT');
   const ext=({'image/png':'.png','image/jpeg':'.jpg','image/gif':'.gif','image/bmp':'.bmp','image/tiff':'.tiff','image/svg+xml':'.svg'})[img.mimeType]||'.bin';
   const path='source_images/asset-'+String(i).padStart(4,'0')+ext;write(output+'/'+path,img.data);
   if(typeof img.filename==='string'&&img.filename&&!/[\r\n]/.test(img.filename))markdown=markdown.split('('+img.filename+')').join('('+path+')').split('src="'+img.filename+'"').join('src="'+path+'"');
   images.push({path,mimeType:img.mimeType,bytes:img.data.length,sha256:hash(img.data),source:img.source});
  }
  write(output+'/source.md',markdown);write(output+'/source.kordoc.md',result.markdown);
  json(output+'/source.json',{...result,images,hosted_ocr:false,model_download:false});
 } else if(operation==='hancom') {
  const markdown=fs.readFileSync(req.markdown,'utf8');
  // patchHwpx's verified edit language uses its default GFM representation.
  // Preserve the same representation in the editable preview; forcing every
  // simple table to HTML creates a false unsupported edit before any change.
  const authoringOpts={...opts,htmlTables:false};
  let bytes,patch=null,before=null,warnings=[];
  if(req.original){
   const original=fs.readFileSync(req.original);if(hash(original)!==req.source_sha256)throw Error('SOURCE_COPY_MISMATCH');
   before=await engine.parse(original.buffer.slice(original.byteOffset,original.byteOffset+original.byteLength),authoringOpts);
   if(!before.success)throw Error('PARSE_FAILED');
   patch=before.fileType==='hwpx'?await engine.patchHwpx(original,markdown,{verify:true}):await engine.patchHwp(original,markdown,{verify:true});
   const stats=patch.verification?.stats;
   json(output+'/patch-verification.json',{success:patch.success,applied:patch.applied,skipped_count:(patch.skipped||[]).length,residual_diff:stats??null});
   if(!patch.success||!patch.data||(patch.skipped||[]).length||!stats||stats.added||stats.removed||stats.modified)throw Error('PATCH_NOT_VERIFIED');
   bytes=Buffer.from(patch.data);
  }else bytes=Buffer.from(await engine.markdownToHwpx(markdown,{warnings}));
  if(bytes.length>LIMIT)throw Error('OUTPUT_LIMIT');
  const parsed=await engine.parse(bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength),authoringOpts);
  if(!parsed.success||!['hwpx','hwp'].includes(parsed.fileType))throw Error('PARSE_FAILED');
  if(before){
   const imageHashes=r=>(r.images||[]).map(img=>hash(img.data)).sort();
   if(JSON.stringify(imageHashes(before))!==JSON.stringify(imageHashes(parsed)))throw Error('IMAGE_PRESERVATION_FAILED');
   if(JSON.stringify(topology(before.blocks))!==JSON.stringify(topology(parsed.blocks)))throw Error('TABLE_PRESERVATION_FAILED');
  }
  const filename='candidate.'+parsed.fileType;
  write(output+'/'+filename,bytes);write(output+'/candidate-preview.md',parsed.markdown);
  json(output+'/candidate-structure.json',{fileType:parsed.fileType,blocks:parsed.blocks,metadata:parsed.metadata,warnings:parsed.warnings});
  json(output+'/hancom-outcome.json',{schema:'omniforge.hancom-candidate.v1',status:'candidate_created',file:filename,
   operation:req.original?'verified_copy_patch':'new_hwpx',source_sha256:req.source_sha256,output_sha256:hash(bytes),
   parsed_again:true,patch_applied:patch?.applied??null,residual_diff:patch?.verification?.stats??null,
   skipped_changes:0,images_preserved:before?true:null,tables_preserved:before?true:null,generation_warning_count:warnings.length,
   source_preserved:true,existing_results_overwritten:false,quality_status:'needs_review',model_download:false,hosted_ocr:false});
 }else throw Error('OPERATION_INVALID');
}catch(e){const codes=new Set(['OUTPUT_LIMIT','SOURCE_COPY_MISMATCH','PARSE_FAILED','PATCH_NOT_VERIFIED','IMAGE_PRESERVATION_FAILED','TABLE_PRESERVATION_FAILED','OPERATION_INVALID']);process.stderr.write(JSON.stringify({status:'failed',error_type:e.name,code:codes.has(e.message)?e.message:'ENGINE_EXTENSION_NODE_FAILED'})+'\n');process.exitCode=1;}
'''


def node_operation(node, runtime, operation, request, output):
    command = [node, '--input-type=module', '-e', NODE_SCRIPT, operation,
               str(runtime / 'node_modules/kordoc/dist/index.js'), str(request), str(output),
               str(PROJECT / 'omniforge/kordoc_worker.mjs')]
    # Inherit the owned process group; the parent's guardian cleans all children.
    return subprocess.call(command, stdin=subprocess.DEVNULL, env={
        key: value for key, value in os.environ.items() if key in {'PATH', 'HOME', 'TMPDIR', 'LANG'}})


def main():
    operation, engine, runtime, source, output, kind, node, request = sys.argv[1:9]
    runtime, output = Path(runtime), Path(output)
    if operation == 'hancom':
        if engine != 'kordoc': raise ValueError('ENGINE_EXTENSION_ENGINE_UNSUPPORTED')
        if node_operation(node, runtime, 'hancom', request, output): raise ValueError('HANCOM_CANDIDATE_NOT_VERIFIED')
    elif operation == 'group':
        jobs = json.loads(Path(request).read_text())['jobs']
        if not 1 <= len(jobs) <= MAX_GROUP_JOBS: raise ValueError('ENGINE_EXTENSION_GROUP_LIMIT')
        if engine == 'kordoc':
            if node_operation(node, runtime, 'group', request, output): raise ValueError('ENGINE_EXTENSION_GROUP_INTERRUPTED')
        else:
            results = []
            for job in jobs:
                try:
                    if hashlib.sha256(Path(job['source']).read_bytes()).hexdigest() != job['source_sha256']:
                        raise ValueError('SOURCE_COPY_MISMATCH')
                    anydoc_payload(runtime, job['source'], Path(job['output']), job['kind'])
                    status, error = 'candidate_created', None
                except Exception as exc:
                    status, error = 'failed', type(exc).__name__
                row = {'id': job['id'], 'status': status, 'error_type': error,
                       'source_sha256': job['source_sha256'], 'worker_pid': os.getpid(),
                       'quality_status': 'needs_review', 'hosted_ocr': False, 'model_download': False}
                write_json_new(Path(job['output']) / 'extension-outcome.json', row)
                results.append(row); gc.collect()
            write_json_new(output / 'group-outcome.json', {'schema': 'omniforge.engine-group.v1',
                'engine': 'anydoc', 'jobs': results, 'worker_pid': os.getpid(), 'process_count': 1,
                'worker_reused': len(jobs) > 1, 'max_jobs': MAX_GROUP_JOBS})
    elif operation == 'convert':
        if engine == 'anydoc':
            anydoc_payload(runtime, source, output, kind)
        elif kind == 'pptx':
            request_file = output / 'kordoc-request.local.json'
            write_json_new(request_file, {'source': source})
            if node_operation(node, runtime, 'pptx', request_file, output): raise ValueError('KORDOC_PPTX_CANDIDATE_FAILED')
        else:
            command = [node, str(PROJECT / 'omniforge/kordoc_worker.mjs'),
                       str(runtime / 'node_modules/kordoc/dist/index.js'), source, str(output), kind]
            if subprocess.call(command, stdin=subprocess.DEVNULL): raise ValueError('KORDOC_CANDIDATE_FAILED')
    else:
        raise ValueError('ENGINE_EXTENSION_OPERATION_INVALID')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Exception details may include original words/paths. Fixed type only.
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__,
                          'code': 'ENGINE_EXTENSION_WORKER_FAILED'}), file=sys.stderr)
        sys.exit(1)
