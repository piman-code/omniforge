"""Every pinned engine version literal in the product source agrees with tools.TARGETS.

A single lagging pin (for example odl_batch.py still naming an older
OpenDataLoader release) makes the engine look unverified at run time even
though the registry holds the current receipt. This keeps the pins in step.
"""
from pathlib import Path
import re
import unittest

from omniforge import engine_capabilities, engine_tool_jobs, tools

SOURCE = Path(__file__).resolve().parents[1] / 'src/omniforge'
ODL = tools.TARGETS['opendataloader-pdf']['version']
KORDOC = tools.TARGETS['kordoc']['version']
ANYDOC = tools.TARGETS['anydoc']['version']


class EngineVersionPinTests(unittest.TestCase):
    def test_capability_and_tool_job_tables_match_targets(self):
        expected = {name: row['version'] for name, row in tools.TARGETS.items()}
        self.assertEqual(engine_capabilities.KNOWN_VERSIONS, expected)
        self.assertEqual(engine_tool_jobs.VERIFIED_VERSIONS, expected)

    def test_opendataloader_literals_match_target(self):
        pattern = re.compile(r"""['"](2\.\d+\.\d+)['"]""")
        for name in ('convert.py', 'engine_tool_jobs.py', 'odl_batch.py', 'odl_batch_worker.py', 'pdf_full_candidate.py'):
            text = (SOURCE / name).read_text()
            versions = set(pattern.findall(text))
            self.assertTrue(versions, name)
            self.assertEqual(versions, {ODL}, name)

    def test_guide_names_the_bundled_engine_versions(self):
        for name in ('guide_data/직접 변환하기.md', 'guide_data/guide.json'):
            text = (SOURCE / name).read_text()
            self.assertIn(f'@opendataloader/pdf@{ODL} kordoc@{KORDOC} @firecrawl/anydoc@{ANYDOC}', text, name)
            self.assertNotRegex(text, r'@opendataloader/pdf@(?!' + re.escape(ODL) + r'\b)\d', name)
            self.assertNotRegex(text, r'kordoc@(?!' + re.escape(KORDOC) + r'\b)\d', name)
        table = (SOURCE / 'guide_data/직접 변환하기.md').read_text()
        self.assertIn(f'| OpenDataLoader PDF | {ODL} |', table)
        self.assertIn(f'| Kordoc | {KORDOC} |', table)


if __name__ == '__main__':
    unittest.main()
