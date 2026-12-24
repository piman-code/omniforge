"""Engine versions are named in one place: the approval list (engine_approvals).

A version literal left behind in a module makes an approved engine look
unverified at run time, so the modules that used to carry one are checked to
carry none, and every table that names the shipped versions is checked
against the list.
"""
from pathlib import Path
import re
import unittest

from omniforge import engine_approvals, engine_capabilities, engine_tool_jobs, tools

SOURCE = Path(__file__).resolve().parents[1] / 'src/omniforge'
ODL = tools.TARGETS['opendataloader-pdf']['version']
KORDOC = tools.TARGETS['kordoc']['version']
ANYDOC = tools.TARGETS['anydoc']['version']


class EngineVersionPinTests(unittest.TestCase):
    def test_capability_and_tool_job_tables_match_the_shipped_versions(self):
        expected = {name: row['version'] for name, row in tools.TARGETS.items()}
        self.assertEqual(expected, engine_approvals.BUNDLED_VERSIONS)
        self.assertEqual(engine_capabilities.KNOWN_VERSIONS, expected)
        self.assertEqual(engine_tool_jobs.VERIFIED_VERSIONS, expected)

    def test_no_engine_version_literal_outside_the_approval_list(self):
        pattern = re.compile(r"""['"](\d+\.\d+\.\d+)['"]""")
        shipped = set(engine_approvals.BUNDLED_VERSIONS.values())
        for name in ('convert.py', 'engine_capabilities.py', 'engine_tool_jobs.py', 'odl_batch.py', 'odl_batch_worker.py',
                     'pdf_full_candidate.py', 'tools.py', 'portable.py'):
            text = (SOURCE / name).read_text()
            self.assertFalse(shipped & set(pattern.findall(text)), name)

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
