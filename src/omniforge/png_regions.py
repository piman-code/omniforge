"""Bounded spatial evidence for PNG OCR; no spelling/numeric correction."""
from collections import defaultdict
import csv
import io
import re

MAX_WORDS = 12000
MAX_REGIONS = 512
MAX_DIFFERENCES = 200


def validate_ocr_mode(value):
    if not isinstance(value,str) or value not in {'basic','precise'}:
        raise ValueError('INVALID_OCR_MODE')
    return value


def overlap(a, b):
    x = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    y = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return x * y


def parse_tsv(raw, dimensions, scale=1):
    """Convert Tesseract word coordinates into the oriented source plane."""
    if len(raw.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('PNG_OCR_OUTPUT_RESOURCE_LIMIT')
    rows = csv.DictReader(io.StringIO(raw), delimiter='\t', quoting=csv.QUOTE_NONE)
    groups = defaultdict(list)
    count = 0
    for i, row in enumerate(rows):
        if i > MAX_WORDS * 6:
            raise ValueError('PNG_OCR_REGION_LIMIT')
        if row.get('level') == '5' and not isinstance(row.get('text'),str):
            raise ValueError('PNG_OCR_TSV_INVALID')
        if row.get('level') != '5' or not row.get('text', '').strip():
            continue
        try:
            x, y, w, h = [int(row[k]) / scale for k in ('left', 'top', 'width', 'height')]
            key = tuple(int(row[k]) for k in ('page_num', 'block_num', 'par_num', 'line_num'))
        except (KeyError, ValueError, ZeroDivisionError):
            raise ValueError('PNG_OCR_TSV_INVALID') from None
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > dimensions[0] + 1 or y + h > dimensions[1] + 1:
            raise ValueError('PNG_OCR_TSV_INVALID')
        count += 1
        if count > MAX_WORDS:
            raise ValueError('PNG_OCR_REGION_LIMIT')
        groups[key].append({'text': row['text'], 'box': [round(x, 3), round(y, 3), round(x+w, 3), round(y+h, 3)]})
    if len(groups) > MAX_REGIONS:
        raise ValueError('PNG_OCR_REGION_LIMIT')
    lines = []
    for key, words in groups.items():
        # Preserve each engine line's word order. Identical values at different
        # positions remain independent occurrences.
        box = [min(w['box'][0] for w in words), min(w['box'][1] for w in words),
               max(w['box'][2] for w in words), max(w['box'][3] for w in words)]
        lines.append({'engine_line': list(key), 'box': box, 'text': ' '.join(w['text'] for w in words), 'words': words})
    return lines


def source_box(box, dimensions, orientation):
    """Inverse EXIF transform, axis-aligned coordinates in original PNG."""
    w, h = dimensions
    def point(x, y):
        return {1: (x,y), 2:(w-x,y), 3:(w-x,h-y), 4:(x,h-y),
                5:(y,x), 6:(y,h-x), 7:(w-y,h-x), 8:(w-y,x)}[orientation]
    points = [point(x,y) for x in (box[0],box[2]) for y in (box[1],box[3])]
    return [min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)]


def spatial_evidence(basic, precise, original_dimensions, orientation):
    """Report overlap/omission and local disagreements, never infer correctness."""
    bwords = [word for line in basic for word in line['words']]
    pwords = [word for line in precise for word in line['words']]
    # Limit comparisons, including pathological OCR output. No unbounded O(n²).
    if len(bwords) * len(pwords) > 2_000_000:
        raise ValueError('PNG_OCR_COMPARISON_RESOURCE_LIMIT')
    covered = sum(any(overlap(b['box'], p['box']) >= .25 * (b['box'][2]-b['box'][0]) * (b['box'][3]-b['box'][1])
                      for p in pwords) for b in bwords)
    differences = []
    new_numbers = []
    difference_total = numeric_total = new_numeric_total = 0
    for b in bwords:
        matches = [p for p in pwords if overlap(b['box'],p['box']) > 0]
        if not matches:
            continue
        p = max(matches, key=lambda p: overlap(b['box'],p['box']))
        area = min((b['box'][2]-b['box'][0])*(b['box'][3]-b['box'][1]),
                   (p['box'][2]-p['box'][0])*(p['box'][3]-p['box'][1]))
        if overlap(b['box'],p['box']) < .35 * area or b['text'] == p['text']:
            continue
        # No normalization of decimals, minus signs, dates, or units.
        kind = 'numeric_disagreement' if re.search(r'\d', b['text'] + p['text']) else 'text_disagreement'
        difference_total+=1
        numeric_total+=kind=='numeric_disagreement'
        if len(differences) < MAX_DIFFERENCES:
            differences.append({'kind': kind, 'basic': b['text'], 'precise': p['text'],
                                'oriented_box': b['box'], 'source_box': source_box(b['box'],original_dimensions,orientation)})
    for p in pwords:
        if re.search(r'\d',p['text']) and not any(overlap(b['box'],p['box'])>0 for b in bwords):
            new_numeric_total+=1
            if len(new_numbers)<MAX_DIFFERENCES:
                new_numbers.append({'text':p['text'],'oriented_box':p['box'],
                                    'source_box':source_box(p['box'],original_dimensions,orientation),
                                    'status':'basic_not_detected_precise_value_unverified'})
    regions = []
    for i,line in enumerate(precise, 1):
        regions.append({'id': i, 'text': line['text'], 'oriented_box': line['box'],
                        'source_box': source_box(line['box'],original_dimensions,orientation),
                        'engine_line':line['engine_line'], 'crop':False})
    return {'coordinate_space': 'oriented_source_pixels', 'original_coordinate_space': 'original_png_pixels',
            'method':'Tesseract detected lines, no inferred table grid or column semantics',
            'regions':regions, 'differences':differences, 'new_numeric_regions':new_numbers,
            'differences_total':difference_total, 'numeric_differences_total':numeric_total,
            'new_numeric_regions_total':new_numeric_total,
            'new_numeric_regions_may_be_truncated':new_numeric_total>MAX_DIFFERENCES,
            'difference_limit': MAX_DIFFERENCES, 'differences_may_be_truncated':difference_total>MAX_DIFFERENCES,
            'baseline_words':len(bwords), 'baseline_spatially_covered':covered,
            'baseline_coverage':covered/len(bwords) if bwords else None,
            'confidence_is_probability':False, 'numeric_correction':False,
            'duplicate_removal':'none; repeated values at separate positions preserved'}
