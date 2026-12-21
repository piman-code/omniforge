// Standalone, MD-body-only teaching helper. No OmniForge modules or services.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
// Execute each installed JavaScript CLI with Node directly, including Windows.
export function runEngine(args) {
  const packageFile=path.join(process.cwd(),'node_modules',...args[0].split('/'),'package.json');
  const info=JSON.parse(fs.readFileSync(packageFile,'utf8'));
  const entry=typeof info.bin==='string'?info.bin:Object.values(info.bin||{})[0];
  if(typeof entry!=='string')throw Error('ENGINE_FAILED');
  const cli=path.resolve(path.dirname(packageFile),entry);
  if(!cli.startsWith(path.dirname(packageFile)+path.sep)||!fs.statSync(cli).isFile())throw Error('ENGINE_FAILED');
  return spawnSync(process.execPath,[cli,...args.slice(1)],{encoding:'utf8',timeout:120000,maxBuffer:32*1024*1024,env:{...process.env,KORDOC_OFFLINE:'1'}});
}

const extensions = new Set(['.pdf','.hwp','.hwpx','.docx','.pptx','.xlsx']);
export function inventory(input, output) {
  const source = fs.realpathSync(input);
  const requested = path.resolve(output);
  const destination = path.join(fs.realpathSync(path.dirname(requested)),path.basename(requested));
  if (!fs.statSync(source).isDirectory()) throw Error('입력 폴더를 확인하세요.');
  if (fs.existsSync(destination)) throw Error('아직 없는 새 결과 폴더를 지정하세요.');
  const relative = path.relative(source,destination);
  if (relative === '' || (!relative.startsWith('..'+path.sep) && relative !== '..' && !path.isAbsolute(relative))) throw Error('결과는 입력 폴더 밖에 저장하세요.');
  const files = [], targets = new Set();
  function walk(directory) {
    for (const item of fs.readdirSync(directory,{withFileTypes:true}).sort((a,b)=>a.name.localeCompare(b.name))) {
      if (item.name.startsWith('.') || item.isSymbolicLink()) continue;
      const filename = path.join(directory,item.name);
      if (item.isDirectory()) { walk(filename); continue; }
      const ext = path.extname(item.name).toLowerCase();
      if (!item.isFile() || !extensions.has(ext)) continue;
      const rel = path.relative(source,filename), note = rel.slice(0,-ext.length)+'.md';
      const normalized = note.normalize('NFC').toLowerCase();
      if (targets.has(normalized)) throw Error('MD 이름이 겹칩니다. 같은 폴더의 동명 문서를 나누세요.');
      targets.add(normalized);files.push({filename,rel,note,ext});
    }
  }
  walk(source);
  return {source,destination,files};
}
function hash(filename) {
  const descriptor=fs.openSync(filename,'r'), sum=crypto.createHash('sha256'), buffer=Buffer.alloc(256*1024);
  try { let n;while((n=fs.readSync(descriptor,buffer,0,buffer.length,null)))sum.update(buffer.subarray(0,n)); }
  finally { fs.closeSync(descriptor); }
  return sum.digest('hex');
}
export function commandFor(item) {
  if(item.ext==='.pdf')return ['@opendataloader/pdf',item.filename,'-f','markdown','--image-output','off','--to-stdout'];
  if(item.ext==='.hwp'||item.ext==='.hwpx')return ['kordoc',item.filename,'--no-images'];
  return ['@firecrawl/anydoc',item.filename];
}
export function convertFolder(input,output,run=runEngine) {
  const plan=inventory(input,output);
  if(!plan.files.length)throw Error('지원 문서가 없습니다.');
  fs.mkdirSync(plan.destination,{mode:0o700}); // Exclusive new root; old results are never used.
  const report=[];
  for(const item of plan.files) {
    const before=hash(item.filename), args=commandFor(item), entry={source:item.rel,note:item.note,engine:args[0],status:'failed'};
    try {
      const result=run(args);
      if(result.error||result.status!==0)throw Error('ENGINE_FAILED');
      if(hash(item.filename)!==before)throw Error('SOURCE_CHANGED');
      const body=result.stdout;
      if(typeof body!=='string'||!body.trim())throw Error('EMPTY_RESULT');
      const target=path.join(plan.destination,item.note);
      fs.mkdirSync(path.dirname(target),{recursive:true});
      fs.writeFileSync(target,body,{flag:'wx',mode:0o600});
      entry.status='completed';entry.bytes=Buffer.byteLength(body);entry.source_sha256=before;
    } catch(error) {
      entry.error=['ENGINE_FAILED','SOURCE_CHANGED','EMPTY_RESULT'].includes(error.message)?error.message:error.code==='EEXIST'?'OUTPUT_CONFLICT':'FILE_FAILED';
    }
    report.push(entry);
    // The manifest is private, contains no document body, and is rewritten only in this new root.
    fs.writeFileSync(path.join(plan.destination,'변환목록.json'),JSON.stringify({md_body_only:true,records:report},null,2)+'\n',{mode:0o600});
    console.log(`${report.length}/${plan.files.length} ${entry.status==='completed'?'완료':'실패'}`);
  }
  return report;
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  try {
    if(process.argv.length!==4)throw Error('사용법: node bulk-convert.mjs "입력 폴더" "새 결과 폴더"');
    const records=convertFolder(process.argv[2],process.argv[3]);
    if(records.some(r=>r.status!=='completed'))process.exitCode=1;
  } catch(error) {console.error(error.message);process.exitCode=1;}
}
