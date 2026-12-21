"""Page-range parts of one converted result that is too large for one export package.

Planning only: sizes come from the result's own artifact list, no asset is read.
A part is whole pages in order and carries every picture its pages show (a picture shown
in two parts travels with both, as each part is a package of its own).
The package limit itself is unchanged and is applied to each part when it is built.
"""
from .quality import PAGE_PATTERN

# Planned below the real limit: the note text is carried a few times (reading note,
# preserved original, guidance) and the receipt and review files are generated on top.
HEADROOM = 0.9
TEXT_COPIES = 4
PART_OVERHEAD = 256 * 1024
MAX_PARTS = 64


def page_slices(markdown):
    """[(page, start, end)] over the whole text, cut only at page markers outside code.

    The text before the first marker stays with the first page. None when the text
    has no usable markers (fewer than two pages, or page numbers not rising).
    """
    from .obsidian_export import segments
    marks, offset = [], 0
    for code, part in segments(markdown):
        if not code:
            marks += [(int(match[1]), offset + match.start()) for match in PAGE_PATTERN.finditer(part)]
        offset += len(part)
    numbers = [number for number, _ in marks]
    if len(marks) < 2 or numbers != sorted(set(numbers)):
        return None
    starts = [0] + [start for _, start in marks[1:]]
    return [(number, start, end) for number, start, end in zip(numbers, starts, starts[1:] + [len(markdown)])]


def plan(markdown, sizes, *, references, budget, fixed=0, loose=(), first=()):
    """Parts that each fit the budget, or None when one package is enough or the text cannot be cut.

    sizes: logical asset name -> bytes. references(text) -> logical names the text shows.
    fixed: bytes that travel with the first part (document-wide files).
    loose: asset names no page shows; they go to the first part that still has room.
    first: asset names that must travel with the first part (what its document-wide files point at).
    Returns [{'first', 'last', 'start', 'end', 'assets': [names]}].
    """
    from .obsidian_export import reference_images
    capacity = int(budget * HEADROOM)
    first = sorted(set(first))
    fixed += sum(sizes[name] for name in first)
    if reference_images(markdown) != markdown:      # reference-style pictures: definitions live elsewhere
        return None
    slices = page_slices(markdown)
    if slices is None:
        return None
    seen, parts, totals = set(first), [], []
    for number, start, end in slices:
        names = list(dict.fromkeys(references(markdown[start:end])))
        if any(name not in sizes for name in names):
            raise ValueError('BUNDLE_REFERENCED_ASSET_MISSING')
        seen.update(names)
        text = len(markdown[start:end].encode()) * TEXT_COPIES
        if parts:
            added = [name for name in names if name not in parts[-1]['assets']]
            if totals[-1] + text + sum(sizes[name] for name in added) <= capacity:
                parts[-1]['last'], parts[-1]['end'] = number, end
                parts[-1]['assets'] += added
                totals[-1] += text + sum(sizes[name] for name in added)
                continue
        if len(parts) >= MAX_PARTS:
            raise ValueError('LIBRARY_OUTPUT_PART_LIMIT')
        held = (first if not parts else []) + [name for name in names if parts or name not in first]
        total = PART_OVERHEAD + (fixed if not parts else 0) + text + sum(sizes[name] for name in held if parts or name not in first)
        if total > capacity:        # one page (with what travels beside it) is heavier than a whole package
            raise ValueError('LIBRARY_OUTPUT_PAGE_LIMIT')
        parts.append({'first': number, 'last': number, 'start': start, 'end': end, 'assets': held})
        totals.append(total)
    for name in sorted(loose):      # pictures no page shows
        if name in seen:
            continue
        for index, part in enumerate(parts):
            if totals[index] + sizes[name] <= capacity:
                part['assets'].append(name)
                totals[index] += sizes[name]
                break
        else:
            raise ValueError('LIBRARY_OUTPUT_PAGE_LIMIT')
    return parts if len(parts) > 1 else None


def for_run(run, *, profile, budget):
    """Parts for one committed result (see plan), each row with its 'index' and 'count'; None for one package."""
    import json
    from pathlib import Path
    from . import bundles, convert as core
    root = core.safe_path(Path(run), core.PROJECT) / 'results'
    manifest = json.loads((root / 'manifest.json').read_text())
    processing = manifest.get('processing', {})
    if processing.get('pdf_chunks') or processing.get('pdf_reprocess') or processing.get('adapter') == 'markdown-passthrough':
        return None
    allowed = {row['path']: row for row in manifest['artifacts']}
    if 'source.md' not in allowed:
        return None
    sizes = {name: core.safe_path(root / name, root).stat().st_size for name in allowed}

    def references(text):
        if profile == 'obsidian':
            from .obsidian_export import reference_images, visible_markup
            from .reading import _local_reference
            return [_local_reference(value) for value in bundles.image_references(visible_markup(reference_images(text)))]
        return [bundles.local_asset_path(value) for value in bundles.image_references(text)]

    document, inventory = bundles.selection(allowed)
    # The retained copy of the source PDF is named by the evidence file, which travels with the first part
    # (its fixed name; the evidence file itself can be tens of MB and is not parsed here).
    pinned = {'source_images/original-source.pdf'} & set(allowed)
    parts = plan((root / 'source.md').read_text(), sizes, references=references, budget=budget,
                 fixed=sum(sizes[name] for name in document), loose=inventory, first=pinned)
    if parts is None:
        return None
    return [{**part, 'index': index, 'count': len(parts)} for index, part in enumerate(parts, 1)]
