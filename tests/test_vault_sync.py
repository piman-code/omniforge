"""Vault sync: read-only matching, folder proposals and create-only vault publication (synthetic)."""
import hashlib
import json
import os
import uuid
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from omniforge import vault_sync as vs


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree(root):
    """Every file below root with its sha256, for before/after comparison."""
    return {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in root.rglob('*') if p.is_file()}


class NameRules(unittest.TestCase):
    def test_parser_suffix_year_and_space_are_normalized(self):
        self.assertIn('계획.pdf', vs.name_variants('2026 계획.pdf'))
        self.assertEqual(vs.name_key('계획  안.parser.md'), '계획 안')

    def test_folder_rule_puts_year_first(self):
        self.assertEqual(vs.proposed_folder_name('(연구회) 2026 고등학교 독서토론', '230-연구', '2026'),
                         '2026 (연구회) 고등학교 독서토론')
        self.assertEqual(vs.proposed_folder_name('(강의) 0401 가온중', '220-동아리', '2026'),
                         '2026 (강의) 0401 가온중')
        self.assertEqual(vs.proposed_folder_name('1차 직무연수', '2026 (연구회) X', '2026'), '1차 직무연수')
        self.assertEqual(vs.folder_key('(연수) 대입 진학지도'), vs.folder_key('2026 (연수) 대입 진학 지도'))

    def test_frontmatter_reads_quoted_values(self):
        meta = vs.parse_frontmatter('---\n원본경로: "100-활동/a/김*상 명단.pdf"\nx: \'y\'\n---\n본문')
        self.assertEqual(meta['원본경로'], '100-활동/a/김*상 명단.pdf')
        self.assertEqual(meta['x'], 'y')
        self.assertIsNone(vs.parse_frontmatter('# 제목만 있는 메모\n'))


class Matching(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.source = base / '2026 활동' / '200-활동'
        self.vault = base / 'Notes'
        self.target = self.vault / '200-활동'
        (self.vault / '.obsidian').mkdir(parents=True)
        files = {
            '230-연구/(연구회) 2026 독서 연구회/운영 계획.pdf': b'plan',
            '230-연구/(연구회) 2026 독서 연구회/명단_가상고_김가상.pdf': b'names',
            '230-연구/(연구회) 2026 독서 연구회/새 공문.hwp': b'new-doc',
            '230-연구/(연구회) 2026 독서 연구회/사본/운영 계획.pdf': b'plan',
            '220-동아리/(강의) 0401 가온중/강의안.pptx': b'slides',
            '220-동아리/(강의) 0401 가온중/바뀐 문서.docx': b'version-2',
            '220-동아리/(강의) 0401 가온중/코드/README.txt': b'readme',
            '220-동아리/(강의) 0401 가온중/코드/main.py': b'print(1)',
            '220-동아리/(강의) 0401 가온중/사진.jpg': b'jpg',
            '220-동아리/(강의) 0401 가온중/~$임시.docx': b'tmp',
        }
        for rel, data in files.items():
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        notes = {
            # Legacy notes: old origin tree, masked names, year-first folders.
            '230-연구/2026 (연구회) 독서 연구회/운영 계획.parser.md':
                '---\n원본경로: "100-활동/130-독서토론/2026 (연구회) 독서 연구회/운영 계획.pdf"\n---\n',
            '230-연구/2026 (연구회) 독서 연구회/명단_가상고_김○상.parser.md':
                '---\n원본경로: "100-활동/130-독서토론/2026 (연구회) 독서 연구회/명단_가상고_김*상.pdf"\n---\n',
            '230-연구/2025 (연구회) 독서 연구회/운영 계획.parser.md':
                '---\n원본경로: "100-활동/130-독서토론/2025 (연구회) 독서 연구회/운영 계획.pdf"\n---\n',
            # A note written by this feature for an older version of the source.
            '220-동아리/2026 (강의) 0401 가온중/바뀐 문서.md':
                '---\n원본경로: "200-활동/220-동아리/(강의) 0401 가온중/바뀐 문서.docx"\n'
                f'원본sha256: "{sha(b"version-1")}"\n---\n',
            '220-동아리/2026 (강의) 0401 가온중/강의안.md':
                f'---\n원본sha256: "{sha(b"slides")}"\n---\n',
            # Hand-written memo: no origin, never a conversion candidate.
            '220-동아리/2026-10-14-메모.md': '# 메모\n',
        }
        for rel, text in notes.items():
            path = self.target / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def tearDown(self):
        self.temp.cleanup()

    def preview(self, pairs=None, saved=None):
        docs, excluded, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        folders = vs.propose_folders(dirs, self.source, index['folders'], saved or {})
        hashes = {r['rel']: vs.file_sha256(self.source / r['rel'], r['stamp']) for r in docs}
        items, self.learned = vs.classify(self.source, docs, hashes, index, folders, pairs or {})
        return {i['rel']: i for i in items}, excluded, folders

    def test_five_way_classification(self):
        before = tree(self.source), tree(self.target)
        items, excluded, folders = self.preview()
        status = {rel: item['status'] for rel, item in items.items()}
        self.assertEqual(status['230-연구/(연구회) 2026 독서 연구회/운영 계획.pdf'], 'exists')
        self.assertEqual(items['230-연구/(연구회) 2026 독서 연구회/운영 계획.pdf']['note'],
                         '230-연구/2026 (연구회) 독서 연구회/운영 계획.parser.md')
        # ○ in the note name and * in the old origin both stand for one hidden letter.
        self.assertEqual(status['230-연구/(연구회) 2026 독서 연구회/명단_가상고_김가상.pdf'], 'exists')
        self.assertEqual(items['230-연구/(연구회) 2026 독서 연구회/명단_가상고_김가상.pdf']['basis'], 'legacy_wildcard')
        self.assertEqual(status['230-연구/(연구회) 2026 독서 연구회/새 공문.hwp'], 'new')
        self.assertEqual(status['220-동아리/(강의) 0401 가온중/강의안.pptx'], 'exists')
        self.assertEqual(items['220-동아리/(강의) 0401 가온중/강의안.pptx']['basis'], 'hash')
        self.assertEqual(status['220-동아리/(강의) 0401 가온중/바뀐 문서.docx'], 'changed')
        # An identical copy in a subfolder is the same document, not a question.
        self.assertEqual(status['230-연구/(연구회) 2026 독서 연구회/사본/운영 계획.pdf'], 'exists')
        reasons = {r['rel']: r['reason'] for r in excluded}
        self.assertEqual(reasons['220-동아리/(강의) 0401 가온중/코드/README.txt'], 'code_folder')
        self.assertEqual(reasons['220-동아리/(강의) 0401 가온중/사진.jpg'], 'unsupported')
        self.assertEqual(reasons['220-동아리/(강의) 0401 가온중/~$임시.docx'], 'office_temp')
        self.assertEqual(folders['230-연구/(연구회) 2026 독서 연구회']['vault'],
                         '230-연구/2026 (연구회) 독서 연구회')
        self.assertEqual(folders['220-동아리/(강의) 0401 가온중']['status'], 'auto')
        self.assertEqual((tree(self.source), tree(self.target)), before)

    def test_ambiguous_legacy_name_needs_review_and_saved_pair_is_reused(self):
        rel = '230-연구/(연구회) 2026 독서 연구회/새 공문.hwp'
        for name in ('새 공문.parser.md', '하위/새 공문.parser.md'):
            path = self.target / '230-연구/2026 (연구회) 독서 연구회' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('---\n원본경로: "100-활동/x/새 공문.hwp"\n---\n')
        items, _, _ = self.preview()
        self.assertEqual(items[rel]['status'], 'exists')  # the one in the same folder wins
        (self.target / '230-연구/2026 (연구회) 독서 연구회/새 공문.parser.md').rename(
            self.target / '230-연구/2026 (연구회) 독서 연구회/하위/새  공문.parser.md')
        (self.target / '230-연구/2026 (연구회) 독서 연구회/하위/새  공문.parser.md').write_text(
            '---\n원본경로: "100-활동/y/새  공문.hwp"\n---\n')
        items, _, _ = self.preview()
        self.assertEqual(items[rel]['status'], 'review')
        chosen = items[rel]['candidates'][0]
        items, _, _ = self.preview(pairs={rel: {'note': chosen, 'sha256': None}})
        self.assertEqual((items[rel]['status'], items[rel]['note']), ('exists', chosen))
        items, _, _ = self.preview(pairs={rel: {'note': None}})
        self.assertEqual(items[rel]['status'], 'new')

    def test_settings_are_versioned_and_never_overwritten(self):
        store = vs.Store(Path(self.temp.name), 'p' * 32)
        version, settings = store.load()
        self.assertEqual(version, 0)
        settings['folders'] = {'230-연구/a': '230-연구/2026 a'}
        self.assertEqual(store.save(0, vs.validate_settings(settings)), 1)
        with self.assertRaises(vs.SyncError):
            store.save(0, settings)
        self.assertEqual(store.save(1, vs.validate_settings(settings)), 2)
        self.assertEqual(sorted(p.name for p in store.folder.iterdir()), ['settings-0001.json', 'settings-0002.json'])
        with self.assertRaises(vs.SyncError):
            vs.validate_settings({**settings, 'folders': {'../x': 'y'}})

    def test_roots_must_not_overlap(self):
        with self.assertRaises(vs.SyncError):
            vs.validate_roots(str(self.source), str(self.source / '230-연구'))
        self.assertEqual(vs.vault_base(self.target), self.vault)

    def test_names_hidden_by_old_notes_are_suggested(self):
        self.preview()
        self.assertEqual(self.learned, ['김가상'])

    def test_changed_source_still_pairs_after_its_name_joins_the_list(self):
        rel = '220-동아리/(강의) 0401 가온중/김가상 상담.docx'
        (self.source / rel).write_bytes(b'v2')
        note = self.target / '220-동아리/2026 (강의) 0401 가온중/김가상 상담.md'
        note.write_text('---\n원본경로: "200-활동/' + rel + '"\n원본sha256: "' + sha(b'v1') + '"\n---\n')
        docs, _, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        hashes = {r['rel']: vs.file_sha256(self.source / r['rel'], r['stamp']) for r in docs}
        for names in ([], ['김가상']):
            folders = vs.propose_folders(dirs, self.source, index['folders'], {}, names)
            items, _ = vs.classify(self.source, docs, hashes, index, folders, {}, names)
            item = {i['rel']: i for i in items}[rel]
            self.assertEqual((item['status'], item['basis']), ('changed', 'origin_path'), names)

    def classify_with(self, names):
        docs, _, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        hashes = {r['rel']: vs.file_sha256(self.source / r['rel'], r['stamp']) for r in docs}
        folders = vs.propose_folders(dirs, self.source, index['folders'], {}, names)
        return {i['rel']: i for i in vs.classify(self.source, docs, hashes, index, folders, {}, names)[0]}

    def put_note(self, name, origin, content):
        note = self.target / '220-동아리/2026 (강의) 0401 가온중' / name
        note.write_text('---\n원본경로: "' + origin + '"\n원본sha256: "' + sha(content) + '"\n---\n')

    def test_a_look_alike_hidden_name_never_becomes_another_persons_new_version(self):
        folder = '220-동아리/(강의) 0401 가온중/'
        (self.source / (folder + '김나상 상담.hwp')).write_bytes(b'other student')
        self.put_note('김가상 상담.md', '200-활동/' + folder + '김가상 상담.hwp', b'old')
        item = self.classify_with([])[folder + '김나상 상담.hwp']
        self.assertEqual(item['status'], 'new')
        item = self.classify_with(['김가상', '김나상'])[folder + '김나상 상담.hwp']
        self.assertEqual((item['status'], item['basis']), ('review', 'masked_origin_ambiguous'))

    def test_two_sources_hiding_to_one_path_need_a_decision(self):
        folder = '220-동아리/(강의) 0401 가온중/'
        (self.source / (folder + '김나상 상담.hwp')).write_bytes(b'min v2')
        (self.source / (folder + '김가상 상담.hwp')).write_bytes(b'jun v2')
        self.put_note('김○상 상담.md', '200-활동/' + folder + '김○상 상담.hwp', b'min v1')
        self.put_note('김○상 상담_2.md', '200-활동/' + folder + '김○상 상담.hwp', b'jun v1')
        items = self.classify_with(['김가상', '김나상'])
        self.assertEqual({items[folder + n]['status'] for n in ('김나상 상담.hwp', '김가상 상담.hwp')}, {'review'})

    def test_a_note_saved_with_a_hidden_path_still_pairs_with_its_only_source(self):
        folder = '220-동아리/(강의) 0401 가온중/'
        (self.source / (folder + '김가상 상담.hwp')).write_bytes(b'jun v2')
        self.put_note('김○상 상담.md', '200-활동/' + folder + '김○상 상담.hwp', b'jun v1')
        item = self.classify_with(['김가상'])[folder + '김가상 상담.hwp']
        self.assertEqual((item['status'], item['basis'], item['note']),
                         ('changed', 'origin_path', '220-동아리/2026 (강의) 0401 가온중/김○상 상담.md'))

    def test_skip_decision_holds_until_the_source_changes(self):
        rel = '230-연구/(연구회) 2026 독서 연구회/새 공문.hwp'
        items, _, _ = self.preview(pairs={rel: {'skip': True, 'sha256': sha(b'new-doc')}})
        self.assertEqual(items[rel]['status'], 'skipped')
        (self.source / rel).write_bytes(b'new-doc-v2')
        items, _, _ = self.preview(pairs={rel: {'skip': True, 'sha256': sha(b'new-doc')}})
        self.assertEqual(items[rel]['status'], 'new')

    def test_masked_new_folder_and_note_names(self):
        docs, _, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        folders = vs.propose_folders(dirs | {'230-연구/김가상 자료'}, self.source, index['folders'], {}, ['김가상'])
        self.assertTrue(folders['230-연구/김가상 자료']['vault'].endswith('김○상 자료'))
        hashes = {r['rel']: vs.file_sha256(self.source / r['rel'], r['stamp']) for r in docs}
        items, _ = vs.classify(self.source, docs, hashes, index, folders, {}, ['김가상'])
        new = {i['rel']: i for i in items}['230-연구/(연구회) 2026 독서 연구회/새 공문.hwp']
        self.assertEqual(new['note_name'], '새 공문.md')
        saved = vs.propose_folders({'230-연구', '230-연구/김가상 자료'}, self.source, index['folders'],
                                   {'230-연구/김가상 자료': '230-연구/2026 김가상 자료'}, ['김가상'])
        self.assertEqual(saved['230-연구/김가상 자료']['vault'], '230-연구/2026 김○상 자료')
        existing = vs.propose_folders({'230-연구'}, self.source, index['folders'] + ['230-연구/김가상'],
                                      {'230-연구': '230-연구/김가상'}, ['김가상'])
        self.assertEqual(existing['230-연구']['vault'], '230-연구/김가상')  # existing folders never renamed
        self.assertEqual(vs.mask_name('김가상'), '김○상')
        self.assertEqual(vs.mask_name('남궁가온'), '남○○온')
        self.assertEqual(vs.mask_name('가온'), '가○')
        self.assertEqual(vs.apply_mask('가상고_김가상.pdf 김가상', ['김가상']), '가상고_김○상.pdf 김○상')


class MaskRules(unittest.TestCase):
    """변환하면서 가리기 (2026-11-10): saved ② mask rules applied to one note text in memory."""
    RULES = [{'mode': 'mask', 'pattern_kind': 'phone', 'mask_style': 'type'},
             {'mode': 'mask', 'pattern_kind': 'name_list', 'mask_style': 'middle', 'names': ['이지서', '김민준']},
             {'mode': 'mask', 'pattern_kind': 'email', 'mask_style': 'type'},
             {'mode': 'mask', 'pattern_kind': 'name', 'mask_style': 'middle'}]

    def test_rules_apply_like_the_preview_with_syntax_protected(self):
        from omniforge.markdown_batch import apply_mask_rules
        text = ('# 명단\n이지서 010-1234-5678 kim@example.com\n'
                '`010-1234-5678` [이지서](이지서.md)\n| 이름 | 전화 |\n|---|---|\n| 김민준 | 010-2222-3333 |\n')
        out, counts = apply_mask_rules(text, self.RULES[:3])
        self.assertEqual(out, '# 명단\n이○서 010-****-**** (이메일)\n'
                              '`010-1234-5678` [이지서](이지서.md)\n| 이름 | 전화 |\n|---|---|\n| 김○준 | 010-****-**** |\n')
        self.assertEqual(counts, {'phone': 2, 'name_list': 2, 'email': 1})
        # Nothing to hide: the text comes back as is with no counts.
        self.assertEqual(apply_mask_rules('그냥 글\n', self.RULES[:3]), ('그냥 글\n', {}))
        # Overlapping matches merge once (a listed name inside a longer literal), never cascade.
        rules = [{'mode': 'mask', 'pattern_kind': 'literal', 'mask_style': 'all', 'needle': '이지서 학생'},
                 {'mode': 'mask', 'pattern_kind': 'name_list', 'mask_style': 'middle', 'names': ['이지서']}]
        self.assertEqual(apply_mask_rules('이지서 학생 왔다', rules), ('(가림) 왔다', {'literal': 1}))
        # Prose between two inline code spans is prose: each code span closes with its own backtick.
        self.assertEqual(apply_mask_rules('`010-1111-2222` 글 010-2222-3333 `코드` 글 010-3333-4444\n', self.RULES[:1]),
                         ('`010-1111-2222` 글 010-****-**** `코드` 글 010-****-****\n', {'phone': 2}))
        with self.assertRaises(ValueError):  # a find/replace set is not a mask set
            apply_mask_rules('x', [{'query': 'a', 'operation': 'replace', 'replacement': 'b'}])

    def test_risky_kinds_are_skipped_unless_turned_on(self):
        applied, skipped = vs.select_mask_rules(self.RULES, False)
        self.assertEqual(([r['pattern_kind'] for r in applied], skipped), (['phone', 'name_list', 'email'], ['name']))
        applied, skipped = vs.select_mask_rules(self.RULES, True)
        self.assertEqual((len(applied), skipped), (4, []))
        with self.assertRaises(vs.SyncError):
            vs.select_mask_rules([{'query': 'a', 'operation': 'delete'}], True)
        self.assertEqual(vs.masked_summary({'phone': 2, 'email': 1, 'name_list': 2}), '전화번호 2 · 이메일 1 · 엑셀 명단 이름 2')
        self.assertEqual(vs.masked_summary({}), '없음')

    def test_settings_keep_the_rule_set_choice(self):
        base = {'folders': {}, 'pairs': {}, 'extensions': ['pdf']}
        self.assertEqual(vs.validate_settings(base)['mask_rule_set'], '')
        self.assertIs(vs.validate_settings(base)['mask_rule_risky'], False)
        ok = vs.validate_settings({**base, 'mask_rule_set': 'a' * 32, 'mask_rule_risky': True})
        self.assertEqual((ok['mask_rule_set'], ok['mask_rule_risky']), ('a' * 32, True))
        for bad in ({'mask_rule_set': 'A' * 32}, {'mask_rule_set': 'abc'}, {'mask_rule_set': None}, {'mask_rule_risky': 1}):
            with self.assertRaisesRegex(vs.SyncError, 'VAULT_SYNC_MASK_RULES_INVALID'):
                vs.validate_settings({**base, **bad})


class Settings(unittest.TestCase):
    def test_old_settings_get_mask_defaults_and_names_are_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            store = vs.Store(Path(temp), 'q' * 32)
            old = {'folders': {}, 'pairs': {}, 'extensions': ['pdf']}
            store.save(0, vs.validate_settings(old))
            version, settings = store.load()
            self.assertEqual((settings['mask_names'], settings['mask_body']), ([], True))
            for names in (['김'], ['Kim'], ['김가상', '김가상'], 'x'):
                with self.assertRaises(vs.SyncError):
                    vs.validate_settings({**old, 'mask_names': names})
            with self.assertRaises(vs.SyncError):
                vs.validate_settings({**old, 'pairs': {'a/b.pdf': {'skip': True}}})
            store.record_failure('a/b.pdf', 'b' * 64, 'VAULT_SYNC_CONVERSION_FAILED')
            store.record_failure('a/b.pdf', 'b' * 64, 'SECOND')
            self.assertEqual(store.failures(), {('a/b.pdf', 'b' * 64): {'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': None}})

    def test_old_settings_keep_their_extensions_and_read_naming_as_same(self):
        # Q1 (2026-11-03): md/markdown/csv are converted by default, png stays off.
        for ext in ('md', 'markdown', 'csv'):
            self.assertIn(ext, vs.DEFAULT_EXTENSIONS)
        self.assertNotIn('png', vs.DEFAULT_EXTENSIONS)
        with tempfile.TemporaryDirectory() as temp:
            fresh = vs.Store(Path(temp), 'n' * 32)
            self.assertEqual(fresh.load(), (0, {**vs.DEFAULT_SETTINGS, 'extensions': list(vs.DEFAULT_EXTENSIONS)}))
            self.assertEqual(fresh.load()[1]['naming'], 'same')
            # A pair saved before (no naming key, its own short extension list) keeps that list; a file from before
            # web documents were on by default gets html and htm once (2026-12-26, see test_vault_html_default).
            store = vs.Store(Path(temp), 'o' * 32)
            old = {'folders': {}, 'pairs': {}, 'extensions': ['pdf', 'hwp']}
            store.save(0, vs.validate_settings(old))
            saved = json.loads((store.folder / 'settings-0001.json').read_text())['settings']
            saved.pop('naming')  # as a file written before the setting existed
            (store.folder / 'settings-0002.json').write_text(json.dumps({'schema': vs.SCHEMA, 'settings': saved}))
            version, settings = store.load()
            self.assertEqual((version, settings['extensions'], settings['naming']), (2, ['pdf', 'hwp', 'html', 'htm'], 'same'))
            for naming in ('brand', 'plain', '', None, 1):
                with self.assertRaises(vs.SyncError) as caught:
                    vs.validate_settings({**old, 'naming': naming})
                self.assertEqual(str(caught.exception), 'VAULT_SYNC_NAMING_INVALID')
            for naming in vs.NAMING:
                self.assertEqual(vs.validate_settings({**old, 'naming': naming})['naming'], naming)

    def test_failure_reason_is_kept_and_old_records_still_read(self):
        with tempfile.TemporaryDirectory() as temp:
            store = vs.Store(Path(temp), 'pair')
            store.record_failure('a/암호.pdf', 'c' * 64, 'VAULT_SYNC_CONVERSION_FAILED', 'PASSWORD_REQUIRED')
            store.record_failure('a/암호.pdf', 'c' * 64, 'VAULT_SYNC_CONVERSION_FAILED', 'LIBRARY_FILE_TIMEOUT')
            # A record written before reasons were kept (error only) reads as reason None ...
            old = store.folder / 'failures' / 'old.json'
            old.write_text(json.dumps({'schema': vs.SCHEMA, 'rel': 'a/옛.pdf', 'sha256': 'd' * 64,
                                       'error': 'VAULT_SYNC_CONVERSION_FAILED', 'recorded_at': 'x'}))
            failures = store.failures()
            self.assertEqual(failures[('a/암호.pdf', 'c' * 64)], {'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': 'PASSWORD_REQUIRED'})
            self.assertEqual(failures[('a/옛.pdf', 'd' * 64)], {'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': None})
            # ... and gains the reason once the same version fails again, without rewriting the old file.
            store.record_failure('a/b.pdf', 'b' * 64, 'VAULT_SYNC_CONVERSION_FAILED')
            plain = sorted(p.name for p in (store.folder / 'failures').glob('*.json'))
            store.record_failure('a/b.pdf', 'b' * 64, 'VAULT_SYNC_CONVERSION_FAILED', 'OCR_REQUIRED_NO_EXTRACTABLE_TEXT')
            store.record_failure('a/b.pdf', 'b' * 64, 'VAULT_SYNC_CONVERSION_FAILED', 'SOURCE_EMPTY')
            self.assertEqual(store.failures()[('a/b.pdf', 'b' * 64)]['reason'], 'OCR_REQUIRED_NO_EXTRACTABLE_TEXT')
            self.assertEqual(len(list((store.folder / 'failures').glob('*.json'))), len(plain) + 1)
            # A reason that is not a plain code is ignored.
            store.record_failure('a/e.pdf', 'e' * 64, 'VAULT_SYNC_CONVERSION_FAILED', 'bad reason /x')
            self.assertIsNone(store.failures()[('a/e.pdf', 'e' * 64)]['reason'])

    def test_hash_cache_survives_a_new_service(self):
        with tempfile.TemporaryDirectory() as temp:
            cache = vs.HashCache(Path(temp))
            cache.put([1, 2, 3, 4, 5], 'c' * 64)
            cache.put([9, 9, 9, 9, 9], 'd' * 64)
            cache.save([[1, 2, 3, 4, 5]])
            again = vs.HashCache(Path(temp))
            self.assertEqual(again.get([1, 2, 3, 4, 5]), 'c' * 64)
            self.assertIsNone(again.get([9, 9, 9, 9, 9]))
            self.assertEqual([p.name for p in (Path(temp) / 'vault-sync').iterdir()], ['hash-cache.json'])


class Publication(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.staging = base / 'staging'
        self.vault = base / 'Notes'
        self.target = self.vault / '200-활동'
        (self.vault / '.obsidian').mkdir(parents=True)
        self.target.mkdir()
        note = ('---\ntitle: "계획"\n---\n\n# 계획\n\n![그림](<../첨부/수업/images_/%EA%B3%84%ED%9A%8D(1).png>)\n'
                '[원문](../첨부/수업/기록_/abc/v1/_attachments/x.txt) · [표](../첨부/수업/files_/%EA%B3%84%ED%9A%8D(1).xlsx)\n'
                '```\n![코드 속](../첨부/수업/images_/%EA%B3%84%ED%9A%8D(1).png)\n```\n')
        self.payload = {'수업/계획.md': note.encode(), '첨부/수업/images_/계획(1).png': b'png',
                        '첨부/수업/files_/계획(1).xlsx': b'xlsx', '첨부/수업/기록_/abc/v1/_attachments/x.txt': b'txt'}
        for rel, data in self.payload.items():
            path = self.staging / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.receipt = {'note_path': '수업/계획.md',
                        'files': [{'path': k, 'sha256': sha(v), 'bytes': len(v)} for k, v in self.payload.items()]}

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, **extra):
        return vs.publish_document(staging=self.staging, receipt=self.receipt, target=self.target,
                                   base=self.vault, vault_dir='240-모임/2026 (강의) 수업', source_name='200-활동',
                                   source_rel='240-모임/(강의) 수업/계획.hwp', source_sha='a' * 64,
                                   converted_at='2026-10-24T15:00:00+09:00', **extra)

    def test_note_in_vault_folder_and_attachments_in_mirrored_roots(self):
        result = self.publish()
        self.assertEqual(result['note'], '200-활동/240-모임/2026 (강의) 수업/계획.md')
        self.assertEqual(sorted(result['attachments']),
                         ['_attachments/200-활동/240-모임/2026 (강의) 수업/계획(1).xlsx',
                          '_images/200-활동/240-모임/2026 (강의) 수업/계획(1).png'])
        text = (self.vault / result['note']).read_text()
        self.assertIn('원본sha256: "' + 'a' * 64 + '"', text)
        self.assertIn('원본경로: "200-활동/240-모임/(강의) 수업/계획.hwp"', text)
        self.assertTrue(text.startswith('---\ntitle: "계획"\n원본경로:'))
        self.assertIn('](<../../../_images/200-%ED%99%9C%EB%8F%99/', text)
        # A dropped record link keeps its label; code blocks are left as written.
        self.assertIn(' 원문 · ', text.replace('\n', ' '))
        self.assertIn('![코드 속](../첨부/수업/images_/', text)
        self.assertNotIn('기록_', text.split('```')[0])
        image_link = text.split('](<')[1].split('>)')[0]
        from urllib.parse import unquote
        self.assertTrue((self.vault / '200-활동/240-모임/2026 (강의) 수업' / unquote(image_link)).resolve().is_file())
        # Only Markdown below the target folder.
        self.assertEqual({p.suffix for p in self.target.rglob('*') if p.is_file()}, {'.md'})

    def test_listed_names_are_hidden_in_names_and_text(self):
        self.receipt['note_path'] = '수업/계획.md'
        result = self.publish(mask_names=['계획'], mask_body=False)
        self.assertEqual(result['note'], '200-활동/240-모임/2026 (강의) 수업/계○.md')
        self.assertTrue(all('계○' in a for a in result['attachments']))
        text = (self.vault / result['note']).read_text()
        self.assertIn('title: "계○"', text)
        self.assertIn('원본경로: "200-활동/240-모임/(강의) 수업/계○.hwp"', text)
        self.assertIn('# 계획', text)  # body untouched when only names in the header are hidden
        second = self.publish(mask_names=['계획'], mask_body=True)
        self.assertNotIn('계획', (self.vault / second['note']).read_text())

    def test_existing_files_are_never_overwritten(self):
        folder = self.target / '240-모임/2026 (강의) 수업'
        folder.mkdir(parents=True)
        (folder / '계획.md').write_text('사람이 고친 기존 노트')
        before = tree(self.vault)
        result = self.publish(new_version_date='2026-10-24')
        self.assertEqual(result['note'], '200-활동/240-모임/2026 (강의) 수업/계획_2026-10-24.md')
        second = self.publish(new_version_date='2026-10-24')
        self.assertEqual(second['note'], '200-활동/240-모임/2026 (강의) 수업/계획_2026-10-24_2.md')
        after = tree(self.vault)
        self.assertTrue(all(after[k] == v for k, v in before.items()))

    def test_naming_suffix_and_new_version_date_combine(self):
        cases = {('same', None): '계획', ('same', '2026-10-24'): '계획_2026-10-24',
                 ('omniforge', None): '계획_omniforge', ('omniforge', '2026-10-24'): '계획_omniforge_2026-10-24',
                 ('date', None): '계획_2026-10-24', ('date', '2026-10-24'): '계획_2026-10-24',
                 ('date', '2026-10-25'): '계획_2026-10-24_2026-10-25'}
        for (naming, version), stem in cases.items():
            with self.subTest(naming=naming, new_version=version):
                folder = f'240-모임/{naming}-{version}'
                result = vs.publish_document(staging=self.staging, receipt=self.receipt, target=self.target,
                                             base=self.vault, vault_dir=folder, source_name='200-활동',
                                             source_rel='240-모임/(강의) 수업/계획.hwp', source_sha='a' * 64,
                                             naming=naming, naming_date='2026-10-24', new_version_date=version)
                self.assertEqual(result['note'], f'200-활동/{folder}/{stem}.md')
                self.assertEqual(sorted(result['attachments']),
                                 [f'_attachments/200-활동/{folder}/{stem}(1).xlsx', f'_images/200-활동/{folder}/{stem}(1).png'])
                text = (self.vault / result['note']).read_text()
                self.assertIn('원본경로: "200-활동/240-모임/(강의) 수업/계획.hwp"', text, 'the suffix never touches provenance')
                self.assertIn(f'_images/200-%ED%99%9C%EB%8F%99/', text)
        # The suffix sits after the hidden name, and a second note on the same day gets _2 as before.
        masked = self.publish(mask_names=['계획'], naming='omniforge')
        self.assertEqual(masked['note'], '200-활동/240-모임/2026 (강의) 수업/계○_omniforge.md')
        again = self.publish(mask_names=['계획'], naming='omniforge')
        self.assertEqual(again['note'], '200-활동/240-모임/2026 (강의) 수업/계○_omniforge_2.md')
        self.assertEqual(vs.note_stem('a/이름.pdf', naming='omniforge', new_version_date='2026-11-03'), '이름_omniforge_2026-11-03')

    def test_changed_staging_bytes_stop_before_any_vault_write(self):
        (self.staging / '첨부/수업/images_/계획(1).png').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual([p for p in self.vault.rglob('*') if p.is_file()], [])


class Service(unittest.TestCase):
    """Preview -> stale check through the application service, conversion mocked out."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.source = base / 'src'
        self.target = base / 'vault'
        (self.source / 'a').mkdir(parents=True)
        self.target.mkdir()
        (self.source / 'a/문서.pdf').write_bytes(b'pdf')
        app = type('App', (), {})()
        app.root = base / 'state'
        app.root.mkdir()
        self.service = vs.VaultSync(app)
        self.body = {'source_root': str(self.source), 'target_root': str(self.target)}

    def tearDown(self):
        self.temp.cleanup()

    def wait(self, preview):
        import time
        for _ in range(200):
            status = self.service.operation('preview-status', {'preview_id': preview['id']})
            if status['state'] != 'running':
                return status
            time.sleep(0.01)
        self.fail('preview did not finish')

    def test_preview_counts_and_stale_start_is_refused(self):
        opened = self.service.operation('open', self.body)
        self.assertEqual(opened['document_count'], 1)
        status = self.wait(self.service.operation('preview', self.body))
        self.assertEqual(status['state'], 'ready')
        self.assertEqual(status['result']['counts']['new'], 1)
        start = lambda: self.service.operation('start', {'preview_id': status['id'], 'selected': ['a/문서.pdf']})
        # Changes beside the chosen document do not refuse the start (2026-11-10): another document added,
        # a note edited elsewhere in the vault. This bare app has no conversion, so the start fails later, not as STALE.
        (self.source / 'a/추가.hwp').write_bytes(b'hwp')
        (self.target / '다른 노트.md').write_text('# 다른 노트\n')
        with self.assertRaises(Exception) as caught:
            start()
        self.assertNotEqual(str(caught.exception), 'VAULT_SYNC_PREVIEW_STALE', caught.exception)
        # The chosen document itself changed: that is stale.
        (self.source / 'a/문서.pdf').write_bytes(b'pdf v2')
        with self.assertRaises(vs.SyncError) as caught:
            start()
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_PREVIEW_STALE')
        # Settings saved after the preview (a folder pair, a skip) are stale too.
        status = self.wait(self.service.operation('preview', self.body))
        settings = self.service.operation('open', self.body)['settings']
        self.service.operation('save', {**self.body, 'expected_version': 0, 'settings': {**settings, 'folders': {'a': 'a-볼트'}}})
        with self.assertRaises(vs.SyncError) as caught:
            start()
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_PREVIEW_STALE')

    def test_failure_skip_retry_list_and_export(self):
        store = vs.Store(self.service.app.root, vs.pair_id(self.source.resolve(), self.target.resolve()))
        store.record_failure('a/문서.pdf', sha(b'pdf'), 'VAULT_SYNC_CONVERSION_FAILED')
        status = self.wait(self.service.operation('preview', self.body))
        item = status['result']['items'][0]
        self.assertEqual(item['last_failure'], 'VAULT_SYNC_CONVERSION_FAILED')
        self.assertNotIn('last_failure_reason', item)  # unknown cause: the screen keeps its plain sentence
        store.record_failure('a/문서.pdf', sha(b'pdf'), 'VAULT_SYNC_CONVERSION_FAILED', 'DOCUMENT_ENCRYPTED')
        item = self.wait(self.service.operation('preview', self.body))['result']['items'][0]
        self.assertEqual((item['last_failure'], item['last_failure_reason']), ('VAULT_SYNC_CONVERSION_FAILED', 'DOCUMENT_ENCRYPTED'))
        status = self.wait(self.service.operation('preview', self.body))
        markdown = self.service.preview_markdown(status['id']).decode()
        self.assertIn('## 새 문서 (1)', markdown)
        self.assertIn('지난번 변환 실패', markdown)
        with self.assertRaises(vs.SyncError):  # retry only for chosen documents that failed before
            self.service.operation('start', {'preview_id': status['id'], 'selected': [], 'retry': ['a/문서.pdf']})
        opened = self.service.operation('open', self.body)
        settings = {**opened['settings'], 'pairs': {'a/문서.pdf': {'skip': True, 'sha256': sha(b'pdf')}}}
        self.service.operation('save', {**self.body, 'expected_version': 0, 'settings': settings})
        result = self.wait(self.service.operation('preview', self.body))['result']
        self.assertEqual((result['counts']['new'], result['counts']['excluded']), (0, 1))
        self.assertEqual(result['excluded']['groups'], {'user_skipped': {'pdf': 1}})

    def screen_job(self, names):
        rel = '김가상 반/강의교안(김가상).pdf'
        job = {'id': 'J', 'state': 'publishing', 'queue_id': 'Q', 'retried': False, 'items': {rel: {}},
               'mask_names': names, 'current': rel, 'error': None,
               'conversion': {'state': 'running', 'counts': {}, 'active': [vs._place(rel)]},
               'published': [{'rel': rel, 'note': '노트.md'}], 'failed': [{'rel': rel, 'error': 'X_FAILED'}]}
        return rel, job, self.service._job_view(job)

    def test_screen_names_are_hidden_but_rel_stays_for_selection(self):
        (self.source / 'a/강의교안(김가상).pdf').write_bytes(b'other')
        opened = self.service.operation('open', self.body)
        settings = {**opened['settings'], 'mask_names': ['김가상']}
        self.service.operation('save', {**self.body, 'expected_version': 0, 'settings': settings})
        status = self.wait(self.service.operation('preview', self.body))
        item = next(i for i in status['result']['items'] if '강의교안' in i['rel'])
        self.assertEqual((item['rel'], item['rel_display']), ('a/강의교안(김가상).pdf', 'a/강의교안(김○상).pdf'))
        markdown = self.service.preview_markdown(status['id']).decode()
        self.assertIn('강의교안(김○상).pdf', markdown)
        self.assertNotIn('김가상', markdown)
        rel, job, view = self.screen_job(['김가상'])
        self.assertEqual(view['saving'], {'name': '강의교안(김○상).pdf', 'folder': '김○상 반'})
        self.assertEqual(view['conversion']['active'], [{'name': '강의교안(김○상).pdf', 'folder': '김○상 반'}])
        self.assertEqual([(x['rel'], x['rel_display']) for x in view['published'] + view['failed']],
                         [(rel, '김○상 반/강의교안(김○상).pdf')] * 2)
        self.assertNotIn('rel_display', job['published'][0], 'the saved job keeps its own records unchanged')
        self.assertEqual(job['conversion']['active'], [vs._place(rel)])

    def test_empty_mask_list_shows_names_as_before(self):
        status = self.wait(self.service.operation('preview', self.body))
        item = status['result']['items'][0]
        self.assertEqual(item['rel_display'], item['rel'])
        self.assertIn('| a/문서.pdf |', self.service.preview_markdown(status['id']).decode())
        rel, job, view = self.screen_job([])
        self.assertEqual(view['saving'], vs._place(rel))
        self.assertEqual(view['conversion'], job['conversion'])
        self.assertEqual([x['rel_display'] for x in view['published'] + view['failed']], [rel, rel])

    def test_retry_runs_once_only_for_requested_past_failures(self):
        import sqlite3
        from contextlib import contextmanager
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE library_items(job_id TEXT, relative_path TEXT);"
                         "CREATE TABLE jobs(id TEXT, state TEXT);"
                         "INSERT INTO library_items VALUES('J1','a/문서.pdf');"
                         "INSERT INTO jobs VALUES('J1','deferred_failed');")
        calls = []
        self.service.app.queue = lambda key: Path('/unused')
        self.service.app.start_library = lambda key, action, body: calls.append(action)
        job = {'queue_id': 'q', 'retry': {'a/문서.pdf'}, 'retried': False}
        with patch('omniforge.library.provenance_database', contextmanager(lambda queue: (yield db))):
            self.assertTrue(self.service._retry_once(job))
            self.assertFalse(self.service._retry_once(job))
            self.assertFalse(self.service._retry_once({'queue_id': 'q', 'retry': set(), 'retried': False}))
        self.assertEqual(calls, ['retry'])

    def test_retry_that_cannot_start_falls_back_to_saving(self):
        import sqlite3
        from contextlib import contextmanager
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE library_items(job_id TEXT, relative_path TEXT);"
                         "CREATE TABLE jobs(id TEXT, state TEXT);"
                         "INSERT INTO library_items VALUES('J1','a/문서.pdf');"
                         "INSERT INTO jobs VALUES('J1','deferred_failed');")
        self.service.app.queue = lambda key: Path('/unused')
        def refuse(key, action, body):
            raise ValueError('LIBRARY_RETRY_SOURCE_CHANGED')
        self.service.app.start_library = refuse
        job = {'queue_id': 'q', 'retry': {'a/문서.pdf'}, 'retried': False}
        with patch('omniforge.library.provenance_database', contextmanager(lambda queue: (yield db))):
            self.assertFalse(self.service._retry_once(job))
        self.assertEqual((job['retried'], job['retry_error']), (True, 'LIBRARY_RETRY_SOURCE_CHANGED'))

    def test_unexpected_publish_error_still_ends_the_job(self):
        import sqlite3
        job = {'queue_id': 'q', 'pair_id': 'p' * 32, 'state': 'publishing', 'items': {}, 'published': [],
               'failed': [], 'error': None, 'target': self.target}
        with patch('omniforge.library.load_binding', side_effect=sqlite3.OperationalError('locked')):
            self.service._publish(job, Path('/unused'))
        self.assertEqual(job['state'], 'failed')
        import time
        self.service.jobs['j'] = job
        self.service.wait_published(time.monotonic() + 0.3)  # quitting is no longer blocked

    def test_quit_waits_for_vault_writes(self):
        import time
        self.service.jobs['j'] = {'state': 'publishing'}
        with self.assertRaises(RuntimeError) as caught:
            self.service.wait_published(time.monotonic() + 0.3)
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_PUBLISHING')
        self.service.jobs['j']['state'] = 'finished'
        self.service.wait_published(time.monotonic() + 0.3)

    def test_second_preview_reuses_remembered_fingerprints(self):
        self.wait(self.service.operation('preview', self.body))
        fresh = vs.VaultSync(self.service.app)
        with patch.object(vs, 'file_sha256', side_effect=AssertionError('re-hashed')):
            status = self.wait_on(fresh, fresh.operation('preview', self.body))
        self.assertEqual(status['state'], 'ready', status)

    def wait_on(self, service, preview):
        import time
        for _ in range(200):
            status = service.operation('preview-status', {'preview_id': preview['id']})
            if status['state'] != 'running':
                return status
            time.sleep(0.01)
        self.fail('preview did not finish')

    def _live_job(self, state, letter='j'):
        job = {'id': letter * 32, 'state': state, 'queue_id': 'q', 'pair_id': vs.pair_id(self.source, self.target),
               'source': self.source, 'target': self.target, 'items': {'a/문서.pdf': {}}, 'new_versions': set(),
               'retry': set(), 'retried': False, 'mask_names': [], 'mask_body': True,
               'published': [], 'failed': [], 'remaining': [], 'error': None,
               'stop_requested': False, 'halt': False, 'started_at': '2026-10-25T10:00:00+09:00'}
        self.service.jobs[job['id']] = job
        return job

    def test_stop_cancels_conversion_or_halts_saving(self):
        calls = []
        self.service.app.cancel = lambda key, body: calls.append(key)
        job = self._live_job('converting')
        view = self.service.operation('cancel', {'job_id': job['id']})
        self.assertEqual((calls, view['stop_requested'], job['halt']), (['q'], True, False))
        self.service.operation('cancel', {'job_id': job['id']})
        self.assertEqual(calls, ['q'], 'a second press does not cancel again')
        self.assertFalse(self.service._retry_once({**job, 'retry': {'a/문서.pdf'}}), 'no retry after stop')
        saving = self._live_job('publishing', 's')
        self.service.operation('cancel', {'job_id': saving['id']})
        self.assertEqual((calls, saving['halt']), (['q'], True), 'saving finishes the current note, no queue cancel')
        for state, code in (('finished', 'VAULT_SYNC_JOB_NOT_ACTIVE'), ('stopped', 'VAULT_SYNC_JOB_NOT_ACTIVE')):
            job['state'] = state
            with self.assertRaises(vs.SyncError) as caught:
                self.service.operation('cancel', {'job_id': job['id']})
            self.assertEqual(str(caught.exception), code)
        with self.assertRaises(vs.SyncError) as caught:
            self.service.operation('cancel', {'job_id': 'x' * 32})
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_JOB_UNKNOWN')
        with self.assertRaises(vs.SyncError):
            self.service.operation('cancel', {'job_id': job['id'], 'extra': 1})

    def test_stop_while_saving_still_reports_a_failed_conversion(self):
        import sqlite3
        from contextlib import contextmanager
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE library_items(job_id TEXT, relative_path TEXT, export_json TEXT, run_path TEXT,"
                         " profile_key TEXT, error TEXT);"
                         "CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);"
                         "INSERT INTO library_items VALUES('J1','a/문서.pdf',NULL,NULL,NULL,NULL);"
                         "INSERT INTO jobs VALUES('J1','failed',NULL);")
        job = self._live_job('publishing')
        job.update(stop_requested=True, halt=True, items={'a/문서.pdf': {'sha256': sha(b'pdf')}})
        with patch('omniforge.library.load_binding', return_value={'config': {'output_root': '/unused'}}), \
                patch('omniforge.library.provenance_database', contextmanager(lambda queue: (yield db))):
            self.service._publish(job, Path('/unused'))
        self.assertEqual((job['state'], [f['rel'] for f in job['failed']], job['remaining']),
                         ('finished', ['a/문서.pdf'], []))

    def test_protective_stop_leaves_unconverted_documents_for_resume_not_failures(self):
        import sqlite3
        from contextlib import contextmanager
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE library_items(job_id TEXT, relative_path TEXT, export_json TEXT, run_path TEXT,"
                         " profile_key TEXT, error TEXT);"
                         "CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);"
                         "INSERT INTO library_items VALUES('J1','a/큰표.xlsx',NULL,NULL,NULL,NULL);"
                         "INSERT INTO jobs VALUES('J1','failed','LIBRARY_MEMORY_BUDGET_EXCEEDED');"
                         "INSERT INTO library_items VALUES('J2','a/남음.pdf',NULL,NULL,NULL,NULL);"
                         "INSERT INTO jobs VALUES('J2','waiting',NULL);"
                         "INSERT INTO library_items VALUES('J3','a/취소.hwp',NULL,NULL,NULL,NULL);"
                         "INSERT INTO jobs VALUES('J3','cancelled',NULL);")
        job = self._live_job('converting')
        job['items'] = {rel: {'sha256': sha(b'x')} for rel in ('a/큰표.xlsx', 'a/남음.pdf', 'a/취소.hwp')}
        self.service.app.status = lambda key: {'state': 'stopped', 'worker_active': False, 'counts': {},
                                               'protective_stop_reason': 'LIBRARY_MEMORY_BUDGET_EXCEEDED'}
        self.service.app.queue = lambda key: Path('/unused')
        started = []
        with patch('threading.Thread', lambda target, args, daemon: type('T', (), {'start': lambda s: started.append(args)})()):
            self.service.operation('status', {'job_id': job['id']})
        self.assertEqual((job['state'], job['stop_reason'], len(started)), ('publishing', 'LIBRARY_MEMORY_BUDGET_EXCEEDED', 1))
        with patch('omniforge.library.load_binding', return_value={'config': {'output_root': '/unused'}}), \
                patch('omniforge.library.provenance_database', contextmanager(lambda queue: (yield db))):
            self.service._publish(job, Path('/unused'))
        self.assertEqual((job['state'], sorted(job['remaining']), [(f['rel'], f.get('reason')) for f in job['failed']]),
                         ('stopped', ['a/남음.pdf', 'a/취소.hwp'], [('a/큰표.xlsx', 'LIBRARY_MEMORY_BUDGET_EXCEEDED')]))
        view = self.service._job_view(job)
        self.assertEqual((view['stop_reason'], view['remaining'], view['resume']['selected']),
                         ('LIBRARY_MEMORY_BUDGET_EXCEEDED', 2, ['a/남음.pdf', 'a/취소.hwp']))

    def test_refused_stop_is_reported_only_while_the_worker_still_runs(self):
        def refuse(key, body):
            raise RuntimeError('WORKER_NOT_ACTIVE')
        self.service.app.cancel = refuse
        self.service.app.status = lambda key: {'state': 'running', 'worker_active': True}
        job = self._live_job('converting')
        with self.assertRaises(vs.SyncError) as caught:
            self.service.operation('cancel', {'job_id': job['id']})
        self.assertEqual((str(caught.exception), job['stop_requested']), ('VAULT_SYNC_STOP_FAILED', False))
        # The worker has just finished: the press is accepted and the converted documents are saved as usual.
        self.service.app.status = lambda key: {'state': 'finished', 'worker_active': False}
        self.assertTrue(self.service.operation('cancel', {'job_id': job['id']})['stop_requested'])

    def test_open_and_recent_carry_the_limits_behind_failure_codes(self):
        # The screen quotes the page/byte limits in its failure sentences; the numbers come from the converter's constants.
        from omniforge import source_image, library_export, library_limits
        limits = {'pdf_pages': source_image.MAX_PAGES, 'pdf_bytes': source_image.MAX_RENDER_BYTES,
                  'package_bytes': library_export.MAX_PACKAGE_BYTES, 'source_bytes': library_limits.MAX_SOURCE_BYTES,
                  'free_bytes': 50 * 1024**3}
        self.assertEqual(self.service.operation('open', self.body)['failure_limits'], limits)
        self.assertEqual(self.service.operation('recent', {})['failure_limits'], limits)
        self.assertEqual((limits['pdf_pages'], limits['pdf_bytes'] // 1024**2, limits['package_bytes'] // 1024**2,
                          limits['source_bytes'] // 1024**2), (128, 32, 64, 256))

    def test_last_job_survives_a_restart_and_an_unfinished_one_reads_interrupted(self):
        self.assertIsNone(self.service.operation('recent', {})['last_job'])
        job = self._live_job('converting')
        job['items'] = {'a/문서.pdf': {}, 'a/바뀜.pdf': {}}
        job['new_versions'] = {'a/바뀜.pdf'}
        self.service._remember(job)
        live = self.service.operation('open', self.body)['last_job']
        self.assertEqual((live['live'], live['job']['state']), (True, 'converting'))
        again = self.service.operation('recent', {})['last_job']
        self.assertEqual((again['live'], again['job']['id'], again['source_root']), (True, job['id'], str(self.source)),
                         'a reopened page finds the running job and its folders')
        fresh = vs.VaultSync(self.service.app)  # the app was closed while converting
        last = fresh.operation('recent', {})['last_job']
        self.assertEqual((last['state'], last['live'], last['selected'], last['new_versions'], last['total']),
                         ('interrupted', False, ['a/문서.pdf'], ['a/바뀜.pdf'], 2))
        job.update(state='stopped', remaining=['a/문서.pdf'])
        self.service._remember(job)
        last = fresh.operation('recent', {})['last_job']
        self.assertEqual((last['selected'], last['new_versions'], last['remaining']), (['a/문서.pdf'], [], 1),
                         'a stopped record lists only what is left, new versions included')
        path = self.service.app.root / 'vault-sync' / job['pair_id'] / 'last-job.json'
        self.assertEqual(oct(path.stat().st_mode & 0o777), '0o600')
        self.assertEqual([p.name for p in path.parent.iterdir() if p.name.startswith('.last-job')], [])
        path.write_text('{broken')
        self.assertIsNone(fresh.operation('recent', {})['last_job'])

    def test_stopped_job_is_offered_on_reload_and_source_folder_is_shown_hidden(self):
        self.source = self.source.parent / '김가상 자료'
        (self.source / 'a').mkdir(parents=True)
        (self.source / 'a/문서.pdf').write_bytes(b'pdf')
        self.body = {'source_root': str(self.source), 'target_root': str(self.target)}
        opened = self.service.operation('open', self.body)
        self.assertEqual(opened['source_display'], str(self.source), 'an empty list shows the folder as before')
        settings = {**opened['settings'], 'mask_names': ['김가상']}
        self.service.operation('save', {**self.body, 'expected_version': 0, 'settings': settings})
        shown = self.service.operation('open', self.body)['source_display']
        self.assertEqual(shown, str(self.source.parent / '김○상 자료'))
        job = self._live_job('stopped')
        job['remaining'] = ['a/문서.pdf']
        self.service._remember(job)
        # The app stayed open: a reloaded page still finds the stopped job.
        last = self.service.operation('recent', {})['last_job']
        self.assertEqual((last['live'], last['job']['state'], last['job']['resume']['selected']),
                         (True, 'stopped', ['a/문서.pdf']))
        self.assertEqual((last['source_root'], last['source_root_display']), (str(self.source), shown))
        last = vs.VaultSync(self.service.app).operation('recent', {})['last_job']  # after a restart
        self.assertEqual((last['live'], last['state'], last['source_root_display']), (False, 'stopped', shown))
        job.update(state='finished', remaining=[])
        self.service._remember(job)
        self.assertIsNone(self.service.operation('recent', {})['last_job'], 'a finished job is not offered')

    def test_selection_must_come_from_preview(self):
        status = self.wait(self.service.operation('preview', self.body))
        for selected in (['a/없음.pdf'], [], ['../x']):
            with self.assertRaises(vs.SyncError):
                self.service.operation('start', {'preview_id': status['id'], 'selected': selected})


class LongPdf(unittest.TestCase):
    """A long PDF the per-document deadline cut goes on from its finished page ranges, in the same queue."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.queue = Path(self.temp.name) / 'queue'
        self.queue.mkdir()
        import sqlite3
        with sqlite3.connect(self.queue / 'queue.sqlite') as db:
            db.executescript("CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);"
                             "INSERT INTO jobs VALUES('PDF000001','failed','LIBRARY_FILE_TIMEOUT');"
                             "INSERT INTO jobs VALUES('PDF000002','failed','PDF_CHUNK_PARTIAL');"
                             "INSERT INTO jobs VALUES('PDF000003','failed','LIBRARY_FILE_TIMEOUT');"   # no ledger: not a split PDF
                             "INSERT INTO jobs VALUES('PDF000004','failed','LIBRARY_OUTPUT_PACKAGE_LIMIT');"   # smaller ranges do not shrink the result
                             "INSERT INTO jobs VALUES('PDF000005','completed',NULL);")
        self.receipt('PDF000001', 1, 40, 'completed')
        self.receipt('PDF000001', 41, 80, 'failed')
        self.receipt('PDF000002', 1, 40, 'completed')
        self.receipt('PDF000004', 1, 40, 'completed')
        self.receipt('PDF000005', 1, 40, 'completed')
        self.calls = []
        app = type('App', (), {})()
        app.root = Path(self.temp.name)
        app.queue = lambda key: self.queue
        app.start_library = lambda key, action, body, only_jobs=None: self.calls.append((action, only_jobs))
        self.service = vs.VaultSync(app)

    def tearDown(self):
        self.temp.cleanup()

    def receipt(self, job, first, last, status, number=1):
        folder = self.queue / 'items' / job / 'chunk-ledger-abc' / 'ranges' / ('pages-%06d-%06d' % (first, last))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ('receipt-%06d.json' % number)).write_text(json.dumps({'first_page': first, 'last_page': last, 'status': status}))

    def test_progress_lists_only_deadline_cut_documents_with_finished_ranges(self):
        self.assertEqual(vs._long_pdf_progress(self.queue), {
            'PDF000001': {'done': 1, 'tried': 2, 'covered': False},
            'PDF000002': {'done': 1, 'tried': 1, 'covered': False}})

    def test_continues_while_ranges_finish_and_stops_without_progress(self):
        job = {'queue_id': 'q'}
        done = {'state': 'finished'}
        self.assertTrue(self.service._continue_long(job, done))
        self.assertEqual(self.calls, [('retry', ['PDF000001', 'PDF000002'])])
        self.assertFalse(self.service._continue_long(job, done), 'no new finished range: no further round')
        self.receipt('PDF000001', 41, 80, 'completed', 2)
        self.assertTrue(self.service._continue_long(job, done))
        self.assertEqual(self.calls[-1], ('retry', ['PDF000001']))
        self.assertEqual(job['long_rounds'], 2)

    def test_goes_on_past_four_rounds_while_each_round_finishes_more(self):
        job = {'queue_id': 'q'}
        for number in range(1, 9):
            self.receipt('PDF000002', number * 40 + 1, number * 40 + 40, 'completed')
            self.assertTrue(self.service._continue_long(job, {'state': 'finished'}), number)
        self.assertEqual(job['long_rounds'], 8)
        self.assertFalse(self.service._continue_long(job, {'state': 'finished'}))

    def test_failed_range_retried_in_halves_counts_until_single_pages(self):
        job = {'queue_id': 'q'}
        self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
        self.receipt('PDF000001', 41, 60, 'failed')     # the failed 41-80 was retried as two halves
        self.receipt('PDF000001', 61, 80, 'failed')
        self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
        self.assertEqual(self.calls[-1], ('retry', ['PDF000001']))
        self.receipt('PDF000001', 41, 60, 'failed', 2)  # the same ranges failing again is not progress
        self.assertFalse(self.service._continue_long(job, {'state': 'finished'}))

    def test_all_ranges_finished_gets_two_merge_rounds(self):
        ledger = self.queue / 'items' / 'PDF000002' / 'chunk-ledger-abc'
        (ledger / 'binding.json').write_text(json.dumps({'page_count': 40}))
        self.assertTrue(vs._long_pdf_progress(self.queue)['PDF000002']['covered'])
        job = {'queue_id': 'q'}
        self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
        for _ in range(vs.LONG_PDF_MERGE_ROUNDS):
            self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
            self.assertEqual(self.calls[-1], ('retry', ['PDF000002']))
        self.assertFalse(self.service._continue_long(job, {'state': 'finished'}))

    def test_round_limit_stop_and_refusal(self):
        done = {'state': 'finished'}
        self.assertFalse(self.service._continue_long({'queue_id': 'q', 'long_rounds': vs.LONG_PDF_ROUNDS}, done))
        self.assertFalse(self.service._continue_long({'queue_id': 'q', 'stop_requested': True}, done))
        self.assertFalse(self.service._continue_long({'queue_id': 'q'}, {'state': 'stopped'}), 'a protective stop is not continued')
        self.assertEqual(self.calls, [])

        def refuse(key, action, body, only_jobs=None):
            raise ValueError('LIBRARY_RETRY_SOURCE_CHANGED')
        self.service.app.start_library = refuse
        job = {'queue_id': 'q'}
        self.assertFalse(self.service._continue_long(job, done))
        self.assertEqual((job.get('long_rounds', 0), job['retry_error']), (0, 'LIBRARY_RETRY_SOURCE_CHANGED'))


class SmallPdfSplit(unittest.TestCase):
    """A PDF under the page limit that failed whole for size, memory or time is retried once in page ranges."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.queue = Path(self.temp.name) / 'queue'
        self.queue.mkdir()
        import sqlite3
        rows = [('PDF000001', 'failed', 'PDF_SOURCE_CONTAINER_BYTE_LIMIT', 'a/무거운.PDF'),
                ('PDF000002', 'failed', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'a/이미 나눈.pdf'),      # has a range ledger
                ('PPT000003', 'failed', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'a/발표.pptx'),          # PDFs only
                ('PDF000004', 'failed', 'PASSWORD_REQUIRED', 'a/잠긴.pdf'),                          # not a size failure
                ('PDF000005', 'failed', 'LIBRARY_OUTPUT_PACKAGE_LIMIT', 'a/결과가 큰.pdf'),          # ranges do not shrink the result
                ('PDF000006', 'deferred_failed', 'PDF_JVM_MEMORY_LIMIT', 'a/지난번 실패.pdf'),
                ('PDF000007', 'completed', None, 'a/끝난.pdf')]
        with sqlite3.connect(self.queue / 'queue.sqlite') as db:
            db.executescript('CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);'
                             'CREATE TABLE library_items(job_id TEXT, relative_path TEXT);')
            db.executemany('INSERT INTO jobs VALUES(?,?,?)', [r[:3] for r in rows])
            db.executemany('INSERT INTO library_items VALUES(?,?)', [(r[0], r[3]) for r in rows])
        (self.queue / 'items' / 'PDF000002' / 'chunk-ledger-abc').mkdir(parents=True)
        self.calls = []
        app = type('App', (), {})()
        app.root = Path(self.temp.name)
        app.queue = lambda key: self.queue
        app.start_library = lambda key, action, body, only_jobs=None: self.calls.append((action, only_jobs))
        self.service = vs.VaultSync(app)

    def test_fresh_size_failures_are_split_once(self):
        from omniforge.conversion_options import for_item, SMALL_SPLIT_PAGES
        job = {'queue_id': 'q'}
        self.assertTrue(self.service._split_small(job, {'state': 'finished'}))
        self.assertEqual(self.calls, [('retry', ['PDF000001'])])
        self.assertEqual(for_item(self.queue, 'PDF000001', {'markdown_with_html': False, 'split_pdf': True}),
                         {'markdown_with_html': False, 'split_pdf': True, 'pdf_chunk_pages': SMALL_SPLIT_PAGES, 'split_small': True})
        self.assertEqual(for_item(self.queue, 'PDF000004', {'split_pdf': True}), {'split_pdf': True})
        self.assertFalse(self.service._split_small(job, {'state': 'finished'}), 'asked once per document')
        self.assertEqual(len(self.calls), 1)

    def test_not_after_a_stop(self):
        self.assertFalse(self.service._split_small({'queue_id': 'q', 'stop_requested': True}, {'state': 'finished'}))
        self.assertFalse(self.service._split_small({'queue_id': 'q'}, {'state': 'stopped'}))
        self.assertEqual(self.calls, [])
        self.assertFalse((self.queue / 'split-requests').exists())

    def test_earlier_failure_is_split_only_when_the_user_retries_it(self):
        self.assertEqual(vs._small_split_candidates(self.queue), [('PDF000001', 'a/무거운.PDF')])
        self.assertEqual(vs._small_split_candidates(self.queue, ('failed', 'deferred_failed')),
                         [('PDF000001', 'a/무거운.PDF'), ('PDF000006', 'a/지난번 실패.pdf')])

    def test_refused_request_name(self):
        from omniforge.conversion_options import request_small_split
        with self.assertRaises(ValueError):
            request_small_split(self.queue, '../x')


class EndToEnd(unittest.TestCase):
    """Real library conversion of synthetic .txt/.md into staging, then create-only vault copy."""

    def setUp(self):
        from omniforge import convert as core, library
        base = core.PROJECT / '.local-runs'
        base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='vault-sync-e2e-', dir=base)
        root = Path(self.temp.name).resolve()
        self.source = root / '2026 활동' / '200-활동'
        self.vault = root / 'Notes'
        self.target = self.vault / '200-활동'
        (self.vault / '.obsidian').mkdir(parents=True)
        for rel, text in {'230-연구/(연구회) 2026 독서토론/운영 계획.txt': '운영 계획 본문\n',
                          '230-연구/(연구회) 2026 독서토론/기존 문서.txt': '이미 변환된 문서\n',
                          '230-연구/(연구회) 2026 독서토론/회의록.md': '# 회의록\n내용\n'}.items():
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        legacy = self.target / '230-연구/2026 (연구회) 독서토론/기존 문서.parser.md'
        legacy.parent.mkdir(parents=True)
        legacy.write_text('---\n원본경로: "100-활동/130-독서토론/2026 (연구회) 독서토론/기존 문서.txt"\n---\n사람이 정리한 노트\n')
        self.after_first = None
        self.app = self._app(root / 'state', library)

    def _app(self, state, library):
        from omniforge import batch
        queues = {}
        app = type('App', (), {})()
        app.root = state
        state.mkdir()
        app.libraries = library.Libraries(state)

        def library_queue(library_id, body):
            key = uuid.uuid4().hex
            queues[key] = app.libraries.create_queue(
                library_id, body['generation'], state / 'queues', key, selected_ids=body['selected_ids'],
                naming=body['naming'], output_layout=body['output_layout'], order='engine',
                split_pdf=body['split_pdf'])
            self.assertIs(body['split_pdf'], True)  # long PDFs are converted in page ranges, as in the convert tab
            return {'id': key}

        def start_library(key, action, body):
            # after_first: what the user does once the first document is converted (pressing stop).
            # The library worker must run on the main thread, so the press happens inside its stop check.
            held = []

            def stopped():
                if self.after_first and not held:
                    with library.provenance_database(queues[key]) as db:
                        done = db.execute("SELECT COUNT(*) FROM library_items i JOIN jobs j ON j.id=i.job_id"
                                          " WHERE j.state IN ('completed','reused') AND i.export_json IS NOT NULL").fetchone()[0]
                    if done:
                        held.append(self.after_first())
                return False
            with patch('omniforge.library.MIN_FREE', 1024 * 1024):
                result = library.run_queue(queues[key], timeout=60, stopped=stopped)
            self.assertEqual(result['state'], 'cancelled' if held else 'finished', result)

        def cancel(key, body):
            if not batch.request_cancel(queues[key])['cancel_requested']:
                raise RuntimeError('WORKER_NOT_ACTIVE')

        app.library_queue = library_queue
        app.start_library = start_library
        app.cancel = cancel
        app.queue = lambda key: queues[key]
        app.status = lambda key: {**app.libraries.status(queues[key]), 'worker_active': False}
        return app

    def tearDown(self):
        if getattr(self.app, 'markdown_batch', None) is not None:
            self.app.markdown_batch.close()  # before the folder goes: close() checkpoints its database
        self.temp.cleanup()

    def run_sync(self, service, body):
        import time
        preview = service.operation('preview', body)
        for _ in range(500):
            status = service.operation('preview-status', {'preview_id': preview['id']})
            if status['state'] != 'running':
                break
            time.sleep(0.01)
        self.assertEqual(status['state'], 'ready', status)
        return status

    def finish(self, service, job):
        import time
        for _ in range(1000):
            job = service.operation('status', {'job_id': job['id']})
            if job['state'] in ('finished', 'failed', 'stopped'):
                return job
            time.sleep(0.01)
        self.fail('sync job did not finish')

    def test_new_documents_land_once_and_are_recognized_next_time(self):
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        settings = service.operation('open', body)['settings']
        self.assertIn('md', settings['extensions'], 'Markdown sources are converted by default (2026-11-03)')
        self.assertNotIn('png', settings['extensions'])
        service.operation('save', {**body, 'expected_version': 0, 'settings': settings})
        before_source, before_vault = tree(self.source), tree(self.vault)
        status = self.run_sync(service, body)
        counts = status['result']['counts']
        self.assertEqual((counts['new'], counts['exists']), (2, 1), status['result']['items'])
        new = [i['rel'] for i in status['result']['items'] if i['status'] == 'new']
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))
        self.assertEqual((job['state'], job['failed']), ('finished', []), job)
        self.assertEqual(len(job['published']), 2)
        after_vault = tree(self.vault)
        self.assertEqual(tree(self.source), before_source)
        self.assertTrue(all(after_vault[k] == v for k, v in before_vault.items()))
        added = sorted(set(after_vault) - set(before_vault))
        self.assertEqual(added, ['200-활동/230-연구/2026 (연구회) 독서토론/운영 계획.md',
                                 '200-활동/230-연구/2026 (연구회) 독서토론/회의록.md'])
        note = (self.vault / added[0]).read_text()
        self.assertIn('원본경로: "200-활동/230-연구/(연구회) 2026 독서토론/운영 계획.txt"', note)
        self.assertIn('원본sha256: "' + sha('운영 계획 본문\n'.encode()) + '"', note)
        self.assertIn('운영 계획 본문', note)
        self.assertNotIn('기록_', note)
        # The next preview recognizes the new notes by hash; nothing is new any more.
        again = self.run_sync(service, body)['result']
        self.assertEqual((again['counts']['new'], again['counts']['exists']), (0, 3))
        self.assertEqual({i['basis'] for i in again['items']}, {'hash', 'legacy_name'})

    def test_naming_suffix_is_used_and_changing_it_keeps_published_notes_as_existing(self):
        # A Markdown source with a picture beside it: the note goes to the vault folder, the picture to _images.
        folder = self.source / '230-연구/(연구회) 2026 독서토론'
        (folder / '그림.png').write_bytes(bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c63f8cfc0f01f0005000'
                                                         '1ff7e4a6bab0000000049454e44ae426082'))
        (folder / '회의록.md').write_text('# 회의록\n내용\n![그림](그림.png)\n')
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        settings = {**service.operation('open', body)['settings'], 'naming': 'omniforge'}
        service.operation('save', {**body, 'expected_version': 0, 'settings': settings})
        before_vault = tree(self.vault)
        status = self.run_sync(service, body)
        items = {i['rel']: i for i in status['result']['items']}
        self.assertEqual(status['result']['naming'], 'omniforge')
        self.assertEqual(items['230-연구/(연구회) 2026 독서토론/회의록.md']['note_name'], '회의록_omniforge.md')
        new = sorted(rel for rel, i in items.items() if i['status'] == 'new')
        self.assertEqual(len(new), 2, items)
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))
        self.assertEqual((job['state'], job['failed']), ('finished', []), job)
        added = sorted(set(tree(self.vault)) - set(before_vault))
        self.assertEqual(added, ['200-활동/230-연구/2026 (연구회) 독서토론/운영 계획_omniforge.md',
                                 '200-활동/230-연구/2026 (연구회) 독서토론/회의록_omniforge.md',
                                 '_images/200-활동/230-연구/2026 (연구회) 독서토론/회의록_omniforge(1).png'])
        note = (self.vault / added[1]).read_text()
        self.assertIn('![그림](', note)
        link = note.split('![그림](')[1].split(')')[0].strip('<>')
        from urllib.parse import unquote
        self.assertEqual(unquote(link), '../../../_images/200-활동/230-연구/2026 (연구회) 독서토론/회의록_omniforge(1).png')
        self.assertTrue((self.vault / added[1]).parent.joinpath(unquote(link)).resolve().is_file())
        self.assertEqual({p.suffix for p in self.target.rglob('*') if p.is_file()}, {'.md'}, 'only Markdown below the target')
        # The name rule changes afterwards: the notes already in the vault are still recognized (by fingerprint, never by name).
        for naming in ('date', 'same'):
            opened = service.operation('open', body)
            service.operation('save', {**body, 'expected_version': opened['settings_version'],
                                       'settings': {**opened['settings'], 'naming': naming}})
            again = self.run_sync(service, body)['result']
            self.assertEqual((again['naming'], again['counts']['new'], again['counts']['exists']), (naming, 0, 3), again['items'])
            self.assertEqual({i['basis'] for i in again['items']}, {'hash', 'legacy_name'})

    def test_a_document_blocked_before_conversion_is_remembered_as_failed(self):
        broken = '230-연구/(연구회) 2026 독서토론/깨진 문서.docx'
        (self.source / broken).write_text('not a real docx')
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status = self.run_sync(service, body)
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': [broken]}))
        self.assertEqual([f['rel'] for f in job['failed']], [broken], job)
        # 변환하지 못한 문서 모으기: the source copy and the list note sit in the vault folder, by start time.
        kept = self.target / job['failed_folder']['folder']
        self.assertEqual((kept.parent.name, job['failed_folder']['copied']), (vs.FAILED_FOLDER, 1), job)
        self.assertEqual((kept / '원본' / broken).read_text(), 'not a real docx')
        self.assertIn('형식을 알 수 없거나 깨진 파일이에요', (kept / '변환 못한 문서 목록.md').read_text())
        item = {i['rel']: i for i in self.run_sync(service, body)['result']['items']}[broken]
        self.assertTrue(item['last_failure'].startswith('VAULT_SYNC_CONVERSION_'), item)
        # The library's own cause travels with the failure, in the job answer and in the next preview.
        self.assertEqual(job['failed'][0].get('reason'), 'SOURCE_FORMAT_UNKNOWN', job)
        self.assertEqual(item.get('last_failure_reason'), job['failed'][0]['reason'], item)

    def test_second_sync_picks_up_documents_added_later(self):
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status = self.run_sync(service, body)
        new = [i['rel'] for i in status['result']['items'] if i['status'] == 'new']
        self.assertEqual(self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))['state'], 'finished')
        (self.source / '230-연구/(연구회) 2026 독서토론/추가 문서.txt').write_text('새로 추가된 문서\n')
        before = tree(self.vault)
        status = self.run_sync(service, body)
        new = [i['rel'] for i in status['result']['items'] if i['status'] == 'new']
        self.assertEqual(new, ['230-연구/(연구회) 2026 독서토론/추가 문서.txt'])
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))
        self.assertEqual((job['state'], len(job['published']), job['failed']), ('finished', 1, []), job)
        after = tree(self.vault)
        self.assertTrue(all(after[k] == v for k, v in before.items()))
        self.assertEqual(sorted(set(after) - set(before)), ['200-활동/230-연구/2026 (연구회) 독서토론/추가 문서.md'])

    def test_refused_start_leaves_no_job_and_status_names_the_current_document(self):
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status = self.run_sync(service, body)
        new = [i['rel'] for i in status['result']['items'] if i['status'] == 'new']
        start = {'preview_id': status['id'], 'selected': new}

        def refuse(key, action, body):  # a document conversion already holds the library worker
            raise RuntimeError('WORKER_ALREADY_ACTIVE')
        self.app.start_library = refuse
        with self.assertRaisesRegex(RuntimeError, 'WORKER_ALREADY_ACTIVE'):
            service.operation('start', start)
        self.assertEqual((service.jobs, service.busy()), ({}, False), 'a job that never started must not block the next save')

        self.app.start_library = lambda key, action, body: None
        self.app.status = lambda key: {'state': 'running', 'counts': {'running': 1, 'waiting': 1}, 'worker_active': True,
                                       'active_items': [{'id': 'J1', 'name': new[0]}]}
        job = service.operation('status', {'job_id': service.operation('start', start)['id']})
        self.assertEqual(job['conversion']['active'],
                         [{'name': new[0].rsplit('/', 1)[-1], 'folder': '230-연구/(연구회) 2026 독서토론'}])
        self.assertIsNone(job['saving'])
        inner = service.jobs[job['id']]
        inner.update(state='publishing', current=new[0])
        self.assertEqual(service._job_view(inner)['saving']['folder'], '230-연구/(연구회) 2026 독서토론')
        inner['state'] = 'finished'
        self.assertIsNone(service._job_view(inner)['saving'])


    def _two_new(self, service, body):
        # These tests count documents: keep them to the two .txt files (the .md is a default source now).
        settings = {**service.operation('open', body)['settings'], 'extensions': ['txt']}
        service.operation('save', {**body, 'expected_version': 0, 'settings': settings})
        (self.source / '230-연구/(연구회) 2026 독서토론/연간 일정.txt').write_text('연간 일정 본문\n')
        status = self.run_sync(service, body)
        new = sorted(i['rel'] for i in status['result']['items'] if i['status'] == 'new')
        self.assertEqual(len(new), 2, status['result']['items'])
        return status, new

    def test_start_tolerates_changes_beside_the_chosen_documents(self):
        # While the preview waits for the user, Obsidian edits another note and a document lands in another folder:
        # the chosen documents still save (2026-11-10). Before, any change anywhere refused with PREVIEW_STALE.
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status, new = self._two_new(service, body)
        legacy = self.target / '230-연구/2026 (연구회) 독서토론/기존 문서.parser.md'
        legacy.write_text(legacy.read_text() + '\n사용자가 덧붙인 줄\n')
        (self.source / '230-연구/다른 폴더/나중 문서.txt').parent.mkdir(parents=True)
        (self.source / '230-연구/다른 폴더/나중 문서.txt').write_text('나중에 추가된 문서\n')
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))
        self.assertEqual((job['state'], len(job['published']), job['failed']), ('finished', 2, []), job)
        self.assertIn('사용자가 덧붙인 줄', legacy.read_text(), 'the edited note is untouched')

    def test_stop_while_converting_saves_only_converted_and_resume_finishes_the_rest(self):
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status, new = self._two_new(service, body)
        before_source, before_vault = tree(self.source), tree(self.vault)

        def press_stop_twice():  # pressing twice is harmless
            only = next(iter(service.jobs))
            return [service.operation('cancel', {'job_id': only}) for _ in range(2)]
        self.after_first = press_stop_twice
        job = service.operation('start', {'preview_id': status['id'], 'selected': new})
        self.assertTrue(job['stop_requested'])
        job = self.finish(service, job)
        self.assertEqual((job['state'], len(job['published']), job['remaining'], job['failed']), ('stopped', 1, 1, []), job)
        self.assertEqual(len(job['resume']['selected']), 1)
        self.assertEqual(job['resume']['new_versions'], [])
        with self.assertRaises(vs.SyncError) as caught:
            service.operation('cancel', {'job_id': job['id']})
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_JOB_NOT_ACTIVE')
        first = sorted(set(tree(self.vault)) - set(before_vault))
        self.assertEqual(len(first), 1, first)
        first_bytes = (self.vault / first[0]).read_bytes()
        store = vs.Store(self.app.root, vs.pair_id(self.source, self.target))
        self.assertEqual(store.failures(), {}, 'a stopped document is not a conversion failure')

        # The app restarts: the stopped job is still known, then [이어하기] picks only what is left.
        self.after_first = None
        fresh = vs.VaultSync(self.app)
        last = fresh.operation('recent', {})['last_job']
        self.assertEqual((last['state'], last['live'], last['published'], last['remaining'], last['total']),
                         ('stopped', False, 1, 1, 2))
        self.assertEqual(last['selected'], job['resume']['selected'], 'resume picks only what the stop left')
        self.assertEqual(len(last['selected']), 1)
        self.assertEqual((last['source_root'], last['target_root']), (str(self.source), str(self.target)))
        self.assertEqual(fresh.operation('open', body)['last_job']['job_id'], job['id'])
        status = self.run_sync(fresh, body)
        items = {i['rel']: i for i in status['result']['items']}
        left = [rel for rel in last['selected'] if items[rel]['status'] == 'new']
        self.assertEqual(len(left), 1)
        self.assertEqual(items[next(r for r in new if r not in left)]['basis'], 'hash')
        job = self.finish(fresh, fresh.operation('start', {'preview_id': status['id'], 'selected': left}))
        self.assertEqual((job['state'], len(job['published']), job['failed'], job['remaining']), ('finished', 1, [], 0), job)
        after = tree(self.vault)
        self.assertEqual(tree(self.source), before_source)
        self.assertTrue(all(after[k] == v for k, v in before_vault.items()))
        self.assertEqual(len(set(after) - set(before_vault)), 2)
        self.assertEqual((self.vault / first[0]).read_bytes(), first_bytes, 'the first note is never rewritten')
        self.assertIsNone(fresh.operation('recent', {})['last_job'], 'a finished resume clears the hint')
        self.assertEqual(fresh.operation('open', body)['last_job']['state'], 'finished')
        self.assertEqual(self.run_sync(fresh, body)['result']['counts']['new'], 0)

    def test_started_folders_are_remembered_so_resume_does_not_ask_again(self):
        """2026-11-14: a folder created by the first part of a save looked like a candidate for the next
        source folder, so [이어하기] asked for a folder pair the user never had to confirm before."""
        for name in ('활동 기록 가', '활동 기록 나'):
            path = self.source / '활동 묶음' / name / '기록.txt'
            path.parent.mkdir(parents=True)
            path.write_text(name + ' 본문\n')
        (self.source / '고르지 않음').mkdir()
        (self.source / '고르지 않음/메모.txt').write_text('고르지 않은 문서\n')
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        opened = service.operation('open', body)
        status = self.run_sync(service, body)
        chosen = ['활동 묶음/활동 기록 가/기록.txt', '활동 묶음/활동 기록 나/기록.txt']
        self.assertEqual([f for f in status['result']['folders_need_review'] if f.startswith('활동 묶음')], [])

        def press_stop():
            return service.operation('cancel', {'job_id': next(iter(service.jobs))})
        self.after_first = press_stop
        started = service.operation('start', {'preview_id': status['id'], 'selected': chosen})
        job = self.finish(service, started)
        self.assertEqual((job['state'], len(job['published']), job['remaining']), ('stopped', 1, 1), job)
        # The start remembered the folders of what it saves (parents too), nothing else.
        after = service.operation('open', body)
        added = {k: v for k, v in after['settings']['folders'].items() if k not in opened['settings']['folders']}
        self.assertEqual(added, {'활동 묶음': '활동 묶음', '활동 묶음/활동 기록 가': '활동 묶음/활동 기록 가',
                                 '활동 묶음/활동 기록 나': '활동 묶음/활동 기록 나'})
        self.assertEqual(started['settings_version'], after['settings_version'])
        self.assertEqual(after['settings_version'], opened['settings_version'] + 1)
        # The vault now has a folder with a close name; the next preview still does not ask.
        self.after_first = None
        status = self.run_sync(service, body)
        self.assertEqual([f for f in status['result']['folders_need_review'] if f.startswith('활동 묶음')], [])
        left = job['resume']['selected']
        again = service.operation('start', {'preview_id': status['id'], 'selected': left})
        self.assertEqual(again['settings_version'], after['settings_version'], 'nothing new to remember: no new settings version')
        job = self.finish(service, again)
        self.assertEqual((job['state'], len(job['published']), job['failed']), ('finished', 1, []), job)

    def test_stop_while_saving_finishes_the_note_and_resume_reuses_the_conversion(self):
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        status, new = self._two_new(service, body)
        before_vault = tree(self.vault)
        real = vs.publish_document
        holder = {}

        def publish_then_stop(**kwargs):  # the user presses stop while the first note is being written
            result = real(**kwargs)
            if not holder.get('pressed'):
                holder['pressed'] = service.operation('cancel', {'job_id': holder['id']})
            return result
        with patch.object(vs, 'publish_document', side_effect=publish_then_stop):
            job = service.operation('start', {'preview_id': status['id'], 'selected': new})
            holder['id'] = job['id']
            job = self.finish(service, job)
        self.assertEqual(holder['pressed']['state'], 'publishing')
        self.assertEqual((job['state'], len(job['published']), job['remaining'], job['failed']), ('stopped', 1, 1, []), job)
        self.assertEqual(job['conversion']['counts'].get('completed'), 2, 'both were converted before saving')
        added = sorted(set(tree(self.vault)) - set(before_vault))
        self.assertEqual(len(added), 1, 'only the finished note, no half-written files')
        self.assertTrue(added[0].endswith('.md'))
        status = self.run_sync(service, body)
        left = [i['rel'] for i in status['result']['items'] if i['status'] == 'new' and i['rel'] in job['resume']['selected']]
        self.assertEqual(len(left), 1)
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': left}))
        self.assertEqual((job['state'], len(job['published'])), ('finished', 1), job)
        counts = job['conversion']['counts']
        self.assertEqual((counts.get('reused'), counts.get('completed', 0)), (1, 0), 'converted once, reused on resume')
        self.assertEqual(len(set(tree(self.vault)) - set(before_vault)), 2)

    def _with_rules(self, rules, name='학교 기본'):
        """A ② workspace beside the synthetic app holding one saved rule set; returns its id."""
        from omniforge.markdown_batch import BatchWorkspace
        if getattr(self.app, 'markdown_batch', None) is None:
            self.app.markdown_batch = BatchWorkspace(Path(self.app.root) / 'markdown-batch')
        return self.app.markdown_batch.rules_save(name, rules)['id']

    def test_rule_set_is_applied_while_converting_and_recorded(self):
        folder = self.source / '230-연구/(연구회) 2026 독서토론'
        # A Markdown source: its body stays prose in the note. (A .txt source is wrapped in a ```text code block
        # by the converter, and code is protected syntax, so a rule set hides nothing there, like ② with 문법 보호.)
        (folder / '연락처.md').write_text('# 연락처\n담당 이지서 010-1234-5678\n학부모 박서연 010-9999-8888\n')
        set_id = self._with_rules([{'mode': 'mask', 'pattern_kind': 'phone', 'mask_style': 'type'},
                                   {'mode': 'mask', 'pattern_kind': 'name_list', 'mask_style': 'middle', 'names': ['이지서']},
                                   {'mode': 'mask', 'pattern_kind': 'name', 'mask_style': 'middle'}])
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        opened = service.operation('open', body)
        self.assertEqual([(s['name'], s['kinds']) for s in opened['mask_rule_sets']], [('학교 기본', ['name', 'name_list', 'phone'])])
        self.assertIn('name', opened['risky_mask_kinds'])
        self.assertEqual(opened['mask_kind_labels']['phone'], '전화번호')
        service.operation('save', {**body, 'expected_version': 0,
                                   'settings': {**opened['settings'], 'mask_rule_set': set_id}})
        before_source, before_vault = tree(self.source), tree(self.vault)
        status = self.run_sync(service, body)
        rel = '230-연구/(연구회) 2026 독서토론/연락처.md'
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': [rel]}))
        self.assertEqual((job['state'], job['failed']), ('finished', []), job)
        self.assertEqual(tree(self.source), before_source, 'the source is never touched')
        self.assertEqual(job['mask_rule_set'], {'id': set_id, 'name': '학교 기본'})
        self.assertEqual((job['mask_skipped_kinds'], job['masked_total']), (['name'], 3))
        self.assertEqual(job['published'][0]['masked'], {'phone': 2, 'name_list': 1})
        note = (self.vault / job['published'][0]['note']).read_text()
        self.assertIn('이○서 010-****-****', note)
        self.assertIn('박서연 010-****-****', note, 'the three-letter name finder is skipped by default')
        self.assertNotIn('010-1234-5678', note)
        self.assertIn('가림규칙: "학교 기본"', note)
        self.assertIn('가린곳: "전화번호 2 · 엑셀 명단 이름 1"', note)
        self.assertEqual(sorted(set(tree(self.vault)) - set(before_vault)), [job['published'][0]['note']], 'no copy of the unmasked text anywhere')
        last = vs.Store(self.app.root, opened['pair_id']).last_job()
        self.assertEqual((last['masked'], last['mask_rule_set']['name']), (3, '학교 기본'))
        self.assertEqual(service.operation('open', body)['last_job']['masked'], 3)
        # The risky kinds apply once the pair turns them on; a new document shows it.
        (folder / '연락처 2.md').write_text('# 연락처 2\n학부모 박서연 010-9999-8888\n')
        opened = service.operation('open', body)
        service.operation('save', {**body, 'expected_version': opened['settings_version'],
                                   'settings': {**opened['settings'], 'mask_rule_risky': True}})
        status = self.run_sync(service, body)
        job = self.finish(service, service.operation('start', {'preview_id': status['id'],
                                                               'selected': ['230-연구/(연구회) 2026 독서토론/연락처 2.md']}))
        self.assertEqual((job['state'], job['mask_skipped_kinds'], job['published'][0]['masked']), ('finished', [], {'phone': 1, 'name': 1}), job)
        self.assertIn('박○연 010-****-****', (self.vault / job['published'][0]['note']).read_text())

    def test_a_deleted_rule_set_refuses_the_start_before_any_file(self):
        set_id = self._with_rules([{'mode': 'mask', 'pattern_kind': 'phone', 'mask_style': 'type'}])
        service = vs.VaultSync(self.app)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        opened = service.operation('open', body)
        service.operation('save', {**body, 'expected_version': 0, 'settings': {**opened['settings'], 'mask_rule_set': set_id}})
        with self.app.markdown_batch._db() as db:
            db.execute('DELETE FROM rules WHERE id=?', (set_id,))
        self.assertEqual(service.operation('open', body)['mask_rule_sets'], [])
        before_vault = tree(self.vault)
        status = self.run_sync(service, body)
        new = [i['rel'] for i in status['result']['items'] if i['status'] == 'new']
        with self.assertRaisesRegex(vs.SyncError, 'VAULT_SYNC_MASK_RULES_MISSING'):
            service.operation('start', {'preview_id': status['id'], 'selected': new})
        self.assertEqual(tree(self.vault), before_vault)
        self.assertEqual(service.jobs, {}, 'no job was created')
        # Without a rule set nothing changes: no masked counts, no frontmatter keys.
        opened = service.operation('open', body)
        service.operation('save', {**body, 'expected_version': opened['settings_version'], 'settings': {**opened['settings'], 'mask_rule_set': ''}})
        status = self.run_sync(service, body)
        job = self.finish(service, service.operation('start', {'preview_id': status['id'], 'selected': new}))
        self.assertEqual((job['state'], job['mask_rule_set'], job['masked_total']), ('finished', None, None), job)
        self.assertNotIn('masked', job['published'][0])
        self.assertNotIn('가린곳', (self.vault / job['published'][0]['note']).read_text())


class Preparing(unittest.TestCase):
    def test_names_the_next_waiting_document_in_processing_order(self):
        from unittest.mock import patch
        from omniforge import library as lib, batch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve(); area = root / '.local-runs' / 'test'; inputs = area / 'input' / '수업'
            inputs.mkdir(parents=True)
            for name in ('가 계획.txt', '나 평가.txt', '다 기록.txt'):
                (inputs / name).write_text('Synthetic text.\n')
            with patch.object(lib.core, 'PROJECT', root):
                manager = lib.Libraries(area / 'state'); registered = manager.register(str(area / 'input'), str(area / 'out'), True)
                scan = manager.scan(registered['id'])
                queue = manager.create_queue(registered['id'], scan['generation'], area / 'state' / 'queues', uuid.uuid4().hex)
                first = vs._preparing(queue)
                self.assertIn(first['name'], ('가 계획.txt', '나 평가.txt', '다 기록.txt'))
                self.assertEqual(first['folder'], '수업')
                with batch.connect(queue) as db:
                    db.execute("UPDATE jobs SET state='completed' WHERE id IN (SELECT job_id FROM library_items WHERE relative_path=?)",
                               ('수업/' + first['name'],))
                second = vs._preparing(queue)
                self.assertNotEqual(second['name'], first['name'], 'moves on once the document is done')
                with batch.connect(queue) as db:
                    db.execute("UPDATE jobs SET state='completed'")
                self.assertIsNone(vs._preparing(queue))
                self.assertIsNone(vs._preparing(area / 'missing'), 'an unreadable queue names nothing')

    def test_status_names_the_prepared_document_only_while_nothing_runs_and_hides_names(self):
        app = type('App', (), {})()
        with tempfile.TemporaryDirectory() as temp:
            app.root = Path(temp)
            service = vs.VaultSync(app)
            app.queue = lambda key: Path(temp) / 'q'
            state = {'state': 'running', 'worker_active': True, 'counts': {'completed': 1}, 'active_items': []}
            app.status = lambda key: state
            job = {'id': 'j' * 32, 'state': 'converting', 'queue_id': 'q', 'retried': False, 'items': {'a': {}},
                   'mask_names': ['김가상'], 'published': [], 'failed': [], 'error': None, 'remaining': []}
            service.jobs[job['id']] = job
            with patch.object(vs, '_preparing', return_value=vs._place('김가상 반/김가상 계획.pptx')):
                view = service.operation('status', {'job_id': job['id']})
                self.assertEqual(view['conversion']['preparing'], {'name': '김○상 계획.pptx', 'folder': '김○상 반'})
                state['active_items'] = [{'name': '다른.pdf'}]
                view = service.operation('status', {'job_id': job['id']})
                self.assertEqual((view['conversion'].get('preparing'), view['conversion']['active']), (None, [{'name': '다른.pdf', 'folder': ''}]))
                state.update(active_items=[], worker_active=False)
                self.assertIsNone(service.operation('status', {'job_id': job['id']})['conversion'].get('preparing'))


    def test_failed_so_far_lists_documents_not_converted_with_reason(self):
        from omniforge import library as lib, batch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve(); area = root / '.local-runs' / 'test'; inputs = area / 'input' / '수업'
            inputs.mkdir(parents=True)
            for name in ('가 계획.txt', '나 평가.txt', '다 기록.txt'):
                (inputs / name).write_text('Synthetic text.\n')
            with patch.object(lib.core, 'PROJECT', root):
                manager = lib.Libraries(area / 'state'); registered = manager.register(str(area / 'input'), str(area / 'out'), True)
                scan = manager.scan(registered['id'])
                queue = manager.create_queue(registered['id'], scan['generation'], area / 'state' / 'queues', uuid.uuid4().hex)
                self.assertEqual(vs._failed_so_far(queue), [])
                with batch.connect(queue) as db:
                    for rel, state, error in (('수업/가 계획.txt', 'failed', 'PASSWORD_REQUIRED'),
                                              ('수업/나 평가.txt', 'failure_blocked', 'free text, not a code'),
                                              ('수업/다 기록.txt', 'deferred_failed', 'LIBRARY_FILE_TIMEOUT')):
                        db.execute('UPDATE jobs SET state=?,error=? WHERE id IN (SELECT job_id FROM library_items WHERE relative_path=?)',
                                   (state, error, rel))
                got = sorted(vs._failed_so_far(queue), key=lambda x: x['name'])
                self.assertEqual(got, [
                    {'name': '가 계획.txt', 'folder': '수업', 'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': 'PASSWORD_REQUIRED', 'carried': False},
                    {'name': '나 평가.txt', 'folder': '수업', 'error': 'VAULT_SYNC_CONVERSION_FAILURE_BLOCKED', 'reason': None, 'carried': False},
                    # failed in an earlier run and left as is: not converted again this time
                    {'name': '다 기록.txt', 'folder': '수업', 'error': 'VAULT_SYNC_CONVERSION_DEFERRED_FAILED', 'reason': 'LIBRARY_FILE_TIMEOUT', 'carried': True}])
                self.assertEqual(vs._failed_so_far(area / 'missing'), [], 'an unreadable queue lists nothing')

    def test_status_lists_failed_documents_only_when_counted_and_hides_names(self):
        app = type('App', (), {})()
        with tempfile.TemporaryDirectory() as temp:
            app.root = Path(temp)
            service = vs.VaultSync(app)
            app.queue = lambda key: Path(temp) / 'q'
            state = {'state': 'running', 'worker_active': True, 'counts': {'completed': 1}, 'active_items': [{'name': 'a.pdf'}]}
            app.status = lambda key: state
            job = {'id': 'k' * 32, 'state': 'converting', 'queue_id': 'q', 'retried': False, 'items': {'a': {}},
                   'mask_names': ['김가상'], 'published': [], 'failed': [], 'error': None, 'remaining': []}
            service.jobs[job['id']] = job
            row = {**vs._place('김가상 반/김가상 표.xlsx'), 'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': 'PASSWORD_REQUIRED'}
            with patch.object(vs, '_failed_so_far', return_value=[row]) as read:
                self.assertEqual(service.operation('status', {'job_id': job['id']})['conversion']['failed'], [])
                read.assert_not_called()  # no failure counted: the queue is not read for it
                state['counts'] = {'completed': 1, 'deferred_failed': 1}
                view = service.operation('status', {'job_id': job['id']})
                self.assertEqual(view['conversion']['failed'], [{'name': '김○상 표.xlsx', 'folder': '김○상 반',
                                                                 'error': 'VAULT_SYNC_CONVERSION_FAILED', 'reason': 'PASSWORD_REQUIRED'}])
                self.assertEqual(job['conversion']['failed'][0]['name'], '김가상 표.xlsx', 'the job keeps the real name; only the view hides it')


class FolderReview(unittest.TestCase):
    def test_child_of_unconfirmed_parent_is_blocked_too(self):
        source = Path('/x/2026 활동/200-활동')
        folders = vs.propose_folders({'A활동', 'A활동/B'}, source, ['A활동1', 'A활동2'], {})
        self.assertEqual(folders['A활동']['status'], 'review')
        self.assertTrue(vs._unsettled('A활동/B', folders))
        folders = vs.propose_folders({'A활동', 'A활동/B'}, source, ['A활동1', 'A활동2'], {'A활동': 'A활동2'})
        self.assertFalse(vs._unsettled('A활동/B', folders))
        self.assertEqual(folders['A활동/B']['vault'], 'A활동2/B')

    def test_preview_lists_blocked_child_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            (base / 'src/A활동/B').mkdir(parents=True)
            (base / 'src/A활동/B/문서.pdf').write_bytes(b'pdf')
            for name in ('A활동1', 'A활동2'):
                (base / 'vault' / name).mkdir(parents=True)
            app = type('App', (), {})()
            app.root = base / 'state'
            app.root.mkdir()
            service = vs.VaultSync(app)
            body = {'source_root': str(base / 'src'), 'target_root': str(base / 'vault')}
            preview = service.operation('preview', body)
            import time
            while (status := service.operation('preview-status', {'preview_id': preview['id']}))['state'] == 'running':
                time.sleep(0.01)
            self.assertEqual(status['result']['folders_need_review'], ['A활동/B'])
            with self.assertRaises(vs.SyncError) as caught:
                service.operation('start', {'preview_id': status['id'], 'selected': ['A활동/B/문서.pdf']})
            self.assertEqual(str(caught.exception), 'VAULT_SYNC_FOLDERS_NEED_REVIEW')



class ConversionOutputInVault(unittest.TestCase):
    def test_library_page_names_the_vault_holding_its_result_folder(self):
        from omniforge import convert as core, library
        base = core.PROJECT / '.local-runs'
        base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='vault-output-', dir=base) as temp:
            root = Path(temp).resolve()
            (root / 'src').mkdir()
            (root / 'src/a.txt').write_text('a')
            (root / 'Notes/.obsidian').mkdir(parents=True)
            manager = library.Libraries(root / 'state')
            inside = manager.register(str(root / 'src'), str(root / 'Notes/200-활동'))
            self.assertEqual(inside['output_vault'], str(root / 'Notes'))
            outside = manager.register(str(root / 'src'), str(root / 'plain-output'))
            self.assertIsNone(outside['output_vault'])
            self.assertIsNone(vs.obsidian_vault(root / 'nowhere'))


if __name__ == '__main__':
    unittest.main()
