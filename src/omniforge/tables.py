"""Conservative Markdown table improvement from existing ODL JSON structure.

No document words are returned in reports. A table is changed only when its
ordered text uniquely matches one original pipe table and its grid is valid.
"""
from collections import Counter
from hashlib import sha256
from html import escape, unescape
from html.parser import HTMLParser
import json
import re
import unicodedata


class TableError(ValueError):
    """A fixed, body-free reason to preserve the original table."""


def _positive(value, reason):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise TableError(reason)
    return value


def _normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text) if c.isalnum())


def _text_signature(text):
    # Unlike block matching, relationship checks keep punctuation. Whitespace
    # is display layout; moving a date/value to a different cell is not.
    return "".join(c for c in unicodedata.normalize("NFKC", text) if not c.isspace())


def _cell_text(node):
    if not isinstance(node, dict):
        raise TableError("invalid_cell_content")
    if node.get("type") in {"image", "table"}:
        raise TableError("unsupported_nontext_cell")
    content = node.get("content")
    kids = node.get("kids", [])
    items = node.get("list items", [])
    if not isinstance(kids, list) or not isinstance(items, list) or content is not None and not isinstance(content, str):
        raise TableError("invalid_cell_content")
    if kids and items:
        raise TableError("ambiguous_cell_content")
    kids = kids + items
    # Having both a parent's text and children's text may duplicate contents;
    # avoid choosing one source on behalf of the converter.
    if content and kids:
        raise TableError("ambiguous_cell_content")
    parts = ([content] if content is not None else []) + [_cell_text(kid) for kid in kids]
    return "\n".join(part for part in parts if part)


def _grid(table):
    if not isinstance(table, dict) or table.get("type") != "table":
        raise TableError("invalid_table")
    table_id = table.get("id")
    if not isinstance(table_id, int) or isinstance(table_id, bool) or table_id < 0:
        raise TableError("invalid_table_id")
    height = _positive(table.get("number of rows"), "invalid_row_count")
    width = _positive(table.get("number of columns"), "invalid_column_count")
    if height * width > 100_000:
        raise TableError("table_grid_limit")
    rows = table.get("rows")
    if not isinstance(rows, list) or len(rows) != height:
        raise TableError("invalid_rows")
    occupied = set()
    row_numbers = set()
    cells = []
    for row in rows:
        if not isinstance(row, dict):
            raise TableError("invalid_row")
        number = _positive(row.get("row number"), "invalid_row_number")
        if number > height or number in row_numbers:
            raise TableError("invalid_row_number")
        row_numbers.add(number)
        children = row.get("cells")
        if not isinstance(children, list):
            raise TableError("invalid_cells")
        for cell in children:
            if not isinstance(cell, dict) or cell.get("type") != "table cell":
                raise TableError("invalid_cell")
            r = _positive(cell.get("row number"), "invalid_cell_row")
            c = _positive(cell.get("column number"), "invalid_cell_column")
            rs = _positive(cell.get("row span", 1), "invalid_row_span")
            cs = _positive(cell.get("column span", 1), "invalid_column_span")
            if r != number or r + rs - 1 > height or c + cs - 1 > width:
                raise TableError("cell_out_of_bounds")
            positions = {(y, x) for y in range(r, r + rs) for x in range(c, c + cs)}
            if occupied & positions:
                raise TableError("cell_overlap")
            occupied.update(positions)
            cells.append({"row": r, "column": c, "rowspan": rs, "colspan": cs,
                          "text": _cell_text(cell)})
    if row_numbers != set(range(1, height + 1)) or len(occupied) != height * width:
        raise TableError("grid_gap")
    return height, width, sorted(cells, key=lambda cell: (cell["row"], cell["column"]))


def _render(table, height, cells):
    lines = ['<table data-source-table="' + str(table["id"]) + '">']
    for row in range(1, height + 1):
        lines.append("<tr>")
        for cell in cells:
            if cell["row"] != row:
                continue
            attrs = "".join(' ' + name + '="' + str(cell[name]) + '"'
                            for name in ("rowspan", "colspan") if cell[name] > 1)
            text = escape(cell["text"], quote=True).replace("\n", "<br>")
            lines.append("<td" + attrs + ">" + text + "</td>")
        lines.append("</tr>")
    lines.append("</table>")
    return "\n".join(lines)


class _TableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.table_id = None
        self.rows = []
        self.row = None
        self.cell = None
        self.table_open = False
        self.table_seen = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if len(attributes) != len(attrs):
            raise TableError("duplicate_html_attribute")
        if tag == "table":
            if self.table_seen or self.table_open:
                raise TableError("multiple_html_tables")
            self.table_seen = self.table_open = True
            self.table_id = attributes.get("data-source-table")
        elif tag in {"thead", "tbody", "tfoot"}:
            if not self.table_open or self.row is not None:
                raise TableError("invalid_html_group")
        elif tag in {'colgroup','col'}:
            if not self.table_open or self.row is not None or self.rows:
                raise TableError('invalid_html_columns')
            if tag=='col' and not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?%',attributes.get('width','')):
                raise TableError('invalid_column_width')
        elif tag == "tr":
            if not self.table_open or self.row is not None:
                raise TableError("invalid_html_row")
            self.row = []
        elif tag in {"td", "th"}:
            if self.row is None or self.cell is not None:
                raise TableError("invalid_html_cell")
            spans = {}
            for name in ("rowspan", "colspan"):
                value = attributes.get(name, "1")
                if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]*", value):
                    raise TableError("invalid_html_span")
                spans[name] = int(value)
            self.cell = {**spans, "parts": [], "tag": tag}
        elif tag == "br":
            if self.cell is None:
                raise TableError("invalid_html_break")
            self.cell["parts"].append("\n")
        else:
            raise TableError("unsupported_html_tag")

    def handle_endtag(self, tag):
        if tag in {"td", "th"}:
            if self.cell is None or tag != self.cell["tag"]:
                raise TableError("invalid_html_cell_end")
            self.row.append({"rowspan": self.cell["rowspan"], "colspan": self.cell["colspan"],
                             "text": "".join(self.cell["parts"])})
            self.cell = None
        elif tag == "tr":
            if self.row is None or self.cell is not None:
                raise TableError("invalid_html_row_end")
            self.rows.append(self.row)
            self.row = None
        elif tag == "table":
            if not self.table_open or self.row is not None:
                raise TableError("invalid_html_table_end")
            self.table_open = False
        elif tag in {"thead", "tbody", "tfoot", "colgroup"}:
            if not self.table_open or self.row is not None:
                raise TableError("invalid_html_group_end")
        elif tag != "br":
            raise TableError("unsupported_html_tag")

    def handle_startendtag(self, tag, attrs):
        if tag != "br":
            raise TableError("unsupported_self_closing_tag")
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["parts"].append(data)
        elif data.strip():
            raise TableError("text_outside_html_cell")

    def handle_comment(self, data):
        raise TableError("unexpected_html_comment")


def _records(cells):
    return [(cell["row"], cell["column"], cell["rowspan"], cell["colspan"],
             _text_signature(cell["text"])) for cell in cells]


def _digest(records):
    return sha256(json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def validate_table_html(table, html):
    """Check an HTML table's cell positions, spans and text against ODL JSON.

    The report contains counts and hashes, never cell contents. This verifies
    fidelity to JSON; it does not establish JSON's fidelity to the PDF image.
    """
    report = {"valid": False, "issue": None, "expected_cells": 0, "actual_cells": 0}
    try:
        height, width, expected = _grid(table)
        report["expected_cells"] = len(expected)
        report["expected_grid_sha256"] = _digest(_records(expected))
        parser = _TableHTML()
        parser.feed(html)
        parser.close()
        if not parser.table_seen or parser.table_open or parser.row is not None or parser.cell is not None:
            raise TableError("incomplete_html_table")
        if parser.table_id != str(table["id"]):
            raise TableError("source_table_id_mismatch")
        if len(parser.rows) != height:
            raise TableError("html_row_count_mismatch")
        occupied = set()
        actual = []
        for r, row in enumerate(parser.rows, 1):
            c = 1
            for cell in row:
                while (r, c) in occupied:
                    c += 1
                rs, cs = cell["rowspan"], cell["colspan"]
                if r + rs - 1 > height or c + cs - 1 > width:
                    raise TableError("html_cell_out_of_bounds")
                positions = {(y, x) for y in range(r, r + rs) for x in range(c, c + cs)}
                if occupied & positions:
                    raise TableError("html_cell_overlap")
                occupied.update(positions)
                actual.append({**cell, "row": r, "column": c})
                c += cs
        report["actual_cells"] = len(actual)
        report["actual_grid_sha256"] = _digest(_records(actual))
        if len(occupied) != height * width:
            raise TableError("html_grid_gap")
        if _records(actual) != _records(expected):
            raise TableError("cell_relationship_mismatch")
        report["valid"] = True
    except (TableError, TypeError, OverflowError, RecursionError) as exc:
        report["issue"] = str(exc) if isinstance(exc, TableError) else "malformed_table_data"
    return report


def _tables(document):
    if isinstance(document, dict):
        if document.get("type") == "table":
            yield document
        for value in document.values():
            if isinstance(value, (dict, list)):
                yield from _tables(value)
    elif isinstance(document, list):
        for value in document:
            yield from _tables(value)


def _pipe_cells(line):
    # Split only unescaped pipes; backslashes are retained in the cell text.
    text = line.strip()[1:-1]
    cells = []
    current = []
    escaped = False
    for char in text:
        if char == "|" and not escaped:
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        escaped = char == "\\" and not escaped
    cells.append("".join(current).strip())
    return cells


def _pipe_blocks(markdown):
    blocks = []
    lines = markdown.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    index = 0
    page = None
    fenced = False
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fenced = not fenced
            index += 1
            continue
        if fenced:
            index += 1
            continue
        marker = re.fullmatch(r"<!-- page: (\d+) -->", stripped)
        if marker:
            page = int(marker.group(1))
        if not (lines[index].strip().startswith("|") and lines[index].strip().endswith("|")):
            index += 1
            continue
        begin = index
        text = []
        separator_seen = False
        while index < len(lines) and lines[index].strip().startswith("|") and lines[index].strip().endswith("|"):
            cells = _pipe_cells(lines[index])
            if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                separator_seen = True
            else:
                text.extend(cells)
            index += 1
        if separator_seen:
            joined = unescape(re.sub(r"<br\s*/?>", "\n", "".join(text), flags=re.I))
            blocks.append({"start": offsets[begin], "end": offsets[index],
                           "signature": _normalized(joined),
                           "page": page,
                           "trailing_newline": lines[index - 1].endswith("\n")})
    return blocks


def improve_tables(markdown, document, only_merged=False):
    """Return improved Markdown and a body-free, conservative change report."""
    report = {"tables_seen": 0, "tables_replaced": 0, "tables_preserved": 0,
              "issues": [], "tables": [],
              "basis": "ODL JSON cell positions/spans; PDF visual correctness requires separate review."}
    blocks = _pipe_blocks(markdown)
    candidates = []
    try:
        tables = list(_tables(document))
    except RecursionError:
        report["issues"].append({"id": None, "page": None, "issue": "document_nesting_limit"})
        return markdown, report
    id_counts = Counter(table.get("id") for table in tables
                        if isinstance(table.get("id"), int) and not isinstance(table.get("id"), bool))
    for table in tables:
        report["tables_seen"] += 1
        table_id = table.get("id")
        page = table.get("page number")
        entry = {"id": table_id if isinstance(table_id, int) and not isinstance(table_id, bool) else None,
                 "page": page if isinstance(page, int) and not isinstance(page, bool) else None,
                 "status": "preserved", "span_preserved": False}
        report["tables"].append(entry)
        try:
            height, width, cells = _grid(table)
            if only_merged and not any(cell['rowspan'] > 1 or cell['colspan'] > 1 for cell in cells):
                entry.update(status='unchanged_no_merge_repair_needed', span_preserved=None)
                continue
            if id_counts[table_id] > 1:
                raise TableError("duplicate_source_table_id")
            signature = _normalized("".join(cell["text"] for cell in cells))
            if not signature:
                raise TableError("empty_table_text")
            matches = [i for i, block in enumerate(blocks) if block["signature"] == signature
                       and (entry["page"] is None or block["page"] is None or block["page"] == entry["page"])]
            if len(matches) != 1:
                raise TableError("ambiguous_markdown_match" if matches else "no_markdown_match")
            html = _render(table, height, cells)
            validation = validate_table_html(table, html)
            if not validation["valid"]:
                raise TableError(validation["issue"])
            candidates.append((matches[0], html, entry, validation, height, width))
        except (TableError, TypeError, OverflowError, RecursionError) as exc:
            issue = str(exc) if isinstance(exc, TableError) else "malformed_table_data"
            report["issues"].append({"id": entry["id"], "page": entry["page"], "issue": issue})
            entry["issue"] = issue
    claims = Counter(candidate[0] for candidate in candidates)
    replacements = []
    for block_index, html, entry, validation, height, width in candidates:
        if claims[block_index] > 1:
            entry["issue"] = "ambiguous_json_match"
            report["issues"].append({"id": entry["id"], "page": entry["page"], "issue": entry["issue"]})
            continue
        block = blocks[block_index]
        replacements.append((block["start"], block["end"], html + ("\n" if block["trailing_newline"] else "")))
        entry.update({"status": "replaced", "span_preserved": True, "rows": height,
                      "columns": width, "validation": validation})
        report["tables_replaced"] += 1
    for start, end, replacement in sorted(replacements, reverse=True):
        markdown = markdown[:start] + replacement + markdown[end:]
    report["tables_preserved"] = report["tables_seen"] - report["tables_replaced"]
    return markdown, report
