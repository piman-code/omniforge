"""Frozen per-queue conversion options; no global runtime mutation."""

def validate(markdown_with_html=False, split_pdf=False, pdf_chunk_pages=40):
    if type(markdown_with_html) is not bool:
        raise ValueError("MARKDOWN_WITH_HTML_INVALID")
    if type(split_pdf) is not bool:
        raise ValueError("SPLIT_PDF_INVALID")
    if type(pdf_chunk_pages) is not int or not 1 <= pdf_chunk_pages <= 128:
        raise ValueError("PDF_CHUNK_PAGES_INVALID")
    options = {"markdown_with_html": markdown_with_html}
    # Historical bindings retain their exact shape and default behaviour.
    if split_pdf or pdf_chunk_pages != 40:
        options.update(split_pdf=split_pdf, pdf_chunk_pages=pdf_chunk_pages)
    return options


# A PDF that failed whole for its size, memory or time is retried in page ranges this small, whatever
# its page count. Failed ranges are halved further by the range converter itself.
SMALL_SPLIT_PAGES = 16


def request_small_split(queue, job_id):
    """Record that this queue item is converted in page ranges from now on. Create-only; True when new."""
    import re
    from pathlib import Path
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(job_id)):
        raise ValueError("SPLIT_REQUEST_INVALID")
    folder = Path(queue) / 'split-requests'
    folder.mkdir(exist_ok=True, mode=0o700)
    try:
        with open(folder / (job_id + '.json'), 'x') as handle:
            handle.write('{"policy":"small-pdf-split-after-failure-v1"}\n')
        return True
    except FileExistsError:
        return False


def for_item(queue, job_id, options):
    """The queue's options, with the per-document page-range request applied when one was recorded."""
    from pathlib import Path
    if (Path(queue) / 'split-requests' / (str(job_id) + '.json')).is_file():
        return {**options, 'split_pdf': True, 'pdf_chunk_pages': SMALL_SPLIT_PAGES, 'split_small': True}
    return options


def from_binding(binding):
    options = binding.get("conversion_options", {})
    if not isinstance(options, dict) or set(options) - {"markdown_with_html", "split_pdf", "pdf_chunk_pages"}:
        raise ValueError("CONVERSION_OPTIONS_INVALID")
    return validate(options.get("markdown_with_html", False), options.get("split_pdf", False), options.get("pdf_chunk_pages", 40))
