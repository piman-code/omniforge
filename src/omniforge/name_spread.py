"""Names the detector confirmed in the body also reach titles, link text and paths.

The automatic name detector needs surrounding words, so "# 김가상 상담" or a
file name "2026-03-14 김가상 상담.md" is never a candidate by itself. Once a
name is selected somewhere in the body it is masked as a fixed string in the
other places the privacy step promises (file/folder/attachment names, headings,
link display text, quoted front-matter values). Link targets are never edited
here; the path transaction rewrites them to the renamed files.
"""
from __future__ import annotations
import re
import unicodedata

# "key:" or "- " before a front-matter value; the key keeps its bytes.
_FRONT_KEY = re.compile(r'^(\s*(?:-\s+)?(?:[^:\s"\'#][^:]*:)?)')
_TARGET = re.compile(r'(?<=\[\[)[^\]|#\n]*|\]\(<[^>\n]*>\)|\]\([^)\n]*\)')
# Spans whose bytes address something: changing them would break a link or code.
# A wiki heading fragment (#제목) is editable: headings are masked the same way.
_KEEP = re.compile(r'`[^`\n]*`'                     # inline code
                   r'|(?<=\[\[)[^\]|#\n]*'           # wiki link target (fragment, alias stay editable)
                   r'|\]\(<[^>\n]*>\)|\]\([^)\n]*\)'  # Markdown link destination
                   r'|<[A-Za-z/!?][^>\n]*>'          # HTML tag or autolink
                   r'|(?:https?|file)://[^\s<>\])]+'
                   r'|\$(?=\S)[^$\n]*(?<=\S)\$(?![0-9])')  # inline math, not "$5 ... $10"
# Lines that are prose although indented: list items and footnote definitions.
_PROSE_INDENT = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s|^\s*\[\^[^\]\n]+\]:')


def nfc(value): return unicodedata.normalize('NFC', value)


def confirmed_names(manager, job_id, rules):
    """Names selected for masking by the automatic name rule.

    A name the teacher unchecked anywhere (excluded but not protected) is not
    spread: that choice wins over the fixed-string copy.
    Returns (names, path rule or None).
    """
    indices = [i for i, r in enumerate(rules) if r.get('operation') == 'mask' and r.get('pattern_kind') == 'name']
    if not indices: return [], None
    with manager._db() as db:
        rows = db.execute('SELECT text,excluded,hard FROM matches WHERE job=? AND rule IN (%s)' % ','.join('?' * len(indices)),
                          (job_id, *indices)).fetchall()
    kept = {nfc(r['text']) for r in rows if not r['excluded']}
    refused = {nfc(r['text']) for r in rows if r['excluded'] and not r['hard']}
    from .name_detection import spreadable
    names = sorted(n for n in kept - refused if n.strip() and spreadable(n))
    if not names: return [], None
    style = rules[indices[0]]['mask_style']
    return names, dict(mode='mask', operation='mask', pattern_kind='name_list', names=names, mask_style=style,
                       needle='', query='', ignore_whitespace=False, replacement='', spread=True)


def _mask(line, pattern, rule, keep=True):
    from .markdown_batch import _replacement
    blocked = [m.span() for m in _KEEP.finditer(line)] if keep else []
    parts = []; cursor = 0; hits = 0
    for m in pattern.finditer(line):
        if any(a < m.end() and m.start() < b for a, b in blocked): continue
        parts.extend((line[cursor:m.start()], _replacement(m.group(), rule))); cursor = m.end(); hits += 1
    parts.append(line[cursor:])
    return ''.join(parts), hits


def spread(text, rule):
    """Mask the rule's names in editable prose, headings, link text and front-matter values.

    Fenced/indented code and math stay untouched, except the converter's
    literal TXT block under "# 텍스트 원문". Returns (text, replacements).
    """
    if rule is None: return text, 0
    pattern = re.compile('|'.join(re.escape(n) for n in sorted(rule['names'], key=len, reverse=True)))
    out = []; total = 0; fence = None; literal = False; math = False; front = False; previous = ''
    for index, line in enumerate(text.splitlines(keepends=True)):
        stripped = line.strip()
        if index == 0 and stripped.lstrip('﻿') == '---':
            front = True; out.append(line); continue
        if front:
            if stripped in ('---', '...'): front = False; out.append(line); continue
            # Values only; [[link]] targets keep their bytes and a path-like value
            # (a "/" in it) is left alone so property links keep working.
            key = _FRONT_KEY.match(line).group(1); value = line[len(key):]
            if '/' in value or '\\' in value: out.append(line); continue
            masked, hits = _mask(value, pattern, rule); total += hits; out.append(key + masked); continue
        mark = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if mark:
            if fence is None:
                fence = mark.group(1); literal = previous == '# 텍스트 원문' and stripped[len(fence):].strip() == 'text'
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not stripped[len(mark.group(1)):].strip():
                fence = None; literal = False
            out.append(line); previous = stripped; continue
        if stripped: previous = stripped
        if fence is not None:
            if literal:
                masked, hits = _mask(line, pattern, rule, keep=False); total += hits; out.append(masked)
            else: out.append(line)
            continue
        if stripped.count('$$') % 2: math = not math; out.append(line); continue
        if math or line.startswith(('    ', '\t')) and not _PROSE_INDENT.match(line) or re.match(r'^\s*\[[^\]^\n][^\]\n]*\]:', line):
            out.append(line); continue
        masked, hits = _mask(line, pattern, rule); total += hits; out.append(masked)
    return ''.join(out), total


def link_target_hits(text, rule):
    """Names inside link targets, which only a file-name rename can change."""
    if rule is None: return 0
    pattern = re.compile('|'.join(re.escape(n) for n in sorted(rule['names'], key=len, reverse=True)))
    return sum(len(pattern.findall(nfc(m.group()))) for m in _TARGET.finditer(text))
