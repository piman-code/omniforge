"""Source-preserving edits to links recognized by the installed CommonMark parser.

Only parser-confirmed spans can change. Code examples and HTML block contents
are not reparsed as Markdown. Ambiguous source mapping fails closed.
"""
import re
from bisect import bisect_left


def transform(markdown, destination=None, *, flatten_empty=False):
    if '[' not in markdown:
        return markdown, []
    from markdown_it import MarkdownIt
    from markdown_it.rules_inline.link import link
    from markdown_it.rules_inline.image import image
    parser = MarkdownIt('commonmark', {'html': True, 'inline_definitions': True}).enable('table')
    normalized = markdown.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '\ufffd')
    removed = [match.start() - index for index, match in enumerate(re.finditer(r'\r\n', markdown))]
    offsets = [0] + [m.end() for m in re.finditer('\n', normalized)]
    if offsets[-1] != len(normalized): offsets.append(len(normalized))
    edits = []
    records = []
    current_source = None

    def capture(rule, kind):
        def wrapped(state, silent):
            begin, count = state.pos, len(state.tokens)
            label_start = begin + (2 if kind == 'image' else 1)
            # Compute boundaries before recursive label tokenization mutates state.
            label_end = (state.md.helpers.parseLinkLabel(state, label_start - 1, kind == 'link')
                         if state.src[begin:label_start] == ('![' if kind == 'image' else '[') else -1)
            matched = rule(state, silent)
            if matched and not silent and state.src is current_source and label_end >= 0:
                token = next((t for t in state.tokens[count:] if t.type == ('image' if kind == 'image' else 'link_open')), None)
                if token is not None:
                    records.append((begin, state.pos, label_start, label_end, kind,
                                    token.attrGet('src' if kind == 'image' else 'href')))
            return matched
        return wrapped
    parser.inline.ruler.at('link', capture(link, 'link'))
    parser.inline.ruler.at('image', capture(image, 'image'))

    def inline(state):
        nonlocal current_source, records
        cursors = {}
        for token in state.tokens:
            if token.type != 'inline': continue
            current_source = token.content
            records = []
            token.children = []
            state.md.inline.parse(token.content, state.md, state.env, token.children)
            wanted = []
            literal_html = [(m.start(), m.end()) for m in re.finditer(r'<(pre|code)\b[^>]*>[\s\S]*?</\1\s*>', token.content, re.I)]
            for begin, end, label_start, label_end, kind, href in records:
                if any(start <= begin < stop for start, stop in literal_html): continue
                if flatten_empty and kind == 'link' and href == '':
                    # Keep label syntax exactly, including emphasis and image children.
                    wanted.extend([(begin, label_start, ''), (label_end, end, '')])
                    continue
                if destination is None: continue
                replacement = destination(href)
                if replacement == href: continue
                pos = label_end + 1
                if token.content[pos:pos + 1] != '(': continue  # Definition rewritten separately.
                pos += 1
                while pos < end and token.content[pos] in ' \t\n': pos += 1
                result = parser.helpers.parseLinkDestination(token.content, pos, end)
                if not result.ok: raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
                angled = token.content[pos:pos + 1] == '<'
                wanted.append((pos, result.pos, '<' + replacement + '>' if angled else replacement))
            if not wanted: continue
            if token.map is None: raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
            start, end = offsets[token.map[0]], offsets[token.map[1]]
            key = tuple(token.map)
            cursor = cursors.get(key, start)
            mapping = []
            for line in token.content.splitlines(keepends=True):
                content = line[:-1] if line.endswith('\n') else line
                found = normalized.find(content, cursor, end)
                if found < 0: raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
                mapping.extend(range(found, found + len(content)))
                cursor = found + len(content)
                if line.endswith('\n'):
                    newline = normalized.find('\n', cursor, end)
                    if newline < 0: raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
                    mapping.append(newline); cursor = newline + 1
            cursors[key] = cursor
            for a, b, value in wanted:
                if a == b: continue
                if b > len(mapping) or any(mapping[i] + 1 != mapping[i + 1] for i in range(a, b - 1)):
                    raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
                edits.append((mapping[a], mapping[b - 1] + 1, value))
    parser.core.ruler.at('inline', inline)
    tokens = parser.parse(normalized)
    if destination is not None:
        for token in tokens:
            if token.type != 'definition': continue
            href = token.meta['url']; replacement = destination(href)
            if replacement == href: continue
            start, end = offsets[token.map[0]], offsets[token.map[1]]
            raw = normalized[start:end]
            match = re.search(r'\[(?:\\.|[^\]\\])*\]:[ \t\n]*', raw)
            if match is None: raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
            result = parser.helpers.parseLinkDestination(raw, match.end(), len(raw))
            if not result.ok or parser.normalizeLink(result.str) != href:
                raise ValueError('BUNDLE_LINK_SOURCE_MAPPING_UNSUPPORTED')
            value = '<' + replacement + '>' if raw[match.end():match.end()+1] == '<' else replacement
            edits.append((start + match.end(), start + result.pos, value))
    edits = sorted(set(edits))
    previous = -1
    for start, end, _ in edits:
        if start < previous: raise ValueError('BUNDLE_LINK_EDIT_OVERLAP')
        previous = end
    result = markdown
    evidence = []
    for start, end, value in reversed(edits):
        a, b = start + bisect_left(removed, start), end + bisect_left(removed, end)
        result = result[:a] + value + result[b:]
        evidence.append({'start': a, 'end': b, 'replacement_characters': len(value)})
    if flatten_empty and edits and _rendered_without_empty_links(markdown) != _rendered_without_empty_links(result):
        raise ValueError('BUNDLE_EMPTY_LINK_PROJECTION_CHANGED')
    return result, list(reversed(evidence))


def _rendered_without_empty_links(markdown):
    # Removing brackets can change adjacent emphasis or turn a label into block
    # syntax. Require the same rendered structure after removing only empty
    # anchors; a changed label/format is held rather than silently accepted.
    from html.parser import HTMLParser
    from markdown_it import MarkdownIt
    class Structure(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.events = []; self.anchors = []
        def handle_starttag(self, tag, attrs):
            if tag == 'a':
                empty = dict(attrs).get('href') == ''
                self.anchors.append(empty)
                if empty: return
            self.events.append(('open', tag, tuple(attrs)))
        def handle_endtag(self, tag):
            if tag == 'a' and self.anchors and self.anchors.pop(): return
            self.events.append(('close', tag))
        def handle_startendtag(self, tag, attrs):
            self.events.append(('void', tag, tuple(attrs)))
        def handle_data(self, data):
            if self.events and self.events[-1][0] == 'text':
                self.events[-1] = ('text', self.events[-1][1] + data)
            else: self.events.append(('text', data))
        def handle_comment(self, data): self.events.append(('comment', data))
    output = Structure()
    output.feed(MarkdownIt('commonmark', {'html': True}).enable('table').render(markdown))
    return output.events


def flatten_empty_files(files):
    """Publish safe Markdown and retain exact engine bytes as inert .md.txt files."""
    import hashlib
    adjustments = []
    for name, data in list(files.items()):
        if not name.endswith('.md'): continue
        projected, edits = transform(data.decode('utf-8'), flatten_empty=True)
        if not edits: continue
        raw_name = name + '.txt'
        if raw_name in files and files[raw_name] != data:
            raise ValueError('BUNDLE_RAW_MARKDOWN_PATH_COLLISION')
        files[raw_name] = data
        files[name] = projected.encode('utf-8')
        adjustments.append({'markdown': name, 'raw_markdown': raw_name,
                            'raw_sha256': hashlib.sha256(data).hexdigest(),
                            'projection_sha256': hashlib.sha256(files[name]).hexdigest(),
                            'empty_link_count': len(edits) // 2, 'edits': edits})
    return adjustments
