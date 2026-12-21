// Kordoc 4.24.54 EqEdit corrections, scoped to a pinned read-only bundle.
// The installed package is never written. Unsupported bundle/signature fails closed.
// The engine's ESM graph is split across chunk files, so the corrections are
// served through a one-shot `node:module` load hook keyed by pinned file URLs.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {registerHooks} from 'node:module';

// Reproduce: shasum -a 256 dist/index.js dist/chunk-D5G3ZTB5.js dist/chunk-LT4QALSF.js
export const PINNED_EQUATION_ENGINE=Object.freeze({version:'4.24.54',files:Object.freeze({
  'index.js':'38ffc1a16ed49f4918f86407b022b574d22c5036a6c25bd75de5fea7d524f217',
  'chunk-D5G3ZTB5.js':'3b2070706229c409df40df23c98743a79844a1a746d4cff001c3d76c01cc64b6',
  'chunk-LT4QALSF.js':'e4398e356e610fe4dffaab104549eca79f75b56e7b93775c3ad2b1848c380e65'})});
export const PINNED_EQUATION_ENGINE_SHA256=PINNED_EQUATION_ENGINE.files['index.js'];

function prepareSourceEquation(input) {
  // HWP backticks denote spacing. Resolve before script boundaries, not afterwards.
  const transform=part=>part.replace(/`/g,' ')
    .replace(/(^|[^A-Za-z\\])(bar|vec|hat|dot|ddot|tilde|int|sum|prod|lim|matrix|pmatrix|bmatrix|dmatrix|cases|eqalign)(?=[^A-Za-z]|$)/g,'$1 $2 ')
    .replace(/\brm(?=[A-Z])/g,'rm ')
    .replace(/\bit(?=[A-Z])/g,'it ')
    .replace(/\b(vec|bar|hat)(?=[A-Z])/g,'$1 ')
    .replace(/\b(sinh|cosh|tanh|arcsin|arccos|arctan|sin|cos|tan|ln|log)(?=[a-z(])/g,'$1 ')
    .replace(/(^|[^A-Za-z\\])over(?=[^A-Za-z]|$)/gi,'$1 over ')
    .replace(/(^|[^A-Za-z\\])(cdot|times)(?=[^A-Za-z]|$)/gi,'$1 $2 ')
    .replace(/\bcdots\b/gi,'\\cdots')
    .replace(/\b(left|right)(?=[({[|)\]}])/gi,'$1 ')
    .replace(/\b(bar|vec|hat|dot|ddot|tilde)\s+((?:rm|it)\s+)?([A-Za-z0-9]+)/g,
      (_all,accent,font,atom)=>accent+'{'+(font||'')+atom+'}')
    .replace(/(^|[^A-Za-z\\])sqrt(?=\s*[{\d])/gi,'$1\\sqrt ')
    .replace(/(^|[^A-Za-z\\])root\s*(?=\d)/gi,'$1\\sqrt ')
    .replace(/(^|[^A-Za-z\\])root(?=\s*\{)/gi,'$1 root ');
  // Literal quoted text is not a mathematical command stream.
  return input.split(/("[^"]*")/g).map((part,i)=>i%2?part:transform(part)).join('');
}

function safeRoot(eqString) {
  let cursor=0;
  while(true) {
    const at=findKeywordToken(eqString,'root',cursor);
    if(at<0)break;
    let start=at+4;while(/\s/.test(eqString[start]||''))start++;
    if(eqString[start]!=='{')throw new Error('HWP_EQUATION_ROOT_ARGUMENT_UNSUPPORTED');
    const [a,b]=findBrackets(eqString,start);
    if(a!==start)throw new Error('HWP_EQUATION_ROOT_ARGUMENT_UNSUPPORTED');
    let after=b;while(/\s/.test(eqString[after]||''))after++;
    if(eqString.slice(after,after+2)==='of' && /\s|\{/.test(eqString[after+2]||'')) {
      let next=after+2;while(/\s/.test(eqString[next]||''))next++;
      if(eqString[next]!=='{')throw new Error('HWP_EQUATION_ROOT_ARGUMENT_UNSUPPORTED');
      const [c,d]=findBrackets(eqString,next);
      const replacement='\\sqrt['+eqString.slice(a+1,b-1)+']{'+eqString.slice(c+1,d-1)+'}';
      eqString=eqString.slice(0,at)+replacement+eqString.slice(d);cursor=at;
    } else {
      eqString=eqString.slice(0,at)+'\\sqrt '+eqString.slice(a);cursor=at+6;
    }
  }
  return eqString;
}

function safeFrac(eqString) {
  const backGroup=(end)=> {let depth=0;for(let i=end-1;i>=0;i--) {
    if(eqString[i]==='}')depth++;else if(eqString[i]==='{' && --depth===0)return i;
  }throw new Error('HWP_EQUATION_GROUP_UNBALANCED');};
  const forwardGroup=(start)=> {let depth=0;for(let i=start;i<eqString.length;i++) {
    if(eqString[i]==='{')depth++;else if(eqString[i]==='}' && --depth===0)return i+1;
  }throw new Error('HWP_EQUATION_GROUP_UNBALANCED');};
  const trimBack=end=>{while(end>0 && /\s/.test(eqString[end-1]))end--;return end;};
  const trimForward=start=>{while(start<eqString.length && /\s/.test(eqString[start]))start++;return start;};
  const leftAtom=end=> {
    end=trimBack(end);if(!end)throw new Error('HWP_EQUATION_FRACTION_ARGUMENT_MISSING');
    if(eqString[end-1]==='}') {
      let start=backGroup(end),before=trimBack(start);
      if(before>0 && /[_^]/.test(eqString[before-1]))return leftAtom(before-1);
      const prefix=/\\(?:sqrt(?:\[[^\]]*\])?|overline|overrightarrow|widehat|dot|ddot|widetilde|underline|mathrm)\s*$/.exec(eqString.slice(0,start));
      if(prefix)return prefix.index;
      return start;
    }
    let start=end;while(start>0 && !/[\s{}]/.test(eqString[start-1]))start--;
    return start;
  };
  const rightAtom=start=> {
    start=trimForward(start);if(start>=eqString.length)throw new Error('HWP_EQUATION_FRACTION_ARGUMENT_MISSING');
    let end;
    if(eqString[start]==='{')end=forwardGroup(start);
    else {
      const cmd=/^\\(?:sqrt(?:\[[^\]]*\])?|overline|overrightarrow|widehat|dot|ddot|widetilde|underline|mathrm)\b/.exec(eqString.slice(start));
      if(cmd){const arg=trimForward(start+cmd[0].length);if(eqString[arg]!=='{')throw new Error('HWP_EQUATION_FRACTION_ARGUMENT_UNSUPPORTED');end=forwardGroup(arg);}
      else {end=start;while(end<eqString.length && !/[\s{}]/.test(eqString[end]))end++;}
    }
    let next=trimForward(end);
    while(/[_^]/.test(eqString[next]||'') && next<eqString.length) {
      const arg=trimForward(next+1);end=eqString[arg]==='{'?forwardGroup(arg):rightAtom(arg);next=trimForward(end);
    }
    return end;
  };
  let cursor=0;
  while(true) {
    let at=-1,bestDepth=-1;
    for(let pos=findKeywordToken(eqString,'over');pos>=0;pos=findKeywordToken(eqString,'over',pos+4)) {
      let depth=0;for(const ch of eqString.slice(0,pos)){if(ch==='{')depth++;else if(ch==='}')depth--;}
      if(depth>=bestDepth){at=pos;bestDepth=depth;}
    }
    if(at<0)break;
    const a=leftAtom(at),b=rightAtom(at+4),n=eqString.slice(a,at).trim(),d=eqString.slice(at+4,b).trim();
    if(!n||!d)throw new Error('HWP_EQUATION_FRACTION_ARGUMENT_MISSING');
    const replacement='\\frac{'+n+'}{'+d+'}';
    eqString=eqString.slice(0,a)+replacement+eqString.slice(b);cursor=a+replacement.length;
  }
  return eqString;
}

function safeBars(eqString) {
  for(const [marker,command]of Object.entries(BAR_CONVERT_MAP)) {
    let cursor=0;
    while(true) {
      const at=eqString.indexOf(marker,cursor);if(at<0)break;
      let start=at+marker.length;while(/\s/.test(eqString[start]||''))start++;
      // Never search for a later brace: it can belong to a different formula.
      if(eqString[start]!=='{')throw new Error('HWP_EQUATION_ACCENT_ARGUMENT_UNSUPPORTED');
      const [a,b]=findBrackets(eqString,start);
      const replacement=command+eqString.slice(a,b);
      eqString=eqString.slice(0,at)+replacement+eqString.slice(b);cursor=at+replacement.length;
    }
  }
  return eqString;
}

function safeEquation(equation) {
  let s=prepareSourceEquation(equation.replace(/\0/g,'')).replace(/\s+/g,' ').trim();
  if(!s)return '';
  let balance=0,balanced='';for(const ch of s){
    if(ch==='{')balance++;
    else if(ch==='}'){if(balance===0)continue;balance--;}
    balanced+=ch;
  }
  s=balanced;
  // HWP permits omitted closing braces at the end of an EqEdit script.
  // Close only a still-open tail group; never invent a middle expression.
  if(balance>8)throw new Error('HWP_EQUATION_GROUP_UNBALANCED');
  s+='}'.repeat(balance);
  s=normalizeScripts(s);s=normalizeOperators(s);s=normalizeWords(s);
  s=s.replace(/\broot\s+(?!\{)(\S+)\s+of(?![A-Za-z0-9])/gi,'root { $1 } of');
  // Bare sqrt2 is handled as one source number, not TeX's one-token argument.
  s=s.replace(/\\sqrt\s+(\d+(?:\.\d+)?)/g,'\\sqrt{$1}');
  s=s.replace(/\b(sinh|cosh|tanh|arcsin|arccos|arctan)\b/g,'\\$1');
  const out=hmlToLatex(s).replace(/\s+/g,' ').trim();
  const nums=x=>JSON.stringify((x.match(/\d+(?:\.\d+)?/g)||[]).sort());
  if(nums(equation)!==nums(out))throw new Error('HWP_EQUATION_NUMERIC_CONTENT_CHANGED');
  if(/HULK|(?<!\\)\b(?:sqrt|root|over|int|cdots|matrix|pmatrix|bmatrix|dmatrix|cases|eqalign)\b/.test(out.replace(/\\text\{[^}]*\}/g,'').replace(/\\(?:begin|end)\{[^}]+\}/g,'')))throw new Error('HWP_EQUATION_COMMAND_UNCONVERTED');
  return out;
}

function replaceFunction(code,name,following,replacement) {
  const begin='function '+name+'(',start=code.indexOf(begin),end=code.indexOf(following,start+begin.length);
  if(start<0||end<0||code.indexOf(begin,start+begin.length)>=0)throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  return code.slice(0,start)+replacement+'\n'+code.slice(end);
}

function replaceOnce(code,literal,replacement) {
  const parts=code.split(literal);
  if(parts.length!==2)throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  return parts.join(replacement);
}

function importedNames(code,specifier) {
  const match=new RegExp('import \\{([^}]*)\\} from "\\./'+specifier.replace(/[.]/g,'\\.')+'";').exec(code);
  return match?match[1].split(',').map(n=>n.trim()).filter(Boolean):[];
}

// chunk-LT4QALSF.js: EqEdit → TeX core (hmlToLatex and its replace* helpers).
export function patchEqeditChunk(code) {
  code=replaceFunction(code,'replaceFrac','function replaceRootOf',safeFrac.toString().replace('safeFrac','replaceFrac'));
  code=replaceFunction(code,'replaceRootOf','function replaceAllMatrix',safeRoot.toString().replace('safeRoot','replaceRootOf'));
  code=replaceFunction(code,'replaceAllBar','function replaceAllBrace',safeBars.toString().replace('safeBars','replaceAllBar'));
  code=replaceOnce(code,'const outer = matElem.removeOutterBrackets ? findEnclosingBrackets(input, cursor) : null;','const outer = null;');
  code=replaceOnce(code,'out = replaceFrac(out);\n  out = replaceRootOf(out);\n  out = replaceAllMatrix(out);\n  out = replaceAllBar(out);',
    'out = replaceRootOf(out);\n  out = replaceAllBar(out);\n  out = replaceFrac(out);\n  out = replaceAllMatrix(out);');
  return code;
}

// chunk-D5G3ZTB5.js: HWP5 equation entry (hwpEquationToLatex, normalizeScripts).
export function patchEquationChunk(code) {
  code=replaceFunction(code,'hwpEquationToLatex','// src/hwp5/ir-assemble.ts',prepareSourceEquation.toString()+'\n'+safeEquation.toString().replace('safeEquation','hwpEquationToLatex'));
  const scriptSignature='function normalizeScripts(input) {\n  return input.replace';
  if(!code.includes(scriptSignature))throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  const scriptAtom='([^\\s{}_^]+)';
  if(code.split(scriptAtom).length!==3)throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  return code.split(scriptAtom).join('([^\\s{}_^&#]+)');
}

// index.js: public entry. It must import both patched chunks statically, and the
// audit exports are added here because index.js only imports these bindings.
export function patchEntry(code) {
  if(code.split('from "./chunk-D5G3ZTB5.js";').length!==2||code.split('import "./chunk-LT4QALSF.js";').length!==2)
    throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  if(!importedNames(code,'chunk-D5G3ZTB5.js').includes('hwpEquationToLatex')||!importedNames(code,'chunk-J6RGZQIL.js').includes('mapPuaText'))
    throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  return code+'\nexport {hwpEquationToLatex as auditEquationToLatex, mapPuaText as auditMapPuaText};\n';
}

export const PATCHERS=Object.freeze({'index.js':patchEntry,'chunk-D5G3ZTB5.js':patchEquationChunk,'chunk-LT4QALSF.js':patchEqeditChunk});

// Inputs whose corrected output differs from the engine's own conversion.
const SELFTEST=[['{a} over {b}','\\frac{{a}}{{b}}'],['1 over16','\\frac{1}{16}'],['bar x + vec v','\\overline{x}+\\overrightarrow{v}']];

export async function loadSafeHwpEngine(modulePath,pins=PINNED_EQUATION_ENGINE) {
  if(typeof registerHooks!=='function')throw new Error('HWP_EQUATION_ENGINE_RUNTIME_UNSUPPORTED');
  const directory=path.dirname(modulePath),byUrl=new Map(),shas={};
  let indexUrl;
  for(const [name,expected]of Object.entries(pins.files)) {
    const file=name==='index.js'?modulePath:path.join(directory,name);
    let raw;
    try {raw=fs.readFileSync(file);} catch {throw new Error('HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED');}
    const sha=crypto.createHash('sha256').update(raw).digest('hex');
    if(sha!==expected)throw new Error('HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED');
    shas[name]=sha;
    // Signature checks run before any process-wide hook exists.
    const source=PATCHERS[name](raw.toString('utf8'));
    const url=pathToFileURL(fs.realpathSync.native(file)).href;
    byUrl.set(url,source);
    if(name==='index.js')indexUrl=url;
  }
  const applied=new Set();
  const hooks=registerHooks({load(url,context,nextLoad) {
    if(byUrl.has(url)){applied.add(url);return {format:'module',shortCircuit:true,source:byUrl.get(url)};}
    return nextLoad(url,context);
  }});
  let engine;
  try {engine=await import(indexUrl);} finally {hooks.deregister();}
  // An already-cached unpatched graph (import order mistake) never passes silently.
  if(applied.size!==byUrl.size)throw new Error('HWP_EQUATION_ENGINE_PATCH_NOT_APPLIED');
  if(engine.VERSION!==pins.version)throw new Error('HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED');
  if(typeof engine.parse!=='function'||typeof engine.auditEquationToLatex!=='function'||typeof engine.auditMapPuaText!=='function')
    throw new Error('HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH');
  for(const [input,expected]of SELFTEST) {
    if(engine.auditEquationToLatex(input).replace(/\s+/g,'')!==expected)throw new Error('HWP_EQUATION_ENGINE_SELFTEST_FAILED');
  }
  return {engine,evidence:{method:'pinned_read_only_kordoc_eqedit_adapter',loader:'node:module.registerHooks(load)',version:engine.VERSION,
    installed_bundle_sha256:shas['index.js'],installed_bundle_sha256s:shas,patched_files:Object.keys(pins.files),
    installed_bundle_written:false,source_script_numeric_guard:true,
    corrections:['root_sqrt_arguments','fraction_group_boundaries','accent_immediate_argument','spacing_before_script_boundaries','hwp_implicit_or_redundant_group_closures'],
    scope:'EqEdit semantic syntax corrections; native visual reproduction not claimed'}};
}
