"""가명으로 바꾸기: a listed person is written as 학생A wherever they stand (김하나, 김 하나, 하나야), the same one in
every later preview; the table of who is whom stays on this Mac. Synthetic names and notes only."""
from pathlib import Path
import unicodedata
import unittest

import test_note_operations as fixtures
from omniforge import markdown_batch as mb
from omniforge.markdown_privacy import PrivacyError

PRACTICE = Path(__file__).resolve().parents[1] / 'docs/practice/name-alias/연습-가명'


def rule(names, variants=True, style='alias'):
    return [{'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': style, 'names': names, **({'variants': True} if variants else {})}]


class RuleTests(unittest.TestCase):
    def test_the_labels_run_a_to_z_and_then_aa(self):
        self.assertEqual([mb.alias_label(i) for i in (0, 1, 25, 26, 27, 701, 702)], ['학생A', '학생B', '학생Z', '학생AA', '학생AB', '학생ZZ', '학생AAA'])
        for index in (0, 25, 26, 701, 702, 20000): self.assertEqual(mb._alias_index(mb.alias_label(index)), index)
        self.assertEqual((mb._alias_index('반장'), mb._alias_index('학생a'), mb._alias_index('학생')), (-1, -1, -1))

    def test_only_names_the_user_gave_take_a_pseudonym_and_who_is_whom_never_comes_from_a_request(self):
        self.assertEqual(mb._rules(rule(['김하나']))[0]['mask_style'], 'alias')
        self.assertEqual(mb._rules([{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '김하나', 'mask_style': 'alias'}])[0]['mask_style'], 'alias')
        for kind in ('name', 'phone', 'school', 'phrase', 'secret', 'email'):
            bad = {'mode': 'mask', 'pattern_kind': kind, 'needle': '', 'mask_style': 'alias', **({'names': ['가온']} if kind in ('school', 'phrase') else {})}
            with self.assertRaisesRegex(PrivacyError, 'MASK_RULE_INVALID', msg=kind): mb._rules([bad])
        for extra in ({'aliases': {'김하나': '반장'}}, {'aliases': {}}, {'alias_given': {'하나': '반장'}}):
            for style in ('alias', 'middle'):
                with self.assertRaisesRegex(PrivacyError, 'MASK_RULE_INVALID', msg=extra): mb._rules([{**rule(['김하나'], style=style)[0], **extra}])

    def test_every_way_a_person_is_written_becomes_the_one_pseudonym(self):
        only = mb._alias_rules(mb._rules(rule(['김하나', '박서연', '남궁민수'])), {'김하나': '학생A', '박서연': '학생B', '남궁민수': '학생C'})[0]
        for text, want in (('김하나', '학생A'), ('김 하나', '학생A'), ('김  하나', '학생A'), ('하나', '학생A'), ('서연', '학생B'), ('남궁 민수', '학생C'), ('민수', '학생C')):
            self.assertEqual(mb._replacement(text, only), want, text)

    def test_a_given_name_two_people_share_is_hidden_and_names_neither(self):
        only = mb._alias_rules(mb._rules(rule(['김하나', '이하나', '박서연'])), {'김하나': '학생A', '이하나': '학생B', '박서연': '학생C'})[0]
        self.assertEqual(only['alias_given'], {'서연': '학생C'})
        self.assertEqual((mb._replacement('하나', only), mb._replacement('김하나', only), mb._replacement('이 하나', only)), ('하○', '학생A', '학생B'))

    def test_without_its_pseudonyms_a_rule_hides_the_name_and_never_shows_it(self):
        """A saved set applied with no preview (변환하면서 가리기) has no table to read."""
        only = mb._rules(rule(['김하나']))[0]
        self.assertEqual((mb._replacement('김하나', only), mb._replacement('김 하나', only), mb._replacement('하나', only)), ('김○○', '김 ○○', '하○'))
        text, hits = mb.apply_mask_rules('김하나 학생과 박서연 학생', rule(['김하나', '박서연'], variants=False))
        self.assertEqual((text, sum(hits.values()) if isinstance(hits, dict) else hits), ('김○○ 학생과 박○○ 학생', 2))
        partly = mb._alias_rules(mb._rules(rule(['김하나', '박서연'])), {'김하나': '학생A'})[0]
        self.assertEqual((mb._replacement('박서연', partly), mb._replacement('서연', partly)), ('박○○', '서○'))

    def test_what_may_stand_as_a_pseudonym(self):
        names = ['김하나', '박서연']
        for alias in ('반장', '학생A', 'Student 1', '민들레', '1번'): self.assertEqual(mb.alias_error(alias, names, {'학생B'}), '', alias)
        for alias in ('', ' ', ' 반장', '반장 ', 'a/b', 'a\\b', 'a:b', 'a*b', 'a?b', 'a"b', 'a<b', 'a>b', 'a|b', '[반장]', '#반장', '반^장', '반\n장', '반\t장', '.반장', '반○장', '가' * 22, '반`장', '반$장', '반\u200b장', '반\u202e장', '반\u2028장', 7, None):
            self.assertEqual(mb.alias_error(alias, names, set()), 'NAME_ALIAS_INVALID', repr(alias))
        self.assertEqual(mb.alias_error('학생B', names, {'학생B'}), 'NAME_ALIAS_TAKEN')
        for alias in ('김하나', '우리 김하나', '하나', '하나짱', '서연이', '박서연'): self.assertEqual(mb.alias_error(alias, names, set()), 'NAME_ALIAS_HOLDS_NAME', alias)

    def test_a_receipt_and_a_saved_set_carry_the_shape_and_nobody(self):
        rules = mb._alias_rules(mb._rules(rule(['김하나'])), {'김하나': '학생A'})
        self.assertEqual(mb._manifest_rules(rules), [{'mode': 'mask', 'operation': 'mask', 'pattern_kind': 'name_list', 'mask_style': 'alias'}])
        self.assertNotIn('aliases', mb._rules(rule(['김하나']))[0])

    def test_the_step_remembers_the_shape(self):
        value = {'types': ['name_list'], 'literal': '', 'schools': '', 'nameStyle': 'alias', 'maskStyle': 'type', 'maskAll': False, 'protect': True, 'names': ['김하나']}
        self.assertEqual(mb._view_settings('mask', value)['nameStyle'], 'alias')
        with self.assertRaisesRegex(PrivacyError, 'VIEW_INVALID'): mb._view_settings('mask', {**value, 'maskStyle': 'alias'})

    def test_two_masks_on_one_place_keep_the_pseudonym_and_a_partly_covered_one_is_hidden_whole(self):
        rules = [dict(rule(['김하나'])[0], operation='mask'), {'operation': 'mask', 'mode': 'mask', 'pattern_kind': 'literal', 'mask_style': 'alias'}]
        same = [dict(start=0, end=3, rule=0, replacement='학생A'), dict(start=0, end=3, rule=1, replacement='학생A')]
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(same, rules)], ['학생A'])
        partly = [dict(start=0, end=3, rule=0, replacement='학생A'), dict(start=2, end=5, rule=1, replacement='학생B')]
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(partly, rules)], ['(가림)'])
        two = [dict(start=0, end=3, rule=0, replacement='학생A'), dict(start=0, end=3, rule=1, replacement='학생B')]
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(two, rules)], ['(가림)'], 'two people on one place: neither')

    def test_the_automatic_search_on_the_same_place_does_not_take_the_pseudonym_away(self):
        rules = [{'operation': 'mask', 'mode': 'mask', 'pattern_kind': 'name', 'mask_style': 'middle'}, dict(rule(['김하나'])[0], operation='mask')]
        both = [dict(start=0, end=3, rule=0, replacement='김○나'), dict(start=0, end=3, rule=1, replacement='학생A')]
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(both, rules)], ['학생A'])
        wider = [dict(start=0, end=4, rule=0, replacement='김○○나'), dict(start=0, end=3, rule=1, replacement='학생A')]
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(wider, rules)], ['(가림)'], 'a tail the pseudonym does not cover is never left')

    def test_the_fallback_mask_merges_like_any_character_mask(self):
        """With no pseudonym the place shows 김○○; another mask on it must still give the full marker."""
        text, _ = mb.apply_mask_rules('김하나 학생', rule(['김하나'], variants=False) + [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '김하나', 'mask_style': 'all'}])
        self.assertEqual(text, '(가림) 학생')

    def test_a_given_name_is_one_persons_only_when_no_other_rule_knows_a_second(self):
        rules = mb._rules(rule(['김하나', '박서연']) + [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '이하나', 'mask_style': 'alias'}])
        listed = mb._alias_rules(rules, {'김하나': '학생A', '박서연': '학생B', '이하나': '학생C'})[0]
        self.assertEqual(listed['alias_given'], {'서연': '학생B'}); self.assertEqual(mb._replacement('하나', listed), '하○')

    def test_a_typed_name_that_takes_a_pseudonym_is_one_plain_line(self):
        for needle in ('가' * 100, '김하나\n', '김\t하나', ' ', '\u3000', '\xa0', 7, None):
            with self.assertRaisesRegex(PrivacyError, 'MASK_RULE_INVALID', msg=needle): mb._rules([{'mode': 'mask', 'pattern_kind': 'literal', 'needle': needle, 'mask_style': 'alias'}])


class TableTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call

    def job(self, rules):
        return fixtures.NotesTests.batch(self, rules)

    def table(self):
        return {a['name']: a['alias'] for a in self.app.markdown_batch.name_alias('list')['aliases']}

    def replaced(self, job):
        with self.app.markdown_batch._db() as db:
            return sorted({(r['text'], r['replacement']) for r in db.execute('SELECT text,replacement FROM matches WHERE job=? AND hard=0', (job,))})

    def targets(self, job, **options):
        return {c['path']: c for c in self.call('rename-preview', job_id=job, include_body=True, include_filenames=True, **options)['candidates']}

    def saved(self, job):
        preview = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)
        ids, review = fixtures.NotesTests.review(self, preview)
        return Path(fixtures.NotesTests.apply(self, preview, ids, review)['output_root'])

    def test_the_practice_folder_shows_what_its_guide_says(self):
        """docs/practice/name-alias: what 연습-가명-따라하기.md promises."""
        for path in sorted(PRACTICE.glob('*.md')): self.write(path.name, path.read_bytes())
        manager = self.app.markdown_batch
        first = self.job([{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}])
        sure = sorted(g['name'] for g in manager.name_groups(first)['groups'] if g['tier'] == 'sure')
        self.assertEqual(sure, ['김하나', '박서연', '이도윤'], 'step 4: three names are ticked')
        self.assertEqual(self.table(), {}, 'names the app only guessed take no pseudonym')
        job = self.job(rule(sure))
        self.assertEqual(self.table(), {'김하나': '학생A', '박서연': '학생B', '이도윤': '학생C'})
        self.assertEqual(sorted((v['kind'], v['text'], v['places'], v['included']) for v in manager.name_variants(job)['variants']),
                         [('v_call', '서연', 1, 1), ('v_call', '하나', 2, 2), ('v_given', '도윤', 1, 1), ('v_given', '서연', 1, 1), ('v_spaced', '김 하나', 1, 1)])
        self.assertEqual(self.targets(job)['김하나 상담.md']['target'], '학생A 상담.md')
        out = self.saved(job)
        self.assertEqual(sorted(p.name for p in out.rglob('*.md')), ['명렬표.md', '학급일지.md', '학생A 상담.md'])
        talk = (out / '학생A 상담.md').read_text(encoding='utf-8'); diary = (out / '학급일지.md').read_text(encoding='utf-8')
        for line in ('이름: 학생A', '학생A 학생과 상담했다. 학생A는 발표를 걱정했다.', '"학생A야, 천천히 해도 돼." 하고 말해 주었다.', '학생A 어머니와 통화함.'): self.assertIn(line, talk)
        for line in ('학생B 학생이 전입했다. 학생B는 학생C 옆자리에 앉았다.', '학생C는 학생B에게 교실을 안내했다.', '점심에는 학생A, 학생B, 학생C가 같이 먹었다.', '상담 내용은 [[학생A 상담]]에 적었다.'):
            self.assertIn(line, diary)
        self.assertIn('| 1 | 학생A | 발표 |', (out / '명렬표.md').read_text(encoding='utf-8'))
        # Nothing in the result folder says who is who: no real name, in a file or in a file's name.
        for path in out.rglob('*'):
            held = unicodedata.normalize('NFC', path.name) + (unicodedata.normalize('NFC', path.read_bytes().decode('utf-8', 'replace')) if path.is_file() else '')
            for name in ('김하나', '박서연', '이도윤', '하나', '서연', '도윤'): self.assertNotIn(name, held, path.name)
        again = self.job(rule(['이도윤', '김하나', '박서연']))
        self.assertIn(('김하나', '학생A'), self.replaced(again), 'the last step: the same person, the same pseudonym')
        self.assertEqual(self.table(), {'김하나': '학생A', '박서연': '학생B', '이도윤': '학생C'})
        self.assertEqual(manager.name_alias('clear'), {'aliases': [], 'total': 0})

    def test_a_person_keeps_the_pseudonym_and_a_new_person_takes_the_next_one(self):
        self.write('a.md', '김하나 박서연 이도윤 최민준\n'); manager = self.app.markdown_batch
        self.job(rule(['김하나', '박서연'], variants=False))
        job = self.job(rule(['이도윤', '박서연', '김하나'], variants=False))
        self.assertEqual(self.table(), {'김하나': '학생A', '박서연': '학생B', '이도윤': '학생C'})
        self.assertEqual(self.replaced(job), [('김하나', '학생A'), ('박서연', '학생B'), ('이도윤', '학생C')])
        # A forgotten person's pseudonym is not handed to the next person; an emptied table starts over.
        manager.name_alias('remove', '박서연'); self.job(rule(['최민준'], variants=False))
        self.assertEqual(self.table(), {'김하나': '학생A', '이도윤': '학생C', '최민준': '학생D'})
        manager.name_alias('set', '최민준', '학생AB'); self.job(rule(['박서연'], variants=False))
        self.assertEqual(self.table()['박서연'], '학생AC')
        manager.name_alias('clear'); self.job(rule(['최민준'], variants=False))
        self.assertEqual(self.table(), {'최민준': '학생A'})

    def test_a_preview_keeps_the_pseudonyms_it_was_made_with(self):
        self.write('김하나 상담.md', '김하나 학생.\n'); manager = self.app.markdown_batch
        job = self.job(rule(['김하나'])); before = manager.status(job)['fingerprint']
        self.assertEqual(manager.dispatch('name-alias', {'action': 'set', 'name': '김하나', 'alias': '반장'})['aliases'], [{'name': '김하나', 'alias': '반장'}])
        self.assertEqual(self.targets(job)['김하나 상담.md']['target'], '학생A 상담.md', 'the body of this preview says 학생A, so its file name does too')
        self.assertEqual(manager.status(job)['fingerprint'], before)
        manager.name_alias('clear')
        self.assertEqual((self.saved(job) / '학생A 상담.md').read_text(encoding='utf-8'), '학생A 학생.\n')
        later = self.job(rule(['김하나']))
        self.assertEqual(self.table(), {'김하나': '학생A'}); self.assertEqual(self.targets(later)['김하나 상담.md']['target'], '학생A 상담.md')
        manager.name_alias('set', '김하나', '반장'); newest = self.job(rule(['김하나']))
        self.assertEqual(self.targets(newest)['김하나 상담.md']['target'], '반장 상담.md'); self.assertEqual(self.replaced(newest), [('김하나', '반장')])

    def test_a_name_typed_by_hand_takes_a_pseudonym_too(self):
        self.write('a.md', 'Kim Hana 와 김하나, Kim  Hana\n'); manager = self.app.markdown_batch
        typed = [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': 'Kim Hana', 'mask_style': 'alias', 'ignore_whitespace': True},
                 {'mode': 'mask', 'pattern_kind': 'literal', 'needle': '김하나', 'mask_style': 'alias'}]
        job = self.job(typed)
        self.assertEqual(self.table(), {'Kim Hana': '학생A', '김하나': '학생B'})
        self.assertEqual(self.replaced(job), [('Kim  Hana', '학생A'), ('Kim Hana', '학생A'), ('김하나', '학생B')])

    def test_a_shared_given_name_is_hidden_in_the_body_and_in_a_file_name(self):
        self.write('도윤 상담.md', '김도윤과 이도윤. 도윤아, 이리 와.\n')
        job = self.job(rule(['김도윤', '이도윤']))
        self.assertEqual(self.replaced(job), [('김도윤', '학생A와'), ('도윤', '도○'), ('이도윤', '학생B')])  # 김도윤과 → 학생A와; a hidden 도○ keeps its 아
        self.assertEqual(self.targets(job)['도윤 상담.md']['target'], '도○ 상담.md')

    def test_two_notes_that_would_take_one_name_are_held(self):
        self.write('김하나 상담.md', '김하나 학생.\n'); self.write('하나 상담.md', '김하나 학생. 하나는 왔다.\n'); manager = self.app.markdown_batch
        job = self.job(rule(['김하나'])); manager.name_variant_pick(job, 'v_given', '하나', True)
        found = self.targets(job)
        self.assertEqual({path: (c['target'], c.get('blocked'), c.get('reason')) for path, c in found.items()},
                         {'김하나 상담.md': ('학생A 상담.md', True, 'NAME_COLLISION'), '하나 상담.md': ('학생A 상담.md', True, 'NAME_COLLISION')})

    def test_folders_and_attachments_take_the_pseudonym(self):
        self.write('김하나/상담.md', '김하나 학생. ![[김하나 사진.png]]\n'); self.write('김하나/김하나 사진.png', b'\x89PNG')
        job = self.job(rule(['김하나']))
        preview = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True, include_folders=True, include_attachments=True)
        said = ' '.join(str(v) for c in preview['candidates'] for v in c.values()) + str(preview.get('attachments', ''))
        self.assertIn('학생A', said); self.assertNotIn('김○', said)

    def test_the_table_is_asked_for_with_care(self):
        manager = self.app.markdown_batch; self.write('a.md', '김하나 박서연\n'); self.job(rule(['김하나', '박서연']))
        for body in ({'action': 'drop'}, {'action': 'list', 'name': '김하나'}, {'action': 'clear', 'alias': '반장'}, {'action': 'set', 'name': '김하나'},
                     {'action': 'set', 'alias': '반장'}, {'action': 'remove'}, {'action': 'remove', 'name': '김하나', 'alias': '반장'}, {'action': 'remove', 'name': ' '},
                     {'action': 'remove', 'name': 7}, {'action': 'set', 'name': '김하나', 'alias': 7}, {'action': 'set', 'name': '가' * 400, 'alias': '반장'}, {}):
            with self.assertRaisesRegex(PrivacyError, 'REQUEST_INVALID', msg=body): manager.dispatch('name-alias', body)
        for name, alias, code in (('최민준', '반장', 'NAME_ALIAS_NOT_FOUND'), ('김하나', '학생B', 'NAME_ALIAS_TAKEN'), ('김하나', '서연', 'NAME_ALIAS_HOLDS_NAME'),
                                  ('김하나', '김하나', 'NAME_ALIAS_HOLDS_NAME'), ('김하나', 'a/b', 'NAME_ALIAS_INVALID'), ('김하나', '', 'NAME_ALIAS_INVALID')):
            with self.assertRaisesRegex(PrivacyError, code, msg=alias): manager.name_alias('set', name, alias)
        with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_NOT_FOUND'): manager.name_alias('remove', '최민준')
        self.assertEqual(self.table(), {'김하나': '학생A', '박서연': '학생B'}, 'a refused change leaves the table as it was')
        self.assertEqual(manager.name_alias('set', ' 김하나 ', ' 학생A ')['aliases'][0], {'name': '김하나', 'alias': '학생A'}, 'writing the same one again is no clash')

    def test_a_table_that_is_full_refuses_the_preview_and_adds_nobody(self):
        self.write('a.md', '김하나\n'); manager = self.app.markdown_batch; limit = mb.NAME_ALIAS_LIMIT
        try:
            mb.NAME_ALIAS_LIMIT = 2; self.job(rule(['김하나', '박서연'], variants=False))
            scope = manager.open(str(self.source), True)
            with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_LIMIT'): manager.preview(scope['id'], {'all': True}, rule(['김하나', '최민준'], variants=False))
            self.assertEqual(self.table(), {'김하나': '학생A', '박서연': '학생B'})
        finally: mb.NAME_ALIAS_LIMIT = limit

    def test_a_name_that_looks_like_a_label_is_never_inside_someone_elses(self):
        self.write('a.md', '학생A 학생 김하나\n')
        self.job(rule(['학생A', '김하나'], variants=False))
        table = self.table()
        self.assertNotIn('학생A', (table['학생A'], table['김하나'])); self.assertEqual(len(set(table.values())), 2)


    def test_a_name_no_label_can_avoid_is_refused_and_nothing_hangs(self):
        self.write('a.md', '학생 김학생 김하나\n'); manager = self.app.markdown_batch; scope = manager.open(str(self.source), True)
        for names in (['학생'], ['김하나', '학생'], ['김학생']):
            with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_NO_LABEL', msg=names): manager.preview(scope['id'], {'all': True}, rule(names, variants=False))
        with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_NO_LABEL'):
            manager.preview(scope['id'], {'all': True}, [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '학생', 'mask_style': 'alias'}])
        self.assertEqual(self.table(), {}, 'a refused preview adds nobody')
        self.job(rule(['김하나'], variants=False)); manager.name_alias('set', '김하나', '학생' + 'Z' * 58)
        with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_NO_LABEL'): manager.preview(scope['id'], {'all': True}, rule(['박서연'], variants=False))
        manager.name_alias('set', '김하나', '반장'); self.job(rule(['박서연'], variants=False))
        self.assertEqual(self.table()['박서연'], '학생B')

    def test_a_name_like_a_label_only_blocks_the_labels_that_hold_it(self):
        self.write('a.md', '학생B 김하나 박서연\n')
        self.job(rule(['학생B', '김하나', '박서연'], variants=False))
        self.assertEqual(self.table(), {'학생B': '학생A', '김하나': '학생C', '박서연': '학생D'})

    def test_a_pseudonym_written_by_hand_never_meets_the_real_name_of_a_later_person(self):
        self.write('a.md', '박서연 과 김하나\n'); manager = self.app.markdown_batch; scope = manager.open(str(self.source), True)
        self.job(rule(['박서연'], variants=False))
        for written in ('김하나', '하나', '우리 하나'):
            manager.name_alias('set', '박서연', written)
            with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_CLASH', msg=written): manager.preview(scope['id'], {'all': True}, rule(['박서연', '김하나'], variants=False))
            self.assertEqual(self.table(), {'박서연': written})
        manager.name_alias('set', '박서연', '반장'); job = self.job(rule(['박서연', '김하나'], variants=False))
        self.assertEqual(self.replaced(job), [('김하나', '학생B'), ('박서연', '반장')])

    def test_a_later_person_called_like_a_label_in_use_is_refused(self):
        self.write('a.md', '김하나 박서연 이도윤 학생C\n'); manager = self.app.markdown_batch; scope = manager.open(str(self.source), True)
        self.job(rule(['김하나', '박서연', '이도윤'], variants=False))
        for name in ('학생C', '생A'):
            with self.assertRaisesRegex(PrivacyError, 'NAME_ALIAS_CLASH', msg=name): manager.preview(scope['id'], {'all': True}, rule([name], variants=False))
        self.assertEqual(len(self.table()), 3)
        with manager._db() as db: self.assertEqual(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0], 1, 'a refused preview leaves no job')

    def test_the_label_of_a_forgotten_person_is_never_handed_on(self):
        self.write('a.md', '김하나 박서연 이도윤 최민준\n'); manager = self.app.markdown_batch
        self.job(rule(['김하나', '박서연', '이도윤'], variants=False)); manager.name_alias('remove', '이도윤')
        self.job(rule(['최민준'], variants=False)); self.assertEqual(self.table()['최민준'], '학생D')
        self.job(rule(['이도윤'], variants=False)); self.assertEqual(self.table()['이도윤'], '학생E', 'the same person, forgotten, comes back as someone new')

    def test_the_search_and_the_list_together_still_name_the_listed_person(self):
        for path in sorted(PRACTICE.glob('*.md')): self.write(path.name, path.read_bytes())
        job = self.job([{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}] + rule(['김하나', '박서연', '이도윤']))
        out = self.saved(job); held = ''.join(p.read_text(encoding='utf-8') for p in out.rglob('*.md'))
        self.assertIn('| 1 | 학생A | 발표 |', held); self.assertIn('이름: 학생A', held); self.assertIn('학생B 학생이 전입했다.', held)
        self.assertNotIn('(가림)', held); self.assertNotIn('○', held)

    def test_a_typed_name_is_kept_as_typed_without_its_edges(self):
        self.write('a.md', '오늘 김하나 왔다\n'); manager = self.app.markdown_batch
        job = self.job([{'mode': 'mask', 'pattern_kind': 'literal', 'needle': ' 김하나 ', 'mask_style': 'alias'}])
        self.assertEqual(self.table(), {'김하나': '학생A'}); self.assertEqual(self.replaced(job), [(' 김하나 ', '학생A')])
        self.assertEqual(manager.name_alias('remove', '김하나'), {'aliases': [], 'total': 0})


class ParticleTests(unittest.TestCase):
    """빌드 124: the particle after a pseudonym follows the pseudonym (서연이는 → 학생B는), and only there."""
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    job = TableTests.job
    saved = TableTests.saved

    def named(self, **aliases):
        manager = self.app.markdown_batch
        for name, alias in aliases.items(): manager.name_alias('set', name, alias)

    def body(self, text, names, **options):
        self.write('a.md', text)
        return (self.saved(self.job(rule(names, **options))) / 'a.md').read_text(encoding='utf-8')

    def test_how_a_pseudonym_ends_when_read_aloud(self):
        for word, want in (('학생A', 0), ('학생L', 2), ('학생M', 1), ('학생N', 1), ('학생R', 2), ('학생AB', 0), ('학생AL', 2), ('민준', 1), ('하늘', 2), ('반장', 1), ('민들레', 0),
                           ('1번', 1), ('학생1', 2), ('학생2', 0), ('학생3', 1), ('학생10', 1), ('학생7', 2), ('Tom', None), ('KIM', None), ('학생a', None), ('학생①', None), ('학생!', None)):
            self.assertEqual(mb._ending(word), want, word)

    def test_each_pair_after_a_final_consonant_and_after_a_vowel(self):
        fit = lambda tail, name, alias, why='': (lambda f: f and f[1])(mb._josa(name + tail + ' 끝', len(name), name, alias, why))
        for tail, want in (('은', '는'), ('이', '가'), ('을', '를'), ('과', '와'), ('으로', '로'), ('아', '야'), ('이랑', '랑'), ('이는', '는'), ('이가', '가'), ('이를', '를'), ('이와', '와'), ('이도', '도'), ('이한테', '한테'), ('이야', '야')):
            self.assertEqual(fit(tail, '박서연', '학생A'), want, tail)
        for tail, want in (('는', '은'), ('가', '이'), ('를', '을'), ('와', '과'), ('로', '으로'), ('랑', '이랑'), ('야', '이야')):
            self.assertEqual(fit(tail, '김하나', '민준'), want, tail)
        self.assertEqual((fit('야', '하나', '민준', 'v_call'), fit('로', '김하나', '하늘'), fit('로', '김하나', '학생L'), fit('으로', '박서연', '학생L'), fit('로', '강하늘', '민준')), ('아', None, None, '로', '으로'))
        # 서연이 alone: the subject, or 서연이 어머니. The 이 goes; it is never made 가.
        self.assertEqual((fit('이', '서연', '학생A', 'v_given'), fit('이', '서연', '학생A', 'v_call'), fit('이', '서연', '학생A')), ('', '', ''))
        # Nothing to do: the same ending, a particle that is the same after both, an ending nobody can tell.
        for tail, name, alias in (('은', '박서연', '민준'), ('는', '김하나', '학생A'), ('에게', '박서연', '학생A'), ('도', '김하나', '민준'), ('의', '박서연', '학생A'), ('은', '박서연', 'Tom'), ('는', '김하나', 'KIM')):
            self.assertIsNone(fit(tail, name, alias), (tail, name, alias))

    def test_only_a_particle_that_ends_its_word_is_taken(self):
        fit = lambda rest, name='박서연', alias='학생A': mb._josa(name + rest, len(name), name, alias, '')
        for rest in ('은행에 갔다', '이라는 학생', '은1', '은_', '이었다', '을지로', '아버지', '', ' 은', '님은', '은은은은'): self.assertIsNone(fit(rest), rest)
        for rest in ('은', '은.', '은,', '은 ', '은\n', '은)', '은"', '은…'): self.assertEqual(fit(rest), (4, '는'), rest)

    def test_a_saved_note_reads_right_and_an_unticked_place_is_as_it_was(self):
        text = '박서연은 왔다. 서연이는 웃었다. 서연아, 이리 와. 박서연이 말했다. 서연이 어머니와 통화함. 박서연과 김하나를 불렀다. 박서연으로 정했다.\n'
        self.assertEqual(self.body(text, ['박서연', '김하나']),
                         '학생A는 왔다. 학생A는 웃었다. 학생A야, 이리 와. 학생A가 말했다. 학생A 어머니와 통화함. 학생A와 학생B를 불렀다. 학생A로 정했다.\n')
        job = self.job(rule(['박서연', '김하나']))
        manager = self.app.markdown_batch
        with manager._db() as db:
            rows = [dict(r) for r in db.execute('SELECT id,text,replacement,tail,start,end,before_text,after_text,snippet_match_offset,snippet_match_length FROM matches WHERE job=? ORDER BY start', (job,))]
        first = rows[0]
        # The place holds name and particle; what is kept as the found text is the name alone (variants are grouped by it).
        self.assertEqual((first['text'], first['replacement'], first['tail'], first['end'] - first['start']), ('박서연', '학생A는', '은', len('박서연은'.encode())))
        self.assertEqual((first['before_text'][:10], first['after_text'][:10], first['snippet_match_length']), ('박서연은 왔다. 서', '학생A는 왔다. 서', 4))
        self.assertEqual([r['tail'] for r in rows], ['은', '이는', '아', '이', '이', '과', '', '으로'])       # 김하나를 already fits 학생B
        listed = {m['id']: m for m in manager.matches(job, 0, 50)['items']}
        self.assertEqual([listed[str(r['id'])]['particle_fitted'] for r in rows], [True, True, True, True, True, True, False, True])
        self.assertFalse(any(m['text_truncated'] for m in listed.values()))
        manager.exclude(job, [str(rows[0]['id']), str(rows[1]['id'])], True)
        self.assertTrue((self.saved(job) / 'a.md').read_text(encoding='utf-8').startswith('박서연은 왔다. 서연이는 웃었다. 학생A야,'))

    def test_a_pseudonym_with_a_final_consonant_and_one_nobody_can_read(self):
        self.write('a.md', '김하나는 왔다. 하나야, 이리 와. 김하나가 김하나를 불렀다. 박서연은 박서연이랑 갔다.\n')
        self.job(rule(['김하나', '박서연'])); self.named(김하나='민준', 박서연='Tom')
        self.assertEqual((self.saved(self.job(rule(['김하나', '박서연']))) / 'a.md').read_text(encoding='utf-8'),
                         '민준은 왔다. 민준아, 이리 와. 민준이 민준을 불렀다. Tom은 Tom이랑 갔다.\n')

    def test_a_link_code_and_the_other_ways_of_hiding_are_left_alone(self):
        text = '박서연은 [박서연은](https://example.invalid/a) `박서연은` 박서연은\n'
        self.assertEqual(self.body(text, ['박서연']).split(' ')[0], '학생A는')
        out = self.body(text, ['박서연'])
        self.assertIn('`박서연은`', out); self.assertIn('[박서연은](', out); self.assertTrue(out.endswith(' 학생A는\n'), out)
        for style, want in (('middle', '박○○은 왔다.\n'), ('all', None)):
            got = self.body('박서연은 왔다.\n', ['박서연'], style=style)
            self.assertTrue(got.endswith('은 왔다.\n') and '박서연' not in got, (style, got))

    def test_a_particle_another_rule_also_found_stays_as_written(self):
        self.write('a.md', '박서연은 왔다.\n')
        rules = [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '은 왔', 'mask_style': 'all'}] + rule(['박서연'])
        job = self.job(rules)
        with self.app.markdown_batch._db() as db:
            self.assertEqual([r['tail'] for r in db.execute("SELECT tail FROM matches WHERE job=? AND text='박서연'", (job,))], [''])
        self.assertNotIn('박서연', (self.saved(job) / 'a.md').read_text(encoding='utf-8'))

    def test_two_rules_on_one_name_keep_the_fitted_particle(self):
        self.write('a.md', '박서연은 왔다.\n')
        rules = rule(['박서연']) + [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '박서연', 'mask_style': 'alias'}, {'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}]
        self.assertEqual((self.saved(self.job(rules)) / 'a.md').read_text(encoding='utf-8'), '학생A는 왔다.\n')

    def test_where_places_meet_the_particle_follows_only_its_own_pseudonym(self):
        """The same results as before the particle was fitted, wherever the pseudonym does not win the place."""
        typed = lambda needle, style: {'mode': 'mask', 'pattern_kind': 'literal', 'needle': needle, 'mask_style': style}
        self.write('a.md', '박서연은 왔다. 박서연을 불렀다.\n')
        self.job(rule(['박서연']) + [typed('서연', 'alias')])                      # 서연 is written down as someone else
        for rules, want in ((rule(['박서연']) + [typed('서연', 'alias')], '(가림)은 왔다. (가림)을 불렀다.\n'),       # two people on one place: the particle stays
                            ([typed('박서연', 'all')] + rule(['박서연']), '(가림)은 왔다. (가림)을 불렀다.\n'),         # the rule that hides it whole comes first
                            (rule(['박서연']) + [typed('박서연', 'all')], '학생A는 왔다. 학생A를 불렀다.\n'),           # the pseudonym comes first, with its particle
                            (rule(['박서연']) + [typed('은', 'all')], '(가림) 왔다. 학생A를 불렀다.\n'),                # a place found later on the particle: all hidden
                            ([typed('은', 'all')] + rule(['박서연']), '학생A(가림) 왔다. 학생A를 불렀다.\n')):          # a place already on the particle: not taken in
            got = (self.saved(self.job(rules)) / 'a.md').read_text(encoding='utf-8')
            self.assertEqual(got, want, rules); self.assertNotIn('서연', got, rules)

    def test_a_paused_preview_moved_to_new_bytes_keeps_the_name_as_the_found_text(self):
        from omniforge import batch_note_reconcile as reconcile
        new = '앞에 한 줄.\n박서연은 왔다.\n'.encode(); start = new.index('박서연'.encode()); end = start + len('박서연은'.encode())
        moved = reconcile.rebase_match({'replacement': '학생A는', 'tail': '은', 'text': '박서연'}, new, start, end, False)
        self.assertEqual((moved['text'], moved['tail'], moved['after_text'], moved['snippet_match_length']), ('박서연', '은', '앞에 한 줄.\n학생A는 왔다.\n', 4))

    def test_a_note_that_ends_on_the_particle(self):
        self.assertEqual(self.body('오늘의 발표자는 박서연은', ['박서연']), '오늘의 발표자는 학생A는')


if __name__ == '__main__':
    unittest.main()
