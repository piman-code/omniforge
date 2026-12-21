"""Drop OpenDataLoader image fragments too small to be a picture.

Some PDFs (PowerPoint exports with textures, gradients or transparency) paint
backgrounds as thousands of tiny image tiles. The engine writes each tile as
its own PNG and Markdown link: one 76-page deck gave 252,726 links and 453,015
8x8-pixel files (1.8 GB), and Obsidian crashed opening the resulting notes.
Only links whose JSON element is smaller than MIN_SIDE_PT on both sides are
removed; their files, and tile files the engine wrote but never used, move
out of the result tree. Nothing is deleted.
"""
import os
from pathlib import Path
import re

# 12 pt is about 4 mm on paper. Real pictures in the incident deck were all
# 150 pt or larger; every fragment was under 2 pt.
MIN_SIDE_PT = 12.0
LINK = re.compile(r'!\[[^\]\n]*\]\(<?([^)<>\n]+?)>?\)')


def fragment_sources(document, min_side=MIN_SIDE_PT):
    """Relative image paths of engine image elements below min_side on both sides."""
    found = set()

    def visit(value):
        if isinstance(value, dict):
            box = value.get('bounding box')
            source = value.get('source')
            if value.get('type') == 'image' and isinstance(source, str) and isinstance(box, list) and len(box) == 4:
                try:
                    width, height = float(box[2]) - float(box[0]), float(box[3]) - float(box[1])
                except (TypeError, ValueError):
                    width = height = None
                if width is not None and max(abs(width), abs(height)) < min_side:
                    found.add(source)
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(document)
    return found


def strip_links(markdown, sources):
    """Remove image links to sources and the blank lines they leave behind."""
    if not sources:
        return markdown, 0
    removed = 0

    def drop(match):
        nonlocal removed
        if match.group(1).strip() in sources:
            removed += 1
            return ''
        return match.group(0)

    text = LINK.sub(drop, markdown)
    if removed:
        # Table cells joined fragments with <br>; collapse the empty runs.
        text = re.sub(r'(?:<br>){3,}', '<br><br>', text)
        text = re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', text)
    return text, removed


def image_sources(document):
    found = set()

    def visit(value):
        if isinstance(value, dict):
            if value.get('type') == 'image' and isinstance(value.get('source'), str):
                found.add(value['source'])
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(document)
    return found


def move_unreferenced(payload, image_dir, kept, holding):
    """Move files in payload/image_dir whose relative path is not in kept."""
    folder = Path(payload) / image_dir
    if not folder.is_dir() or folder.is_symlink():
        return 0
    holding = Path(holding)
    moved = 0
    for entry in os.scandir(folder):
        if image_dir + '/' + entry.name in kept or not entry.is_file(follow_symlinks=False):
            continue
        if not moved:
            holding.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.replace(entry.path, holding / entry.name)
        moved += 1
    return moved


def strip_elements(value, sources):
    """Copy of the engine JSON without image elements pointing at sources."""
    if isinstance(value, dict):
        return {key: strip_elements(item, sources) for key, item in value.items()}
    if isinstance(value, list):
        return [strip_elements(item, sources) for item in value
                if not (isinstance(item, dict) and item.get('type') == 'image' and item.get('source') in sources)]
    return value


def prune(markdown, document, payload, holding, min_side=MIN_SIDE_PT):
    """Return (markdown, document, report) with fragment images taken out.

    The engine also writes files for tiles it never links; any file in its
    image folders that neither the Markdown nor the JSON still uses moves out.
    """
    every = image_sources(document)
    sources = fragment_sources(document, min_side)
    removed = 0
    if sources:
        markdown, removed = strip_links(markdown, sources)
        document = strip_elements(document, sources)
    kept = (every - sources) | {match.group(1).strip() for match in LINK.finditer(markdown)}
    image_dirs = sorted({source.split('/', 1)[0] for source in every if '/' in source})
    moved = sum(move_unreferenced(payload, name, kept, holding) for name in image_dirs)
    return markdown, document, {'min_side_pt': min_side, 'fragment_elements': len(sources),
                                'links_removed': removed, 'files_moved_out': moved}
