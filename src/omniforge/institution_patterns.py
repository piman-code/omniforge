"""Conservative, offline school / official document identifier candidates.

Matches are review candidates, never claims of complete identification.
"""
import re

SCHOOL = re.compile(r'(?<![가-힣A-Za-z0-9])(?:[가-힣A-Za-z][가-힣A-Za-z0-9]{1,39})(?:초등학교|중학교|고등학교|대학교|교육대학교|특수학교)(?![가-힣A-Za-z0-9]*(?:학교))')
# An explicit label permits a wider issuer name; an unlabelled identifier
# must contain a school/education authority suffix. Dates and plain numbers
# can therefore never be document numbers by themselves.
DOCUMENT = re.compile(r'(?:(?:문서번호|문서 번호|시행번호|접수번호)\s*[:：]\s*(?P<labelled>[가-힣A-Za-z][가-힣A-Za-z0-9·.() ]{1,60}-\d{1,8}(?:-\d{1,8})?)|(?<![가-힣A-Za-z0-9])(?P<issuer>[가-힣A-Za-z][가-힣A-Za-z0-9]{1,39}(?:학교|교육청|교육지원청)-\d{1,8}(?:-\d{1,8})?))(?![0-9-])')


def occurrences(text, kind, names=()):
    spans = []
    if kind == 'school':
        spans.extend(m.span() for m in SCHOOL.finditer(text))
        for name in names:
            spans.extend(m.span() for m in re.finditer(re.escape(name), text))
    elif kind == 'document_number':
        spans.extend(m.span('labelled' if m.group('labelled') else 'issuer') for m in DOCUMENT.finditer(text))
    owned = []
    for start, end in sorted(set(spans), key=lambda item: (item[0], -(item[1]-item[0]))):
        if not any(start < b and a < end for a, b in owned):
            owned.append((start, end))
    yield from owned
