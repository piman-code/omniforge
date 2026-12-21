"""Isolated local AnyDoc API worker. No hosted OCR or ambient credentials."""
import html
import copy
import hashlib
import io
import json
from pathlib import Path
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

FIELDS = {
    'Document': ('blocks', 'notes', 'assets'),
    'Block': ('kind', 'level', 'anchor', 'content', 'list', 'table', 'blocks', 'lang', 'text'),
    'Inline': ('kind', 'text', 'style', 'content', 'target', 'alt', 'source', 'anchor', 'note_id', 'checked'),
    'Style': ('bold', 'italic', 'strike', 'code'),
    'LinkTarget': ('kind', 'value'), 'ImageSource': ('kind', 'url', 'asset_id'),
    'List': ('marker', 'start', 'items'), 'ListItem': ('blocks', 'marker_label'),
    'Table': ('grid', 'header_rows', 'kind'),
    'CellSlot': ('kind', 'cell', 'origin_row', 'origin_col'),
    'Cell': ('blocks', 'col_span', 'row_span'), 'Note': ('id', 'kind', 'blocks'),
    'Asset': ('id', 'media_type', 'origin_part'),
}


def serialize(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [serialize(item) for item in value]
    fields = FIELDS[type(value).__name__]
    return {field: serialize(getattr(value, field)) for field in fields}


def preserve_pptx_slide_number_text(data):
    """Expose only explicitly stored slide-number text to the local parser.

    This is an engine-input adapter, not a numbering calculation or an output
    string deduplicator. A field becomes one equivalent run in its original
    paragraph position, so unrelated text with the same value is unaffected.
    The source package and raw native-engine output remain unchanged.
    """
    a = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    p = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
    root = ET.fromstring(data)
    evidence = []

    def empty_ppr(part):
        return (part.tag == a + 'pPr' and not part.attrib
                and not len(part) and not (part.text or '').strip())

    def plain_field(field):
        return (len(field.findall(a + 't')) == 1
                and all(part.tag in {a + 'rPr', a + 't'} or empty_ppr(part)
                        for part in field))

    blocked_fields, placeholder_fields = set(), set()
    parents = {child: parent for parent in root.iter() for child in parent}
    for shape in root.iter(p + 'sp'):
        placeholders = [ph for ph in shape.iter(p + 'ph') if ph.get('type') == 'sldNum']
        if not placeholders:
            continue
        fields = list(shape.iter(a + 'fld'))
        numbers = [field for field in fields if field.get('type') == 'slidenum']
        if not numbers:
            continue
        # AnyDoc omits sldNum placeholder shapes as well as a:fld. Only a
        # dedicated shape containing stored number fields can be exposed.
        # Extra body runs, other fields, semantic pPr or line breaks require
        # interpretation, so leave that complete shape unchanged.
        nonempty = [f for f in numbers if (f.findtext(a + 't') or '').strip()]
        safe = (len(placeholders) == 1 and len(fields) == len(numbers) and nonempty
                and all(plain_field(field) for field in numbers)
                and not any((t.text or '').strip() for run in shape.iter(a + 'r') for t in run.iter(a + 't'))
                and not any(True for _ in shape.iter(a + 'br')))
        if safe:
            parents[placeholders[0]].remove(placeholders[0])
            placeholder_fields.update(numbers)
        else:
            blocked_fields.update(numbers)
    for paragraph_index, paragraph in enumerate(root.iter(a + 'p')):
        for inline_index, child in enumerate(list(paragraph)):
            if child.tag != a + 'fld' or child.get('type') != 'slidenum':
                continue
            texts = child.findall(a + 't')
            text = texts[0].text if len(texts) == 1 else None
            record = {'paragraph_index': paragraph_index, 'inline_index': inline_index,
                      'stored_text': text, 'status': 'empty_stored_text_unmodified'}
            if child in blocked_fields and text is not None and text.strip():
                record['status'] = 'unsupported_placeholder_shape_unmodified'
            elif text is not None and text.strip():
                # Unexpected field children may carry semantics that a normal
                # text run cannot represent. Keep them unchanged and explicit.
                if plain_field(child):
                    # PowerPoint stores an empty field-local pPr as well. It
                    # conveys no paragraph semantics and is not valid in a:r.
                    for part in list(child):
                        if empty_ppr(part):
                            child.remove(part)
                    child.tag = a + 'r'
                    child.attrib.clear()
                    record['status'] = 'stored_text_preserved_as_inline_run'
                    if child in placeholder_fields:
                        record['source_placeholder'] = 'sldNum'
                        record['placeholder_removed_from_engine_input_only'] = True
                else:
                    record['status'] = 'unsupported_field_structure_unmodified'
            elif len(texts) != 1:
                record['status'] = 'unsupported_field_structure_unmodified'
            evidence.append(record)
    if not any(item['status'] == 'stored_text_preserved_as_inline_run' for item in evidence):
        return data, evidence
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), evidence


def pptx_field_holds(slides):
    """Keep conservative field decisions visible in existing quality warnings."""
    reasons = ['pptx_slidenum_field_structure_unverified'] if any(
        record['status'].startswith('unsupported_') for slide in slides
        for record in slide.get('source_display_numbers', [])) else []
    if any(slide.get('empty_table_preservation') for slide in slides):
        reasons.append('pptx_empty_table_drawing_placement_unverified')
    return reasons


def pptx_slide_parts(package, relationship_id):
    """Keep the selected slide and its transitive OPC dependencies.

    Presentation-level masters/themes and each referenced layout, image, note
    or internal link remain intact. The visited set terminates master/layout
    and slide/notes cycles. No original package bytes are rewritten on disk.
    """
    names = set(package.namelist())
    if len(names) != len(package.infolist()) or '[Content_Types].xml' not in names:
        raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
    path = 'ppt/_rels/presentation.xml.rels'
    relationships = ET.fromstring(package.read(path))
    selected = [r for r in relationships if r.get('Type', '').endswith('/slide')
                and r.get('Id') == relationship_id and r.get('TargetMode') != 'External']
    if len(selected) != 1:
        raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
    for relation in list(relationships):
        if relation.get('Type', '').endswith('/slide') and relation.get('Id') != relationship_id:
            relationships.remove(relation)
    replacement = ET.tostring(relationships, encoding='utf-8', xml_declaration=True)
    included, pending = {'[Content_Types].xml'}, ['']
    while pending:
        part = pending.pop()
        if part in included:
            continue
        if part:
            if part not in names:
                raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
            included.add(part)
            directory, base = posixpath.split(part)
            relpath = posixpath.join(directory, '_rels', base + '.rels')
        else:
            relpath = '_rels/.rels'
        if relpath not in names:
            if not part:
                pending.append('ppt/presentation.xml')
            continue
        included.add(relpath)
        graph = ET.fromstring(replacement if relpath == path else package.read(relpath))
        for relation in graph:
            if relation.get('TargetMode') == 'External':
                continue
            target = unquote(relation.get('Target', ''))
            if not target or '\\' in target or '#' in target or '?' in target:
                raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
            resolved = posixpath.normpath(target.lstrip('/') if target.startswith('/') else
                                         posixpath.join(posixpath.dirname(part), target))
            if resolved == '..' or resolved.startswith('../') or resolved not in names:
                raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
            if resolved not in included:
                pending.append(resolved)
    return included, replacement


def pptx_document(data, anydoc, raw_stream=None, native=None):
    """Keep authoritative slide boundaries using the existing local parser.

    The AnyDoc canonical model flattens presentations. Restrict only the
    presentation's slide list per parse; retain layouts, relationships and
    media unchanged. Content within each slide stays in the engine's order.
    """
    ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        presentation = ET.fromstring(package.read('ppt/presentation.xml'))
        listing = presentation.find('p:sldIdLst', ns)
        relationships = ET.fromstring(package.read('ppt/_rels/presentation.xml.rels'))
        targets = {r.get('Id'): unquote(r.get('Target', '')) for r in relationships
                   if r.get('Type', '').endswith('/slide') and r.get('TargetMode') != 'External'}
        slides = list(listing) if listing is not None else []
        # Bound the adapter's repeated work independently of native limits.
        if not slides or len(slides) > 1000:
            raise ValueError('PPTX_SLIDE_RESOURCE_LIMIT')
        # Charge the actual selected dependency packages, rather than copying
        # every unrelated slide/media file once per slide. Preserve the same
        # aggregate 1 GiB work limit and reject before invoking any parser.
        repeated_bytes = 0
        for slide in slides:
            parts, replacement = pptx_slide_parts(package, slide.get('{' + ns['r'] + '}id'))
            repeated_bytes += sum(package.getinfo(name).file_size for name in parts)
            repeated_bytes += max(0, len(replacement) - package.getinfo('ppt/_rels/presentation.xml.rels').file_size)
            if repeated_bytes > 1024 * 1024 * 1024:
                raise ValueError('PPTX_SLIDE_RESOURCE_LIMIT')
        combined = {'blocks': [], 'notes': [], 'assets': []}
        asset_objects, asset_keys, slide_map = [], {}, []
        for ordinal, slide in enumerate(slides, 1):
            rid = slide.get('{' + ns['r'] + '}id')
            target = targets.get(rid)
            if not target:
                raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
            part = posixpath.normpath(posixpath.join('ppt', target)) if not target.startswith('/') else target.lstrip('/')
            if not part.startswith('ppt/') or part not in package.namelist():
                raise ValueError('PPTX_SLIDE_RELATIONSHIP_INVALID')
            one = ET.fromstring(package.read('ppt/presentation.xml'))
            one_list = one.find('p:sldIdLst', ns)
            for child in list(one_list):
                if child.get('{' + ns['r'] + '}id') != rid:
                    one_list.remove(child)
            slide_xml, number_fields = preserve_pptx_slide_number_text(package.read(part))
            parts, selected_relationships = pptx_slide_parts(package, rid)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as subset:
                for info in package.infolist():
                    if info.filename not in parts:
                        continue
                    subset.writestr(copy.copy(info), ET.tostring(one, encoding='utf-8', xml_declaration=True)
                                    if info.filename == 'ppt/presentation.xml' else
                                    selected_relationships if info.filename == 'ppt/_rels/presentation.xml.rels' else
                                    slide_xml if info.filename == part else package.read(info))
            parsed = anydoc.to_document(buffer.getvalue(), 'pptx')
            if raw_stream is not None:
                raw_stream.write(native.to_markdown_bytes(buffer.getvalue(), 'pptx'))
                raw_stream.write('\n\n')
            structured = serialize(parsed)
            empty_tables = preserve_empty_pptx_tables(slide_xml, structured)
            remap = {}
            for asset, info in zip(parsed.assets, structured['assets']):
                key = (asset.origin_part, asset.media_type, hashlib.sha256(asset.data).hexdigest())
                if key not in asset_keys:
                    asset_keys[key] = len(asset_objects)
                    info['id'] = asset_keys[key]
                    combined['assets'].append(info)
                    asset_objects.append(asset)
                remap[asset.id] = asset_keys[key]
            note_ids = {note['id']: f'slide-{ordinal}-' + note['id'] for note in structured['notes']}

            def references(value):
                if isinstance(value, list):
                    for child in value:
                        references(child)
                elif isinstance(value, dict):
                    if value.get('kind') == 'asset':
                        value['asset_id'] = remap[value['asset_id']]
                    if value.get('kind') == 'note_ref' and value.get('note_id') in note_ids:
                        value['note_id'] = note_ids[value['note_id']]
                    for child in value.values():
                        references(child)

            references(structured['blocks'])
            references(structured['notes'])
            for note in structured['notes']:
                note['id'] = note_ids[note['id']]
            start = len(combined['blocks'])
            combined['blocks'].append({'kind': 'heading', 'level': 2,
                                      'content': [{'kind': 'text', 'text': f'슬라이드 {ordinal}'}]})
            combined['blocks'].extend(structured['blocks'])
            combined['notes'].extend(structured['notes'])
            mapping = {'ordinal': ordinal, 'part': part, 'relationship_id': rid,
                       'block_start': start, 'block_end_exclusive': len(combined['blocks'])}
            if number_fields:
                mapping['source_display_numbers'] = number_fields
            if empty_tables:
                mapping['empty_table_preservation'] = empty_tables
            slide_map.append(mapping)
    return combined, asset_objects, slide_map


def preserve_empty_pptx_tables(slide_xml, document):
    """Keep empty source grids omitted by AnyDoc, without inventing values.

    Only the current, relationship-verified slide is inspected. Appendices
    preserve structure; exact drawing placement remains explicitly unverified.
    If any native table exists, do not guess which source table it represents.
    """
    if any(block.get('kind') == 'table' for block in document['blocks']):
        return []
    a = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    sources = list(ET.fromstring(slide_xml).iter(a + 'tbl'))
    a16 = '{http://schemas.microsoft.com/office/drawing/2014/main}'
    allowed_children = {
        'tbl': {'tblPr','tblGrid','tr'}, 'tblPr': {'tableStyleId'},
        'tblGrid': {'gridCol'}, 'gridCol': {'extLst'}, 'tr': {'tc','extLst'},
        'tc': {'txBody','tcPr'}, 'txBody': {'bodyPr','lstStyle','p'},
        'p': {'pPr','r','endParaRPr'}, 'r': {'rPr','t'},
        'bodyPr': set(), 'lstStyle': set(), 'pPr': set(), 'rPr': set(),
        'endParaRPr': set(), 'tcPr': set(), 't': set(), 'tableStyleId': set()}

    def empty_structure(node, parent=None):
        # Known ID-only extensions are metadata, not cell content. Any other
        # extension, namespace, equation, object or nested table is held.
        if node.tag == a + 'extLst':
            expected = {'gridCol': ('{9D8B030D-6E8A-4147-A177-3AD203B41FA5}', 'colId'),
                        'tr': ('{0D108BD9-81ED-4DB2-BD59-A6C34878D82A}', 'rowId')}.get(parent)
            if not expected or node.attrib or len(node) != 1:
                return False
            ext = node[0]
            if ext.tag != a + 'ext' or ext.attrib != {'uri': expected[0]} or len(ext) != 1:
                return False
            identifier = ext[0]
            return (identifier.tag == a16 + expected[1] and len(identifier) == 0 and
                    set(identifier.attrib) == {'val'} and identifier.get('val','').isdigit() and
                    not any((n.text or '').strip() or (n.tail or '').strip() for n in node.iter()))
        if not node.tag.startswith(a):
            return False
        local = node.tag[len(a):]
        if local not in allowed_children or any('}' in key and
                not (local == 't' and key == '{http://www.w3.org/XML/1998/namespace}space')
                for key in node.attrib):
            return False
        if local == 'tableStyleId':
            if not re.fullmatch(r'\{[0-9A-Fa-f-]{36}\}', node.text or ''):
                return False
        elif (node.text or '').strip() or (local == 't' and node.text):
            return False
        if local == 'tc' and (any(node.get(key) not in (None, '1') for key in ('rowSpan','gridSpan')) or
                any(node.get(key) not in (None, '0', 'false') for key in ('hMerge','vMerge'))):
            return False
        return all(not (child.tail or '').strip() and (
                   child.tag == a + 'extLst' and empty_structure(child, local) or
                   child.tag.startswith(a) and child.tag[len(a):] in allowed_children[local] and
                   empty_structure(child, local)) for child in node)

    # Mixed populated/empty tables cannot be joined to native output by text.
    if any(not empty_structure(table) for table in sources):
        return []
    preserved = []
    for ordinal, table in enumerate(sources):
        rows = table.findall(a + 'tr')
        columns = table.find(a + 'tblGrid')
        width = len(columns) if columns is not None else 0
        if not rows or not width or len(rows) * width > 100000:
            continue
        # Merged grids and non-text controls require a separate proved mapping.
        cells = [row.findall(a + 'tc') for row in rows]
        if any(len(row) != width for row in cells) or any(
                any(cell.get(key) not in (None, '1') for key in ('rowSpan', 'gridSpan')) or
                cell.get('hMerge') == '1' or cell.get('vMerge') == '1' or
                any(node.tag.rsplit('}', 1)[-1] in {'blip', 'graphic', 'object', 'fld'} for node in cell.iter())
                for row in cells for cell in row):
            continue
        grid = [[{'kind':'origin','cell':{'blocks':[], 'row_span':1,'col_span':1}}
                 for _ in range(width)] for _ in rows]
        document['blocks'].append({'kind':'table','table':{'grid':grid,'header_rows':0,'kind':'data'}})
        preserved.append({'source_table_index':ordinal,'rows':len(rows),'cols':width,
                          'source_cells_empty':True,'placement':'slide_structure_appendix',
                          'quality_approval':False})
    return preserved


def render_document(document, assets):
    """Render the canonical grid, including spans and nested cell blocks."""
    held = []

    def walk(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    def anchor_valid(value):
        return (isinstance(value, str) and 0 < len(value) <= 2048 and
                not re.search(r'[\x00-\x1f\x7f:/\\#%\ud800-\udfff]', value))

    def heading_text(values):
        parts = []
        for item in values or []:
            if item.get('kind') in {'text', 'math'}:
                parts.append(item.get('text') or '')
            elif item.get('kind') == 'link':
                parts.append(heading_text(item.get('content')))
            elif item.get('kind') == 'image':
                parts.append(item.get('alt') or 'image')
            elif item.get('kind') == 'line_break':
                parts.append('\n')
        return ''.join(parts)

    # Only source bookmarks bound to one actual top-level heading may become
    # active fragments. Match the reader's heading slug; never infer a target
    # from a link's label or activate an arbitrary source URL.
    anchor_counts, heading_counts, heading_anchors = {}, {}, {}
    for item in walk(document):
        value = item.get('anchor')
        if item.get('kind') and isinstance(value, str):
            anchor_counts[value] = anchor_counts.get(value, 0) + 1
    for block in document['blocks']:
        if block.get('kind') != 'heading':
            continue
        text = heading_text(block.get('content'))
        slug = re.sub(r'\s+', '-', re.sub(r'[^\w\s-]', '', text).strip().lower()) or 'section'
        heading_counts[slug] = heading_counts.get(slug, 0) + 1
        for item in walk(block):
            value = item.get('anchor')
            if item.get('kind') and anchor_valid(value):
                heading_anchors[value] = slug

    def inlines(values, html_mode=False, allow_links=True):
        parts = []
        for item in values or []:
            kind = item['kind']
            if kind in ('text', 'math'):
                text = item.get('text') or ''
                rendered = text
                if not html_mode and not (item.get('style') or {}).get('code'):
                    # Source text is literal, not authored Markdown. Escape
                    # punctuation that can create lists, headings or links.
                    rendered = re.sub(r'([\\`*_{}\[\]()#!|+\-.])', r'\\\1', rendered)
                # Escape source Markdown punctuation before encoding HTML.
                # Escaping an entity's '#' would turn an apostrophe into the
                # visible text "x27" and interrupt the original words.
                rendered = html.escape(rendered)
                for key, tag in [('code', 'code'), ('bold', 'strong'), ('italic', 'em'), ('strike', 'del')]:
                    if (item.get('style') or {}).get(key):
                        rendered = '<' + tag + '>' + rendered + '</' + tag + '>'
                parts.append(rendered)
            elif kind == 'line_break':
                parts.append('<br>' if html_mode else '  \n')
            elif kind == 'link':
                label = inlines(item.get('content'), html_mode, False)
                target = item.get('target') if isinstance(item.get('target'), dict) else {}
                value = target.get('value')
                slug = heading_anchors.get(value) if isinstance(value, str) else None
                if not allow_links:
                    held.append('nested_link_target_not_activated')
                elif target.get('kind') != 'anchor':
                    held.append('link_target_external_or_unsupported')
                elif not anchor_valid(value):
                    held.append('internal_link_target_unsafe')
                elif anchor_counts.get(value, 0) > 1 or slug and heading_counts[slug] > 1:
                    held.append('internal_link_target_ambiguous')
                elif not slug:
                    held.append('internal_link_target_missing_heading')
                else:
                    href = '#' + slug
                    parts.append('<a href="' + html.escape(href, quote=True) + '">' + label + '</a>' if html_mode else '[' + label + '](' + href + ')')
                    continue
                parts.append(label)
            elif kind == 'image':
                source = item.get('source') or {}
                path = assets.get(source.get('asset_id')) if source.get('kind') == 'asset' else None
                alt = html.escape(item.get('alt') or 'image', quote=True)
                if not html_mode:
                    alt = re.sub(r'([\\\[\]])', r'\\\1', alt)
                if path:
                    parts.append(f'<img src="{path}" alt="{alt}">' if html_mode else f'![{alt}]({path})')
                else:
                    held.append('image_source_unavailable_or_external')
                    parts.append(alt)
            elif kind == 'note_ref':
                parts.append(html.escape(item.get('note_id') or ''))
            elif kind == 'checkbox':
                parts.append('[x]' if item.get('checked') else '[ ]')
            elif kind == 'anchor':
                continue
            else:
                held.append('unsupported_inline_' + str(kind))
        return ''.join(parts)

    def blocks(values, html_mode=False):
        output = []
        for block in values or []:
            kind = block['kind']
            if kind in ('paragraph', 'heading'):
                text = inlines(block.get('content'), html_mode)
                if html_mode:
                    output.append('<p>' + text + '</p>')
                else:
                    output.append(('#' * (block.get('level') or 1) + ' ' if kind == 'heading' else '') + text)
            elif kind == 'table':
                table = block['table']
                lines = ['<table>']
                for row in table['grid']:
                    lines.append('<tr>')
                    for slot in row:
                        if slot['kind'] == 'covered':
                            continue
                        cell = slot['cell']
                        rs, cs = cell['row_span'], cell['col_span']
                        if not isinstance(rs, int) or not isinstance(cs, int) or min(rs, cs) < 1:
                            raise ValueError('INVALID_TABLE_SPAN')
                        attrs = (f' rowspan="{rs}"' if rs > 1 else '') + (f' colspan="{cs}"' if cs > 1 else '')
                        lines.append('<td' + attrs + '>' + blocks(cell['blocks'], True) + '</td>')
                    lines.append('</tr>')
                lines.append('</table>')
                output.append('\n'.join(lines))
            elif kind == 'list':
                listing = block['list']
                tag = 'ul' if listing['marker'] == 'bullet' else 'ol'
                if html_mode:
                    output.append('<' + tag + '>' + ''.join('<li>' + blocks(item['blocks'], True) + '</li>' for item in listing['items']) + '</' + tag + '>')
                else:
                    for index, item in enumerate(listing['items']):
                        marker = item.get('marker_label') or ('-' if tag == 'ul' else str(listing['start'] + index) + '.')
                        output.append(marker + ' ' + blocks(item['blocks'], False).replace('\n', '\n  '))
            elif kind == 'block_quote':
                text = blocks(block.get('blocks'), html_mode)
                output.append('<blockquote>' + text + '</blockquote>' if html_mode else '> ' + text.replace('\n', '\n> '))
            elif kind in ('code_block', 'math'):
                text = html.escape(block.get('text') or '')
                output.append('<pre>' + text + '</pre>' if html_mode else text)
            elif kind == 'rule':
                output.append('<hr>' if html_mode else '---')
            else:
                held.append('unsupported_block_' + str(kind))
        return ('\n' if html_mode else '\n\n').join(output)

    markdown = blocks(document['blocks'])
    for note in document.get('notes', []):
        markdown += '\n\n[^' + html.escape(note['id']) + ']: ' + blocks(note['blocks'])
    return markdown + '\n', sorted(set(held))


def main():
    runtime, source, output = map(Path, sys.argv[1:4])
    sys.path.insert(0, str(runtime))
    import anydoc
    from anydoc import _anydoc as native
    data = source.read_bytes()
    # The parent supplies the structurally verified format; bytes are checked
    # again here. Never change the original filename to select a parser.
    kind = sys.argv[4]
    if kind not in {'doc', 'docx', 'ppt', 'pptx', 'xlsx'}:
        raise ValueError('ANYDOC_FORMAT_UNSUPPORTED')
    detected = anydoc.format_from_bytes(data)
    if detected is not None and detected != kind:
        raise ValueError('SOURCE_FORMAT_MISMATCH')
    if kind == 'pptx':
        with (output / 'source.anydoc.md').open('x', encoding='utf-8') as raw_stream:
            structured, document_assets, slide_map = pptx_document(data, anydoc, raw_stream, native)
        with (output / 'source-anydoc-provenance.json').open('x', encoding='utf-8') as handle:
            json.dump({'method': 'native_markdown_per_slide_dependency_package',
                       'source_is_original_whole_package': False,
                       'adapters': ['presentation_slide_selection', 'preserve_slide_number_text'],
                       'slide_order': 'presentation_relationship_order'}, handle, indent=2)
    else:
        document = anydoc.to_document(data, kind)
        structured, document_assets, slide_map = serialize(document), document.assets, []
    asset_paths = {}
    extensions = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif',
                  'image/bmp': '.bmp', 'image/tiff': '.tiff', 'image/svg+xml': '.svg',
                  'image/x-wmf': '.wmf', 'image/x-emf': '.emf'}
    if document_assets:
        (output / 'source_images').mkdir(mode=0o700)
    for asset, info in zip(document_assets, structured['assets']):
        relative = 'source_images/asset-' + str(info['id']).zfill(4) + extensions.get(asset.media_type, '.bin')
        with (output / relative).open('xb') as handle:
            handle.write(asset.data)
        info.update(path=relative, bytes=len(asset.data))
        asset_paths[info['id']] = relative
    # Native entry point cannot invoke hosted OCR, unlike the Python convenience wrapper.
    if kind != 'pptx':
        with (output / 'source.anydoc.md').open('x', encoding='utf-8') as handle:
            handle.write(native.to_markdown_bytes(data, kind))
    markdown, held = render_document(structured, asset_paths)
    held = sorted(set(held + pptx_field_holds(slide_map)))
    with (output / 'source.md').open('x', encoding='utf-8') as handle:
        handle.write(markdown)
    with (output / 'source.json').open('x', encoding='utf-8') as handle:
        json.dump({'engine': 'anydoc', 'format': kind,
                         'document': structured, 'held': held, 'slides': slide_map,
                         'slide_order': 'presentation_relationship_order' if slide_map else None,
                         'within_slide_order': 'native_engine_order_visual_order_unverified' if slide_map else None}, handle, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Exceptions may contain source text. Keep only fixed exception identity.
        code = str(exc) if str(exc) in {'SOURCE_FORMAT_MISMATCH', 'ANYDOC_FORMAT_UNSUPPORTED', 'INVALID_TABLE_SPAN', 'PPTX_SLIDE_RESOURCE_LIMIT', 'PPTX_SLIDE_RELATIONSHIP_INVALID'} else None
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__, 'code': code}), file=sys.stderr)
        sys.exit(1)
