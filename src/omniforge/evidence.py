"""Local coordinate/pixel evidence; return counts and identifiers, never text."""
from collections import Counter
import hashlib
from pathlib import Path
import unicodedata


def chars(text):
    return Counter(c for c in unicodedata.normalize('NFKC',text) if c.isalnum())


def content(node):
    return ' '.join([node.get('content','')]+[content(n)
        for key in ('kids','list items') for n in node.get(key,[])])


def tables(node):
    if isinstance(node,dict):
        if node.get('type')=='table':yield node
        for value in node.values():yield from tables(value)
    elif isinstance(node,list):
        for value in node:yield from tables(value)


def coordinate_evidence(document,pdf):
    page_chars={};results=[]
    for table in tables(document):
        total=0;mismatches=[];unavailable=[]
        for row in table.get('rows',[]):
            for cell in row.get('cells',[]):
                number=cell.get('page number',table.get('page number'))
                box=cell.get('bounding box')
                if not number or not box:
                    unavailable.append(cell.get('id'));continue
                if number not in page_chars:
                    page=pdf[number-1]
                    page_chars[number]=[(char['c'],(char['bbox'][0]+char['bbox'][2])/2,page.rect.height-(char['bbox'][1]+char['bbox'][3])/2)
                        for block in page.get_text('rawdict')['blocks'] if block['type']==0
                        for line in block['lines'] for span in line['spans'] for char in span['chars']]
                source=''.join(c for c,x,y in page_chars[number] if box[0]<=x<box[2] and box[1]<=y<box[3])
                total+=1
                if chars(source)!=chars(content(cell)):mismatches.append(cell.get('id'))
        results.append({'table_id':table.get('id'),'page':table.get('page number'),'cells_checked':total,
                        'cell_character_mismatch_ids':mismatches,'cells_without_coordinates':unavailable})
    return {'method':'PDF glyph centers inside ODL cell boxes; NFKC alphanumeric character counts, not semantic or visual approval','tables':results,
            'cells_checked':sum(t['cells_checked'] for t in results),'mismatching_cells':sum(len(t['cell_character_mismatch_ids']) for t in results)}


def image_evidence(pdf,assets,output):
    import pymupdf
    from .library_limits import MemoryBudgetExceeded
    from .process import Cancelled
    fingerprints=set()
    for page in pdf:
        for image in page.get_images(full=True):
            pix=None
            try:
                pix=pymupdf.Pixmap(pdf,image[0])
                if pix.colorspace is None:continue
                if pix.colorspace.n!=3:pix=pymupdf.Pixmap(pymupdf.csRGB,pix)
                if pix.alpha:pix=pymupdf.Pixmap(pix,0)
                fingerprints.add((pix.width,pix.height,hashlib.sha256(pix.samples).hexdigest()))
            except (MemoryBudgetExceeded,Cancelled):raise
            except (ValueError,RuntimeError):continue
            finally:
                pix=None
                # Native decoded images need not stay cached after their exact
                # dimensions/pixel SHA has entered the fingerprint set.
                pymupdf.TOOLS.store_shrink(100)
    matches=0
    for asset in assets:
        pix=None
        try:
            pix=pymupdf.Pixmap(Path(output)/asset['path'])
            if pix.colorspace.n!=3:pix=pymupdf.Pixmap(pymupdf.csRGB,pix)
            if pix.alpha:pix=pymupdf.Pixmap(pix,0)
            matched=(pix.width,pix.height,hashlib.sha256(pix.samples).hexdigest()) in fingerprints
            asset['pixels_match_embedded_pdf_image']=matched
            matches+=matched
        finally:
            pix=None
            pymupdf.TOOLS.store_shrink(100)
    return {'assets_checked':len(assets),'pixel_exact_matches':matches,'unmatched_assets':len(assets)-matches,
            'interpretation':'Pixel equality only; display placement and image meaning require separate review.'}
