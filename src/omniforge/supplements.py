"""Separate source-text recovery from OCR candidates; no body insertion."""
import hashlib
import json
import unicodedata

from .quality import markdown_body, normalized


def select_source_supplements(candidates, page_markdown):
    """Choose missing source words by page and coordinates, never OCR guesses.

    Text stays in the returned local artifact. This function does not join
    words into sentences or reconstruct relationships between fragments.
    """
    seen = set()
    kept = []
    skipped = {'already_searchable':0, 'duplicate_region':0, 'not_source_text':0}
    for item in candidates:
        if item.get('method') != 'pdf_text_layer':
            skipped['not_source_text'] += 1
            continue
        text = normalized(item['text'])
        if not text or text in normalized(markdown_body(page_markdown.get(item['page'],''))):
            skipped['already_searchable'] += 1
            continue
        # Repeated words on different pages/positions are not automatically
        # duplicates: their provenance may refer to different facts.
        key = (item['page'], tuple(round(x,3) for x in item['bbox']), item['text'])
        if key in seen:
            skipped['duplicate_region'] += 1
            continue
        seen.add(key)
        identifier = hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:20]
        kept.append(item | {'id':identifier,'body_insertion':False})
    return kept, skipped


def verify_ocr_against_source(ocr_text, source_text):
    """Agreement is evidence only where a PDF text layer supplies a reference."""
    def signature(text):
        return ''.join(c for c in unicodedata.normalize('NFKC',text) if not c.isspace())
    return bool(signature(source_text)) and signature(ocr_text) == signature(source_text)
