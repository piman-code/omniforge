"""Negative loss mutations must fail independent source expectations."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

PRODUCT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PRODUCT/'scripts'))
from quality_contract import compare_result, semantic_errors
FIXTURES=PRODUCT/'tests/fixtures/quality-v1'
BASE=json.loads((FIXTURES/'baseline.json').read_text())


class QualityContracts(unittest.TestCase):
    def test_fixed_input_bytes_and_observed_baseline(self):
        for name,digest in BASE['fixtures'].items():
            self.assertEqual(hashlib.sha256((FIXTURES/name).read_bytes()).hexdigest(),digest,name)
        self.assertEqual({r['format'] for r in BASE['results']},{'.docx','.hwpx','.xlsx','.pdf'})
        for row in BASE['results']:
            self.assertTrue(compare_result(row,row)['passed'],row['format'])

    def mutate(self,kind,edit,code):
        row=copy.deepcopy(next(r for r in BASE['results'] if r['format']==kind));edit(row)
        self.assertIn(code,semantic_errors(row))

    def test_body_loss_detected_even_with_false_positive_quality_report(self):
        self.mutate('.docx',lambda r:r['markdown'].update({'source.md':r['markdown']['source.md'].replace('中文測試','')}),'SOURCE_FRAGMENT_LOST')

    def test_cell_relationship_swap_not_hidden_by_same_words(self):
        self.mutate('.xlsx',lambda r:r['markdown'].update({'source.md':r['markdown']['source.md'].replace('값 17','TEMP').replace('값 29','값 17').replace('TEMP','값 29')}),'CELL_RELATIONSHIP_LOST')

    def test_merged_span_loss(self):
        self.mutate('.hwpx',lambda r:r['markdown'].update({'source.md':r['markdown']['source.md'].replace('colspan="2"','colspan="1"')}),'MERGE_SPAN_LOST')

    def test_image_loss(self):
        self.mutate('.docx',lambda r:r['assets'].clear(),'IMAGE_ASSET_MISSING')

    def test_page_boundary_loss(self):
        self.mutate('.pdf',lambda r:r['markdown'].update({'source.md':r['markdown']['source.md'].replace('<!-- page: 1 -->','')}),'PAGE_BOUNDARY_LOST')

    def test_unverified_visual_claim_cannot_be_promoted(self):
        self.mutate('.hwpx',lambda r:r['quality']['dimensions']['screen_validation'].update(obsidian='passed'),'VISUAL_LIMIT_LOST')

    def test_order_loss(self):
        self.mutate('.pdf',lambda r:r['markdown'].update({'source.md':'<!-- page: 1 -->\nItem B: 29\nItem A: 17\nSynthetic conversion quality 12345'}),'SOURCE_ORDER_LOST')

    def test_review_reason_loss(self):
        self.mutate('.xlsx',lambda r:r['quality'].update(review_reasons=[]),'XLSX_LIMIT_LOST')

    def test_changed_image_bytes_rejected_even_when_reference_exists(self):
        before=next(r for r in BASE['results'] if r['format']=='.docx');row=copy.deepcopy(before)
        row['assets'][next(iter(row['assets']))]='0'*64
        self.assertFalse(compare_result(row,before)['passed'])

if __name__=='__main__':unittest.main()
