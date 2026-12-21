"""Inert reading nodes for a verified Markdown result, without changing it.

The browser creates these allowlisted nodes using DOM APIs; no rendered HTML
string, user style, or executable attribute crosses the preview boundary.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re
from urllib.parse import unquote, urlsplit

SCHEMA = "omniforge.reading-preview.v1"
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_NODES = 200000
MAX_DEPTH = 128
MAX_SPAN = 1000
ARTIFACT = re.compile(r"/api/queues/[a-f0-9]{32}/jobs/(?:PDF|DOC)[0-9]{3,6}(?:/profiles/obsidian)?/artifacts/[0-9]{1,5}")
ALLOWED = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote",
                     "pre", "code", "a", "img", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
                     "caption", "br", "hr", "strong", "em", "b", "i", "s", "del", "sub", "sup", "div", "span"})
VOID = frozenset({"img", "br", "hr"})
DROP = frozenset({"script", "style", "iframe", "object", "embed", "form", "svg", "math", "video", "audio",
                  "source", "track", "meta", "link", "base", "input", "button", "select", "textarea",
                  "option", "head", "title", "noscript", "template", "applet", "frameset", "frame"})
DROP_VOID = frozenset({"embed", "source", "track", "meta", "link", "base", "input", "frame"})
BLOCKS = frozenset({"p", "div", "table", "ul", "ol", "blockquote", "pre", "hr", "h1", "h2", "h3", "h4", "h5", "h6"})
MESSAGES = {
    "BLOCKED_HTML": "실행·외부 로딩·입력 요소는 읽기 미리보기에서 제외했습니다. Markdown 소스는 보존됩니다.",
    "BLOCKED_IMAGE_URL": "외부 주소나 안전하지 않은 이미지 경로를 차단했습니다. 원문 alt 설명을 표시합니다.",
    "MISSING_IMAGE_ASSET": "검증된 결과 자산과 연결되지 않는 이미지는 표시하지 않았습니다.",
    "BLOCKED_LINK_URL": "안전하지 않은 링크는 이동 기능을 제거하고 링크 문구만 표시합니다.",
    "MISSING_LINK_ASSET": "결과 자산이나 문서 제목에 연결되지 않는 링크는 문구만 표시합니다.",
    "UNSUPPORTED_TABLE_SPAN": "안전 처리 범위를 벗어나는 표 병합 속성은 제외했습니다. Markdown 소스를 확인하세요.",
    "IMAGE_SIZE_IGNORED": "올바른 범위를 벗어나는 이미지 크기 속성은 제외했습니다.",
    "UNRESOLVED_TABLE_IMAGE_REFERENCE": "HTML 표 안의 참조형 Markdown 이미지는 원문 표기로 남았습니다. 이미지 탭과 Markdown 소스를 확인하세요.",
}


def _control(value):
    return any(ord(character) < 32 or ord(character) == 127 for character in value)


def _decode(value):
    decoded = unquote(value, encoding="utf-8", errors="strict")
    # Reject encoded traversal/schemes hidden behind another percent-encoding
    # layer. Literal percent characters in an actual asset name remain usable.
    further = unquote(decoded, encoding="utf-8", errors="strict")
    if further != decoded and (_control(further) or "\\" in further or
                               any(part == ".." for part in further.split("/")) or
                               urlsplit(further).scheme or further.startswith("/")):
        raise ValueError("UNSAFE_REFERENCE")
    return decoded


def _local_reference(value):
    if not isinstance(value, str) or not value or _control(value) or "\\" in value:
        raise ValueError("UNSAFE_REFERENCE")
    value = _decode(value)
    if _control(value) or "\\" in value:
        raise ValueError("UNSAFE_REFERENCE")
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or value.startswith("/"):
        raise ValueError("UNSAFE_REFERENCE")
    while value.startswith("./"):
        value = value[2:]
    if not value or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("UNSAFE_REFERENCE")
    return value


def _slug(value):
    return re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", value).strip().lower()) or "section"


def _text(nodes):
    return "".join(node["text"] if "text" in node else
                   node["attrs"].get("alt", "") if node["tag"] == "img" else _text(node["children"])
                   for node in nodes)


class _ReadingParser(HTMLParser):
    def __init__(self, assets, image_paths, table_images=None):
        super().__init__(convert_charrefs=True)
        self.assets, self.image_paths = assets, image_paths
        self.table_images = table_images
        self.nodes = []
        self.stack = [{"tag": None, "children": self.nodes, "blocked": False}]
        self.warning_codes = set()
        self.count = 0
        self.heading_aliases = {}
        self.heading_slugs = {}
        self.heading_source_ids = {}

    def warn(self, code):
        self.warning_codes.add(code)

    def append(self, node):
        self.count += 1
        if self.count > MAX_NODES:
            raise ValueError("PREVIEW_RESOURCE_LIMIT")
        self.stack[-1]["children"].append(node)

    def _implied_close(self, tag):
        if self.stack[-1]["blocked"]:
            return
        targets = {"li"} if tag == "li" else {"td", "th"} if tag in {"td", "th"} else {"tr"} if tag == "tr" else {"p"} if tag in BLOCKS else set()
        if not targets:
            return
        boundary = {"ul", "ol"} if tag == "li" else {"table"} if tag in {"tr", "td", "th"} else set()
        for index in range(len(self.stack) - 1, 0, -1):
            current = self.stack[index]["tag"]
            if current in boundary:
                break
            if current in targets:
                del self.stack[index:]
                break

    def handle_starttag(self, tag, attributes):
        tag = tag.lower()
        self._implied_close(tag)
        if len(self.stack) >= MAX_DEPTH:
            raise ValueError("PREVIEW_RESOURCE_LIMIT")
        blocked = self.stack[-1]["blocked"] or tag in DROP
        if tag in DROP:
            self.warn("BLOCKED_HTML")
        values = dict(attributes)
        if blocked:
            if tag not in VOID | DROP_VOID:
                self.stack.append({"tag": tag, "children": [], "blocked": True})
            return
        if tag not in ALLOWED:
            # Unrecognised non-active tags are transparent, never returned to
            # the browser. Their ordinary text and allowlisted children survive.
            self.stack.append({"tag": tag, "children": self.stack[-1]["children"], "blocked": False})
            return
        attrs = {}
        node = {"tag": tag, "attrs": attrs, "children": []}
        if tag == "img":
            alt = values.get("alt") or "이미지"
            try:
                name = _local_reference(values.get("src"))
            except (ValueError, UnicodeError):
                self.warn("BLOCKED_IMAGE_URL")
                self.append({"tag": "span", "attrs": {"class": "preview-unavailable"},
                             "children": [{"text": "[이미지 표시 불가: " + alt + "]"}]})
                return
            if name not in self.image_paths or name not in self.assets:
                self.warn("MISSING_IMAGE_ASSET")
                self.append({"tag": "span", "attrs": {"class": "preview-unavailable"},
                             "children": [{"text": "[이미지 자산 확인 필요: " + alt + "]"}]})
                return
            attrs.update(src=self.assets[name], alt=alt)
            if values.get("title") is not None:
                attrs["title"] = values["title"]
            for key in ("width", "height"):
                if key in values:
                    number = values[key]
                    if isinstance(number, str) and re.fullmatch(r"[0-9]{1,5}", number) and 1 <= int(number) <= 10000:
                        attrs[key] = str(int(number))
                    else:
                        self.warn("IMAGE_SIZE_IGNORED")
        elif tag == "a":
            # Resolve after all headings are known. Private attributes are
            # removed before returning any browser-facing node.
            attrs["_href"] = values.get("href")
            if values.get("title") is not None:
                attrs["title"] = values["title"]
        elif tag in {"td", "th"}:
            for key in ("rowspan", "colspan"):
                if key in values:
                    number = values[key]
                    if isinstance(number, str) and re.fullmatch(r"[0-9]{1,4}", number) and 1 <= int(number) <= MAX_SPAN:
                        attrs[key] = str(int(number))
                    else:
                        self.warn("UNSUPPORTED_TABLE_SPAN")
        elif tag in {"ol", "li"}:
            key = "start" if tag == "ol" else "value"
            number = values.get(key)
            if isinstance(number, str) and re.fullmatch(r"-?[0-9]{1,7}", number):
                attrs[key] = number
        elif re.fullmatch(r"h[1-6]", tag) and values.get("id"):
            attrs["_source_id"] = values["id"]
        self.append(node)
        if tag not in VOID:
            self.stack.append({"tag": tag, "children": node["children"], "blocked": False})

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        if tag.lower() not in VOID | DROP_VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index]["tag"] == tag.lower():
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not data or self.stack[-1]["blocked"]:
            return
        if (self.table_images is not None and any(frame["tag"] == "table" for frame in self.stack) and
                not any(frame["tag"] in {"pre", "code"} for frame in self.stack)):
            for kind, value in self.table_images(data):
                if kind == "image":
                    self.handle_starttag("img", value)
                elif kind == "reference":
                    self.warn("UNRESOLVED_TABLE_IMAGE_REFERENCE")
                    self._append_text(value)
                else:
                    self._append_text(value)
            return
        self._append_text(data)

    def _append_text(self, data):
        if not data:
            return
        children = self.stack[-1]["children"]
        if children and "text" in children[-1]:
            children[-1]["text"] += data
        else:
            self.append({"text": data})

    def headings(self, nodes, occurrences, allocated=None):
        if allocated is None:
            allocated = set()
        for node in nodes:
            if "text" in node:
                continue
            if re.fullmatch(r"h[1-6]", node["tag"]):
                text = _text(node["children"])
                slug = _slug(text)
                occurrences[slug] = occurrences.get(slug, 0) + 1
                suffix = "" if occurrences[slug] == 1 else "-" + str(occurrences[slug])
                identifier = "preview-heading-" + slug + suffix
                while identifier in allocated:
                    occurrences[slug] += 1
                    suffix = "-" + str(occurrences[slug])
                    identifier = "preview-heading-" + slug + suffix
                allocated.add(identifier)
                source_id = node["attrs"].pop("_source_id", None)
                node["attrs"]["id"] = identifier
                self.heading_slugs.setdefault(slug, identifier)
                if source_id and not _control(source_id):
                    self.heading_source_ids.setdefault(source_id, identifier)
                for alias in (slug + suffix, identifier, text.strip()):
                    if alias and not _control(alias):
                        self.heading_aliases.setdefault(alias, identifier)
            self.headings(node["children"], occurrences, allocated)

    def anchor(self, value):
        try:
            if not isinstance(value, str) or not value or _control(value) or "\\" in value:
                raise ValueError("UNSAFE_REFERENCE")
            original = value
            value = _decode(value)
            if _control(value) or "\\" in value:
                raise ValueError("UNSAFE_REFERENCE")
            if value.startswith("#"):
                fragment = value[1:]
                target = (self.heading_source_ids.get(fragment) or self.heading_slugs.get(fragment) or
                          self.heading_aliases.get(fragment) or self.heading_slugs.get(_slug(fragment)) or
                          self.heading_aliases.get(_slug(fragment)))
                if target:
                    return {"href": "#" + target}
                self.warn("MISSING_LINK_ASSET")
                return None
            parsed = urlsplit(value)
            if parsed.scheme in {"http", "https"} and parsed.netloc and parsed.hostname and not any(c.isspace() for c in value):
                parsed.port  # Reject a malformed port without fetching the URL.
                return {"href": value, "target": "_blank", "rel": "noopener noreferrer"}
            if parsed.scheme or parsed.netloc:
                raise ValueError("UNSAFE_REFERENCE")
            name = _local_reference(original)
            if name in self.assets:
                return {"href": self.assets[name]}
            self.warn("MISSING_LINK_ASSET")
            return None
        except (ValueError, UnicodeError):
            self.warn("BLOCKED_LINK_URL")
            return None

    def finish(self, nodes):
        finished = []
        for node in nodes:
            if "text" in node:
                finished.append(node)
                continue
            node["children"] = self.finish(node["children"])
            if node["tag"] == "a":
                href = self.anchor(node["attrs"].pop("_href", None))
                if href is None:
                    finished.extend(node["children"])
                    continue
                node["attrs"].update(href)
            if node["tag"] == "table":
                self.count += 1
                if self.count > MAX_NODES:
                    raise ValueError("PREVIEW_RESOURCE_LIMIT")
                finished.append({"tag": "div", "attrs": {"class": "table-scroll"}, "children": [node]})
            else:
                finished.append(node)
        return finished


def render(markdown, assets, *, image_paths):
    """Render source to inert nodes bound only to verified result artifacts."""
    if not isinstance(markdown, str):
        raise ValueError("PREVIEW_TEXT_REQUIRED")
    if len(markdown.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError("PREVIEW_INPUT_TOO_LARGE")
    if not isinstance(assets, dict) or not isinstance(image_paths, (set, frozenset)) or not image_paths.issubset(assets):
        raise ValueError("INVALID_PREVIEW_ASSETS")
    try:
        for name, url in assets.items():
            if _local_reference(name) != name or not isinstance(url, str) or not ARTIFACT.fullmatch(url):
                raise ValueError("INVALID_PREVIEW_ASSETS")
    except (ValueError, UnicodeError):
        raise ValueError("INVALID_PREVIEW_ASSETS") from None
    # Existing installed parser is needed only for a requested reading preview;
    # document conversion and engine startup do not import this dependency.
    from markdown_it import MarkdownIt
    from .bundles import INLINE_IMAGE, portable_markdown

    class ImageAttributes(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.attributes = None
        def handle_starttag(self, tag, attributes):
            if tag == "img":
                self.attributes = attributes

    reference_image = re.compile(r"!\[(?:\\[^\n]|[^\\\]\n])*\]\s*\[[^\]\n]*\]")
    def image_alt(tokens):
        # The installed parser represents escaped brackets as text_special;
        # its default image renderer omits that token type. Preserve literal
        # alt text from the parsed inline tokens, without guessing characters.
        pieces = []
        for token in tokens or []:
            if token.type in {"text", "text_special", "code_inline"}:
                pieces.append(token.content)
            elif token.type in {"softbreak", "hardbreak"}:
                pieces.append("\n")
            elif token.type == "image":
                pieces.append(image_alt(token.children))
        return "".join(pieces)

    def table_images(data):
        cursor = 0
        parts = []
        for match in INLINE_IMAGE.finditer(data):
            # A deliberately escaped image marker remains ordinary source text.
            escapes = 0
            previous = match.start() - 1
            while previous >= 0 and data[previous] == "\\":
                escapes += 1
                previous -= 1
            if escapes % 2:
                continue
            if match.start() > cursor:
                before = data[cursor:match.start()]
                parts.append(("reference" if reference_image.search(before) else "text", before))
            converted, _ = portable_markdown("<table>" + match[0] + "</table>", {})
            image = ImageAttributes()
            image.feed(converted)
            if image.attributes is None:
                parts.append(("text", match[0]))
            else:
                inline = parser.parseInline(match[0])
                token = next((child for block in inline for child in block.children or [] if child.type == "image"), None)
                if token is not None:
                    values = dict(image.attributes)
                    values["alt"] = image_alt(token.children)
                    image.attributes = list(values.items())
                parts.append(("image", image.attributes))
            cursor = match.end()
        if cursor < len(data):
            after = data[cursor:]
            parts.append(("reference" if reference_image.search(after) else "text", after))
        return parts

    parser = MarkdownIt("commonmark", {"html": True, "maxNesting": MAX_DEPTH}).enable("table")
    def literal_image(tokens, index, options, env):
        # Reuse the table-image alt rule for ordinary Markdown images too.
        # Escaped punctuation is already represented by parsed text tokens.
        tokens[index].attrSet('alt', image_alt(tokens[index].children))
        return parser.renderer.renderToken(tokens, index, options, env)
    parser.renderer.rules['image'] = literal_image
    rendered = parser.render(markdown)
    reader = _ReadingParser(assets, image_paths, table_images)
    reader.feed(rendered)
    reader.close()
    reader.headings(reader.nodes, {})
    nodes = reader.finish(reader.nodes)
    def check_depth(items, depth=1):
        if depth > MAX_DEPTH:
            raise ValueError("PREVIEW_RESOURCE_LIMIT")
        for item in items:
            if "tag" in item and item["children"]:
                check_depth(item["children"], depth + 1)
    check_depth(nodes)
    return {"schema": SCHEMA, "nodes": nodes,
            "warnings": [{"code": code, "message": MESSAGES[code]} for code in sorted(reader.warning_codes)],
            "quality_approval": False}
