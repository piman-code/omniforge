"""The vault tab explains the converter's failure codes in Korean (FAILURE_REASON_CAUSE / FAILURE_CAUSES in vault_sync.js):
every code it names is one the product raises, the codes counted in real failure records are all covered, every cause
has Korean wording with a next step, and the limit numbers come from the server (failure_limits), not a second copy in JS.
Static read of the product sources only."""
from pathlib import Path
import re
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src/omniforge'
# Codes counted in the user's real failure records on 2026-11-05 (codes only, no document names).
SEEN = ['PDF_SOURCE_ADMISSION_PAGE_LIMIT', 'PDF_SOURCE_CONTAINER_BYTE_LIMIT', 'LIBRARY_OUTPUT_PACKAGE_LIMIT',
        'BUNDLE_COMPACT_REFERENCE_UNSUPPORTED', 'SOURCE_TABLE_RESOURCE_LIMIT', 'PPTX_SLIDE_RESOURCE_LIMIT',
        'PPTX_SLIDE_RELATIONSHIP_INVALID', 'PPT_TEXT_REFERENCE_AMBIGUOUS', 'BUNDLE_LINK_ASSET_MISSING',
        'SOURCE_HANCOM_INVENTORY_BINDING_MISMATCH', 'PDF_SOURCE_TEXT_PAGE_EMPTY_REVIEW_REQUIRED',
        # 2026-11-16: codes in real records that read only as the plain sentence (one showed up in the live ④ list).
        'ANYDOC_MALFORMED_DOCUMENT', 'EMPTY_MARKDOWN', 'PDF_JVM_MEMORY_LIMIT', 'TXT_BINARY_CONTROL_CHARACTER',
        'CONVERTER_NONZERO_EXIT', 'PDF_CHUNK_OUTPUT_LIMIT', 'PNG_DECODE_FAILED', 'PAGE_RECOVERY_PACKAGE_LIMIT',
        'PNG_PIXEL_RESOURCE_LIMIT', 'LIBRARY_SOURCE_SIZE_LIMIT', 'SELECTED_DOCUMENT_CHANGED', 'LIBRARY_RSS_MONITOR_UNAVAILABLE',
        'TXT_BINARY_OR_UNMARKED_WIDE_ENCODING', 'PDF_CHUNK_SOURCE_PAGE_CHANGED', 'XLSX_FORMULA_GROUP_RESOURCE_LIMIT',
        'PDF_SOURCE_EMBEDDED_IMAGE_FORMAT_UNVERIFIED', 'LIBRARY_FILE_TIMEOUT']
# Causes that fail the same way again (password, scan, limits, broken structure) recommend [건너뛰기]; the rest retry.
LASTING = ('secret', 'scan', 'sparse', 'large', 'pages', 'bytes', 'package', 'heavypage', 'table', 'slides', 'format', 'pptx', 'ppt', 'empty',
           'malformed', 'emptyout', 'text', 'image', 'source', 'pdfimage', 'html')
RETRY = ('transient', 'internal', 'crowded', 'long', 'changed', 'timeout', 'crash',
         'scanold')   # a scan an earlier version refused: text recognition reads it now


class VaultFailureWordingTests(unittest.TestCase):
    def setUp(self):
        self.js = (SOURCE / 'web_static/vault_sync.js').read_text(encoding='utf-8')
        causes = re.search(r"const FAILURE_CAUSES = \{(.*?)\};\n", self.js, re.S).group(1)
        rows = re.findall(r"^\s+(\w+):\{text:(.*?), advice:'(skip|retry)'\}", causes, re.M)
        self.text = {name: text for name, text, _ in rows}
        self.advice = {name: advice for name, _, advice in rows}
        reasons = re.search(r"const FAILURE_REASON_CAUSE = \{(.*?)\};\n", self.js, re.S).group(1)
        self.reasons = dict(re.findall(r"([A-Z][A-Z0-9_]+):'(\w+)'", reasons))

    def test_seen_codes_are_covered_and_every_mapped_code_is_raised_with_korean_wording(self):
        self.assertEqual(sorted(set(SEEN) - set(self.reasons)), [])
        sources = '\n'.join(p.read_text(encoding='utf-8') for p in SOURCE.glob('*.py'))
        for code, cause in self.reasons.items():
            self.assertIn(cause, self.text, code)
            self.assertRegex(sources, r"['\"]" + code + r"['\"]", code)  # a code nothing raises would never be explained
        for cause, text in self.text.items():
            self.assertRegex(text, r'[가-힣]', cause)
            self.assertNotRegex(text, r'[A-Z]{3,}_[A-Z]', cause)
        self.assertEqual(sorted(self.advice), sorted(LASTING + RETRY))

    def test_lasting_causes_skip_and_unknown_or_internal_causes_retry(self):
        for cause in LASTING:
            self.assertEqual(self.advice[cause], 'skip', cause)
        for cause in RETRY:
            self.assertEqual(self.advice[cause], 'retry', cause)
        # User rule (2026-11-05): a failure whose cause is unknown defaults to [다시 시도].
        self.assertIn("failureCause(item.last_failure_reason)?.advice || 'retry'", self.js)

    def test_limit_numbers_come_from_the_server_constants(self):
        from omniforge import vault_sync, source_image, library_export, library_limits
        limits = vault_sync.failure_limits()
        self.assertEqual(limits, {'pdf_pages': source_image.MAX_PAGES, 'pdf_bytes': source_image.MAX_RENDER_BYTES,
                                  'package_bytes': library_export.MAX_PACKAGE_BYTES, 'source_bytes': library_limits.MAX_SOURCE_BYTES,
                  'free_bytes': 50 * 1024**3})
        for key in limits:
            self.assertIn('l.' + key, self.js)
        for cause in ('pages', 'bytes', 'package', 'source'):
            self.assertNotRegex(self.text[cause], r'[0-9]', cause)  # no limit typed into the screen code


if __name__ == '__main__':
    unittest.main()
