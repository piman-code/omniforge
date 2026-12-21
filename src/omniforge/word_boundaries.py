"""Restore ASCII word spacing proved by visible PDF glyphs in one native ODL region."""
from collections import Counter
import hashlib
import math
import re

SCHEMA='omniforge.pdf-word-boundaries.v2'
MAX_WORDS=100000
MAX_GLYPHS=500000
MAX_NODES=10000
MAX_INSERTIONS=100000

def inspect_plan(source,payload,work_root,deadline_seconds,*,cancelled=None,lock_fd=None):
    from . import convert as core,library_limits
    from .native_inspection import inspect,MAX_METADATA_BYTES
    from .process import Cancelled
    path=payload/'source.json'
    if path.stat().st_size>MAX_METADATA_BYTES:
        return {'schema':SCHEMA,'status':'held','reason':'WORD_BOUNDARY_JSON_LIMIT','candidates':[],'held':{}}
    if deadline_seconds<=0:raise TimeoutError('LIBRARY_FILE_TIMEOUT')
    try:
        return inspect('word_boundary_plan',source=source,root=payload,
            assets=[{'path':'source.json','bytes':path.stat().st_size,'sha256':core.digest(path)}],
            work_root=work_root,deadline_seconds=deadline_seconds,cancelled=cancelled,lock_fd=lock_fd)
    except (TimeoutError,Cancelled,library_limits.MemoryBudgetExceeded):raise
    except (RuntimeError,ValueError) as exc:
        if str(exc) not in ('DOCUMENT_MEMORY_BUDGET_EXCEEDED','DOCUMENT_WORD_BOUNDARY_RESOURCE_LIMIT','NATIVE_INSPECTION_DOCUMENT_FAILED'):raise
        return {'schema':SCHEMA,'status':'held','reason':str(exc),'candidates':[],'held':{}}

def sha(text):return hashlib.sha256(text.encode()).hexdigest()
def literal(text):return ''.join(c for c in text if not c.isspace())
def inside(box,x,y):return box[0]-.5<=x<=box[2]+.5 and box[1]-.5<=y<=box[3]+.5
def contains(box,other):return inside(box,other[0],other[1]) and inside(box,other[2],other[3])
def overlap(a,b):return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])

def leaves(node,table=False):
    if isinstance(node,dict):
        if table or node.get('type') in ('table','caption','hidden','hidden text') or node.get('hidden') is True or node.get('is hidden') is True:return
        if node.get('type') in ('paragraph','heading') and isinstance(node.get('content'),str):yield node
        for key in ('kids','list items'):yield from leaves(node.get(key,[]))
    elif isinstance(node,list):
        for item in node:yield from leaves(item)

def table_nodes(node):
    if isinstance(node,dict):
        if node.get('type')=='table':yield node
        for value in node.values():yield from table_nodes(value)
    elif isinstance(node,list):
        for item in node:yield from table_nodes(item)

def rect(node,height):
    b=node.get('bounding box')
    if (not isinstance(b,list) or len(b)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in b)
            or not b[0]<b[2] or not b[1]<b[3]):return None
    return (b[0],height-b[3],b[2],height-b[1])

def logical_trace_spans(traces,paint):
    """Represent proved 2 Tr fill+stroke painting once, without fuzzy dedup.

    MuPDF TextPage already treats these two rendering spans as one word.
    All glyph tuples and every span field except type/seqno must be exact;
    both paints must be visible, consecutive fill-text then stroke-text.
    Independent repeated text, transparent text and changed glyphs stay as
    separate spans and remain subject to the original ownership checks.
    """
    result=[];index=0
    required={'chars','font','size','dir','flags','opacity','wmode','colorspace','color','bbox','type','seqno'}
    while index<len(traces):
        span=traces[index]
        following=traces[index+1] if index+1<len(traces) else None
        pair=False
        if following is not None and required<=set(span) and set(span)==set(following):
            a=span.get('seqno');b=following.get('seqno');opacity=span.get('opacity')
            pair=(span.get('type')==0 and following.get('type')==1
                and type(a) is int and type(b) is int and b==a+1 and 0<=a<b<len(paint)
                and isinstance(opacity,(int,float)) and not isinstance(opacity,bool)
                and math.isfinite(opacity) and 0<opacity<=1
                and bool(span.get('chars'))
                and {k:v for k,v in span.items() if k not in ('type','seqno')}
                    =={k:v for k,v in following.items() if k not in ('type','seqno')}
                and paint[a][0]=='fill-text' and paint[b][0]=='stroke-text')
        if pair:
            # Occlusion starts after the complete fill+stroke operation.
            result.append(dict(span,seqno=following['seqno']));index+=2
        else:result.append(span);index+=1
    return result

def collect(document,pdf):
    held=Counter();held_regions=[];candidates=[];seen_words=0;seen_glyphs=0;insertions=0
    def hold(reason,node,number):
        held[reason]+=1;held_regions.append({'page':number,'node_id':node['id'],'reason':reason})
    nodes=list(leaves(document));tables=list(table_nodes(document))
    identities=Counter((n.get('page number'),n.get('id')) for n in nodes if type(n.get('id')) is int)
    if len(nodes)>MAX_NODES:return {'schema':SCHEMA,'status':'held','reason':'WORD_BOUNDARY_NODE_LIMIT','candidates':[],'held':{}}
    for number,page in enumerate(pdf,1):
        words=page.get_text('words',sort=True)
        traces=page.get_texttrace();paint=page.get_bboxlog()
        logical_traces=logical_trace_spans(traces,paint)
        seen_words+=len(words);seen_glyphs+=sum(len(span['chars']) for span in traces)
        if seen_words>MAX_WORDS or seen_glyphs>MAX_GLYPHS:
            return {'schema':SCHEMA,'status':'held','reason':'WORD_BOUNDARY_SOURCE_LIMIT','candidates':[],'held':{}}
        regions=[]
        for node in nodes:
            if node.get('page number')==number and type(node.get('id')) is int:
                box=rect(node,page.rect.height)
                if box:regions.append((node,box))
        table_boxes=[rect(n,page.rect.height) for n in tables if n.get('page number')==number]
        glyphs=[(chr(c[0]),(c[3][0]+c[3][2])/2,(c[3][1]+c[3][3])/2,span,c[3])
                for span in logical_traces for c in span['chars'] if 0<=c[0]<=0x10ffff and not chr(c[0]).isspace()]
        for node,box in regions:
            if identities[(number,node['id'])]!=1:hold('node_identity_ambiguous',node,number);continue
            if any(b and overlap(box,b) for b in table_boxes):hold('table_region',node,number);continue
            selected=[w for w in words if inside(box,(w[0]+w[2])/2,(w[1]+w[3])/2)]
            if not selected:hold('source_words_unavailable',node,number);continue
            if any(sum(inside(b,(w[0]+w[2])/2,(w[1]+w[3])/2) for _,b in regions)!=1 for w in selected):
                hold('ambiguous_source_region',node,number);continue
            texts=[w[4] for w in selected]
            source_literal=''.join(literal(t) for t in texts)
            boundaries=[];cursor=0
            for text in texts[:-1]:
                cursor+=len(literal(text));boundaries.append(cursor)
            # U+0001 is retained exactly. Only this region's proved source
            # word boundaries may explain an otherwise extra control marker.
            # It has no inferred global meaning and never replaces a glyph.
            positions=[];cursor=0;markers=set();mapped=True
            for i,char in enumerate(node['content']):
                if char.isspace():continue
                if char=='\x01':
                    if cursor not in boundaries or cursor in markers or '\x01' in source_literal:
                        mapped=False;break
                    markers.add(cursor);continue
                if cursor>=len(source_literal) or char!=source_literal[cursor]:
                    mapped=False;break
                positions.append(i);cursor+=1
            if not mapped or cursor!=len(source_literal):
                hold('ordered_literal_difference',node,number);continue
            valid=True
            for w in selected:
                chosen=[g for g in glyphs if inside(w[:4],g[1],g[2])]
                if (not chosen or not contains(box,w[:4]) or any(not contains(box,g[4])
                        or g[3].get('type') not in (0,1) or g[3].get('opacity',0)<=0
                        or tuple(g[3].get('dir',()))!=(1,0) for g in chosen)):
                    valid=False;break
                # Whole source glyphs must have exactly one region owner.
                if any(sum(contains(b,g[4]) for _,b in regions)!=1
                       or any(other is not node and overlap(b,g[4]) for other,b in regions) for g in chosen):valid=False;break
                if any(g[0]=='\x01' and inside(box,g[1],g[2]) for g in glyphs):valid=False;break
                # A later opaque drawing can hide otherwise normal text.
                if any(any(kind in ('fill-image','fill-path') and inside(b,g[1],g[2])
                           for kind,b in paint[g[3]['seqno']+1:]) for g in chosen):valid=False;break
                if ''.join(g[0] for g in sorted(chosen,key=lambda g:g[1]))!=literal(w[4]):valid=False;break
            if not valid:hold('visible_full_glyph_proof_unavailable',node,number);continue
            offsets=[];removals=[]
            for cursor in boundaries:
                before=positions[cursor-1];after=positions[cursor]
                between=node['content'][before+1:after]
                if not between or between=='\x01':offsets.append(after)
                # Existing whitespace is preserved without adding a duplicate.
                elif any(not c.isspace() and c!='\x01' for c in between):
                    raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_MAPPING_INVALID')
            # Remove only literal ASCII spaces strictly inside a source word.
            # A layout newline, tab or non-ASCII space in this gap keeps the
            # whole gap unchanged. Source boundaries/leading/trailing whitespace
            # and every existing nonspace codepoint, including U+0001, survive.
            for cursor in range(1,len(positions)):
                if cursor in boundaries:continue
                left=positions[cursor-1]+1;right=positions[cursor]
                between=node['content'][left:right]
                if between and all(c==' ' for c in between):removals.extend(range(left,right))
            if not offsets and not removals:continue
            insertions+=len(offsets)+len(removals)
            if insertions>MAX_INSERTIONS:
                return {'schema':SCHEMA,'status':'held','reason':'WORD_BOUNDARY_INSERTION_LIMIT','candidates':[],'held':{}}
            candidates.append({'node_id':node['id'],'page':number,'content_sha256':sha(node['content']),
                'literal_sha256':sha(literal(node['content'])),'insertions':offsets,'removals':removals,'source_word_occurrences':len(selected)})
        glyphs=traces=logical_traces=paint=words=None
        # The owned inspector exits before the parent imports its native PDF
        # library; decoded page state need not accumulate within this helper.
        import pymupdf
        pymupdf.TOOLS.store_shrink(100)
    return {'schema':SCHEMA,'status':'completed','candidates':candidates,'held':dict(held),'held_regions':held_regions,
            'source_word_occurrences_seen':seen_words,'source_glyph_occurrences_seen':seen_glyphs}

def valid(plan):
    if not isinstance(plan,dict) or plan.get('schema')!=SCHEMA or plan.get('status') not in ('held','completed'):return False
    if not set(plan)<={'schema','status','reason','candidates','held','held_regions','source_word_occurrences_seen','source_glyph_occurrences_seen'}:return False
    if (not isinstance(plan.get('held'),dict) or any(not isinstance(k,str) or not re.fullmatch('[a-z_]{1,80}',k)
        or type(v) is not int or v<0 for k,v in plan['held'].items())):return False
    regions=plan.get('held_regions',[])
    if not isinstance(regions,list) or len(regions)>MAX_NODES:return False
    for row in regions:
        if (not isinstance(row,dict) or set(row)!={'page','node_id','reason'} or type(row['page']) is not int or row['page']<=0
            or type(row['node_id']) is not int or not isinstance(row['reason'],str) or not re.fullmatch('[a-z_]{1,80}',row['reason'])):return False
    if 'reason' in plan and (not isinstance(plan['reason'],str) or not re.fullmatch('[A-Z_]{1,100}',plan['reason'])):return False
    for key in ('source_word_occurrences_seen','source_glyph_occurrences_seen'):
        if key in plan and (type(plan[key]) is not int or plan[key]<0):return False
    rows=plan.get('candidates')
    if not isinstance(rows,list) or len(rows)>MAX_NODES:return False
    total=0;identities=set()
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'node_id','page','content_sha256','literal_sha256','insertions','removals','source_word_occurrences'}
                or type(row['node_id']) is not int or type(row['page']) is not int or row['page']<=0
                or type(row['source_word_occurrences']) is not int or row['source_word_occurrences']<1
                or (row['source_word_occurrences']==1 and row['insertions'])
                or any(not isinstance(row[k],str) or not re.fullmatch('[a-f0-9]{64}',row[k]) for k in ('content_sha256','literal_sha256'))
                or not isinstance(row['insertions'],list) or not isinstance(row['removals'],list)
                or not row['insertions'] and not row['removals']
                or any(type(i) is not int or i<=0 for i in row['insertions']+row['removals'])
                or row['insertions']!=sorted(set(row['insertions']))
                or row['removals']!=sorted(set(row['removals']))
                or set(row['insertions'])&set(row['removals'])):return False
        identity=(row['page'],row['node_id'])
        if identity in identities:return False
        identities.add(identity);total+=len(row['insertions'])+len(row['removals'])
    return total<=MAX_INSERTIONS and (plan['status']!='held' or not rows)

def protected_ranges(markdown):
    # Conservative scanner: matching HTML stacks, comments through EOF,
    # line-delimited fences, and equal-run inline code across newlines.
    ranges=[];stack=[];cursor=0
    tokens=re.compile(r'<!--|</?(table|pre|code|script|style|textarea|xmp|iframe|noembed|noframes)\b',re.I)
    while match:=tokens.search(markdown,cursor):
        cursor=match.end()
        if match[0]=='<!--':
            end=markdown.find('-->',cursor);finish=end+3 if end>=0 else len(markdown)
            if not re.fullmatch(r'<!--\s*page:\s*\d+\s*-->',markdown[match.start():finish]):
                ranges.append((match.start(),finish))
            cursor=finish;continue
        # A > inside a quoted attribute never closes the opening tag.
        quote=None;finish=None
        for i in range(cursor,len(markdown)):
            char=markdown[i]
            if quote:
                if char==quote:quote=None
            elif char in ('"',"'"):quote=char
            elif char=='>':finish=i+1;break
        if finish is None:ranges.append((match.start(),len(markdown)));break
        cursor=finish;tag=match[1].lower()
        if not match[0].startswith('</'):stack.append((tag,match.start()))
        elif stack and stack[-1][0]==tag:
            _,start=stack.pop();ranges.append((start,finish))
    ranges.extend((start,len(markdown)) for _,start in stack)
    opened=None;offset=0
    for line in markdown.splitlines(keepends=True):
        fence=re.match(r'^[ \t]{0,3}(`{3,}|~{3,})(.*)$',line.rstrip('\r\n'))
        if fence:
            marker=fence[1]
            if opened is None:opened=(offset,marker[0],len(marker))
            elif marker[0]==opened[1] and len(marker)>=opened[2] and not fence[2].strip():
                ranges.append((opened[0],offset+len(line)));opened=None
        if re.match(r'^(?: {4}|\t)',line):ranges.append((offset,offset+len(line)))
        offset+=len(line)
    if opened:ranges.append((opened[0],len(markdown)))
    cursor=0;backticks=re.compile(r'`+')
    while match:=backticks.search(markdown,cursor):
        if any(a<=match.start()<b for a,b in ranges):cursor=match.end();continue
        size=len(match[0]);finish=None
        for closing in backticks.finditer(markdown,match.end()):
            if len(closing[0])==size:finish=closing.end();break
        if finish is None:finish=len(markdown)
        ranges.append((match.start(),finish));cursor=finish
    # Multiline labels and unfinished link destinations remain untouched.
    cursor=0
    while (start:=markdown.find('[',cursor))>=0:
        depth=1;i=start+1
        while i<len(markdown) and depth:
            if markdown[i]=='\\':i+=2;continue
            if markdown[i]=='[':depth+=1
            elif markdown[i]==']':depth-=1
            i+=1
        finish=i if not depth else len(markdown)
        if not depth:
            j=i
            while j<len(markdown) and markdown[j].isspace():j+=1
            if j<len(markdown) and markdown[j] in ('(','['):
                opening=markdown[j];closing=')' if opening=='(' else ']';depth=1;i=j+1
                while i<len(markdown) and depth:
                    if markdown[i]=='\\':i+=2;continue
                    if markdown[i]==opening:depth+=1
                    elif markdown[i]==closing:depth-=1
                    i+=1
                finish=i if not depth else len(markdown)
        ranges.append((start,finish));cursor=finish
    return ranges

def apply(markdown,document,plan):
    if not valid(plan):raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_PLAN_INVALID')
    report={'method':'visible PDF word glyphs in unique owned native region; restore ASCII word spaces only; retain every nonspace codepoint and source-boundary-proved U+0001 marker',
            'status':plan['status'],'changed_regions':0,'spaces_inserted':0,'spaces_removed':0,'held':dict(plan.get('held',{})),
            'regions':[dict(row,status='held') for row in plan.get('held_regions',[])],
            'semantic_review':'not_performed','visual_confirmation':'not_performed'}
    if plan['status']=='held':report['reason']=plan.get('reason','WORD_BOUNDARY_COLLECTION_HELD');return markdown,report
    nodes={(n.get('page number'),n.get('id')):n for n in leaves(document)}
    protected=protected_ranges(markdown)
    markers=[m for m in re.finditer(r'<!--\s*page:\s*(\d+)\s*-->',markdown)
             if not any(a<=m.start() and b>=m.end() for a,b in protected)]
    pages={}
    for i,m in enumerate(markers):pages.setdefault(int(m[1]),[]).append((m.end(),markers[i+1].start() if i+1<len(markers) else len(markdown)))
    edits=[];held=Counter(report['held'])
    def hold(reason,row):
        held[reason]+=1;report['regions'].append({'page':row['page'],'node_id':row['node_id'],'status':'held','reason':reason})
    for row in plan['candidates']:
        node=nodes.get((row['page'],row['node_id']));ranges=pages.get(row['page'],[])
        if node is None or sha(node['content'])!=row['content_sha256'] or sha(literal(node['content']))!=row['literal_sha256']:
            raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_OWNER_CHANGED')
        text=node['content']
        if len(ranges)!=1 or any(c in text for c in '<>[]`*_\\$~|'):
            hold('markdown_markup_or_page_ambiguous',row);continue
        start,end=ranges[0];matches=list(re.finditer(re.escape(text),markdown[start:end]))
        if len(matches)!=1:hold('native_literal_occurrence_ambiguous',row);continue
        begin=start+matches[0].start();finish=begin+len(text)
        line_start=markdown.rfind('\n',0,begin)+1
        line_end=markdown.find('\n',finish)
        line=markdown[line_start:line_end if line_end>=0 else len(markdown)]
        if any(c in line for c in '<>[]`*_\\$~|'):
            hold('non_plain_markdown_line',row);continue
        if any(a<finish and b>begin for a,b in protected):hold('protected_markdown_region',row);continue
        if any(begin<e and finish>s for s,e,_ in edits):hold('overlapping_native_regions',row);continue
        if any(i>=len(text) or text[i].isspace() or text[i-1].isspace() for i in row['insertions']):
            raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_OFFSETS_INVALID')
        if any(i>=len(text)-1 or text[i]!=' ' for i in row['removals']):
            raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_OFFSETS_INVALID')
        restored=text
        operations=[(i,True) for i in row['insertions']]+[(i,False) for i in row['removals']]
        for i,insert in sorted(operations,reverse=True):
            restored=restored[:i]+' '+restored[i:] if insert else restored[:i]+restored[i+1:]
        if literal(restored)!=literal(text):raise RuntimeError('PROCESS_NATIVE_WORD_BOUNDARY_LITERAL_CHANGED')
        edits.append((begin,finish,restored));report['spaces_inserted']+=len(row['insertions']);report['spaces_removed']+=len(row['removals'])
        report['regions'].append({'page':row['page'],'node_id':row['node_id'],'status':'spaces_restored',
            'spaces_inserted':len(row['insertions']),'spaces_removed':len(row['removals']),'source_word_occurrences':row['source_word_occurrences'],
            'literal_sha256':row['literal_sha256']})
    for begin,finish,restored in sorted(edits,reverse=True):markdown=markdown[:begin]+restored+markdown[finish:]
    report.update(changed_regions=len(edits),held=dict(held))
    return markdown,report
