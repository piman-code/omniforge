"""Bounded local credential candidates; not a complete secret detector.

Only single-line literal values are supported. Labels/quotes/Bearer prefixes
are outside each match. Raw values are returned only to the process performing
edits; public snippets must use redact_slice on the original candidate ranges.
"""
from collections import namedtuple
import base64
import json
import re

MASK='MASKED_SECRET'
MAX_VALUE_CHARS=4096
CONTEXT_BYTES=8192
RECHECK_LIMIT=500
FORMS=('explicit API-key/token/secret assignment','Authorization Bearer','known key prefix','signed JWT shape')

class SecretLimitError(ValueError):
    def __init__(self):super().__init__('MD_SECRET_VALUE_LIMIT_4096')

class Match(namedtuple('_Match','a b value')):
    __slots__=()
    def span(self):return self.a,self.b
    def start(self):return self.a
    def end(self):return self.b
    def group(self,index=0):return self.value if index==0 else None
    def __getitem__(self,index):return self.value if index==0 else tuple.__getitem__(self,index)

_LABEL=re.compile(r'''(?ix)(?<![a-z0-9_]) ["']? (?:[a-z][a-z0-9_-]{0,64}[_-])?
    (?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|access[_-]?key|token|secret)
    ["']? [\t ]{0,32} [:=] [\t ]{0,32}''')
_BEARER=re.compile(r'''(?ix)(?<![a-z0-9_]) ["']? authorization ["']? [\t ]{0,32} [:=]
    [\t ]{0,32} ["']? bearer [\t ]{1,32}''')
_KNOWN=re.compile(r'(?<![A-Za-z0-9_-])(?:sk-(?:proj-|svcacct-)?|gh[pousr]_|github_pat_|AIza|xox[bpars]-|[sr]k_(?:live|test)_)[A-Za-z0-9_-]+')
_JWT=re.compile(r'(?<![A-Za-z0-9_.-])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?![A-Za-z0-9_.-])')
_ALLOWED=re.compile(r'[A-Za-z0-9._~+/=:\-]+\Z')
_PLACEHOLDER=re.compile(r'(?i)(?:MASKED_SECRET|redacted|masked|removed|hidden|none|null|undefined|not[_-]?set|your[_-]?.*|(?:example|sample|placeholder|dummy|demo|fake|replace[_-]?me)(?:[_-]?[a-z0-9]*)|x{4,}|\*+)\Z')
_TERMINATORS=set(' \t\r\n\"\'`,;<>|()[]{}&?#')

def _value(text,start):
    if start>=len(text):return None
    quote=text[start] if text[start] in ('"',"'") else None
    begin=start+1 if quote else start;end=begin
    while end<len(text) and text[end] not in _TERMINATORS:
        end+=1
        if end-begin>MAX_VALUE_CHARS:raise SecretLimitError()
    if quote and (end>=len(text) or text[end]!=quote):return None
    if not quote and end<len(text) and text[end] in '([{':return None
    if end==begin:return None
    return begin,end,text[begin:end]

def _candidate(value,known=False,strong=False):
    if len(value)>MAX_VALUE_CHARS:raise SecretLimitError()
    if not (1 if strong else 8)<=len(value) or _PLACEHOLDER.fullmatch(value) or not _ALLOWED.fullmatch(value):return False
    if value.startswith(('$','http:','https:','file:')) or re.match(r'(?i)(?:process\.env(?:\.|$)|os\.environ(?:\.|$)|getenv$|(?:config|settings|secrets|vault|env)\.)',value):return False
    if strong:return True
    if len(set(value.lower()))<4:return False
    if known:
        suffix=re.sub(r'^(?:sk-(?:proj-|svcacct-)?|gh[pousr]_|github_pat_|AIza|xox[bpars]-|[sr]k_(?:live|test)_)','',value)
        return not bool(_PLACEHOLDER.fullmatch(suffix))
    return (any(c.isalpha() for c in value) and any(c.isdigit() for c in value)
            or len(value)>=24 and any(c.islower() for c in value) and any(c.isupper() for c in value))

def _jwt(value):
    if len(value)>MAX_VALUE_CHARS:raise SecretLimitError()
    parts=value.split('.')
    if len(parts)!=3 or any(len(p)<8 for p in parts) or len(parts[2])<16:return False
    try:
        decoded=[json.loads(base64.urlsafe_b64decode(p+'='*(-len(p)%4))) for p in parts[:2]]
    except (ValueError,UnicodeError):return False
    return (all(isinstance(v,dict) for v in decoded) and isinstance(decoded[0].get('alg'),str)
            and decoded[0]['alg'].lower()!='none')

def finditer(text):
    found=[]
    for pattern in (_LABEL,_BEARER):
        for match in pattern.finditer(text):
            value=_value(text,match.end())
            strong=pattern is _BEARER or bool(re.search(r'api[_-]?key|client[_-]?secret|access[_-]?token|auth[_-]?token|access[_-]?key',match[0],re.I))
            if value and _candidate(value[2],strong=strong):found.append(Match(*value))
    for match in _KNOWN.finditer(text):
        value=match[0]
        # Never truncate a long candidate or accept a prefix before another
        # credential character; the entire contiguous value owns the span.
        if len(value)>MAX_VALUE_CHARS:raise SecretLimitError()
        if match.end()<len(text) and text[match.end()] not in _TERMINATORS:continue
        if len(value)>=20 and _candidate(value,known=True):found.append(Match(match.start(),match.end(),value))
    for match in _JWT.finditer(text):
        if _jwt(match[0]):found.append(Match(match.start(),match.end(),match[0]))
    # Assignments own complete values; a known prefix/JWT inside that value
    # must not create a second, narrower edit or leave a suffix untouched.
    result=[]
    for match in sorted(found,key=lambda m:(m.a,-m.b)):
        if result and match.a<result[-1].b:continue
        result.append(match)
    yield from result

def redact_slice(text,start,end,matches):
    """Mask even clipped intersections, never return part of a candidate."""
    chunks=[];cursor=start
    for match in matches:
        if match.b<=start:continue
        if match.a>=end:break
        left=max(start,match.a);right=min(end,match.b)
        chunks.extend((text[cursor:left],MASK));cursor=right
    chunks.append(text[cursor:end]);return ''.join(chunks)

def redact(text):return redact_slice(text,0,len(text),list(finditer(text)))
