"""Document risk grades: decision order, odd values, structure links, 3,000-note speed.

Synthetic folders only; no AI call.
"""
import json, tempfile, threading, time, unicodedata, unittest
from pathlib import Path
from unittest.mock import patch
from test_note_operations import App
from omniforge import document_grades as g, structure_jobs as s, note_operations as n, workspace_tools as w


class GradeModelTests(unittest.TestCase):
    def test_front_matter_keys_and_values(self):
        cases = {'---\n등급: 1\n---\n본문': (1, None), '---\ngrade: "3"\n---\n': (3, None), "---\nrisk: '2'\n---\n": (2, None),
                 '---\nGrade: 3등급\n---\n': (3, None), '﻿---\n등급: 1 # 생활기록부\n---\n': (1, None),
                 '---\ntitle: x\n---\n': (None, None), '# 제목\n등급: 1\n': (None, None), '---\n등급: 1\n': (1, 'FRONT_MATTER_UNCLOSED'),
                 '---\nmeta:\n  등급: 1\n---\n': (None, None)}
        for text, expected in cases.items():
            with self.subTest(text=text): self.assertEqual(g.front_matter(text), expected)

    def test_odd_values_count_as_two_with_warning_and_never_relax(self):
        # The app's own label as a value reads as its number.
        self.assertEqual(g.front_matter('---\n등급: 1등급 · 식별 원본\n---\n'), (1, None))
        for value in ('5', '0', '최고', '', '1.5', 'three', '[1]', '12'):
            with self.subTest(value=value): self.assertEqual(g.front_matter('---\n등급: ' + value + '\n---\n'), (2, 'GRADE_VALUE_INVALID'))
        # A readable 3 next to an odd value is 2; a readable 1 next to it stays 1.
        self.assertEqual(g.front_matter('---\n등급: 3\ngrade: x\n---\n'), (2, 'GRADE_VALUE_INVALID'))
        self.assertEqual(g.front_matter('---\n등급: 1\nrisk: x\n---\n'), (1, 'GRADE_VALUE_INVALID'))
        # Keys that disagree: the most sensitive wins.
        self.assertEqual(g.front_matter('---\n등급: 3\ngrade: 1\n---\n'), (1, 'GRADE_CONFLICT'))

    def test_front_matter_longer_than_the_read_start_is_strict(self):
        big = '---\ngrade: 1\nimage: ' + 'A' * (g.HEAD_BYTES + 10) + '\n---\n# 본문\n'
        self.assertEqual(g.bytes_grade(big.encode()), (1, 'FRONT_MATTER_TOO_LONG'))
        self.assertEqual(g.bytes_grade(('---\nimage: ' + 'A' * (g.HEAD_BYTES + 10) + '\n---\n').encode()), (2, 'FRONT_MATTER_TOO_LONG'))
        self.assertEqual(g.front_matter(big), (1, None), 'the whole text closes it normally')
        self.assertEqual(g.front_matter('---\n수평선 아래 글\n'), (None, None), 'a short note with an open "---" is not front matter')
        self.assertEqual(g.front_matter('---\ngrade: 1\n본문\n'), (1, 'FRONT_MATTER_UNCLOSED'))
        self.assertEqual(g.front_matter('---\n등급: 3\n본문\n'), (2, 'FRONT_MATTER_UNCLOSED'), 'an unclosed 3 is not trusted')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'big.md'; path.write_text(big)
            self.assertEqual(g.read_head(path)[0], 1)

    def test_priority_note_then_nearest_folder_then_two(self):
        folders = {'/v/수업': 3, '/v/수업/상담': 2, '/v/학생': 1}
        self.assertEqual(g.effective(folders, '/v/수업/상담/a.md', 3), {'grade': 3, 'source': 'note', 'folder': None})
        self.assertEqual(g.effective(folders, '/v/수업/상담/깊이/a.md')['grade'], 2)
        self.assertEqual(g.effective(folders, '/v/수업/a.md')['folder'], '/v/수업')
        self.assertEqual(g.effective(folders, '/v/학생/a.md', 3)['grade'], 3, 'the note overrides its folder')
        self.assertEqual(g.effective(folders, '/v/기타/a.md'), {'grade': 2, 'source': 'default', 'folder': None})
        self.assertEqual(g.effective({}, '/a.md')['grade'], 2)
        # A decomposed (NFD), differently cased or doubled-slash path finds the folder saved composed.
        self.assertEqual(g.effective(folders, unicodedata.normalize('NFD', '/v/학생/a.md'))['grade'], 1)
        self.assertEqual(g.effective({'/vault/students': 1}, '/Vault//Students/a.md')['grade'], 1)
        self.assertEqual(g.effective({g._key('/Users/t/v'): 1}, '//System/Volumes/Data/Users/t/v/a.md')['grade'], 1)

    def test_link_direction_matrix(self):
        allowed = {(a, b) for a in g.GRADES for b in g.GRADES if g.link_allowed(a, b)}
        self.assertEqual(allowed, {(2, 2), (2, 3), (3, 3)})
        self.assertEqual(g.link_rule(3, 2), 'LOWER_GRADE_TARGET')
        self.assertEqual(g.link_rule(2, 1), 'TARGET_GRADE_1')
        self.assertEqual(g.link_rule(1, 3), 'SOURCE_GRADE_1')

    def test_settings_round_trip_and_damage(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(g.read(root), {})
            g.save(root, '/v/a/', 1); g.save(root, '/v/b', 3)
            self.assertEqual(g.read(root), {'/v/a': 1, '/v/b': 3})
            g.save(root, '/v/b', None); self.assertEqual(g.read(root), {'/v/a': 1})
            for bad in (0, 4, '1', True):
                with self.assertRaises(ValueError): g.save(root, '/v/c', bad)
            self.assertEqual(g.relevant({'/v': 3, '/v/a/b': 1, '/w': 2, '/': 1}, '/v/a'), {'/v': 3, '/v/a/b': 1, '/': 1})
            (root / g.NAME).write_text('{"version":1,"folders":{"/v":9}}')
            with self.assertRaises(ValueError): g.read(root)


class StructureGradeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='structure-grades-'); self.root = Path(self.temp.name).resolve()
        self.app = App(self.root); self.source = self.root / 'input'; self.source.mkdir(); self.output = self.root / 'output'; self.output.mkdir()
    def tearDown(self): s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()
    def write(self, name, text):
        path = self.source / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
    def scan(self, **options):
        key = s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': True, **options})['scan_job_id']
        # Wall-clock bound, matching the 120 s the 3,000-note test allows; polling counts drift on a loaded machine.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            value = s.status(self.app, key)
            if not value['worker_active']:
                self.assertEqual(value['phase'], 'ready', value.get('error')); return key, value['result']
            time.sleep(.01)
        self.fail('worker timeout')
    def fillers(self, folder=''):
        # Unrelated notes keep a shared heading from counting as a folder template ("## 메모" rule).
        for i in range(8): self.write(f'{folder}filler{i}.md', f'# 기타 {i}\n')
    def all_candidates(self, key):
        with s.db(s.folder_for(self.app, key)) as c: return s.candidates(c, 0, 100)

    def test_grade_one_never_linked_and_three_never_links_to_two(self):
        # Every note shares the heading "# 진로", so without grades every pair would be a candidate.
        self.write('two.md', '# 진로\n민감 메모\n')
        self.write('three.md', '---\n등급: 3\n---\n# 진로\n수업안\n')
        self.write('secret.md', '---\n등급: 1\n---\n# 진로\n김가상 생활기록부 원본 [[two]]\n')
        self.write('also-two.md', '# 진로\n'); self.fillers()
        key, preview = self.scan()
        rows = self.all_candidates(key)
        pairs = {(r['path'], tuple(r['links'])) for r in rows}
        self.assertEqual(pairs, {('two.md', ('also-two',)), ('also-two.md', ('two',)), ('two.md', ('three',)), ('also-two.md', ('three',))})
        for r in rows: self.assertNotIn('secret', r['addition'] + r['path'])
        self.assertTrue(all(r['grade'] <= r['target_grade'] for r in rows))
        self.assertEqual(preview['grade_counts'], {'1': 1, '2': 10, '3': 1})
        reasons = {(x['source'], x['target']): x['reason'] for x in preview['grade_excluded']}
        self.assertEqual(reasons[('three.md', 'two.md')], 'LOWER_GRADE_TARGET')
        # Its link to two.md would make two→secret a back-link candidate; the rule leaves it out.
        self.assertEqual(reasons[('two.md', 'secret.md')], 'TARGET_GRADE_1')
        self.assertNotIn('secret.md', {x['source'] for x in preview['grade_excluded']}, '1등급 notes are not even planned from')
        self.assertEqual(preview['grade_excluded_count'], len(preview['grade_excluded']))
        # The 1등급 note's text and headings are never kept in the scan database.
        with s.db(s.folder_for(self.app, key)) as c:
            self.assertEqual(c.execute("SELECT snippet,tail FROM documents WHERE path='secret.md'").fetchone()[:], ('', ''))
            self.assertIsNone(c.execute("SELECT 1 FROM headings WHERE document='secret.md'").fetchone())

    def test_folder_grades_and_note_override(self):
        g.save(self.app.root, self.source / '학생', 1); g.save(self.app.root, self.source / '수업', 3)
        self.write('학생/a.md', '# 상담\n'); self.write('학생/b.md', '---\n등급: 2\n---\n# 상담\n')
        self.write('수업/x.md', '# 단원\n'); self.write('수업/y.md', '# 단원\n'); self.write('수업/z.md', '---\ngrade: 2\n---\n# 단원\n'); self.fillers('수업/')
        key, preview = self.scan()
        pairs = {(r['path'], r['links'][0]) for r in self.all_candidates(key)}
        self.assertEqual(pairs, {('수업/x.md', '수업/y'), ('수업/y.md', '수업/x'), ('수업/z.md', '수업/x'), ('수업/z.md', '수업/y')})
        self.assertEqual(preview['grade_counts'], {'1': 1, '2': 2, '3': 10})

    def test_existing_links_are_kept_and_counted(self):
        self.write('two.md', '# A\n[[secret]]\n'); self.write('three.md', '---\n등급: 3\n---\n# B\n[[two]]\n')
        self.write('secret.md', '---\n등급: 1\n---\n# C\n[[two]]\n')
        key, preview = self.scan()
        self.assertEqual({(x['document'], x['target'], x['reason']) for x in preview['grade_violations']},
                         {('two.md', 'secret.md', 'TARGET_GRADE_1'), ('three.md', 'two.md', 'LOWER_GRADE_TARGET')})
        self.assertEqual(preview['grade_violation_count'], 2)
        # "existing_link" would propose two→three as the back link; 1등급's back link is never proposed.
        self.assertEqual({(r['path'], r['links'][0]) for r in self.all_candidates(key)}, {('two.md', 'three')})

    def test_new_guide_note_lists_only_allowed_notes(self):
        self.write('반/a.md', '# 가\n'); self.write('반/b.md', '---\n등급: 1\n---\n# 나\n'); self.write('반/c.md', '---\n등급: 3\n---\n# 다\n')
        key, preview = self.scan(parent_guidance=True)
        guide = [r for r in self.all_candidates(key) if r['new_file']]
        self.assertEqual(len(guide), 1); self.assertEqual(guide[0]['links'], ['반/a', '반/c'])
        self.assertIn(('안내.md', '반/b.md', 'TARGET_GRADE_1'), {(x['source'], x['target'], x['reason']) for x in preview['grade_excluded']})

    def test_apply_refused_after_folder_grade_changes(self):
        self.write('a.md', '# 공통\n'); self.write('b.md', '# 공통\n')
        key, preview = self.scan()
        body = {'preview_id': key, 'fingerprint': preview['fingerprint'], 'selected_ids': ['*']}
        review = n.review(self.app, body)
        g.save(self.app.root, self.source, 3)
        request = {**body, 'selection_fingerprint': review['selection_fingerprint'], 'output_root': str(self.output), 'confirm_references': True}
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_GRADES_CHANGED'): s.operation(self.app, 'notes/structure-start-apply', request)
        # Back to the scanned grades, the same preview applies.
        g.save(self.app.root, self.source, None)
        with patch.object(s, 'launch', side_effect=lambda app, key: s.status(app, key)):
            s.operation(self.app, 'notes/structure-start-apply', request)

    def test_scan_without_grade_tables_cannot_be_applied(self):
        self.write('a.md', '# 공통\n'); self.write('b.md', '# 공통\n')
        key, preview = self.scan()
        record = json.loads(n.read_file(s.folder_for(self.app, key), 'preview.json', 1024 * 1024))
        with s.db(s.folder_for(self.app, key)) as c: c.execute("DELETE FROM meta WHERE key='folder_grades'")
        with self.assertRaisesRegex(ValueError, 'GRADES_CHANGED|GRADES_RESCAN_REQUIRED'): s.grades_current(self.app, s.folder_for(self.app, key), record)

    def test_folder_grade_api_reads_and_saves_app_state_only(self):
        (self.source / '상담').mkdir(); (self.source / '수업').mkdir(); (self.source / '.hidden').mkdir()
        before = sorted(p.name for p in self.source.rglob('*'))
        saved = w.workspace_tools_operation(self.app, 'grades/folders-save', {'path': str(self.source / '상담'), 'grade': 1})
        self.assertEqual((saved['grade'], saved['effective']), (1, 1))
        view = w.workspace_tools_operation(self.app, 'grades/folders', {'path': str(self.source)})
        self.assertEqual((view['grade'], view['effective'], view['source']), (None, 2, 'default'))
        self.assertEqual([(x['name'], x['grade'], x['effective']) for x in view['subfolders']], [('상담', 1, 1), ('수업', None, 2)])
        self.assertEqual(sorted(p.name for p in self.source.rglob('*')), before, 'nothing written into the user folder')
        with self.assertRaises(ValueError): w.workspace_tools_operation(self.app, 'grades/folders-save', {'path': str(self.source), 'grade': 4})
        with self.assertRaises(ValueError): w.workspace_tools_operation(self.app, 'grades/folders-save', {'path': '/etc', 'grade': 3})

    def test_old_request_text_action_is_gone_and_local_analysis_stays(self):
        g.save(self.app.root, self.source / '수업', 3)
        self.write('수업/단원.md', '# 단원\n[[상담기록]] [[원본]]\n'); self.write('상담기록.md', '# 상담\n'); self.write('원본.md', '---\n등급: 1\n---\n# 원본\n')
        # The request text now comes from a scan (structure_ai, test_structure_ai.py); this older action no longer exists.
        with self.assertRaisesRegex(ValueError, 'WORKSPACE_ACTION_INVALID'):
            w.workspace_tools_operation(self.app, 'structure/prompt', {'root': str(self.source), 'mode': 'ai'})
        self.assertEqual(len(w.workspace_tools_operation(self.app, 'structure/analyze', {'root': str(self.source)})['documents']), 3)

    def test_legacy_structure_preview_follows_the_same_rules(self):
        self.write('two.md', '# 진로\n'); self.write('three.md', '---\n등급: 3\n---\n# 진로\n'); self.write('secret.md', '---\n등급: 1\n---\n# 진로\n')
        value = w.workspace_tools_operation(self.app, 'notes/structure-preview', {'root': str(self.source)})
        self.assertEqual({(c['path'], c['related_path']) for c in value['candidates']}, {('two.md', 'three.md')})

    def test_three_thousand_notes(self):
        g.save(self.app.root, self.source / 'f00', 1); g.save(self.app.root, self.source / 'f01', 3)
        for i in range(3000):
            front = '---\n등급: 3\n---\n' if i % 7 == 0 else ''
            self.write(f'f{i % 30:02}/n{i:04}.md', front + f'# 주제 {i % 7}\n본문 {i}\n')
        started = time.monotonic(); key, preview = self.scan(); elapsed = time.monotonic() - started
        self.assertEqual(sum(preview['grade_counts'].values()), 3000)
        self.assertEqual(preview['grade_counts']['1'], 85)  # f00's 100 notes minus 15 with 3등급 front matter
        # Grade lookups for 3,000 notes against many folder settings are well under a second.
        folders = {str(self.source / f'f{i:02}' / f'sub{j}'): 1 + j % 3 for i in range(30) for j in range(30)}
        started = time.monotonic()
        for i in range(3000): g.effective(folders, str(self.source / f'f{i % 30:02}' / f'n{i:04}.md'))
        self.assertLess(time.monotonic() - started, .5)
        self.assertLess(elapsed, 120, 'scan of 3,000 notes')
        # Status stays light: a ready status reads stored counts, it does not read any note again.
        with patch.object(g, 'read_head', side_effect=AssertionError('note read during status')):
            started = time.monotonic(); s.status(self.app, key)
            self.assertLess(time.monotonic() - started, 2)


if __name__ == '__main__':
    unittest.main()
