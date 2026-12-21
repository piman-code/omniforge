"""Independent local HWPX ownership/paragraph evidence, never an AI oracle.

ZIP entry order is not document reading order. Only a complete unambiguous
manifest spine authorizes story order. The numeric fallback is disclosed and
cannot authorize a content repair.
"""
import hashlib
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter


def paragraph_value(value):
    """Allow rendering's horizontal-space collapse, never join words/lines."""
    return '\n'.join(re.sub(r'[ \t]+', ' ', line).strip()
                     for line in value.replace('\r\n', '\n').replace('\r', '\n').split('\n')).strip()


def reading_order_evidence(reference, document):
    """Source-owned story sequence vs IR; no guessed coordinate sorting."""
    source, blocks = reference.get('hwpx_body_sequence', []), document.get('blocks', [])
    order = reference.get('hwpx_section_order', {})
    evidence = {'method': 'manifest_spine_source_owned_story_sequence_vs_native_blocks',
                'source_sequence_items': len(source), 'matched_items': 0,
                'unmatched_source_locations': [], 'unsupported_source_stories': 0,
                'sections_verified': bool(order.get('verified')), 'source_is_visual_ground_truth': False,
                'engine_reordered': False, 'review_completed': False}
    if not order.get('verified'):
        return {**evidence, 'status': 'not_verified', 'holds': order.get('holds', [])}
    observed = []
    for index, block in enumerate(blocks):
        if block.get('source_role') in {'header', 'footer'}:
            continue
        if block.get('type') == 'table':
            observed.append(('table', block.get('table', {}).get('sourceId'), index))
        elif block.get('type') in {'paragraph', 'heading'}:
            observed.append(('paragraph', paragraph_value(block.get('text', '')), index))
    cursor = 0
    for item in source:
        if item['kind'] == 'paragraph' and not item.get('supported'):
            evidence['unsupported_source_stories'] += 1
            continue
        identity = (item['kind'], item.get('source_id') if item['kind'] == 'table'
                    else paragraph_value(item['text']))
        matches = [i for i in range(cursor, len(observed)) if observed[i][:2] == identity]
        if not matches:
            evidence['unmatched_source_locations'].append({'part': item['part'], 'locator': item['locator']})
        else:
            cursor = matches[0] + 1
            evidence['matched_items'] += 1
    expected_counts = Counter((item['kind'], item.get('source_id') if item['kind'] == 'table'
                               else paragraph_value(item['text'])) for item in source
                              if item['kind'] == 'table' or item.get('supported'))
    observed_counts = Counter(item[:2] for item in observed)
    evidence['owned_value_occurrence_difference'] = sum(abs(count - observed_counts[identity])
                                                       for identity, count in expected_counts.items())
    evidence['duplicate_occurrences_checked'] = True
    evidence['native_unmapped_story_items'] = sum(count for identity, count in observed_counts.items()
                                                if identity not in expected_counts)
    evidence['limits'] = ['styled_or_inline_object_stories_require_separate_review',
                          'unmapped_native_stories_are_not_automatically_approved',
                          'images_and_equations_are_separate_acceptance_dimensions']
    evidence['status'] = ('difference_observed' if evidence['unmatched_source_locations'] or evidence['owned_value_occurrence_difference'] else
                          'partially_verified' if evidence['unsupported_source_stories'] or evidence['native_unmapped_story_items'] else
                          'owned_story_order_matches_native_ir' if source else 'not_verified')
    return evidence


def local(node):
    return node.tag.rsplit('}', 1)[-1]


def section_order(archive):
    names = archive.namelist()
    sections = [n for n in names if re.fullmatch(r'(?:Contents/)?[Ss]ection\d+\.xml', n)]
    numeric = sorted(sections, key=lambda n: (int(re.search(r'(\d+)\.xml$', n).group(1)), n))
    evidence = {'method': 'independent_manifest_spine', 'verified': False,
                'sections': numeric, 'holds': []}
    if len(names) != len(set(names)):
        evidence['holds'].append('duplicate_package_entries')
        return evidence
    manifests = [n for n in ('Contents/content.hpf', 'content.hpf') if n in names]
    if len(manifests) != 1:
        evidence['holds'].append('manifest_missing_or_ambiguous')
        return evidence
    manifest = manifests[0]
    root = ET.fromstring(archive.read(manifest))
    ids, ambiguous = {}, False
    for item in root.iter():
        if local(item) != 'item':
            continue
        identity, href = item.get('id'), item.get('href', '')
        if not identity or not href:
            continue
        # Normalize only package-local references, reject escapes/URL/query.
        if re.search(r'[:?#\\]', href) or href.startswith('/'):
            ambiguous = True
            continue
        path = posixpath.normpath(posixpath.join(posixpath.dirname(manifest), href))
        if href.startswith('Contents/') and manifest.startswith('Contents/'):
            path = posixpath.normpath(href)
        if path.startswith('../') or path == '..':
            ambiguous = True
            continue
        if identity in ids:
            ambiguous = True
        ids[identity] = path
    refs = [n.get('idref') for n in root.iter() if local(n) == 'itemref']
    resolved, missing = [], False
    for identity in refs:
        path = ids.get(identity)
        if path is None or path not in names:
            missing = True
        elif path in sections:
            resolved.append(path)
    if ambiguous or missing or not refs or len(resolved) != len(set(resolved)) or set(resolved) != set(sections):
        evidence['holds'].append('incomplete_or_ambiguous_manifest_spine')
        return evidence
    evidence.update(verified=True, sections=resolved, manifest=manifest)
    return evidence


def paragraph(node):
    pieces, supported = [], node.get('styleIDRef', '0') == '0'
    allowed = {'p', 'run', 't', 'lineBreak', 'tab', 'linesegarray', 'lineseg'}
    for child in node.iter():
        tag = local(child)
        if tag not in allowed:
            supported = False
        if tag == 'run' and child.get('charPrIDRef', '0') != '0':
            supported = False
    # Read hp:t controls in place, including child.tail, never outside this t.
    def content(t):
        parts = [t.text or '']
        for child in t:
            tag = local(child)
            if tag == 'lineBreak':
                parts.append('\n')
            elif tag == 'tab':
                parts.append('\t')
            else:
                parts.append(''.join(child.itertext()))
            parts.append(child.tail or '')
        return ''.join(parts)
    def owned(current):
        for child in current:
            tag = local(child)
            if tag == 't':
                pieces.append(content(child))
            elif tag not in {'tbl', 'tc', 'header', 'footer', 'drawText', 'p'}:
                owned(child)
    owned(node)
    return {'text': ''.join(pieces), 'source_id': node.get('id'),
            'supported': supported}


def source_reference(path):
    fragments, cells, images, tables, body, running = [], [], [], [], [], []
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > 100000 or sum(i.file_size for i in infos) > 512 * 1024 * 1024:
            raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
        order = section_order(archive)
        for name in archive.namelist():
            if re.search(r'(?:/media/|BinData/)', name, re.I) and not name.endswith('/'):
                raw = archive.read(name)
                images.append({'part': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        for section_index, name in enumerate(order['sections']):
            root = ET.fromstring(archive.read(name))
            parents = {child: parent for parent in root.iter() for child in parent}
            def ancestors(node):
                result, parent = [], parents.get(node)
                while parent is not None:
                    result.append(parent)
                    parent = parents.get(parent)
                return result
            for locator, node in enumerate(root.iter()):
                tag = local(node)
                lineage = [local(n) for n in ancestors(node)]
                if tag == 't':
                    # Paragraph-aware evidence below is authoritative for cells.
                    value = ''.join(node.itertext())
                    if value:
                        fragments.append({'part': name, 'locator': locator, 'text': value})
                if tag == 'p' and not any(t in lineage for t in ('tc', 'header', 'footer', 'drawText', 'caption')):
                    item = paragraph(node)
                    if item['text']:
                        body.append({**item, 'part': name, 'locator': locator,
                                     'section_ordinal': section_index, 'kind': 'paragraph'})
                if tag in {'header', 'footer'}:
                    paras = [paragraph(p) for p in node.iter() if local(p) == 'p']
                    allowed_running = {'header', 'footer', 'subList', 'p', 'run', 't',
                                       'lineBreak', 'tab', 'linesegarray', 'lineseg'}
                    simple = (bool(paras) and all(p['supported'] for p in paras) and
                              all(local(n) in allowed_running for n in node.iter()))
                    running.append({'role': tag, 'part': name, 'source_locator': locator,
                                    'text': '\n'.join(p['text'] for p in paras).strip(), 'supported': simple})
                if tag != 'tbl':
                    continue
                scope = ('nested' if 'tbl' in lineage else 'header_footer' if any(t in lineage for t in ('header', 'footer'))
                         else 'drawing' if 'drawText' in lineage else 'body')
                origins = []
                for row in node:
                    if local(row) != 'tr':
                        continue
                    for cell in row:
                        if local(cell) != 'tc':
                            continue
                        fields = {local(n): n for n in cell}
                        if 'cellAddr' not in fields or 'cellSpan' not in fields:
                            raise ValueError('HWPX_CELL_RELATION_MISSING')
                        addr, span = fields['cellAddr'], fields['cellSpan']
                        r, c = int(addr.get('rowAddr', '-1')), int(addr.get('colAddr', '-1'))
                        rs, cs = int(span.get('rowSpan', '1')), int(span.get('colSpan', '1'))
                        if min(r, c) < 0 or min(rs, cs) < 1 or (r + rs) * (c + cs) > 100000:
                            raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                        sublist = fields.get('subList')
                        paras = [paragraph(p) for p in sublist if local(p) == 'p'] if sublist is not None else []
                        value = '\n'.join(p['text'] for p in paras)
                        simple = (bool(paras) and all(p['supported'] for p in paras) and
                                  cell.get('protect', '0') == '0')
                        item = {'row': r, 'col': c, 'rowspan': rs, 'colspan': cs,
                                'text': value, 'paragraphs': paras, 'plain_paragraphs_verified': simple}
                        origins.append(item)
                        cells.append({'part': name, 'locator': f'{locator}:{r},{c}', 'text': value,
                                      'paragraphs': paras})
                if origins:
                    tables.append({'part': name, 'rows': max(c['row'] + c['rowspan'] for c in origins),
                                   'cols': max(c['col'] + c['colspan'] for c in origins),
                                   'cells': sorted(origins, key=lambda c: (c['row'], c['col'])),
                                   'source_id': node.get('id'), 'scope': scope,
                                   'section_ordinal': section_index})
                    if scope == 'body':
                        body.append({'kind': 'table', 'source_id': node.get('id'), 'part': name,
                                     'locator': locator, 'section_ordinal': section_index})
    return {'method': 'independent_hwpx_manifest_owned_paragraphs', 'fragments': fragments,
            'cells': cells, 'images': images, 'tables': tables,
            'hwpx_section_order': order, 'hwpx_body_sequence': body,
            'hwpx_running_sources': {'source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                     'verified': order['verified'], 'running_controls': running,
                                     'body_paragraph_texts': [p['text'] for p in body if p['kind'] == 'paragraph']},
            'limitations': ['rendered_screen_not_checked', 'complex_cell_stories_not_repaired',
                            'equations_charts_drawing_text_and_formatting_may_be_incomplete']}
