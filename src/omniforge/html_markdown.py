"""Local HTML to Markdown: nothing is fetched, nothing is executed.

Only the Python standard library reads the file. Scripts, styles, frames, form
controls, comments and elements hidden by their own attributes are dropped.
Images are never embedded: a remote image becomes a plain link, a local or
inline one a line of text. The result is written for Obsidian, so text that
would become a wikilink, an embed, a tag, a comment, math or a plugin code
block is escaped. Hiding done by a stylesheet class, by position or by colour
is not evaluated.
"""
from collections import Counter
import codecs
from html import escape
from html.parser import HTMLParser
import re
import sys
import unicodedata

MAX_BYTES = 32 * 1024 * 1024
MAX_DEPTH = 200
MAX_NODES = 1_000_000
MAX_TABLE_CELLS = 200_000
MAX_FRAGMENTS = 5000
MAX_STYLE = 65536
POLICY = 'no-fetch-no-script-v2'

VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'})
# Content that a browser does not lay out as page elements: only the element's own end tag closes it.
OPAQUE = frozenset({'script', 'style', 'template', 'noscript', 'noembed', 'noframes', 'iframe', 'title', 'textarea'})
DROPPED = OPAQUE | frozenset({'head', 'frame', 'frameset', 'object', 'applet', 'svg', 'canvas', 'audio', 'video', 'select',
                              'button', 'datalist', 'dialog'})
HEAD_ONLY = frozenset({'title', 'meta', 'link', 'style', 'script', 'base', 'noscript', 'template'})
BLOCK = frozenset({'address', 'article', 'aside', 'blockquote', 'body', 'caption', 'center', 'dd', 'details', 'dir', 'div', 'dl', 'dt',
                   'fieldset', 'figcaption', 'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr',
                   'html', 'li', 'main', 'menu', 'nav', 'ol', 'p', 'pre', 'section', 'summary', 'table', 'tbody', 'td', 'tfoot', 'th',
                   'thead', 'tr', 'ul'})
HEADINGS = frozenset({'h1', 'h2', 'h3', 'h4', 'h5', 'h6'})
LISTS = frozenset({'ul', 'ol', 'menu', 'dir'})
TABLE_PARTS = frozenset({'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'caption'})
CELL_COMPLEX = frozenset({'ul', 'ol', 'menu', 'dir', 'dl', 'table', 'pre', 'blockquote', 'hr'}) | HEADINGS
ENCODINGS = frozenset({'utf-8', 'euc_kr', 'cp949', 'johab', 'cp1252', 'iso8859-1', 'ascii', 'shift_jis', 'cp932', 'euc_jp',
                       'gb2312', 'gbk', 'gb18030', 'big5', 'cp1250', 'cp1251', 'iso8859-2', 'iso8859-15'})
LINK_SCHEMES = frozenset({'http', 'https', 'mailto', 'tel'})
BR = '\x00'
_EDGE = ' ' + BR

_META_CHARSET = re.compile(rb'<meta[^>]{0,400}?charset\s*=\s*["\']?\s*([A-Za-z0-9_\-:.]{1,40})', re.I)
_SPACE = re.compile(r'[ \t\n\r\f\v\u00a0\u2028\u2029]+')
_SCHEME = re.compile(r'^([A-Za-z][A-Za-z0-9+.\-]*):')
_CSS_ESCAPE = re.compile(r'\\([0-9a-fA-F]{1,6})[ \t\n\r\f]?|\\(.)', re.S)
_NUMBER = re.compile(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?')
_HTML_TEXT = {ord(c): '&#%d;' % ord(c) for c in '[]%#$!`*_~=|\\'}


def decode(data):
    """Strict decoding. Undecodable bytes are an error, never replaced or dropped."""
    if len(data) > MAX_BYTES:
        raise ValueError('HTML_INPUT_RESOURCE_LIMIT')
    reasons = []
    for marker, name in ((b'\xff\xfe\0\0', 'utf-32-le'), (b'\0\0\xfe\xff', 'utf-32-be'), (b'\xef\xbb\xbf', 'utf-8'),
                         (b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be')):
        if data.startswith(marker):
            try:
                text = data[len(marker):].decode(name, errors='strict')
            except UnicodeDecodeError:
                raise ValueError('HTML_ENCODING_UNKNOWN') from None
            return text, {'encoding': name, 'encoding_basis': 'declared_bom', 'declared_charset': None, 'review_reasons': reasons}
    if b'\0' in data:
        raise ValueError('HTML_BINARY_OR_UNMARKED_WIDE_ENCODING')
    declared = None
    match = _META_CHARSET.search(data[:8192])
    if match:
        try:
            declared = codecs.lookup(match[1].decode('ascii')).name
        except LookupError:
            declared = None
    if declared == 'euc_kr':
        declared = 'cp949'   # what browsers do: the label means the Windows superset
    if declared in {'iso8859-1', 'ascii'}:
        declared = 'cp1252'
    try:
        # Valid multi-byte UTF-8 does not happen by accident in a legacy encoding, so it wins over the label.
        text = data.decode('utf-8', errors='strict')
        if declared not in (None, 'utf-8') and not data.isascii():
            reasons.append('html_declared_charset_differs_from_content')
        return text, {'encoding': 'utf-8', 'encoding_basis': 'ascii_compatible' if data.isascii() else 'strict_utf8',
                      'declared_charset': declared, 'review_reasons': reasons}
    except UnicodeDecodeError:
        pass
    if declared in ENCODINGS and declared != 'utf-8':
        try:
            return data.decode(declared, errors='strict'), {'encoding': declared, 'encoding_basis': 'declared_meta_charset',
                                                            'declared_charset': declared, 'review_reasons': reasons}
        except UnicodeDecodeError:
            pass
    try:
        text = data.decode('cp949', errors='strict')
    except UnicodeDecodeError:
        raise ValueError('HTML_ENCODING_UNKNOWN') from None
    if not any('\uac00' <= c <= '\ud7a3' for c in text):
        raise ValueError('HTML_ENCODING_UNKNOWN')
    reasons.append('html_encoding_inferred_requires_source_check')
    return text, {'encoding': 'cp949', 'encoding_basis': 'inferred_korean_encoding', 'declared_charset': declared, 'review_reasons': reasons}


class _Node:
    __slots__ = ('tag', 'attrs', 'children', 'dropped', 'opaque', 'blocky')

    def __init__(self, tag, attrs=None, dropped=False):
        self.tag, self.attrs, self.children, self.dropped, self.blocky = tag, attrs or {}, [], dropped, None
        self.opaque = tag in OPAQUE


def _css_unescape(text):
    def one(match):
        if match[1]:
            code = int(match[1], 16)
            return chr(code) if 0 < code < 0x110000 and not 0xD800 <= code <= 0xDFFF else '\ufffd'
        return match[2]
    return _CSS_ESCAPE.sub(one, text) if '\\' in text else text


def _zero_or_less(value):
    match = _NUMBER.match(value.strip())
    if not match:
        return False
    try:
        return float(match[0]) <= 0
    except ValueError:
        return False


def _hidden(attrs):
    """Hidden by the element's own attributes. An over-long style counts as hidden rather than being trusted unread."""
    if 'hidden' in attrs:
        return True
    style = attrs.get('style')
    if not style:
        return False
    if len(style) > MAX_STYLE:
        return True
    parts, position = [], 0
    while True:   # comments out, without a pattern that can backtrack; an unclosed comment runs to the end
        start = style.find('/*', position)
        if start < 0:
            parts.append(style[position:])
            break
        parts.append(style[position:start])
        end = style.find('*/', start + 2)
        if end < 0:
            break
        position = end + 2
    last = {}
    for declaration in _css_unescape(''.join(parts)).lower().split(';'):
        name, colon, value = declaration.partition(':')
        if colon:
            last[name.strip()] = value.replace('!important', '').strip()
    if last.get('display') == 'none' or last.get('visibility') in {'hidden', 'collapse'} or last.get('content-visibility') == 'hidden':
        return True
    if 'opacity' in last and _zero_or_less(last['opacity']):
        return True
    if 'font-size' in last and _zero_or_less(last['font-size']):
        return True
    return 'font' in last and any(_zero_or_less(token.split('/')[0]) for token in last['font'].split() if token[:1] in '0123456789.+-')


class _Tree(HTMLParser):
    """A forgiving element tree. Dropped subtrees stay on the stack so their end tags match, but hang nowhere."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node('#root')
        self.stack = [self.root]
        self.nodes = 0
        self.removed = Counter()
        self.title = None
        self.hidden = []

    def _count(self):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError('HTML_RESOURCE_LIMIT')

    def _close(self, tags, boundary):
        for index in range(len(self.stack) - 1, 0, -1):
            node = self.stack[index]
            if node.opaque:
                return
            if node.tag in tags:
                del self.stack[index:]
                return
            if node.tag in boundary:
                return

    def _in_opaque(self):
        return any(node.opaque for node in self.stack)

    def _in_head(self):
        return any(node.tag == 'head' for node in self.stack)

    def _leave_head(self):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == 'head':
                del self.stack[index:]
                return

    def handle_startendtag(self, tag, attrs):
        # Browsers ignore the slash on an HTML element, so <script/> still opens a script. Drawings do close themselves.
        self.handle_starttag(tag, attrs)
        if tag in {'svg', 'math'} and self.stack[-1].tag == tag and not self._in_opaque():
            self.stack.pop()

    def handle_starttag(self, tag, attrs):
        self._count()
        if self._in_opaque():
            # Markup inside script-like content is not page structure: keep it on the stack only to find the end tag.
            if tag not in VOID:
                self.stack.append(_Node(tag, None, True))
                if len(self.stack) > MAX_DEPTH:
                    raise ValueError('HTML_NESTING_LIMIT')
            return
        attrs = {name: value or '' for name, value in reversed(attrs)}
        if self._in_head() and tag not in HEAD_ONLY:
            self._leave_head()
        if tag == 'html' and len(self.stack) > 1:
            return
        if tag == 'body':
            if any(node.tag == 'body' for node in self.stack):
                return
            self._leave_head()
        elif tag == 'li':
            self._close({'li'}, LISTS | {'table', 'td', 'th'})
        elif tag in {'dt', 'dd'}:
            self._close({'dt', 'dd'}, {'dl', 'table', 'td', 'th'})
        elif tag in {'thead', 'tbody', 'tfoot'}:
            self._close({'thead', 'tbody', 'tfoot'}, {'table'})
        elif tag == 'tr':
            self._close({'tr'}, {'table', 'thead', 'tbody', 'tfoot'})
        elif tag in {'td', 'th'}:
            self._close({'td', 'th'}, {'tr', 'table'})
        elif tag == 'a':
            self._close({'a'}, BLOCK)
        if tag in BLOCK and tag not in {'html', 'body', 'td', 'th', 'tr', 'thead', 'tbody', 'tfoot', 'caption'}:
            self._close({'p'}, {'table', 'td', 'th', 'caption'})
            if tag in HEADINGS and self.stack[-1].tag in HEADINGS:
                self.stack.pop()
        parent = self.stack[-1]
        if tag in VOID:
            if tag in {'br', 'hr', 'img', 'wbr'}:
                if _hidden(attrs):
                    self.removed['hidden_element'] += 1
                else:
                    parent.children.append(_Node(tag, attrs))
            elif tag == 'input':
                self.removed['form_control'] += 1
            elif tag == 'meta':
                if attrs.get('http-equiv', '').strip().lower() == 'refresh':
                    self.removed['meta_refresh'] += 1
            elif tag == 'link':
                if 'stylesheet' in attrs.get('rel', '').lower():
                    self.removed['stylesheet_link'] += 1
            elif tag == 'base':
                self.removed['base_href'] += 1
            elif tag in {'embed', 'source', 'track'}:
                self.removed['embedded_media'] += 1
            return
        dropped = tag in DROPPED
        hidden = not dropped and _hidden(attrs)
        node = _Node(tag, attrs, dropped or hidden)
        if dropped:
            name = {'script': 'script', 'style': 'style', 'head': 'head', 'title': 'title', 'noscript': 'noscript', 'template': 'template',
                    'select': 'form_control', 'textarea': 'form_control', 'button': 'form_control', 'datalist': 'form_control'}.get(tag, 'embedded_media')
            if name not in {'head', 'title'}:
                self.removed[name] += 1
            # Only the page's own title: one inside a drawing or a hidden element is not kept anywhere.
            if tag == 'title' and self.title is None and not any(n.dropped and n.tag != 'head' for n in self.stack):
                self.title = node
        elif hidden:
            self.removed['hidden_element'] += 1
            if not any(n.dropped for n in self.stack):
                self.hidden.append(node)
        else:
            parent.children.append(node)
        self.stack.append(node)
        if len(self.stack) > MAX_DEPTH:
            raise ValueError('HTML_NESTING_LIMIT')

    def handle_endtag(self, tag):
        if self._in_opaque():
            for index in range(len(self.stack) - 1, 0, -1):
                node = self.stack[index]
                if node.tag == tag:
                    del self.stack[index:]
                    return
                if node.opaque:
                    return
            return
        if tag == 'br':
            return self.handle_starttag('br', [])
        if tag in VOID:
            return
        boundary = {'table'} if tag in TABLE_PARTS else {'td', 'th', 'caption', 'table'}
        for index in range(len(self.stack) - 1, 0, -1):
            node = self.stack[index]
            if node.tag == tag:
                del self.stack[index:]
                return
            if node.tag in boundary:
                return

    def handle_data(self, data):
        if not data:
            return
        node = self.stack[-1]
        if node.tag == 'head' and data.strip():
            self._leave_head()
            node = self.stack[-1]
        self._count()
        node.children.append(data)

    def handle_comment(self, data):
        self.removed['comment'] += 1


def _parse(text):
    parser = _Tree()
    parser.feed(text)
    parser.close()
    return parser


def _ws(text):
    text = _SPACE.sub(' ', text)
    return ''.join(c for c in text if c == ' ' or unicodedata.category(c) != 'Cc')


def _esc(text):
    """Markdown and Obsidian syntax in document text stays text."""
    text = re.sub(r'([\\`*\[\]<>|$!])', r'\\\1', text)
    text = re.sub(r'(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])', r'\\_', text)
    text = text.replace('~~', '\\~\\~').replace('%%', '\\%\\%').replace('==', '\\=\\=')
    text = re.sub(r'(?<![\w/&])#(?=[^\s#]|$)', r'\\#', text)
    return re.sub(r'&(?=#?[A-Za-z0-9]+;)', '&amp;', text)


def _glue(parts):
    """Join rendered pieces so that two of them cannot make syntax neither had: %% == ~~ across a tag, or two code spans."""
    out = []
    last = ''
    for part in parts:
        if not part:
            continue
        if last:
            tail, head = last[-1], part[0]
            if head in '%=~' and tail == head and not last.endswith('\\' + tail):
                part = '\\' + part
            elif head == '`' and tail == '`' and not last.endswith('\\`'):
                part = ' ' + part
        out.append(part)
        last = part
    return ''.join(out)


def _line_start(line):
    """A paragraph line that would open a heading, list, rule, quote or front matter."""
    line = re.sub(r'^(\s*)(\d{1,9})([.)])(?=\s|$)', r'\1\2\\\3', line)
    line = re.sub(r'^(\s*)([-+])(?=\s|$)', r'\1\\\2', line)
    line = re.sub(r'^(\s*)(#{1,6})(?=\s|$)', r'\1\\\2', line)
    return re.sub(r'^(\s*)((?:-{2,}|=+|_{3,})\s*)$', r'\1\\\2', line)


def _raw_text(node):
    parts, todo = [], [node]
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            parts.append(item)
        elif item.tag == 'br':
            parts.append('\n')
        else:
            todo.extend(reversed(item.children))
    return ''.join(parts)


def _blocky(node):
    if node.blocky is None:
        node.blocky = node.tag in BLOCK or any(not isinstance(c, str) and _blocky(c) for c in node.children)
    return node.blocky


def _has(node, tags):
    return any(not isinstance(c, str) and (c.tag in tags or _has(c, tags)) for c in node.children)


def _query_like(text):
    """Inline code a note plugin would run as a query once the leading invisible characters are trimmed."""
    probe = ''.join(c for c in text if not c.isspace() and unicodedata.category(c) not in {'Cf', 'Cc', 'Zs'})
    return probe.startswith(('=', '$='))


def _url(value, *, schemes=LINK_SCHEMES):
    """A link target that is safe to write, or None. Relative references are kept as written."""
    value = ''.join(c for c in value if unicodedata.category(c) not in {'Cc', 'Cf', 'Zl', 'Zp'}).strip()
    if not value:
        return None
    match = _SCHEME.match(value.replace(' ', ''))
    if match and match[1].lower() not in schemes:
        return None
    for char, code in ((' ', '%20'), ('(', '%28'), (')', '%29'), ('<', '%3C'), ('>', '%3E'), ('"', '%22'), ('\\', '%5C'),
                       ('|', '%7C'), ('$', '%24'), ('*', '%2A'), ('`', '%60'), ('[', '%5B'), (']', '%5D'), ('%%', '%25%25'),
                       ('!', '%21'), ('~', '%7E'), ('==', '%3D%3D')):
        value = value.replace(char, code)
    return value[:2048]


def _trim_cell(text):
    """Strip leading and trailing breaks, spaces and cell separators in one pass each."""
    start, end = 0, len(text)
    while True:
        if text.startswith('<br>', start):
            start += 4
        elif text.startswith(' ', start):
            start += 1
        else:
            break
    while end > start:
        if text.endswith('<br>', start, end):
            end -= 4
        elif text[end - 1] in ' ·':
            end -= 1
        else:
            break
    return text[start:end]


class _Ctx:
    __slots__ = ('table', 'styles', 'link')

    def __init__(self, table=False, styles=frozenset(), link=False):
        self.table, self.styles, self.link = table, styles, link

    def with_style(self, style):
        return _Ctx(self.table, self.styles | {style}, self.link)

    def in_link(self):
        return _Ctx(self.table, self.styles, True)


class _Render:
    def __init__(self):
        self.images = Counter()
        self.links_dropped = 0

    def _wrap(self, inner, mark):
        core = inner.strip(_EDGE)
        if not core:
            return inner
        lead, trail = inner[:len(inner) - len(inner.lstrip(_EDGE))], inner[len(inner.rstrip(_EDGE)):]
        return lead + mark + core + mark + trail

    def _image_parts(self, node, linked):
        """(plain words for the image, link target or None). Counted once per image."""
        alt = _ws(node.attrs.get('alt', '')).strip()[:500]
        source = node.attrs.get('src', '').strip()
        label = '그림: ' + alt if alt else '그림'
        if not source:
            self.images['without_source'] += 1
            return (label if alt else ''), None
        if source[:5].lower() == 'data:':
            self.images['inline_data_not_copied'] += 1
            return label + ' · 문서에 박힌 그림은 옮기지 않았습니다', None
        if _SCHEME.match(source) or source.startswith('//'):
            tiny = all(node.attrs.get(name, '').strip() in {'0', '1'} for name in ('width', 'height'))
            if not alt and tiny:
                self.images['tracking_pixel_dropped'] += 1
                return '', None
            self.images['remote_not_fetched'] += 1
            target = _url(source, schemes={'http', 'https'})
            if target is None or source.startswith('//') or linked:
                return label + ' · 인터넷 그림은 받지 않았습니다', None
            return label, target
        self.images['local_not_copied'] += 1
        return label + ' · 원본 옆 파일 ' + _ws(source)[:300], None

    def _image(self, node, ctx):
        words, target = self._image_parts(node, ctx.link)
        if not words:
            return ''
        return '[' + _esc(words) + '](' + target + ')' if target else '(' + _esc(words) + ')'

    def _code(self, node, ctx):
        text = _ws(_raw_text(node)).strip()
        if not text:
            return ''
        if _query_like(text):
            return _esc(text)
        longest = max((len(m.group()) for m in re.finditer(r'`+', text)), default=0)
        fence = '`' * (longest + 1)
        if text.startswith('`') or text.endswith('`'):
            text = ' ' + text + ' '
        if ctx.table:
            text = text.replace('|', '\\|')
        return fence + text + fence

    def _link(self, node, ctx):
        inner = self.inline(node.children, ctx.in_link())
        target = None if ctx.link else _url(node.attrs.get('href', ''))
        if 'href' in node.attrs and target is None and not ctx.link and node.attrs['href'].strip():
            self.links_dropped += 1
        if target is None or target.startswith('#'):
            return inner
        core = inner.strip(_EDGE).replace(BR, ' ')
        if not core:
            core = _esc(target)
        return '[' + core + '](' + target + ')'

    def inline(self, items, ctx):
        parts = []
        for item in items:
            if isinstance(item, str):
                parts.append(_esc(_ws(item)))
                continue
            tag = item.tag
            if tag == 'br':
                parts.append(BR)
            elif tag == 'img':
                parts.append(self._image(item, ctx))
            elif tag in {'wbr', 'rp', 'hr'}:
                pass
            elif tag in {'b', 'strong'}:
                parts.append(self.inline(item.children, ctx) if 'b' in ctx.styles else
                             self._wrap(self.inline(item.children, ctx.with_style('b')), '**'))
            elif tag in {'i', 'em'}:
                parts.append(self.inline(item.children, ctx) if 'i' in ctx.styles else
                             self._wrap(self.inline(item.children, ctx.with_style('i')), '*'))
            elif tag in {'s', 'strike', 'del'}:
                parts.append(self.inline(item.children, ctx) if 's' in ctx.styles else
                             self._wrap(self.inline(item.children, ctx.with_style('s')), '~~'))
            elif tag in {'code', 'kbd', 'samp', 'tt'}:
                parts.append(self._code(item, ctx))
            elif tag == 'a':
                parts.append(self._link(item, ctx))
            elif tag in {'sup', 'sub'}:
                inner = self.inline(item.children, ctx).strip(_EDGE).replace(BR, ' ')
                parts.append('<' + tag + '>' + inner + '</' + tag + '>' if inner else '')
            elif tag == 'q':
                parts.append('“' + self.inline(item.children, ctx) + '”')
            elif tag == 'rt':
                parts.append('(' + self.inline(item.children, ctx) + ')')
            elif tag in BLOCK:
                parts.append(' ' + self.inline(item.children, ctx) + ' ')
            else:
                parts.append(self.inline(item.children, ctx))
        return _glue(parts)

    def paragraph(self, items, ctx, *, single_line=False):
        text = re.sub(r' {2,}', ' ', self.inline(items, ctx))
        text = re.sub(r' ?' + BR + r' ?', BR, text).strip(_EDGE)
        if not text:
            return ''
        if ctx.table:
            return text.replace(BR, '<br>')
        if single_line:
            return re.sub(r' {2,}', ' ', text.replace(BR, ' '))
        return '  \n'.join(_line_start(line) for line in text.split(BR))

    def blocks(self, node, ctx):
        out, run = [], []

        def flush():
            if run:
                text = self.paragraph(run, ctx)
                run.clear()
                if text:
                    out.append(text)
        for child in node.children:
            if isinstance(child, str) or child.tag in {'br', 'img', 'wbr'} or not _blocky(child):
                run.append(child)
                continue
            flush()
            out.extend(self.block(child, ctx))
        flush()
        return out

    def block(self, node, ctx):
        tag = node.tag
        if tag in HEADINGS:
            # A heading left open swallows what follows it: only the text before the first block is the heading.
            cut = next((i for i, c in enumerate(node.children) if not isinstance(c, str) and _blocky(c)), len(node.children))
            text = self.paragraph(node.children[:cut], ctx, single_line=True)
            rest = _Node('div')
            rest.children = node.children[cut:]
            return ([('#' * int(tag[1])) + ' ' + text] if text else []) + self.blocks(rest, ctx)
        if tag in LISTS:
            return self._list(node, ctx)
        if tag == 'li':
            return self._items([node], False, 1, ctx)
        if tag == 'pre':
            text = ''.join(c for c in _raw_text(node).replace('\r\n', '\n').replace('\r', '\n')
                           if c in '\n\t' or unicodedata.category(c) != 'Cc')
            text = text[1:] if text.startswith('\n') else text
            text = text.rstrip()
            if not text.strip():
                return []
            longest = max((len(m.group()) for m in re.finditer(r'`+', text)), default=0)
            fence = '`' * max(3, longest + 1)
            # No language label: in Obsidian a label can hand the block to a plugin that runs it.
            return [fence + '\n' + text + '\n' + fence]
        if tag == 'blockquote':
            inner = '\n\n'.join(self.blocks(node, ctx))
            return ['\n'.join('> ' + line if line else '>' for line in inner.split('\n'))] if inner else []
        if tag == 'hr':
            return ['***']
        if tag == 'table':
            return self._table(node, ctx)
        if tag in {'dt', 'summary', 'caption'} and not any(not isinstance(c, str) and _blocky(c) for c in node.children):
            text = self.paragraph(node.children, ctx.with_style('b'))
            return ['**' + text + '**'] if text else []
        if tag == 'a' and _url(node.attrs.get('href', '')):
            target = _url(node.attrs['href'])
            return self.blocks(node, ctx) + ([] if target.startswith('#') else ['[링크](' + target + ')'])
        return self.blocks(node, ctx)

    def _list(self, node, ctx):
        ordered = node.tag == 'ol'
        start = 1
        if ordered:
            try:
                start = max(0, min(int(node.attrs.get('start', '1').strip()), 999_999_999))
            except ValueError:
                start = 1
        items = []
        for child in node.children:
            if isinstance(child, str):
                if child.strip():
                    items.append(_Node('li'))
                    items[-1].children.append(child)
            elif child.tag == 'li':
                items.append(child)
            elif items:
                items[-1].children.append(child)   # a list placed straight inside a list belongs to the item before it
            else:
                items.append(_Node('li'))
                items[-1].children.append(child)
        return self._items(items, ordered, start, ctx)

    def _items(self, items, ordered, start, ctx):
        lines = []
        for offset, item in enumerate(items):
            marker = f'{start + offset}. ' if ordered else '- '
            blocks = self.blocks(item, _Ctx(False, ctx.styles, ctx.link)) or ['']
            body = blocks[0]
            for previous, block in zip(blocks, blocks[1:]):
                body += '\n' + block if re.match(r'^(?:- |\d+\. )', block) and not re.match(r'^(?:```|\||<table>|> )', previous) else '\n\n' + block
            indent = ' ' * len(marker)
            rows = body.split('\n')
            lines.append('\n'.join([(marker + rows[0]).rstrip()] + [indent + row if row else '' for row in rows[1:]]))
        return ['\n'.join(lines)] if lines else []

    def _rows(self, table):
        """(captions, rows, loose content). A wrapper such as <form> between a table and its rows is looked through;
        text or elements that sit in a table outside any cell are returned so that nothing visible is lost."""
        captions, rows, loose = [], [], []

        def gather(parent, cells):
            for child in parent.children:
                if isinstance(child, str):
                    if child.strip():
                        loose.append(child)
                elif child.tag in {'td', 'th'}:
                    cells.append(child)
                elif child.tag in {'table', 'tr', 'br', 'img', 'wbr', 'hr'} or not child.children:
                    loose.append(child)
                else:
                    gather(child, cells)

        def take(parent, header):
            for child in parent.children:
                if isinstance(child, str):
                    if child.strip():
                        loose.append(child)
                elif child.tag == 'tr':
                    cells = []
                    gather(child, cells)
                    if cells:
                        rows.append((cells, header or all(c.tag == 'th' for c in cells)))
                elif child.tag in {'thead', 'tbody', 'tfoot'}:
                    take(child, header or child.tag == 'thead')
                elif child.tag == 'caption':
                    captions.append(child)
                elif child.tag in {'td', 'th'}:
                    rows.append(([child], child.tag == 'th'))
                elif child.tag in {'table', 'br', 'img', 'wbr', 'hr'} or not child.children:
                    loose.append(child)
                else:
                    take(child, header)
        take(table, False)
        return captions, rows, loose

    @staticmethod
    def _span(cell, name):
        try:
            return max(1, min(int(cell.attrs.get(name, '1').strip()), 1000))
        except ValueError:
            return 1

    @staticmethod
    def _html_text(text):
        # Inside an HTML block Markdown is not read, but a note app may still look for its own marks: write them as entities.
        return escape(text, quote=False).translate(_HTML_TEXT)

    def _html_cell(self, node):
        parts = []
        for child in node.children:
            if isinstance(child, str):
                parts.append(self._html_text(_ws(child)))
            elif child.tag == 'br':
                parts.append('<br>')
            elif child.tag == 'img':
                words, _ = self._image_parts(child, True)
                parts.append('(' + self._html_text(words) + ')' if words else '')
            elif child.tag in {'wbr', 'rp'}:
                pass
            elif child.tag in {'code', 'kbd', 'samp', 'tt'}:
                text = _ws(_raw_text(child)).strip()
                parts.append('' if not text else self._html_text(text) if _query_like(text) else '<code>' + self._html_text(text) + '</code>')
            elif child.tag in {'b', 'strong', 'i', 'em', 'sup', 'sub'}:
                name = {'strong': 'b', 'em': 'i'}.get(child.tag, child.tag)
                inner = self._html_cell(child)
                parts.append('<' + name + '>' + inner + '</' + name + '>' if inner.strip() else inner)
            elif child.tag == 'a':
                target, inner = _url(child.attrs.get('href', ''), schemes={'http', 'https', 'mailto'}), self._html_cell(child)
                if child.attrs.get('href', '').strip() and not (target and _SCHEME.match(target)) and not child.attrs['href'].strip().startswith('#'):
                    self.links_dropped += 1
                parts.append('<a href="' + escape(target, quote=True) + '">' + inner + '</a>'
                             if target and _SCHEME.match(target) and inner.strip() else inner)
            elif child.tag == 'li':
                parts.append('<br>• ' + self._html_cell(child))
            elif child.tag in {'td', 'th'}:
                parts.append(self._html_cell(child) + ' · ')
            elif child.tag in BLOCK:
                parts.append('<br>' + self._html_cell(child) + '<br>')
            else:
                parts.append(self._html_cell(child))
        text = re.sub(r' {2,}', ' ', ''.join(parts))
        text = re.sub(r'(?: ?<br> ?)+', '<br>', text)
        return _trim_cell(text)

    def _table(self, node, ctx):
        captions, rows, loose = self._rows(node)
        total = sum(len(cells) for cells, _ in rows)
        if total > MAX_TABLE_CELLS:
            raise ValueError('HTML_TABLE_RESOURCE_LIMIT')
        out = []
        if loose:
            holder = _Node('div')
            holder.children = loose
            out.extend(self.blocks(holder, ctx))   # where a browser puts it: before the table
        for caption in captions:
            out.extend(self.block(caption, ctx))
        if not total:
            return out
        if total == 1:
            return out + self.blocks(rows[0][0][0], ctx)   # a one-cell table is layout, not data
        merged = any(self._span(c, 'colspan') > 1 or self._span(c, 'rowspan') > 1 for cells, _ in rows for c in cells)
        complex_cell = any(_has(c, CELL_COMPLEX) for cells, _ in rows for c in cells)
        if merged or complex_cell:
            lines = ['<table>']
            for cells, header in rows:
                line = '<tr>'
                for cell in cells:
                    name = 'th' if header or cell.tag == 'th' else 'td'
                    spans = ''.join(f' {key}="{self._span(cell, key)}"' for key in ('colspan', 'rowspan') if self._span(cell, key) > 1)
                    line += '<' + name + spans + '>' + self._html_cell(cell) + '</' + name + '>'
                lines.append(line + '</tr>')
            lines.append('</table>')
            return out + ['\n'.join(lines)]
        width = max(len(cells) for cells, _ in rows)
        cell_ctx = _Ctx(True, ctx.styles, ctx.link)

        def row(cells):
            texts = []
            for cell in cells:
                text = '<br>'.join(self.blocks(cell, cell_ctx)) if any(not isinstance(c, str) and _blocky(c) for c in cell.children) \
                    else self.paragraph(cell.children, cell_ctx)
                texts.append(text.replace('\n', ' '))
            return '| ' + ' | '.join(texts + [''] * (width - len(texts))) + ' |'
        lines = [row(rows[0][0]), '|' + ' --- |' * width]
        lines.extend(row(cells) for cells, _ in rows[1:])
        return out + ['\n'.join(lines)]


def _fragments(root):
    """Visible text as the parser kept it, one entry per text run, in document order."""
    found, todo = [], [root]
    while todo:
        item = todo.pop()
        if isinstance(item, str):
            text = _ws(item).strip()
            if text:
                found.append(text)
        elif item.tag != 'rp':
            todo.extend(reversed(item.children))
    total = len(found)
    if total > MAX_FRAGMENTS:
        step = -(-total // MAX_FRAGMENTS)
        found = found[::step]
    return [{'part': 'html', 'locator': f'text-run-{index}', 'text': text} for index, text in enumerate(found)], total


def convert(data):
    """bytes → (markdown, evidence, reference). Raises ValueError(CODE) for input it will not convert."""
    text, encoding = decode(data)
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, 20000))
    try:
        parsed = _parse(text)
        render = _Render()
        blocks = render.blocks(parsed.root, _Ctx())
        fragments, total = _fragments(parsed.root)
        hidden_characters = sum(len(''.join(_raw_text(node).split())) for node in parsed.hidden)
    except RecursionError:
        raise ValueError('HTML_NESTING_LIMIT') from None
    finally:
        sys.setrecursionlimit(limit)
    markdown = '\n\n'.join(blocks) + '\n' if blocks else ''
    removed = dict(sorted(parsed.removed.items()))
    reasons = list(encoding['review_reasons'])
    if removed.get('hidden_element'):
        reasons.append('html_hidden_elements_removed')
    if removed.get('style') or removed.get('stylesheet_link'):
        reasons.append('html_stylesheet_hidden_text_not_evaluated')
    if render.images:
        reasons.append('html_images_not_copied')
    if render.links_dropped:
        reasons.append('html_unsafe_links_removed')
    title = _ws(_raw_text(parsed.title)).strip()[:500] if parsed.title is not None else ''
    evidence = {'policy': POLICY, **{k: encoding[k] for k in ('encoding', 'encoding_basis', 'declared_charset')},
                'input_bytes': len(data), 'title': title, 'removed': removed, 'hidden_text_characters': hidden_characters,
                'images': dict(sorted(render.images.items())),
                'links_removed': render.links_dropped, 'network_access': False, 'remote_resources_fetched': 0,
                'scripts_executed': False, 'review_reasons': sorted(set(reasons))}
    reference = {'method': 'local_html_visible_text_runs', 'fragments': fragments, 'cells': [], 'images': [], 'tables': [],
                 'limitations': ['reference_shares_the_converter_parser_not_independent', 'table_structure_not_independently_verified']
                 + (['text_runs_sampled_%d_of_%d' % (len(fragments), total)] if total > len(fragments) else [])}
    return markdown, evidence, reference
