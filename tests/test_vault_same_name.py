"""Vault sync: a note of the document's own name anywhere below the vault folder stands for it (synthetic)."""
import hashlib
import tempfile
import unicodedata
import unittest
from pathlib import Path
from omniforge import vault_sync as vs


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SameNameSkip(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.source, self.target = root / '원본', root / '볼트'
        self.source.mkdir()
        self.target.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def doc(self, rel, data):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def note(self, rel, text='# 손으로 옮긴 노트\n'):
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def preview(self, pairs=None, skip=True, mask_names=()):
        docs, _, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        folders = vs.propose_folders(dirs, self.source, index['folders'], {})
        hashes = {r['rel']: vs.file_sha256(self.source / r['rel'], r['stamp']) for r in docs}
        items, _ = vs.classify(self.source, docs, hashes, index, folders, pairs or {}, mask_names,
                               skip_same_name=skip)
        return {i['rel']: i for i in items}

    def test_note_without_frontmatter_in_another_folder_is_skipped(self):
        self.doc('수업/운영 계획.hwp', b'plan')
        self.doc('수업/새 공문.hwp', b'letter')
        self.note('다시 묶음/2026/운영 계획.md')
        items = self.preview()
        plan = items['수업/운영 계획.hwp']
        self.assertEqual((plan['status'], plan['basis'], plan['note']), ('exists', 'same_name', '다시 묶음/2026/운영 계획.md'))
        self.assertNotIn('note_name', plan)
        self.assertEqual((items['수업/새 공문.hwp']['status'], items['수업/새 공문.hwp']['basis']), ('new', 'no_match'))

    def test_setting_off_keeps_the_old_answer(self):
        self.doc('수업/운영 계획.hwp', b'plan')
        self.note('다시 묶음/운영 계획.md')
        item = self.preview(skip=False)['수업/운영 계획.hwp']
        self.assertEqual((item['status'], item['basis']), ('new', 'no_match'))

    def test_moved_note_of_a_changed_and_moved_source_is_skipped(self):
        # Fingerprint and origin path both miss (the source was edited and moved); only the name is left.
        self.doc('새 위치/계획.pdf', b'version-2')
        self.note('정리함/계획.md', f'---\n원본경로: "원본/옛 위치/계획.pdf"\n원본sha256: "{sha(b"version-1")}"\n---\n')
        item = self.preview()['새 위치/계획.pdf']
        self.assertEqual((item['status'], item['basis'], item['note']), ('exists', 'same_name', '정리함/계획.md'))

    def test_fingerprint_still_comes_first(self):
        self.doc('수업/계획.pdf', b'same')
        self.note('가/계획.md', f'---\n원본sha256: "{sha(b"same")}"\n---\n')
        self.note('나/계획.md')
        item = self.preview()['수업/계획.pdf']
        self.assertEqual((item['status'], item['basis'], item['note']), ('exists', 'hash', '가/계획.md'))

    def test_two_notes_of_that_name_are_a_question(self):
        self.doc('수업/회의록.hwp', b'minutes')
        self.note('1학기/회의록.md')
        self.note('2학기/회의록.md')
        item = self.preview()['수업/회의록.hwp']
        self.assertEqual((item['status'], item['basis']), ('review', 'same_name_ambiguous'))
        self.assertEqual(item['candidates'], ['1학기/회의록.md', '2학기/회의록.md'])
        # The user's answer is kept, also for a note without OmniForge frontmatter.
        decided = self.preview(pairs={'수업/회의록.hwp': {'note': '2학기/회의록.md', 'sha256': None}})['수업/회의록.hwp']
        self.assertEqual((decided['status'], decided['basis'], decided['note']), ('exists', 'decided_pair', '2학기/회의록.md'))
        fresh = self.preview(pairs={'수업/회의록.hwp': {'note': None}})['수업/회의록.hwp']
        self.assertEqual((fresh['status'], fresh['basis']), ('new', 'decided_new'))

    def test_one_note_for_two_different_documents_is_a_question(self):
        self.doc('1학기/회의록.hwp', b'spring')
        self.doc('2학기/회의록.hwp', b'autumn')
        self.note('모음/회의록.md')
        items = self.preview()
        for rel in ('1학기/회의록.hwp', '2학기/회의록.hwp'):
            self.assertEqual((items[rel]['status'], items[rel]['basis'], items[rel]['candidates']),
                             ('review', 'legacy_shared', ['모음/회의록.md']))

    def test_note_already_standing_for_the_other_format_is_not_offered(self):
        self.doc('수업/계획.hwp', b'hwp')
        self.doc('수업/계획.pdf', b'pdf')
        self.note('정리함/계획.md', f'---\n원본경로: "원본/수업/계획.hwp"\n원본sha256: "{sha(b"hwp")}"\n---\n')
        items = self.preview()
        self.assertEqual((items['수업/계획.hwp']['status'], items['수업/계획.hwp']['basis']), ('exists', 'hash'))
        # The note already stands for the hwp by fingerprint, so it is not offered to the pdf at all.
        self.assertEqual((items['수업/계획.pdf']['status'], items['수업/계획.pdf']['basis']), ('new', 'no_match'))

    def test_note_of_another_format_nobody_claims_is_a_question(self):
        self.doc('수업/계획.pdf', b'pdf')
        self.note('정리함/계획.md', f'---\n원본경로: "원본/옛 위치/계획.hwp"\n원본sha256: "{sha(b"older")}"\n---\n')
        item = self.preview()['수업/계획.pdf']
        self.assertEqual((item['status'], item['basis'], item['candidates']),
                         ('review', 'same_name_other_format', ['정리함/계획.md']))

    def test_note_of_a_changed_document_never_hides_another_document_of_that_name(self):
        # 1학기 회의록 was saved, then edited. Its note must not stand for the 2학기 회의록 nobody converted yet.
        self.doc('1학기/회의록.hwp', b'spring-edited')
        self.doc('2학기/회의록.hwp', b'autumn')
        self.note('모음/회의록.md', f'---\n원본경로: "원본/1학기/회의록.hwp"\n원본sha256: "{sha(b"spring")}"\n---\n')
        items = self.preview()
        self.assertEqual((items['1학기/회의록.hwp']['status'], items['1학기/회의록.hwp']['basis']), ('changed', 'origin_path'))
        self.assertEqual((items['2학기/회의록.hwp']['status'], items['2학기/회의록.hwp']['basis']), ('new', 'no_match'))

    def test_hidden_name_note_of_one_person_never_hides_another_person(self):
        self.doc('상담/이준서 상담.hwp', b'junseo-edited')
        self.doc('상담2/이민서 상담.hwp', b'minseo')
        self.note('정리/이○서 상담.md', f'---\n원본경로: "원본/상담/이○서 상담.hwp"\n원본sha256: "{sha(b"junseo")}"\n---\n')
        items = self.preview(mask_names=['이준서', '이민서'])
        self.assertEqual(items['상담/이준서 상담.hwp']['status'], 'changed')
        self.assertEqual((items['상담2/이민서 상담.hwp']['status'], items['상담2/이민서 상담.hwp']['basis']), ('new', 'no_match'))

    def test_note_decided_for_one_document_is_a_question_for_the_other(self):
        self.doc('1학기/회의록.hwp', b'spring')
        self.doc('2학기/회의록.hwp', b'autumn')
        self.note('모음/회의록.md')
        items = self.preview(pairs={'1학기/회의록.hwp': {'note': '모음/회의록.md', 'sha256': None}})
        self.assertEqual((items['1학기/회의록.hwp']['status'], items['1학기/회의록.hwp']['basis']), ('exists', 'decided_pair'))
        other = items['2학기/회의록.hwp']
        self.assertEqual((other['status'], other['basis'], other['candidates']), ('review', 'legacy_shared', ['모음/회의록.md']))
        self.assertNotIn('note', other)

    def test_later_note_of_a_split_document_stands_for_nothing(self):
        self.doc('수업/보고서 (2).hwp', b'copy')
        self.note('가/보고서.md', f'---\n원본sha256: "{sha(b"big")}"\n나눔: "1/2"\n---\n')
        self.note('가/보고서 (2).md', f'---\n원본sha256: "{sha(b"big")}"\n나눔: "2/2"\n---\n')
        self.assertEqual(self.preview()['수업/보고서 (2).hwp']['basis'], 'no_match')

    def test_name_respelled_by_a_save_is_recognized(self):
        self.doc('수업/왜 배우는가?.txt', b'why')
        self.note('정리/' + vs._component('왜 배우는가?', 16) + '.md')
        item = self.preview()['수업/왜 배우는가?.txt']
        self.assertEqual((item['status'], item['basis']), ('exists', 'same_name'))

    def test_names_compare_across_unicode_forms_case_and_the_omniforge_tail(self):
        self.doc('수업/Report 계획.PDF', b'r')
        self.doc('수업/안내.hwp', b'g')
        self.note('가/' + unicodedata.normalize('NFD', 'report  계획') + '.md')
        self.note('나/안내_omniforge.md')
        items = self.preview()
        self.assertEqual(items['수업/Report 계획.PDF']['basis'], 'same_name')
        self.assertEqual(items['수업/안내.hwp']['basis'], 'same_name')

    def test_dated_and_numbered_names_are_other_documents(self):
        self.doc('수업/계획.hwp', b'p')
        self.note('가/계획_2.md')
        self.note('나/계획_2026-12-24.md')
        self.note('다/계획 초안.md')
        self.assertEqual(self.preview()['수업/계획.hwp']['basis'], 'no_match')

    def test_hidden_name_note_is_recognized(self):
        self.doc('상담/김가상 상담.hwp', b'c')
        self.note('정리/김○상 상담.md')
        item = self.preview(mask_names=['김가상'])['상담/김가상 상담.hwp']
        self.assertEqual((item['status'], item['basis']), ('exists', 'same_name'))

    def test_failed_folder_and_attachment_folders_are_not_notes(self):
        self.doc('수업/계획.hwp', b'p')
        self.note(vs.FAILED_FOLDER + '/계획.md')
        self.note('가/계획.assets/계획.md')
        self.assertEqual(self.preview()['수업/계획.hwp']['basis'], 'no_match')


class SameNameSetting(unittest.TestCase):
    BASE = {'folders': {}, 'pairs': {}, 'extensions': ['pdf']}

    def test_default_is_on_and_old_settings_still_load(self):
        self.assertIs(vs.DEFAULT_SETTINGS['skip_same_name'], True)
        self.assertIs(vs.validate_settings(dict(self.BASE))['skip_same_name'], True)
        self.assertIs(vs.validate_settings({**self.BASE, 'skip_same_name': False})['skip_same_name'], False)

    def test_only_true_or_false_is_accepted(self):
        for bad in (1, 'yes', None):
            with self.assertRaises(vs.SyncError):
                vs.validate_settings({**self.BASE, 'skip_same_name': bad})


if __name__ == '__main__':
    unittest.main()
