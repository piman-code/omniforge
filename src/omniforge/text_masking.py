"""Mask one text before it is shown or copied out: links, addresses, names, numbers, secrets.

Used by 구조 정리's request text for an outside AI (structure_ai). This is a
candidate detector, never a guarantee that no personal data remains.
"""
from __future__ import annotations
import re

from .markdown_privacy import PATTERNS, _luhn
from .name_detection import name_candidates
from . import personal_patterns, secret_patterns

# Explicit path roots avoid treating fractions and ordinary slash-separated prose
# as files. Unquoted paths end at whitespace; quoted paths may contain spaces.
# This deliberately remains a detector, not a complete filesystem-path parser.
_LOCAL_PATH_START = (
    r'(?:/(?:Users|Volumes|home|private|tmp|var|etc|opt|mnt|media|srv|root|'
    r'Applications|Library|System|usr|bin|sbin|dev|proc|sys)/|'
    r'~[/\\]|[A-Za-z]:[/\\]|\\\\[^\s\\/]+[\\/])'
)
_LOCAL_PATH = re.compile(
    r'(?<![\w/\\:])(?:'
    r'"' + _LOCAL_PATH_START + r'[^"\r\n]+"|'
    r"'" + _LOCAL_PATH_START + r"[^'\r\n]+'|"
    r'`' + _LOCAL_PATH_START + r'[^`\r\n]+`|'
    + _LOCAL_PATH_START + r'''[^\s<>\[\](){}"'`]+)'''
)

# Every kind the privacy tab finds through personal_patterns besides e-mail, which has its own marker here.
_PERSONAL_KINDS = ('account', 'birth_date', 'address', 'student_id', 'vehicle', 'id_number')
_KINDS = ('phone', 'rrn', 'card', 'email', 'name', 'secret') + _PERSONAL_KINDS

class MaskError(ValueError):
    pass

def fail(code):
    raise MaskError('TEXT_MASK_' + code)

def keys(body, allowed):
    if not isinstance(body, dict) or set(body) - set(allowed): fail('REQUEST_INVALID')

def sanitize(text, rules):
    """Drop non-visible metadata/asset destinations and mask reviewed candidates.

    Newline counts remain stable so evidence refers to source line numbers.
    This is a candidate detector, never a guarantee of personal-data absence.
    """
    spans = []
    if text.startswith('---\n') or text.startswith('---\r\n'):
        hit = re.search(r'(?m)^---\s*$', text[4:])
        if hit: spans.append((0, 4 + hit.end(), '[머리말 제외]'))
        else: fail('FRONTMATTER_UNCLOSED')
    for hit in re.finditer(r'!\[[^\]]*\](?:\([\s\S]*?\)|\[[^\]]*\])', text):
        spans.append((*hit.span(), '[이미지 제외]'))
    # Obsidian embeds can be images, attachments or notes; aliases and headings
    # may themselves disclose names, so omit the whole token.
    for hit in re.finditer(r'!?\[\[[^\]]*\]\]', text):
        spans.append((*hit.span(), '[첨부 제외]' if hit[0].startswith('!') else '[링크 제외]'))
    for hit in re.finditer(r'\[([^\]]+)\]\(([\s\S]*?)\)', text):
        spans.append((*hit.span(), '[링크 제외]'))
    for hit in re.finditer(r'(?m)^\s*\[[^\]\n]+\]:[^\n]*', text):
        spans.append((*hit.span(), '[링크 주소 제외]'))
    for hit in re.finditer(r'<!--[\s\S]*?-->|<[^>\n]*>', text):
        spans.append((*hit.span(), ' '))
    for hit in re.finditer(r'(?:https?://|file://)[^\s<>\]\)]+', text):
        spans.append((*hit.span(), '[주소 제외]'))
    for hit in _LOCAL_PATH.finditer(text):
        spans.append((*hit.span(), '[주소 제외]'))
    for hit in re.finditer(r'[\x00-\x08\x0e-\x1b\x1f]', text):
        spans.append((*hit.span(), ' '))
    if rules.get('name', True):
        spans.extend((a, b, '[이름]') for a, b in name_candidates(text))
    for kind, pattern in PATTERNS.items():
        if rules.get(kind, True):
            spans.extend((*hit.span(), '[가림]') for hit in pattern.finditer(text)
                         if kind != 'card' or _luhn(hit[0]))
    if rules.get('email', True):
        spans.extend((*hit.span(), '[이메일]') for hit in re.finditer(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', text))
    # The privacy tab's own detectors, so a document is never sent with less hidden than that tab finds.
    for kind in _PERSONAL_KINDS:
        if rules.get(kind, True):
            spans.extend((a, b, '[가림]') for a, b in personal_patterns.occurrences(text, kind))
    if rules.get('secret', True):
        spans.extend((*hit.span(), '[비밀값]') for hit in secret_patterns.finditer(text))
    names = rules.get('names', [])
    if names:
        pattern = re.compile('|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True)))
        spans.extend((*hit.span(), '[이름]') for hit in pattern.finditer(text))
    # Earlier outer metadata spans own nested hits; no masking joins lines.
    chosen = []
    end = -1
    for a, b, replacement in sorted(spans, key=lambda x: (x[0], -(x[1]-x[0]))):
        if a < end: continue
        replacement += '\n' * text[a:b].count('\n')
        chosen.append((a, b, replacement)); end = b
    result = text
    for a, b, replacement in reversed(chosen): result = result[:a] + replacement + result[b:]
    return result, len(chosen)

def spread_names(texts, rules):
    """Names the detector found anywhere in the request, masked everywhere.

    The detector needs context words; "(김가상)" or a bare name in the
    question is only hidden once the same name was found somewhere.
    """
    if not rules.get('name', True): return rules
    from .name_detection import spreadable
    found = {name for text in texts for a, b in name_candidates(text) if spreadable(name := text[a:b])}
    return dict(rules, names=list(dict.fromkeys([*rules.get('names', []), *sorted(found)])))

def mask_rules(value):
    if value is None: return {}
    if isinstance(value, list):
        converted = dict.fromkeys(_KINDS, False); converted['names'] = []
        for item in value:
            if not isinstance(item, dict): fail('MASK_RULES_INVALID')
            kind = item.get('pattern_kind', item.get('kind'))
            if kind in _KINDS: converted[kind] = True
            elif kind in ('literal', 'name_list'):
                converted['names'].extend(item.get('names', [item.get('query', '')]))
            else: fail('MASK_RULES_INVALID')
        value = converted
    keys(value, {*_KINDS, 'names'})
    if any(type(v) is not bool for k, v in value.items() if k != 'names'): fail('MASK_RULES_INVALID')
    names = value.get('names', [])
    if (not isinstance(names, list) or len(names) > 10000 or
        any(not isinstance(n, str) or not n.strip() or len(n) > 256 or any(ord(c)<32 for c in n) for n in names)):
        fail('MASK_RULES_INVALID')
    return dict(value, names=list(dict.fromkeys(n.strip() for n in names)))
