"""Repair a malformed pipe header only after every source cell agrees.

ODL can join a preceding standalone image (or empty prefix) onto the header
as an extra first column. Preserve that image before the table. This does not
claim that a pipe table can represent merged-cell geometry.
"""
from .evidence import content
from .quality import IMAGE_PATTERN, markdown_body
from .tables import _tables, _pipe_blocks, _pipe_cells, _text_signature


def _siblings(node, target):
    if isinstance(node,list):
        if any(item is target for item in node):return node
        children=node
    elif isinstance(node,dict):children=node.values()
    else:return None
    for child in children:
        found=_siblings(child,target)
        if found is not None:return found
    return None


def repair_table_prefixes(markdown, document, table_ids):
    blocks = _pipe_blocks(markdown)
    changes = []
    report = []
    for table in _tables(document):
        if table.get('id') not in table_ids:
            continue
        width, height = table['number of columns'], table['number of rows']
        matches = []
        for block in blocks:
            if block['page'] != table['page number']:
                continue
            lines = markdown[block['start']:block['end']].splitlines()
            if len(lines) != height+1:
                continue
            rows = [_pipe_cells(line) for line in lines]
            if len(rows[0]) != width+1 or any(len(r)!=width for r in rows[1:]):
                continue
            prefix = rows[0][0]
            if markdown_body(prefix).strip():
                continue
            refs = IMAGE_PATTERN.findall(prefix)
            # A detached image must actually be a standalone preceding JSON
            # node, not a guessed relocation of a table-cell image.
            if refs:
                siblings=_siblings(document,table)
                if siblings is None:continue
                index=next(i for i,item in enumerate(siblings) if item is table)
                previous=siblings[index-1] if index else {}
                if (len(refs)!=1 or previous.get('type')!='image'
                    or previous.get('page number')!=table['page number']
                    or previous.get('source')!=refs[0].strip('<>')):continue
            actual = [rows[0][1:]]+rows[2:]
            expected = [['']*width for _ in range(height)]
            for row in table['rows']:
                for cell in row['cells']:
                    expected[cell['row number']-1][cell['column number']-1]=content(cell)
            if any(_text_signature(markdown_body(a))!=_text_signature(b)
                   for ar,er in zip(actual,expected) for a,b in zip(ar,er)):
                continue
            fixed='|'+ '|'.join(rows[0][1:])+'|'
            replacement=(prefix+'\n\n' if prefix else '')+fixed+'\n'+'\n'.join(lines[1:])
            # A following line may contain pipes without starting with one.
            # Markdown parsers can otherwise swallow it as another table row.
            replacement+='\n\n'
            original=markdown[block['start']:block['end']]
            if IMAGE_PATTERN.findall(original)!=IMAGE_PATTERN.findall(replacement):continue
            matches.append((block['start'],block['end'],replacement))
        note={'table_id':table['id'],'page':table['page number']}
        if len(matches)==1:
            changes.append(matches[0]);report.append(note|{'status':'prefix_detached','all_cell_strings_match':True,'columns':width,'rows':height,'merged_geometry':'not_represented_by_pipe_tables'})
        else:report.append(note|{'status':'held','reason':'no_unique_fully_verified_match'})
    # Reject multiple tables claiming one block instead of choosing arbitrarily.
    if len({(a,b) for a,b,_ in changes})!=len(changes):
        return markdown,{'changes':0,'tables':report,'issue':'ambiguous_source_claim'}
    for start,end,text in sorted(changes,reverse=True):markdown=markdown[:start]+text+markdown[end:]
    return markdown,{'changes':len(changes),'tables':report}
