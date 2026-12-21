"""Text and asset checks. Returned metrics contain no document body."""
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import math
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote, urlsplit


PAGE_PATTERN = re.compile(r"<!-- page: (\d+) -->")
IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\(([^\n)]+)\)")

# Only actual formatting tags are discarded. Unknown angle-bracket text, such
# as a document's literal <기호> notation, remains part of its text.
HTML_TEXT_TAGS = frozenset({
    "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption",
    "colgroup", "col", "br", "p", "div", "span", "strong", "b", "em", "i",
    "u", "s", "del", "ins", "sub", "sup", "code", "pre", "a", "img",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
})
HTML_BLOCK_TAGS = frozenset({
    "table", "thead", "tbody", "tfoot", "tr", "caption", "br", "p", "div",
    "pre", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
})


class _VisibleHTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag not in HTML_TEXT_TAGS:
            self.parts.append(self.get_starttag_text())
        elif tag in HTML_BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag not in HTML_TEXT_TAGS:
            self.parts.append("</" + tag + ">")
        elif tag in HTML_BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    # HTML comments, including page metadata, are not displayed document text.
    def handle_comment(self, data):
        pass


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text) if c.isalnum())


def _literal_code(part):
    # Fenced blocks and inline code are literal. An indented code block is only
    # whitespace-led text: converters emit indented body paragraphs (Kordoc
    # 4.24 HWP5 lists), whose inline HTML is markup, not document characters.
    return part.lstrip().startswith(("`", "~"))


def markdown_body(text):
    from .obsidian_export import segments, _escaped
    parser = _VisibleHTMLText()
    for code, part in segments(text):
        # Literal code can contain Markdown images, HTML or page-like comments.
        # Feed it as characters, never as markup to discard from comparison.
        parser.feed(escape(part, quote=False) if code and _literal_code(part) else
                    PAGE_PATTERN.sub("", IMAGE_PATTERN.sub(
                        lambda match: match[0] if _escaped(match.string, match.start()) else "", part)))
    parser.close()
    return "".join(parser.parts)


def text_metrics(source, output):
    body = markdown_body(output)
    left, right = normalized(source), normalized(body)
    size = min(4, len(left))
    expected = Counter(left[i:i + size] for i in range(max(0, len(left) - size + 1))) if size else Counter()
    observed = Counter(right[i:i + size] for i in range(max(0, len(right) - size + 1))) if size else Counter()
    matching = sum((expected & observed).values())
    missing = sum((Counter(left) - Counter(right)).values())
    additional = sum((Counter(right) - Counter(left)).values())
    words = [normalized(word) for word in source.split() if normalized(word)]
    output_words = [normalized(word) for word in re.split(r"[\s|]+", body) if normalized(word)]
    lines = [normalized(line) for line in source.splitlines() if normalized(line)]
    source_unicode = Counter(c for c in unicodedata.normalize("NFKC", source) if not c.isspace())
    output_unicode = Counter(c for c in unicodedata.normalize("NFKC", body) if not c.isspace())
    if left == right:
        ordered_similarity, order_method = 1.0, 'exact_normalized_equality'
    elif max(len(left), len(right)) <= 8192:
        ordered_similarity = SequenceMatcher(None, left, right, autojunk=False).ratio()
        order_method = 'whole_text_sequence_matcher'
    else:
        # Preserve a conservative order signal while bounding each matching
        # index. This positional block observation is not the old global score.
        width, total, weighted = 8192, 0, 0.0
        for start in range(0, max(len(left), len(right)), width):
            a, b = left[start:start + width], right[start:start + width]
            weight = len(a) + len(b)
            weighted += SequenceMatcher(None, a, b, autojunk=True).ratio() * weight
            total += weight
        ordered_similarity = weighted / total if total else 1.0
        order_method = 'bounded_positional_blocks_8192_not_global_similarity'
    word_counts, output_word_counts, line_counts = Counter(words), Counter(output_words), Counter(lines)
    return {
        "source_characters": len(left), "output_characters": len(right),
        "source_text_sha256": hashlib.sha256(left.encode()).hexdigest(),
        "ordered_similarity": round(ordered_similarity, 6),
        "ordered_similarity_method": order_method,
        "ngram_recall": round(matching / sum(expected.values()), 6) if expected else 0,
        "missing_character_occurrences": missing,
        "additional_character_occurrences": additional,
        "source_word_occurrences": len(words),
        "source_words_found_as_substrings": sum(count for word, count in word_counts.items() if word in right),
        "output_word_occurrences": len(output_words),
        "missing_word_occurrences": sum((word_counts - output_word_counts).values()),
        "additional_word_occurrences": sum((output_word_counts - word_counts).values()),
        "source_lines": len(lines), "source_lines_found_as_substrings": sum(count for line, count in line_counts.items() if line in right),
        "source_nonspace_unicode_characters": sum(source_unicode.values()),
        "output_nonspace_unicode_characters": sum(output_unicode.values()),
        "missing_nonspace_unicode_occurrences": sum((source_unicode - output_unicode).values()),
        "additional_nonspace_unicode_occurrences": sum((output_unicode - source_unicode).values()),
        "source_replacement_characters": source.count("\ufffd"),
        "output_replacement_characters": body.count("\ufffd"),
        "output_control_characters": sum(ord(c) < 32 and c not in "\n\r\t" for c in body),
    }


def localized_review(page_results, page_count, marker_numbers):
    """Page-local observations, never a semantic approval or body filter."""
    if (not isinstance(page_count,int) or isinstance(page_count,bool) or not 0<page_count<=100000 or
            not isinstance(page_results,list) or len(page_results)!=page_count):
        return {'available':False,'reason':'page_observations_unavailable','meaning_verified':False}
    reliable=marker_numbers==list(range(1,page_count+1))
    locations=[];seen=set()
    for item in page_results:
        if not isinstance(item,dict):return {'available':False,'reason':'page_observations_invalid','meaning_verified':False}
        page=item.get('page')
        if not isinstance(page,int) or isinstance(page,bool) or not 1<=page<=page_count or page in seen:
            return {'available':False,'reason':'page_observations_invalid','meaning_verified':False}
        seen.add(page)
        required=('source_characters','ngram_recall','ordered_similarity','missing_character_occurrences','additional_character_occurrences',
                  'missing_nonspace_unicode_occurrences','missing_word_occurrences','additional_word_occurrences',
                  'output_replacement_characters','source_replacement_characters','output_control_characters')
        if any(not isinstance(item.get(key),(int,float)) or isinstance(item[key],bool) or (isinstance(item[key],float) and not math.isfinite(item[key])) or item[key]<0 for key in required):
            return {'available':False,'reason':'page_observations_invalid','meaning_verified':False}
        def positive(key):
            value=item.get(key)
            return isinstance(value,(int,float)) and not isinstance(value,bool) and value>0
        codes=[]
        if not positive('source_characters'):codes.append('page_without_extractable_text')
        if positive('source_characters') and any(isinstance(item.get(k),(int,float)) and item[k]<.98 for k in ('ngram_recall','ordered_similarity')):codes.append('text_difference')
        for metric,code in [('missing_character_occurrences','normalized_character_omission_signal'),('additional_character_occurrences','normalized_character_addition_signal'),('missing_nonspace_unicode_occurrences','nonspace_unicode_omission_signal')]:
            if positive(metric):codes.append(code)
        if positive('missing_word_occurrences') or positive('additional_word_occurrences'):codes.append('word_occurrence_difference_signal')
        replacement=item.get('output_replacement_characters',0);original=item.get('source_replacement_characters',0)
        if positive('output_control_characters') or (isinstance(replacement,(int,float)) and isinstance(original,(int,float)) and replacement>original):codes.append('text_corruption_indicator')
        if codes:locations.append({'kind':'page','page':page,'reason_codes':codes,'status':'needs_review','meaning_verified':False})
    affected=[item['page'] for item in locations]
    return {'available':True,'mapping_reliable':reliable,'locations':locations,'affected_pages':affected,
            'pages_without_local_signal':[p for p in range(1,page_count+1) if p not in affected],
            'affected_page_count':len(affected),'observed_page_count':page_count,'meaning_verified':False,
            'normal_body_retained':True,'scope':'page-local extraction comparison; global relationship and visual limits remain',
            'boundary_reason':None if reliable else 'page_markers_mismatch'}


def quality_dimensions(page_results, assets):
    """Separate observed differences from claims requiring a visual review."""
    missing = sum(p["missing_character_occurrences"] for p in page_results)
    additional = sum(p["additional_character_occurrences"] for p in page_results)
    word_missing = sum(p["missing_word_occurrences"] for p in page_results)
    word_additional = sum(p["additional_word_occurrences"] for p in page_results)
    corruption_pages = [p["page"] for p in page_results
                        if p["output_replacement_characters"] > p["source_replacement_characters"]
                        or p["output_control_characters"]]
    no_reference_pages = [p["page"] for p in page_results if not p["source_characters"]]
    order_pages = [p["page"] for p in page_results if p["source_characters"]
                   and (p["ngram_recall"] < 0.98 or p["ordered_similarity"] < 0.98)]
    unicode_missing = sum(p['missing_nonspace_unicode_occurrences'] for p in page_results)
    integrity_signal = bool(missing or additional or word_missing or word_additional or corruption_pages or unicode_missing)
    return {
        "text_integrity": {
            "status": "needs_review" if integrity_signal or no_reference_pages else "no_automatic_difference_detected",
            "missing_normalized_character_occurrences": missing,
            "additional_normalized_character_occurrences": additional,
            "missing_word_occurrences": word_missing,
            "additional_word_occurrences": word_additional,
            "corruption_indicator_pages": corruption_pages,
            "pages_without_extractable_reference_text": no_reference_pages,
            "nonspace_unicode_observation": {
                "missing_occurrences": sum(p["missing_nonspace_unicode_occurrences"] for p in page_results),
                "additional_occurrences": sum(p["additional_nonspace_unicode_occurrences"] for p in page_results),
                "interpretation": "Observation only: Markdown syntax and formatting can change punctuation counts.",
            },
            "word_comparison": "Auxiliary occurrence-count comparison; whitespace and table boundaries can change tokenization.",
            "limitations": "Matching character counts or word substrings do not establish meaning, cell relationships, or complete text preservation.",
            "review_completed": False,
        },
        "reading_order": {
            "status": "difference_observed" if order_pages else "no_automatic_difference_detected",
            "pages_with_difference": order_pages,
            "ordered_similarity_threshold": 0.98,
            "observed_order_methods": sorted({p.get('ordered_similarity_method','legacy_unspecified') for p in page_results}),
            "ngram_recall_threshold": 0.98,
            "reference": "Source extraction order is a comparison signal, not visual or semantic ground truth.",
            "semantic_error_confirmed": False,
            "review_completed": False,
        },
        "relationships": {
            "status": "not_verified",
            "method": "Page-local text containment alone does not verify table cells, merged cells, or item relationships.",
            "review_completed": False,
        },
        "images": {
            "status": "file_checks_passed" if assets else "no_markdown_image_references",
            "markdown_image_references": len(assets),
            "file_checks": "local nonempty files and SHA-256 recorded",
            "decode": "not_performed",
            "visual_display": "not_performed",
        },
        "visual_review": {
            "original": "not_performed",
            "anonymous": "not_performed",
            "obsidian": "not_performed",
        },
    }


def check_assets(markdown, output_root):
    from .obsidian_export import visible_markup
    refs = IMAGE_PATTERN.findall(visible_markup(markdown))
    assets = []
    for reference in refs:
        reference = reference.strip().strip("<>")
        parsed = urlsplit(reference)
        if parsed.scheme or parsed.netloc or parsed.query:
            raise ValueError("non-local image reference")
        relative = unquote(parsed.path)
        relative_path = Path(relative)
        if not relative or relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError("escaping image reference")
        candidate = output_root / relative_path
        if not candidate.resolve().is_relative_to(output_root.resolve()):
            raise ValueError("escaping image reference")
        if candidate.is_symlink() or not candidate.is_file() or candidate.stat().st_size == 0:
            raise ValueError("missing or empty image")
        assets.append({"path": relative, "bytes": candidate.stat().st_size,
                       "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()})
    return assets


def check_structure(document, page_count, markdown):
    if document.get("number of pages") != page_count:
        raise ValueError("STRUCTURED_PAGE_COUNT_MISMATCH")
    markers = list(PAGE_PATTERN.finditer(markdown))
    by_page = {int(marker.group(1)): normalized(markdown_body(markdown[marker.end():markers[i + 1].start() if i + 1 < len(markers) else len(markdown)]))
               for i, marker in enumerate(markers)}
    types = Counter()
    text_nodes = 0
    text_nodes_found = 0
    page_numbers = set()
    def visit(value):
        nonlocal text_nodes, text_nodes_found
        if isinstance(value, dict):
            page = value.get("page number")
            if page is not None:
                if not isinstance(page, int) or not 1 <= page <= page_count:
                    raise ValueError("INVALID_SOURCE_PAGE_REFERENCE")
                page_numbers.add(page)
            if isinstance(value.get("type"), str):
                types[value["type"]] += 1
            if isinstance(value.get("content"), str) and normalized(value["content"]):
                text_nodes += 1
                text_nodes_found += normalized(value["content"]) in by_page.get(page, "")
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(document.get("kids", []))
    if not text_nodes:
        raise ValueError("EMPTY_STRUCTURED_TEXT")
    return {"page_count": document["number of pages"], "referenced_pages": sorted(page_numbers),
            "element_counts": dict(types), "text_nodes": text_nodes,
            "text_nodes_found_in_page_markdown": text_nodes_found}


def assess(pages, markdown, output_root, document=None):
    if not normalized(markdown_body(markdown)):
        raise ValueError("EMPTY_MARKDOWN")
    markers = list(PAGE_PATTERN.finditer(markdown))
    marker_numbers = [int(m.group(1)) for m in markers]
    reasons = []
    if marker_numbers != list(range(1, len(pages) + 1)):
        reasons.append("page_markers_mismatch")
    page_results = []
    for index, source in enumerate(pages):
        content = ""
        if index < len(markers):
            end = markers[index + 1].start() if index + 1 < len(markers) else len(markdown)
            content = markdown[markers[index].end():end]
        metrics = text_metrics(source, content)
        metrics["page"] = index + 1
        if not metrics["source_characters"]:
            reasons.append("page_without_extractable_text")
        if metrics["source_characters"] and (metrics["ngram_recall"] < 0.98 or metrics["ordered_similarity"] < 0.98):
            reasons.append("text_difference")
        if metrics["output_replacement_characters"] > metrics["source_replacement_characters"] or metrics["output_control_characters"]:
            reasons.append("text_corruption_indicator")
        page_results.append(metrics)
    assets = check_assets(markdown, output_root)
    structure = check_structure(document, len(pages), markdown) if document is not None else None
    if structure and structure["text_nodes_found_in_page_markdown"] != structure["text_nodes"]:
        reasons.append("structured_text_differs_from_markdown")
    dimensions = quality_dimensions(page_results, assets)
    integrity = dimensions["text_integrity"]
    if integrity["missing_normalized_character_occurrences"]:
        reasons.append("normalized_character_omission_signal")
    if integrity["additional_normalized_character_occurrences"]:
        reasons.append("normalized_character_addition_signal")
    if integrity["missing_word_occurrences"] or integrity["additional_word_occurrences"]:
        reasons.append("word_occurrence_difference_signal")
    if integrity['nonspace_unicode_observation']['missing_occurrences']:
        reasons.append('nonspace_unicode_omission_signal')
    return {"status": "needs_review" if reasons else "automatic_checks_passed",
            "review_required": True, "review_reasons": sorted(set(reasons)),
            "human_visual_review": "not_performed", "ocr": "not_run",
            "page_count": len(pages), "output_page_markers": marker_numbers,
            "pages": page_results, "assets": assets, "structure": structure,
            "localized_review": localized_review(page_results,len(pages),marker_numbers),
            "dimensions": dimensions,
            "overall": text_metrics("\n".join(pages), markdown),
            "comparison_method": "NFKC/alphanumeric text; per-page 4-gram recall and explicit ordered_similarity_method (positional bounded blocks above 8192 characters, not global alignment); threshold 0.98"}
