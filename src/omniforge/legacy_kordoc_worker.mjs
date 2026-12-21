// Narrow public BIFF8 API only. No generic parser, OCR, filesystem plugin or macros.
import fs from 'node:fs';
import {pathToFileURL} from 'node:url';
const [modulePath, source, output] = process.argv.slice(2);
const write = (name, value) => fs.writeFileSync(output + '/' + name, value, {flag:'wx', mode:0o600});
try {
  const {parseXls, blocksToMarkdown} = await import(pathToFileURL(modulePath).href);
  const bytes = fs.readFileSync(source);
  const result = await parseXls(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    {keepTrailingEmptyCols:true, ocr:false, formulaOcr:false});
  if (!result.success || result.fileType !== 'xls') {
    write('legacy-engine-failure.json', JSON.stringify({status:'failed', code:result.code || 'KORDOC_XLS_PARSE_FAILED'}));
    process.exitCode = 1;
  } else {
    write('source.kordoc.md', result.markdown);
    // Existing public renderer keeps merge spans instead of flattening tables.
    write('source.md', blocksToMarkdown(result.blocks, {htmlTables:true}));
    write('source.kordoc.json', JSON.stringify(result, null, 2));
  }
} catch (exc) {
  process.stderr.write(JSON.stringify({status:'failed', error_type:exc.name, code:'KORDOC_XLS_WORKER_FAILED'})+'\n');
  process.exitCode = 1;
}
