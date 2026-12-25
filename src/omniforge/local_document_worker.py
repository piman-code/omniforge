"""Fixed local PNG/legacy adapter entry; no document commands are executed."""
import json
from pathlib import Path
import re
import sys
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    source, output = map(Path, sys.argv[1:3])
    kind, runtime, node, timeout = sys.argv[3:7]
    from omniforge.source_formats import detect_source_format
    if kind not in {'png', 'xls', 'ppt', 'txt','md','html'} or detect_source_format(source)['detected_format'] != kind:
        raise ValueError('SOURCE_FORMAT_MISMATCH')
    if kind=='md':
        from omniforge.markdown_passthrough import preserve
        preserve(source,output,sys.argv[7],sys.argv[8],sys.argv[9])
    elif kind=='html':
        import hashlib
        from omniforge import convert as core
        from omniforge.html_markdown import convert as html_to_markdown
        data=source.read_bytes();markdown,evidence,reference=html_to_markdown(data)
        evidence['source_sha256']=hashlib.sha256(data).hexdigest()
        core.write_new(output/'source.md',markdown)
        core.write_new(output/'source.json',{'engine':'local-html','format':'html','blocks':[],
            'adapter_metadata':{'actual_engine':'local-html','adapter':'html-markdown','ocr_used':False,'intermediate_conversion':False,
                'review_reasons':evidence['review_reasons'],'reference':reference,'html':evidence,
                'support_limits':{'content':'visible text and structure from the saved HTML file; nothing fetched, no script run',
                    'formatting':'headings, lists, tables, links and code only; page layout and styles are not kept',
                    'images':'not copied: remote images become links, local and inline images a line of text',
                    'hidden':'elements hidden by their own attributes are removed; hiding done by a stylesheet is not evaluated'}}})
    elif kind=='txt':
        import hashlib
        from omniforge import convert as core
        from omniforge.source_formats import decode_text_source
        data=source.read_bytes();text,info=decode_text_source(data)
        longest=max((len(m.group()) for m in re.finditer(r'`+',text)),default=0)
        fence='`'*max(3,longest+1)
        markdown='# 텍스트 원문\n\n'+fence+'text\n'+text+('' if text.endswith(('\n','\r')) else '\n')+fence+'\n\n[보존한 원본](original.txt) · [문자 인코딩 근거](text-evidence.json)\n'
        evidence={**info,'source_sha256':hashlib.sha256(data).hexdigest(),'decoded_utf8_sha256':hashlib.sha256(text.encode()).hexdigest(),
                  'decoded_text':text,'markup_interpreted':False,'source_bytes_preserved':True}
        core.write_new(output/'source.md',markdown)
        core.write_new(output/'original.txt',data)
        core.write_new(output/'text-evidence.json',evidence)
        core.write_new(output/'source.json',{'engine':'local-txt','format':'txt','blocks':[{'kind':'code_block','text':text}],
            'adapter_metadata':{'actual_engine':'local-txt','adapter':'strict-text','ocr_used':False,'intermediate_conversion':False,
                'original_asset':'original.txt','source_evidence':'text-evidence.json','review_reasons':info['review_reasons'],
                'support_limits':{'text':'strict decoded literal text; original bytes retained','encoding':info['encoding_basis'],'markup':'displayed as literal text; not executed'}}})
    elif kind == 'png':
        from omniforge.png_ocr import convert_png
        from omniforge.png_regions import validate_ocr_mode
        mode = validate_ocr_mode(sys.argv[7] if len(sys.argv) > 7 else 'basic')
        convert_png(source, output, timeout=max(.1, min(float(timeout) * .65, 90)), mode=mode)
    else:
        from omniforge.legacy_office import convert_xls, convert_ppt
        if kind == 'xls':
            convert_xls(source, output, runtime=Path(runtime), node=node)
        else:
            convert_ppt(source, output, runtime=Path(runtime))


if __name__ == '__main__':
    try:
        project=Path(__file__).resolve().parent.parent
        config=project.parent/'native-config.json'
        scope=nullcontext()
        if config.is_file() and json.loads(config.read_text()).get('schema')=='omniforge.native-portable.v1':
            from omniforge import portable
            scope=portable.engine_scope(project,Path.home()/'Library/Application Support/OmniForge',_local_worker=True)
        with scope:
            main()
    except Exception as exc:
        value = str(exc)
        code = value if re.fullmatch(r'[A-Z][A-Z0-9_]{2,100}', value) else 'LOCAL_ADAPTER_FAILED'
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__, 'code': code}), file=sys.stderr)
        sys.exit(1)
