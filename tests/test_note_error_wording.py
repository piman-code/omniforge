"""Every NOTE_OPERATIONS_* code the server can raise has Korean wording on the note screens (note_operations.js),
so the structure, MD and privacy tabs never show a bare code such as NOTE_OPERATIONS_DEPENDENCY_ROOT_NOT_ANCESTOR.
Static read of the product sources only."""
from pathlib import Path
import re
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src/omniforge'
# Modules whose fail('X') raises NOTE_OPERATIONS_X (note_operations.fail or n.fail / notes.fail on that module).
NOTE_MODULES = ('note_operations.py', 'structure_jobs.py', 'structure_io.py', 'note_jobs.py', 'note_path_transaction.py', 'batch_note_reconcile.py')


def raised_codes():
    codes = set()
    for path in SOURCE.glob('*.py'):
        text = path.read_text(encoding='utf-8')
        codes |= set(re.findall(r"NOTE_OPERATIONS_([A-Z][A-Z0-9_]+)", text))
        if path.name in NOTE_MODULES:
            codes |= set(re.findall(r"\b(?:n\.|notes\.)?fail\(\s*'([A-Z][A-Z0-9_]+)'", text))
    return codes


class NoteErrorWordingTests(unittest.TestCase):
    def setUp(self):
        self.js = (SOURCE / 'web_static/note_operations.js').read_text(encoding='utf-8')
        block = re.search(r"const operationMessages=\{(.*?)\};", self.js, re.S).group(1)
        self.messages = dict(re.findall(r"([A-Z][A-Z0-9_]+):'([^']*)'", block))

    def test_every_raised_code_has_korean_wording(self):
        missing = sorted(code for code in raised_codes() if code not in self.messages)
        self.assertEqual(missing, [])
        for code, text in self.messages.items():
            self.assertRegex(text, r'[가-힣]', code)
            self.assertNotRegex(text, r'NOTE_OPERATIONS_|[A-Z]{3,}_[A-Z]', code)

    def test_attachment_base_wording_and_known_messages_without_raw_code(self):
        self.assertIn('첨부 기준 폴더를 이 폴더로 맞추거나', self.messages['DEPENDENCY_ROOT_NOT_ANCESTOR'])
        # A known message is shown alone; only an unknown code keeps " · CODE" for diagnosis.
        self.assertIn("return known||w.readable(e)+(code&&/^[A-Z][A-Z0-9_]+$/.test(code)?' · '+code:'');", self.js)


if __name__ == '__main__':
    unittest.main()
