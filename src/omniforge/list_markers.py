"""Retain literal source symbols replaced by Markdown unordered-list markers.

Only direct ODL lists are handled. Source glyphs in each item's coordinates
must agree; page-local line matching is exact and unambiguous. No labels or
meaning are inferred from a glyph's shape.
"""
from collections import Counter
from html import escape
import re
import unicodedata

from .quality import PAGE_PATTERN


def signature(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if not c.isspace())


def preserve_list_symbols(markdown, document, pdf):
    markers = list(PAGE_PATTERN.finditer(markdown))
    sections = {int(m.group(1)): (m.end(), markers[i+1].start() if i+1 < len(markers) else len(markdown))
                for i, m in enumerate(markers)}
    candidates = []
    report = []
    for node in document.get('kids', []):
        if node.get('type') != 'list' or node.get('numbering style') != 'unordered':
            continue
        for item in node.get('list items', []):
            text = item.get('content', '')
            prefix = re.match(r'^(\S)\s+(.+)$', text, flags=re.S)
            if not prefix or unicodedata.category(prefix[1]) != 'So':
                continue
            number = item.get('page number')
            box = item.get('bounding box')
            note = {'page': number, 'node_id': item.get('id'), 'source_symbol': f'U+{ord(prefix[1]):04X}'}
            if number not in sections or not box or not 1 <= number <= len(pdf):
                report.append(note | {'status': 'held', 'reason': 'missing_source_coordinates'})
                continue
            page = pdf[number-1]
            glyphs = [g for block in page.get_text('rawdict')['blocks'] if block['type']==0
                      for line in block['lines'] for span in line['spans'] for g in span['chars']]
            selected = ''.join(g['c'] for g in glyphs
                if box[0] <= (g['bbox'][0]+g['bbox'][2])/2 < box[2]
                and box[1] <= page.rect.height-(g['bbox'][1]+g['bbox'][3])/2 < box[3])
            if signature(selected) != signature(text):
                report.append(note | {'status':'held','reason':'source_glyph_sequence_difference'})
                continue
            start, end = sections[number]
            pattern = re.compile(r'(?m)^[ \t]*[-+*][ \t]+' + re.escape(prefix[2]) + r'[ \t]*$')
            matches = list(pattern.finditer(markdown, start, end))
            if len(matches) != 1:
                report.append(note | {'status':'held','reason':'ambiguous_or_missing_markdown_line'})
                continue
            match = matches[0]
            candidates.append((match.start(), match.end(),
                '<p data-source-list-item="'+str(int(item['id']))+'">'+escape(text).replace('\n','<br>')+'</p>', note))
    claims = Counter((a,b) for a,b,_,_ in candidates)
    replacements = []
    for start,end,text,note in candidates:
        if claims[start,end] != 1:
            report.append(note | {'status':'held','reason':'ambiguous_source_claim'})
        else:
            replacements.append((start,end,text))
            report.append(note | {'status':'literal_symbol_preserved','source_glyphs_match':True})
    for start,end,text in sorted(replacements, reverse=True):
        markdown = markdown[:start]+text+markdown[end:]
    return markdown, {'changed_items':len(replacements),'items':report,'meaning_inferred':False}
