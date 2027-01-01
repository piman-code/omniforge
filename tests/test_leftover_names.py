"""빌드 124: before the save, the masked notes are read once more for names that were chosen and still stand.
Counts and note paths only; a name itself never travels. Synthetic names and notes only."""
import json
import unittest

import test_note_operations as fixtures
from omniforge import note_operations as ops


def names(listed, variants=False, style='middle'):
    return [{'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': style, 'names': listed, **({'variants': True} if variants else {})}]


def chosen(rules):
    """Rules as the preview hands them on (operation set, as mb._rules does)."""
    from omniforge import markdown_batch as mb
    return mb._rules(rules)


class CountTests(unittest.TestCase):
    def test_a_name_in_the_body_and_one_inside_a_link_or_code_are_counted_apart(self):
        rules = chosen(names(['김하나', '박서연']))
        text = '김하나는 왔다. [상담](김하나 상담.md)\n`박서연` 과 박서연\n```\n김하나\n```\n<span title="박서연">x</span>\n'
        self.assertEqual(ops.leftover_names(text, rules), (2, 4, 0, 0))
        self.assertEqual(ops.leftover_names('김○○ 학생과 박○○ 학생', rules), (0, 0, 0, 0))
        self.assertEqual(ops.leftover_names('', rules), (0, 0, 0, 0))

    def test_only_names_that_were_chosen_are_looked_for(self):
        """The automatic search is not run again, and other kinds of rule are not names."""
        auto = chosen([{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'},
                       {'mode': 'mask', 'pattern_kind': 'phone', 'needle': '', 'mask_style': 'all'}])
        self.assertEqual(ops.leftover_names('담임 김하나 선생님 010-1234-5678', auto), (0, 0, 0, 0))
        typed = chosen([{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '이도윤', 'mask_style': 'all'}])
        self.assertEqual(ops.leftover_names('이도윤, 이도윤', typed), (2, 0, 0, 0))

    def test_a_place_two_rules_both_find_counts_once(self):
        rules = chosen(names(['김하나']) + [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '김하나', 'mask_style': 'all'}])
        self.assertEqual(ops.leftover_names('김하나', rules), (1, 0, 0, 0))

    def test_front_matter_and_a_math_block_cannot_be_ticked_so_they_are_not_body(self):
        rules = chosen(names(['김하나']))
        self.assertEqual(ops.leftover_names('---\ntitle: 김하나\naliases: [김하나]\n---\n# 제목\n김하나 왔다\n\n$$\n김하나\n$$\n', rules), (1, 3, 0, 0))
        self.assertEqual(ops.leftover_names('본문\n---\n김하나\n---\n', rules), (1, 0, 0, 0), 'a rule further down is not front matter')

    def test_a_decomposed_spelling_is_still_the_name(self):
        import unicodedata
        self.assertEqual(ops.leftover_names(unicodedata.normalize('NFD', '김하나 왔다'), chosen(names(['김하나']))), (1, 0, 0, 0))


    def test_a_variant_nobody_ticked_is_told_apart_and_a_ticked_one_is_body(self):
        rules = chosen(names(['신예린', '김하나'], variants=True))
        text = '신 예린 학생. 하나의 방법. 신예린. `신 예린`'
        self.assertEqual(ops.leftover_names(text, rules), (1, 1, 1, 1), 'the one in code is counted with the protected places')
        ticked = [{**rules[0], 'variant_allow': [['v_spaced', '신 예린']]}]
        self.assertEqual(ops.leftover_names(text, ticked), (2, 1, 0, 1))
        typed = ticked + chosen([{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '하나', 'mask_style': 'all'}])
        self.assertEqual(ops.leftover_names('하나의 방법', typed), (1, 0, 0, 0), 'a place another rule chose is counted once')
        two = chosen(names(['신예린'], variants=True) + names(['박예린'], variants=True))
        self.assertEqual(ops.leftover_names('신 예린 왔다', two), (0, 0, 1, 0), 'one place, though 예린 is also 박예린 to the other list')
        off = chosen(names(['신예린']))
        self.assertEqual(ops.leftover_names('신○린 왔다. 신 예린 왔다. 예린이는 왔다.', off), (0, 0, 1, 1), 'counted though nobody asked for variants')


class PreviewTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call

    def job(self, rules):
        return fixtures.NotesTests.batch(self, rules)

    def test_nothing_is_left_when_every_place_is_masked(self):
        self.write('일지.md', '김하나 학생과 박서연 학생이 발표했다.\n')
        value = self.call('rename-preview', job_id=self.job(names(['김하나', '박서연'])), include_body=True, include_filenames=True)
        self.assertEqual(value['leftover_names'], {'ways': ['option'], 'body': 0, 'protected': 0, 'unticked_spaced': 0, 'unticked_short': 0, 'notes': 0, 'files': []})

    def test_an_unticked_place_and_a_link_target_are_told_by_count_and_note_only(self):
        self.write('일지.md', '김하나 학생이 발표했다. 김하나는 잘했다.\n')
        self.write('상담/기록.md', '박서연 [기록](박서연 기록.md)\n')
        self.write('빈.md', '아무 이름도 없다.\n')
        job = self.job(names(['김하나', '박서연']))
        manager = self.app.markdown_batch
        with manager._db() as db:
            row = db.execute("SELECT m.id FROM matches m JOIN documents d ON d.id=m.document WHERE m.job=? AND d.name='일지.md' AND m.hard=0 ORDER BY m.start LIMIT 1", (job,)).fetchone()
        manager.exclude(job, [str(row['id'])], True)               # the teacher unticks the first place
        value = self.call('rename-preview', job_id=job, include_body=True, include_filenames=False)
        left = value['leftover_names']
        self.assertEqual((left['body'], left['protected'], left['notes']), (1, 1, 1))
        # The read-only check before the save (what the step card shows) says the same without staging anything.
        self.assertEqual(self.call('attachment-check', job_id=job)['leftover_names'], left)
        self.assertEqual(sorted((f['path'], f['body'], f['protected']) for f in left['files']), [('상담/기록.md', 0, 1), ('일지.md', 1, 0)])
        held = json.dumps(left, ensure_ascii=False)
        for name in ('김하나', '하나', '서연'): self.assertNotIn(name, held.replace('박서연 기록.md', ''))
        # Asked again with nothing changed: no note is masked a second time; one more unticked place reads that note only.
        calls = []; real = manager.masked_bytes
        manager.masked_bytes = lambda key, doc, raw: (calls.append(doc['name']), real(key, doc, raw))[1]
        try:
            self.assertEqual(self.call('attachment-check', job_id=job)['leftover_names'], left); self.assertEqual(calls, [])
            with manager._db() as db:
                other = db.execute("SELECT m.id FROM matches m JOIN documents d ON d.id=m.document WHERE m.job=? AND d.name='일지.md' AND m.hard=0 AND m.excluded=0 LIMIT 1", (job,)).fetchone()
            manager.exclude(job, [str(other['id'])], True)
            self.assertEqual(self.call('attachment-check', job_id=job)['leftover_names']['body'], 2); self.assertEqual(calls, ['일지.md'])
            manager.exclude(job, [str(other['id'])], False)
            self.assertEqual(self.call('attachment-check', job_id=job)['leftover_names'], left)
        finally: manager.masked_bytes = real
        # File names only (the body is not masked in this run): nothing is claimed about the body.
        only_names = self.call('rename-preview', job_id=job, include_body=False, include_filenames=True)
        self.assertNotIn('leftover_names', only_names)

    def test_an_unticked_spaced_name_is_told_before_the_save_until_it_is_ticked(self):
        self.write('일지.md', '신예린 학생이 왔다.\n신 예린 학생이 발표했다.\n')
        job = self.job(names(['신예린'], variants=True))
        left = self.call('attachment-check', job_id=job)['leftover_names']
        self.assertEqual((left['body'], left['unticked_spaced'], left['unticked_short']), (0, 1, 0))
        self.assertEqual(left['files'], [{'path': '일지.md', 'body': 0, 'protected': 0, 'unticked': 1}])
        staged = self.call('rename-preview', job_id=job, include_body=True, include_filenames=False)
        self.assertEqual(staged['leftover_names'], left)
        self.app.markdown_batch.name_variant_pick(job, 'v_spaced', '신 예린', True)
        left = self.call('attachment-check', job_id=job)['leftover_names']
        self.assertEqual((left['body'], left['unticked_spaced'], left['unticked_short'], left['files']), (0, 0, 0, []))

    def test_the_way_to_tick_a_variant_fits_where_its_name_came_from(self):
        self.write('일지.md', '이름: 신예린\n신 예린 학생이 발표했다.\n')
        auto = [{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}]
        for rules, ways in ((auto, ['names']), (names(['신예린']), ['option']), (names(['신예린'], variants=True), ['list']),
                            (auto + names(['박서연'], variants=True), ['list', 'names'])):
            left = self.call('attachment-check', job_id=self.job(rules))['leftover_names']
            self.assertEqual((left['ways'], left['unticked_spaced']), (ways, 1), rules)

    def test_without_the_protection_no_name_is_left_in_front_matter_code_or_links(self):
        self.write('신예린 상담.md', '상담\n')
        self.write('일지.md', '---\n학생: 신예린\n---\n`신예린` [[신예린 상담]] <!-- 신예린 -->\n```\n신예린\n```\n')
        manager = self.app.markdown_batch; preview = manager.preview
        self.assertEqual(self.call('attachment-check', job_id=self.job(names(['신예린'])))['leftover_names']['protected'], 5)
        manager.preview = lambda scope, selection, rules: preview(scope, selection, rules, False)
        try: job = self.job(names(['신예린']))
        finally: del manager.preview
        left = self.call('attachment-check', job_id=job)['leftover_names']
        self.assertEqual((left['body'], left['protected']), (0, 0))
        value = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)
        item = {c['path']: c for c in value['candidates']}
        self.assertEqual(item['신예린 상담.md']['target'], '신○린 상담.md')
        self.assertEqual(value['leftover_names']['protected'], 0)

    def test_names_that_meet_once_masked_are_counted_as_the_save_holds_them(self):
        for path in ('신예린 상담.md', '신하린 상담.md', '오세찬.md', '오○찬.md', '박서연.md', '신예린/a.md', '신하린/b.md'): self.write(path, '[[신예린 상담]]\n')
        job = self.job(names(['신예린', '신하린', '오세찬', '박서연']))
        self.assertEqual(self.call('attachment-check', job_id=job)['name_collisions'], 5)
        value = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True, include_folders=True)
        self.assertEqual(sum(c['reason'] == 'NAME_COLLISION' for c in value['candidates']), 5)

    def test_the_list_of_notes_is_capped_and_the_totals_are_not(self):
        for i in range(ops.LEFTOVER_FILES + 3): self.write('n%03d.md' % i, '[상담](김하나.md)\n')
        value = self.call('rename-preview', job_id=self.job(names(['김하나'])), include_body=True, include_filenames=False)
        left = value['leftover_names']
        self.assertEqual((len(left['files']), left['protected'], left['body'], left['notes']), (ops.LEFTOVER_FILES, ops.LEFTOVER_FILES + 3, 0, 0))


if __name__ == '__main__':
    unittest.main()
