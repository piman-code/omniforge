// The public buffer API avoids automatic file-path/DRM fallback. OCR is false.
import fs from 'node:fs';
import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
import zlib from 'node:zlib';
import crypto from 'node:crypto';
const [modulePath, source, output, expected] = process.argv.slice(2);
const write = (name, value) => fs.writeFileSync(output + '/' + name, value, {flag:'wx', mode:0o600});
try {
  if (!['hwp','hwpx','hwp3'].includes(expected)) throw new Error('SOURCE_FORMAT_MISMATCH');
  // The pinned EqEdit corrections are served by a module load hook, so for an
  // HWP request the corrected engine must be the first import of this graph;
  // an unpatched import cached earlier would make the hook a silent no-op.
  let kordoc, equationEvidence;
  if (expected === 'hwp') {
    const {loadSafeHwpEngine} = await import('./hwp_equations.mjs');
    const loaded = await loadSafeHwpEngine(modulePath);
    kordoc = loaded.engine; equationEvidence = loaded.evidence;
  } else {
    kordoc = await import(pathToFileURL(modulePath).href);
  }
  const {detectFormat, detectZipFormat, detectOle2Format} = kordoc;
  const bytes = fs.readFileSync(source);
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
  let detected = detectFormat(buffer);
  if (detected === 'hwpx') detected = await detectZipFormat(buffer);
  else if (detected === 'hwp') detected = detectOle2Format(buffer);
  if (detected !== expected && !(expected === 'hwp' && detected === 'hwp3')) throw new Error('SOURCE_FORMAT_MISMATCH');
  // The checked buffer can enter only the selected Hancom parser. Public
  // parse() also applies htmlTables and creates page/section references.
  let result = await kordoc.parse(buffer,
    {ocr:false, formulaOcr:false, removeHeaderFooter:false, keepTrailingEmptyCols:true,
     layoutTables:'keep', htmlTables:expected !== 'hwpx', includeFieldPlaceholders:true});
  if (result.success && result.fileType !== expected && !(expected === 'hwp' && result.fileType === 'hwp3')) throw new Error('SOURCE_FORMAT_MISMATCH');
  if (!result.success) {
    write('engine.failure.json', JSON.stringify({status:'failed', errorCode:result.errorCode || result.code || 'PARSE_FAILED'}));
    // Translate only the parser's exact typed encryption code; never echo its
    // message or treat arbitrary parser strings as application error codes.
    if ((result.errorCode || result.code) === 'ENCRYPTED') {
      process.stderr.write(JSON.stringify({status:'failed', code:'DOCUMENT_ENCRYPTED'}) + '\n');
    }
    process.exitCode = 1;
  } else {
    const originalMarkdown = result.markdown;
    if (result.fileType === 'hwp') {
      const {repairHwpTables} = await import('./hwp_tables.mjs');
      let reference;
      try {reference=JSON.parse(fs.readFileSync(output+'/source-reference.local.json','utf8'));}
      catch {reference=null;}
      const tableReference=reference?.hwp_table_sources||reference;
      const sourceHash=crypto.createHash('sha256').update(bytes).digest('hex');
      const repair=await repairHwpTables(result,
        tableReference?.source_sha256===sourceHash?tableReference:null,kordoc);
      result=repair.result;
      const {separateHwpRunningText}=await import('./hwp_headers.mjs');
      const running=separateHwpRunningText(result,tableReference?.source_sha256===sourceHash?tableReference:null,kordoc);
      result=running.result;
      write('hwp-running-text.json',JSON.stringify(running.evidence,null,2));
      write('hwp-equation-adapter.json',JSON.stringify(equationEvidence,null,2));
      write('hwp-table-repair.json',JSON.stringify(repair.evidence,null,2));
      result.adapter_metadata={adapter:'Kordoc HWP5 source-identified native table structure guard',
        intermediate_conversion:{used:false},
        support_limits:{tables:'source control IDs, cell addresses and spans guard structural repairs; independent body/cell and visual review remains required'},
        review_reasons:[...(running.evidence.holds.length?['hwp_running_text_separation_held']:[]),...(repair.evidence.holds.length?['hwp_table_repair_held']:[]),
          ...(repair.evidence.literal_pua_preservation?.preserved_occurrences?['hwp_unknown_glyph_preserved']:[])],
        table_repairs:repair.evidence.repairs.length,equation_adapter:equationEvidence,source_text_modified:false};
    }
    if (expected === 'hwpx') {
      const {repairHwpxTables} = await import('./hwpx_tables.mjs');
      const reference = JSON.parse(fs.readFileSync(output + '/source-reference.local.json', 'utf8'));
      const repair = await repairHwpxTables(result, reference, kordoc);
      result = repair.result;
      const {separateHwpxRunningText} = await import('./hwpx_headers.mjs');
      const sourceHash = crypto.createHash('sha256').update(bytes).digest('hex');
      const runningSource = reference?.hwpx_running_sources;
      const running = separateHwpxRunningText(result,
        runningSource?.source_sha256 === sourceHash ? runningSource : null, kordoc);
      result = running.result;
      write('hwpx-running-text.json', JSON.stringify(running.evidence, null, 2));
      write('hwpx-table-repair.json', JSON.stringify(repair.evidence, null, 2));
      result.adapter_metadata = {adapter:'Kordoc HWPX source-identified table structure guard',
        intermediate_conversion:{used:false},
        support_limits:{tables:'source-ID and cell/span verified body tables retain HTML structure; uncertain or nested structures unchanged'},
        review_reasons: [...(repair.evidence.holds.length ? ['hwpx_table_repair_held'] : []),
          ...(running.evidence.holds.length ? ['hwpx_running_text_separation_held'] : [])],
        table_repairs: repair.evidence.repairs.length, source_text_modified:false};
    }
    let markdown = result.markdown;
    const images = [];
    if ((result.images || []).length) fs.mkdirSync(output + '/source_images', {mode:0o700});
    for (const [index,img] of (result.images || []).entries()) {
      const ext = ({'image/png':'.png','image/jpeg':'.jpg','image/gif':'.gif','image/bmp':'.bmp','image/tiff':'.tiff','image/svg+xml':'.svg','image/wmf':'.wmf','image/emf':'.emf'})[img.mimeType] || '.bin';
      const path = `source_images/asset-${String(index).padStart(4,'0')}${ext}`;
      write(path, img.data);
      if (typeof img.filename === 'string' && img.filename && !/[\r\n]/.test(img.filename)) {
        markdown = markdown.split('(' + img.filename + ')').join('(' + path + ')')
          .split('src="' + img.filename + '"').join('src="' + path + '"');
      }
      images.push({path,mimeType:img.mimeType,bytes:img.data.length,source:img.source});
    }
    write('source.md', markdown);
    write('source.kordoc.md', originalMarkdown);
    write('source.json', JSON.stringify({...result,images}, (_key,value) => value instanceof Uint8Array ? {bytes:value.length,binaryOmitted:true} : value,2));
    if (result.fileType === 'hwp') {
      // Separate raw HWP5 paragraph-record extraction, using only CFB I/O.
      // It does not establish table relationships or visual reading order.
      try {
        const CFB = createRequire(modulePath)('cfb');
        const container = CFB.read(bytes, {type:'buffer'});
        const headerIndex = container.FullPaths.findIndex(p => p.endsWith('/FileHeader'));
        const header = container.FileIndex[headerIndex]?.content;
        if (!header || header.length < 40 || header.readUInt32LE(36) & 2) throw new Error('HWP_REFERENCE_UNAVAILABLE');
        const compressed = Boolean(header.readUInt32LE(36) & 1);
        const fragments = [];
        for (const [index,part] of container.FullPaths.entries()) {
          if (!/\/BodyText\/Section\d+$/.test(part)) continue;
          let data = Buffer.from(container.FileIndex[index].content);
          if (compressed) data = zlib.inflateRawSync(data, {maxOutputLength:64*1024*1024});
          let offset=0, record=0;
          while(offset+4<=data.length) {
            const header=data.readUInt32LE(offset); offset+=4;
            let size=header>>>20;
            if(size===4095) {if(offset+4>data.length) throw new Error('HWP_RECORD_TRUNCATED');size=data.readUInt32LE(offset);offset+=4;}
            if(offset+size>data.length) throw new Error('HWP_RECORD_TRUNCATED');
            if((header&1023)===67) {
              const text=[];
              for(let p=offset;p+1<offset+size;) {
                const ch=data.readUInt16LE(p); p+=2;
                if(ch===9) {text.push('\t');p+=14;}
                else if(ch===10||ch===13) text.push(String.fromCharCode(ch));
                else if(ch===30||ch===31) text.push(' ');
                else if(ch>=32) text.push(String.fromCharCode(ch));
                // Extended/inline control records occupy eight UTF-16 units.
                else if([1,2,3,4,5,6,7,8,11,12,14,15,16,17,18,19,20,21,22,23].includes(ch)) p+=14;
              }
              if(text.join('').trim()) fragments.push({part:part.replace(/^[^/]+\//,''),locator:record,text:text.join('')});
            }
            offset+=size; record++;
          }
        }
        write('source-reference.hwp.local.json',JSON.stringify({method:'independent_hwp5_paragraph_records',fragments,cells:[],images:[],limitations:['table_relationships_not_verified','embedded_control_text_may_be_incomplete','rendered_screen_not_checked']},null,2));
      } catch (exc) {
        write('source-reference.hwp-status.json',JSON.stringify({status:'not_verified',error_type:exc.name}));
      }
    }
  }
} catch (exc) {
  // Do not expose document words in console failures.
  process.stderr.write(JSON.stringify({status:'failed',error_type:exc.name,
    code:['SOURCE_FORMAT_MISMATCH','INVALID_TABLE_SPAN'].includes(exc.message)||/^HWP_EQUATION_[A-Z_]+$/.test(exc.message)?exc.message:undefined}) + '\n');
  process.exitCode = 1;
}
