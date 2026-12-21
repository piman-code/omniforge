"""Conservative coordinate repair of flattened, overlapping ODL text regions."""
from collections import Counter
from html import escape
import re
from statistics import median
import unicodedata


def characters(text):
    return Counter(c for c in unicodedata.normalize('NFKC', text) if not c.isspace())


def bands(items, start, end, gap=0):
    groups=[]
    for item in sorted(items, key=lambda x:x[start]):
        if groups and item[start] <= max(x[end] for x in groups[-1])+gap:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def cell_lines(words):
    lines=[]
    for word in sorted(words, key=lambda w:((w[1]+w[3])/2,w[0])):
        center=(word[1]+word[3])/2
        target=next((line for line in lines if abs(center-median((w[1]+w[3])/2 for w in line)) <= .35*median(w[3]-w[1] for w in line)),None)
        if target is None:lines.append([word])
        else:target.append(word)
    return [' '.join(w[4] for w in sorted(line,key=lambda w:w[0])) for line in lines]


def coordinate_rows(words):
    rows=[]
    for band in bands(words,1,3):
        gap=.7*median(w[3]-w[1] for w in band)
        cells=[]
        separators=[w for w in band if w[4] in {'/','|'}]
        groups=bands([w for w in band if w not in separators],0,2,gap)
        groups.extend([[w] for w in separators])
        groups.sort(key=lambda group:min(w[0] for w in group))
        joined=[]
        for group in groups:
            if joined and all(re.fullmatch(r'[)\]}.,;:]+',w[4]) for w in group) and min(w[0] for w in group)-max(w[2] for w in joined[-1])<=2*gap:
                joined[-1].extend(group)
            else:joined.append(group)
        for group in joined:
            cells.append({'bbox':[min(w[0] for w in group),min(w[1] for w in group),max(w[2] for w in group),max(w[3] for w in group)],'lines':cell_lines(group)})
        rows.append(cells)
    return rows


def render_grid(rows, source_id):
    # One common x-axis for every row. Empty cells represent original whitespace.
    from .tables import validate_table_html
    edges=sorted({c['bbox'][i] for row in rows for c in row for i in (0,2)})
    if len(edges)<2:raise ValueError('NO_LAYOUT_WIDTH')
    width=edges[-1]-edges[0]
    parts=[f'<table data-source-layout="{int(source_id)}" data-source-table="{int(source_id)}">','<colgroup>']
    parts.extend(f'<col width="{100*(b-a)/width:.5f}%">' for a,b in zip(edges,edges[1:]))
    parts.append('</colgroup>')
    expected={'id':int(source_id),'type':'table','number of rows':len(rows),'number of columns':len(edges)-1,'rows':[]}
    for number,row in enumerate(rows,1):
        parts.append('<tr>');cells=[];cursor=0
        for cell in sorted(row,key=lambda c:c['bbox'][0]):
            start=edges.index(cell['bbox'][0]);end=edges.index(cell['bbox'][2])
            if start<cursor:raise ValueError('OVERLAPPING_LAYOUT_CELLS')
            if start>cursor:cells.append((cursor,start,''))
            cells.append((start,end,'\n'.join(cell['lines'])));cursor=end
        if cursor<len(edges)-1:cells.append((cursor,len(edges)-1,''))
        record={'row number':number,'cells':[]}
        for start,end,text in cells:
            span=end-start
            parts.append(f'<td colspan="{span}">'+escape(text).replace('\n','<br>')+'</td>')
            record['cells'].append({'type':'table cell','row number':number,'column number':start+1,'column span':span,'row span':1,'kids':[{'type':'paragraph','content':text}]})
        expected['rows'].append(record);parts.append('</tr>')
    parts.append('</table>');html='\n'.join(parts)
    validation=validate_table_html(expected,html)
    if not validation['valid']:raise ValueError('LAYOUT_GRID_VALIDATION_FAILED')
    return html,validation


def render_rows(rows,source_id):
    return render_grid(rows,source_id)[0]


def improve_layout(markdown, document, pdf):
    findings=[]; replacements=[]
    paragraphs=[n for n in document.get('kids',[]) if n.get('type')=='paragraph' and n.get('bounding box') and n.get('content')]
    for page_index,page in enumerate(pdf,1):
        nodes=[n for n in paragraphs if n.get('page number')==page_index]
        # Coordinate overlap identifies fragmented regions without any names,
        # filenames, role labels, dates, or document-specific phrases.
        groups=[]
        for n in sorted(nodes,key=lambda n:-n['bounding box'][3]):
            y0,y1=n['bounding box'][1],n['bounding box'][3]
            touching=[g for g in groups if any(min(y1,k['bounding box'][3])>max(y0,k['bounding box'][1]) for k in g)]
            if touching:
                merged=[n]
                for g in touching:merged.extend(g);groups.remove(g)
                groups.append(merged)
            else:groups.append([n])
        words=page.get_text('words')
        for group in groups:
            group.sort(key=lambda n:document['kids'].index(n))
            boxes=[n['bounding box'] for n in group]
            rect=[min(b[0] for b in boxes),page.rect.height-max(b[3] for b in boxes),max(b[2] for b in boxes),page.rect.height-min(b[1] for b in boxes)]
            selected=[w for w in words if rect[0]-1<=(w[0]+w[2])/2<=rect[2]+1 and rect[1]-1<=(w[1]+w[3])/2<=rect[3]+1]
            if not selected:continue
            rows=coordinate_rows(selected)
            if len(group)==1:
                node=group[0];height=node['bounding box'][3]-node['bounding box'][1];size=node.get('font size',10)
                # Only short multi-column fields with vertically stacked cells.
                if not (1.5*size<height<3*size and len(selected)<=24 and len(rows)==1 and len(rows[0])>=3 and any(len(c['lines'])>1 for c in rows[0])):continue
            contents=' '.join(n['content'] for n in group)
            note={'page':page_index,'node_ids':[n['id'] for n in group], 'coordinate_rows':len(rows),'columns_per_row':[len(r) for r in rows]}
            if characters(contents)!=characters(' '.join(w[4] for w in selected)):
                findings.append(note|{'status':'unchanged','reason':'source_character_mismatch'});continue
            matches=[]
            for n in group:
                pattern=re.escape(n['content'])
                occurrences=list(re.finditer(pattern,markdown))
                if len(occurrences)!=1:break
                matches.append(occurrences[0])
            if len(matches)!=len(group):
                findings.append(note|{'status':'unchanged','reason':'ambiguous_markdown_match'});continue
            start=min(m.start() for m in matches);end=max(m.end() for m in matches)
            remaining=markdown[start:end]
            for n in group:remaining=remaining.replace(n['content'],'',1)
            if remaining.strip():
                findings.append(note|{'status':'unchanged','reason':'intervening_content'});continue
            try:html,validation=render_grid(rows,group[0]['id'])
            except ValueError as exc:
                findings.append(note|{'status':'unchanged','reason':str(exc)});continue
            replacements.append((start,end,html))
            findings.append(note|{'status':'coordinate_layout_preserved','source_characters_preserved':True,'cell_line_counts':[[len(c['lines']) for c in row] for row in rows],'semantic_labels_inferred':False,'common_x_grid_validation':validation})
    for start,end,html in sorted(replacements,reverse=True):markdown=markdown[:start]+html+markdown[end:]
    return markdown, {'method':'ODL paragraph boxes plus PDF word coordinates; source character multiset must match exactly','regions':findings,'changed_regions':len(replacements),'visual_confirmation':'not_performed'}
