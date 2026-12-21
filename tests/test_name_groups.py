"""Name candidates as one line per distinct name: why each was found, how sure, and the words to skip next time.
Synthetic names and notes only."""
import time
import unicodedata
import unittest

import name_eval_corpus as corpus
import test_note_operations as fixtures
from omniforge import name_detection as nd, name_score
from omniforge.markdown_privacy import PrivacyError

NAME = [{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}]


class FindingsTests(unittest.TestCase):
    def reasons(self, text):
        return {text[a:b]: why for a, b, why in nd.name_findings(text)}

    def test_every_context_says_why(self):
        text = ('이름: 김가상\n박서연 학생이 왔다.\n담임 한지우\n오가상: 발표\n\n윤하늘\n\n'
                '| 번호 | 이름 | 비고 |\n| --- | --- | --- |\n| 1 | 탁보름 | 정다운 |\n')
        self.assertEqual(self.reasons(text), {'김가상': 'field', '박서연': 'honorific', '한지우': 'role', '오가상': 'label',
                                              '윤하늘': 'line', '탁보름': 'column', '정다운': 'cell'})
        for why in self.reasons(text).values(): self.assertIn(why, nd.REASONS)

    def test_a_span_found_two_ways_keeps_the_stronger_reason(self):
        self.assertEqual(self.reasons('이름: 김가상 학생\n'), {'김가상': 'field'})

    def test_on_the_synthetic_corpus_names_score_above_trap_words(self):
        """What the detector lets through, scored as one place in one note: names in a name column are sure;
        trap words that slip through an honorific never are by that one place."""
        names = corpus.names()[:300]
        table = ''.join('| 번호 | 이름 |\n| --- | --- |\n| 1 | %s |\n\n' % n for n in names if len(n) == 3)
        found = {table[a:b]: why for a, b, why in nd.name_findings(table)}
        self.assertGreater(len(found), 100); self.assertEqual(set(found.values()), {'column'})
        self.assertEqual({name_score.score(n, {'column': 1}, 1, 1)[1] for n in found}, {'sure'})
        traps = [w for w in sorted(name_score.COMMON)]
        prose = ''.join('%s 학생은 왔다.\n' % w for w in traps)
        slipped = {prose[a:b] for a, b, why in nd.name_findings(prose)}
        self.assertGreater(len(slipped), 50, 'the list is made of words the detector does let through')
        self.assertEqual({name_score.score(w, {'honorific': 9}, 9, 9)[1] for w in slipped}, {'check'})


class ScoreTests(unittest.TestCase):
    def test_strong_reasons_and_repeats_are_sure_and_everyday_words_never_are(self):
        self.assertEqual(name_score.score('김가상', {'column': 1}, 1, 1), (5, 'sure', False))
        self.assertEqual(name_score.score('탁보름', {'column': 1}, 1, 1), (4, 'sure', False))  # a name column is enough by itself
        self.assertEqual(name_score.score('김가상', {'honorific': 2, 'line': 1}, 3, 2), (5, 'sure', False))
        self.assertEqual(name_score.score('김가상', {'honorific': 1}, 1, 1)[1], 'check')  # once, one weak-ish cue
        self.assertEqual(name_score.score('김가상', {'line': 1}, 1, 1)[1], 'check')
        self.assertEqual(name_score.score('탁보름', {'column': 5}, 5, 1)[1], 'sure')  # a rare surname in a name column
        points, tier, common = name_score.score('조용한', {'honorific': 9, 'field': 1}, 10, 5)
        self.assertEqual((tier, common), ('check', True)); self.assertLess(points, 6)
        self.assertEqual(name_score.score('김가상', {}, 40, 9)[1], 'check')  # an older preview kept no reasons

    def test_the_everyday_list_is_three_syllable_words_and_no_synthetic_name(self):
        for word in name_score.COMMON: self.assertRegex(word, '^[가-힣]{3}$')
        self.assertGreater(len(name_score.COMMON), 100)
        for name in ('김가상', '박서연', '최예시', '윤하늘', '정다은', '이가은', '김지한'): self.assertNotIn(name, name_score.COMMON)


class GroupTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write

    def job(self, rules=NAME):
        return fixtures.NotesTests.batch(self, rules)

    def notes(self):
        self.write('노트/a.md', '이름: 김가상\n김가상 학생이 발표했다. 김가상 학생도 왔다. 성실한 학생은 드물다.\n본문 중간의 김가상은 단서가 없다.\n\n박서연\n')
        self.write('노트/b.md', '| 번호 | 이름 |\n| --- | --- |\n| 1 | 김가상 |\n| 2 | 탁보름 |\n')

    def test_one_line_per_name_with_places_notes_reasons_and_tier(self):
        self.notes(); manager = self.app.markdown_batch; job = self.job()
        before = manager.status(job)['fingerprint']
        value = manager.name_groups(job); groups = {g['name']: g for g in value['groups']}
        self.assertEqual(set(groups), {'김가상', '박서연', '탁보름', '성실한'})
        kim = groups['김가상']
        self.assertEqual((kim['places'], kim['notes'], kim['tier'], kim['common']), (4, 2, 'sure', False))
        self.assertEqual(kim['reasons'], {'field': 1, 'honorific': 2, 'column': 1})
        self.assertEqual((groups['탁보름']['reasons'], groups['탁보름']['tier']), ({'column': 1}, 'sure'))
        self.assertEqual((groups['박서연']['reasons'], groups['박서연']['tier']), ({'line': 1}, 'check'))
        self.assertEqual((groups['성실한']['tier'], groups['성실한']['common']), ('check', True))
        self.assertEqual([g['name'] for g in value['groups']][0], '김가상'); self.assertEqual([g['tier'] for g in value['groups']], sorted((g['tier'] for g in value['groups']), key=lambda t: t != 'sure'))
        self.assertEqual((value['total'], value['sure'], value['skipped']), (4, 2, []))
        self.assertEqual(manager.status(job)['fingerprint'], before, 'reading the groups changes nothing')

    def test_ticked_names_previewed_as_a_list_reach_every_place_and_nothing_else(self):
        self.notes(); manager = self.app.markdown_batch
        picked = [g['name'] for g in manager.name_groups(self.job())['groups'] if g['tier'] == 'sure']
        self.assertEqual(sorted(picked), ['김가상', '탁보름'])
        job = self.job([{'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': 'middle', 'names': picked}])
        texts = [unicodedata.normalize('NFC', m['text']) for m in manager.matches(job)['items']]
        self.assertEqual(texts.count('김가상'), 5, 'the place without a cue is found too')
        self.assertEqual(sorted(set(texts)), ['김가상', '탁보름'])
        self.assertEqual(manager.name_groups(job), {'groups': [], 'total': 0, 'sure': 0, 'skipped': []})  # no automatic search in this preview

    def test_a_preview_from_before_reasons_were_kept_still_groups(self):
        self.notes(); manager = self.app.markdown_batch; job = self.job()
        with manager._db() as db: db.execute("UPDATE matches SET reason=NULL WHERE job=?", (job,))
        groups = {g['name']: g for g in manager.name_groups(job)['groups']}
        self.assertEqual((groups['김가상']['places'], groups['김가상']['reasons'], groups['김가상']['tier']), (4, {}, 'check'))

    def test_only_a_ready_preview_is_grouped(self):
        self.notes(); manager = self.app.markdown_batch; job = self.job()
        with manager._db() as db: db.execute("UPDATE jobs SET state='stale' WHERE id=?", (job,))
        with self.assertRaisesRegex(PrivacyError, 'PREVIEW_NOT_READY'): manager.name_groups(job)
        with self.assertRaisesRegex(PrivacyError, 'JOB_NOT_FOUND'): manager.name_groups('없는작업')
        with self.assertRaisesRegex(PrivacyError, 'REQUEST_INVALID'): manager.dispatch('name-groups', {'job_id': job, 'extra': 1})

    def test_words_to_skip_are_remembered_on_this_mac_and_can_come_back(self):
        self.notes(); manager = self.app.markdown_batch; job = self.job()
        self.assertEqual(manager.dispatch('name-skip', {'action': 'list'}), {'skipped': []})
        self.assertEqual(manager.name_skip('add', ['성실한', ' 박서연 ', unicodedata.normalize('NFD', '성실한')]), {'skipped': ['박서연', '성실한']})
        value = manager.name_groups(job)
        self.assertEqual({g['name'] for g in value['groups'] if g['skipped']}, {'성실한', '박서연'})
        self.assertEqual([g['skipped'] for g in value['groups']], [False, False, True, True], 'skipped words sink to the end')
        self.assertEqual(value['skipped'], ['박서연', '성실한'])
        again = type(manager)(manager.root) if hasattr(manager, 'root') else manager  # a new start of the app reads the same file
        self.assertEqual(again.name_skip('list'), {'skipped': ['박서연', '성실한']})
        self.assertEqual(manager.name_skip('remove', ['박서연', '없던낱말']), {'skipped': ['성실한']})
        for bad in (('add', None), ('add', []), ('add', ['']), ('add', ['a\nb']), ('add', ['가' * 65]), ('add', [7]), ('add', ['가'] * 201), ('list', ['x']), ('drop', ['x'])):
            with self.assertRaisesRegex(PrivacyError, 'REQUEST_INVALID'): manager.name_skip(*bad)
        from unittest.mock import patch
        from omniforge import markdown_batch as mb
        with patch.object(mb, 'NAME_SKIP_LIMIT', 2):
            with self.assertRaisesRegex(PrivacyError, 'NAME_SKIP_LIMIT'): manager.name_skip('add', ['하나둘', '셋넷다'])
        self.assertEqual(manager.name_skip('list'), {'skipped': ['성실한']}, 'a refused addition adds nothing')

    def test_many_places_group_quickly(self):
        self.write('노트/큰.md', ''.join('가상%04d 메모\n김가상 학생 %d\n' % (i, i) for i in range(4000)))
        manager = self.app.markdown_batch; job = self.job()
        started = time.monotonic(); value = manager.name_groups(job); spent = time.monotonic() - started
        self.assertEqual((value['groups'][0]['name'], value['groups'][0]['places']), ('김가상', 4000)); self.assertLess(spent, 2.0)


if __name__ == '__main__':
    unittest.main()
