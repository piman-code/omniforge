"""Fixed loopback, text-only Ollama adapter. No tools, images, files or shell."""
import json
from pathlib import Path
import sys
import urllib.request
import urllib.error

MODEL = 'gemma4:e4b'
ENDPOINT = 'http://127.0.0.1:11434'
MAX_RESPONSE = 1024 * 1024

def require_local(info):
    """Never let prepared/cloud history silently execute through Ollama."""
    if not isinstance(info, dict) or info.get('cloud') is True or info.get('auth_mode') == 'siwc-direct-oauth' or info.get('runtime') not in (None, 'ollama'):
        raise ValueError('CLOUD_AUTHENTICATION_REQUIRED')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*_args,**_kwargs):
        raise ValueError('ANALYSIS_RUNTIME_REDIRECT_DENIED')

def api(route, data=None, timeout=10):
    if route not in ('/api/tags','/api/show','/api/version','/api/chat'):
        raise ValueError('ANALYSIS_RUNTIME_ROUTE_DENIED')
    request=urllib.request.Request(ENDPOINT+route, data=None if data is None else json.dumps(data).encode(),
        headers={'Content-Type':'application/json'})
    # Do not use user/system proxy variables for local model text.
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(request,timeout=timeout) as response:
        raw=response.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:raise ValueError('ANALYSIS_RUNTIME_OUTPUT_LIMIT')
    return json.loads(raw)

def probe():
    info={'runtime':'ollama','model':MODEL,'cloud':False,'external_transfer':False,
          'tools_provided':False,'images_included':False,'ready':False}
    try:
        installed=next((m for m in api('/api/tags').get('models',[]) if m.get('name')==MODEL),None)
        if not installed:return {**info,'error':'ANALYSIS_MODEL_NOT_INSTALLED'}
        show=api('/api/show',{'model':MODEL})
        architecture=show.get('model_info',{}).get('general.architecture','')
        context=show.get('model_info',{}).get(architecture+'.context_length')
        return {**info,'ready':True,'digest':installed.get('digest','unknown'),
                'version':api('/api/version').get('version','unknown'),
                'model_context':context if type(context) is int else None,
                'execution_context':16384,'output_tokens':3072,'token_estimate':'UTF-8 request bytes + 512; conservative, not exact tokenizer'}
    except (OSError,ValueError,KeyError):return {**info,'error':'ANALYSIS_RUNTIME_UNAVAILABLE'}

def main():
    # The parent alone supplies these newly owned files in the execution directory.
    if len(sys.argv)!=3 or sys.argv[1:]!=['request.json','response.json']:
        raise SystemExit(2)
    try:
        raw=Path('request.json').read_bytes()
        if len(raw)>64000:raise ValueError('ANALYSIS_REQUEST_LIMIT')
        request=json.loads(raw)
        if request.get('model')!=MODEL or request.get('tools')!=[] or request.get('stream') is not False:
            raise ValueError('ANALYSIS_RUNTIME_REQUEST_INVALID')
        value=api('/api/chat',request,timeout=900)
        with Path('response.raw.local.json').open('x') as f:json.dump(value,f,ensure_ascii=False)
        if value.get('message',{}).get('tool_calls') or value.get('done') is not True:
            raise ValueError('ANALYSIS_RUNTIME_UNEXPECTED_TOOLS')
        if value.get('done_reason') in ('length','limit'):raise ValueError('ANALYSIS_OUTPUT_TRUNCATED')
        if value.get('model')!=MODEL:raise ValueError('ANALYSIS_RUNTIME_MODEL_CHANGED')
        content=value.get('message',{}).get('content')
        if not isinstance(content,str) or len(content.encode())>128000:raise ValueError('ANALYSIS_OUTPUT_LIMIT')
        result={'result':json.loads(content),'model':value['model'],'done_reason':value.get('done_reason'),
                'prompt_eval_count':value.get('prompt_eval_count'),'eval_count':value.get('eval_count'),
                'total_duration_ns':value.get('total_duration')}
        with Path('response.json').open('x') as f:json.dump(result,f,ensure_ascii=False)
    except urllib.error.HTTPError as exc:
        # Error body can echo prompt. Never copy it to shared diagnostics.
        print('ANALYSIS_RUNTIME_HTTP_'+str(exc.code),file=sys.stderr);return 2
    except Exception as exc:
        with Path('runtime-error.json').open('x') as f:json.dump({'kind':type(exc).__name__,'code':str(exc) if isinstance(exc,ValueError) and str(exc).startswith('ANALYSIS_') else 'RESPONSE_PARSE_FAILED'},f)
        code=str(exc) if isinstance(exc,ValueError) and str(exc).startswith('ANALYSIS_') else 'ANALYSIS_RUNTIME_RESPONSE_INVALID'
        print(code,file=sys.stderr);return 2
    return 0
if __name__=='__main__':raise SystemExit(main())
