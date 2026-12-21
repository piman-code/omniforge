"""② 개인정보 가리기 (4단위, 2026-11-03): automatic mask rules and the teacher's own find/replace/delete rules go in
one preview. When both catch the same characters, the mask rule owns the span whatever its position in the list;
the user rule's hit is shown as excluded ("overlap"). Nothing is replaced twice, and a user rule next to a masked
span still applies. Synthetic folders and state only."""
import time
import unittest
import test_note_operations as fixtures
from omniforge import markdown_batch as mb

PHONE = {'mode': 'mask', 'pattern_kind': 'phone', 'needle': '', 'mask_style': 'type'}
NAMES = {'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': 'middle', 'names': ['김철수']}
DIGITS = {'query': '1234', 'replacement': 'XXXX', 'operation': 'replace'}
GREETING = {'query': '철수야 안녕', 'replacement': '안녕', 'operation': 'replace'}
TERM = {'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}
NOTE = '1학기 연락처\n담임 김철수 010-1234-5678\n철수야 안녕 (내선 1234)\n'


class MixedRuleOverlapTests(unittest.TestCase):
    setUp, tearDown, write, batch = (fixtures.NotesTests.setUp, fixtures.NotesTests.tearDown,
                                     fixtures.NotesTests.write, fixtures.NotesTests.batch)

    def preview(self, rules):
        self.write('명단/연락처.md', NOTE)
        key = self.batch(rules)
        manager = self.app.markdown_batch
        items = manager.matches(key)['items']
        return key, manager.status(key), items

    def copy(self, key):
        manager = self.app.markdown_batch
        manager.apply(key, manager.status(key)['fingerprint'], save_mode='copy', suffix='_사본', include_assets=False)
        for _ in range(1000):
            job = manager.status(key)
            if job['state'] not in ('queued', 'validating', 'applying'): break
            time.sleep(.005)
        self.assertEqual(job['state'], 'completed', job)
        return (self.source / '명단/연락처_사본.md').read_text()

    def test_mask_rule_owns_the_span_when_it_is_listed_first(self):
        key, job, items = self.preview([PHONE, DIGITS, TERM])
        by_rule = {r: [m for m in items if m['rule_id'] == r] for r in ('r1', 'r2', 'r3')}
        self.assertEqual([m['before'][m['snippet_match_offset']:][:13] for m in by_rule['r1']], ['010-1234-5678'])
        # The user's "1234" hits twice: inside the phone (excluded, overlap) and in the extension (kept).
        inside, extension = sorted(by_rule['r2'], key=lambda m: m['start'])
        self.assertTrue(inside['excluded'] and inside['protected'] and inside['warning'] == 'overlap_first_rule_wins', inside)
        self.assertEqual(inside['overlap_owner']['pattern_kind'], 'phone')
        self.assertFalse(extension['excluded'] or extension['warning'], extension)
        self.assertEqual(job['included_matches'], 3)
        self.assertEqual(self.copy(key), '2학기 연락처\n담임 김철수 010-****-****\n철수야 안녕 (내선 XXXX)\n')

    def test_mask_rule_owns_the_span_when_the_user_rule_is_listed_first(self):
        # The decision for the merged tab: 가림 먼저, 그다음 내 문구, whatever order the list arrived in.
        key, job, items = self.preview([DIGITS, TERM, PHONE])
        inside = next(m for m in items if m['rule_id'] == 'r1' and m['excluded'])
        self.assertEqual((inside['warning'], inside['overlap_owner']['pattern_kind']), ('overlap_first_rule_wins', 'phone'))
        self.assertEqual(job['included_matches'], 3)
        self.assertEqual(self.copy(key), '2학기 연락처\n담임 김철수 010-****-****\n철수야 안녕 (내선 XXXX)\n')
        self.assertEqual(job['semantics'], 'mask_rules_then_user_rules_no_cascade')

    def test_partial_overlap_with_a_listed_name_keeps_the_name_mask_whole(self):
        # "철수야 안녕" starts inside the listed name "김철수": the name mask wins, the greeting rule is dropped there.
        key, job, items = self.preview([GREETING, NAMES])
        greeting = [m for m in items if m['rule_id'] == 'r1']
        self.assertEqual(len(greeting), 1)
        self.assertFalse(greeting[0]['excluded'], 'the greeting on its own line does not touch the name')
        self.assertEqual(self.copy(key), '1학기 연락처\n담임 김○수 010-1234-5678\n안녕 (내선 1234)\n')

    def test_user_rule_inside_a_name_is_dropped_not_cascaded(self):
        key, job, items = self.preview([{'query': '철수', 'replacement': '영희', 'operation': 'replace'}, NAMES])
        hits = sorted((m for m in items if m['rule_id'] == 'r1'), key=lambda m: m['start'])
        self.assertEqual([bool(m['excluded']) for m in hits], [True, False], hits)
        self.assertEqual(self.copy(key), '1학기 연락처\n담임 김○수 010-1234-5678\n영희야 안녕 (내선 1234)\n')

    def test_delete_rule_overlapping_a_mask_is_dropped(self):
        key, job, items = self.preview([{'query': '1234-5678', 'operation': 'delete'}, PHONE])
        self.assertEqual(self.copy(key), '1학기 연락처\n담임 김철수 010-****-****\n철수야 안녕 (내선 1234)\n')

    def test_find_only_rules_never_own_a_span(self):
        key, job, items = self.preview([{'query': '1234', 'operation': 'find'}, PHONE])
        self.assertEqual(job['included_matches'], 1)
        self.assertEqual(self.copy(key), '1학기 연락처\n담임 김철수 010-****-****\n철수야 안녕 (내선 1234)\n')

    def test_mask_rules_meeting_each_other_in_a_mixed_set_still_merge_to_one_mask(self):
        # Two mask rules cover "김철수" and "철수선" in part; with a typed rule beside them the mask edits still
        # merge to one (가림) as on the mask-only screen, so no tail of the name stays readable.
        self.write('명단/연락처.md', NOTE)
        self.write('명단/인사.md', '김철수선생 1학기\n')
        literal = {'mode': 'mask', 'pattern_kind': 'literal', 'needle': '철수선', 'mask_style': 'middle'}
        key = self.batch([NAMES, literal, TERM])
        manager = self.app.markdown_batch
        items = [m for m in manager.matches(key)['items'] if m['name'] == '명단/인사.md']
        masks = sorted((m for m in items if m['pattern_kind']), key=lambda m: m['start'])
        self.assertEqual([(m['warning'], bool(m['excluded'])) for m in masks], [('overlap_mask_union', False)] * 2, masks)
        self.assertEqual(masks[0]['effective_result']['after'], '(가림)생 2학기\n', 'the shown result composes every selected edit')
        self.assertEqual(self.copy(key).count('010-****-****'), 0, 'the other note has no phone rule here')
        self.assertEqual((self.source / '명단/인사_사본.md').read_text(), '(가림)생 2학기\n')

    def test_file_names_follow_the_same_mixed_rule(self):
        from omniforge import note_operations as notes
        literal = {'mode': 'mask', 'pattern_kind': 'literal', 'needle': '철수선', 'mask_style': 'middle'}
        rules = mb._rules([NAMES, literal, {'query': '명단', 'replacement': '목록', 'operation': 'replace'}])
        self.assertEqual(notes.rename('김철수선생 명단', rules), ('(가림)생 목록', 3))
        self.assertEqual(notes.rename('김철수 목록', mb._rules([{'query': '철수', 'replacement': '영희', 'operation': 'replace'}, NAMES])), ('김○수 목록', 2))  # path form: ○ instead of *
        self.assertEqual(notes.rename('그대로', rules), ('그대로', 0))
        self.assertEqual(notes.rename('김철수', mb._rules([NAMES])), ('김○수', 1), 'a mask-only name keeps its style (path form)')

    def test_priority_order_is_explicit(self):
        order = [mb._rule_priority(r, 9)[0] for r in ({'pattern_kind': 'secret'}, {'pattern_kind': 'document_number'},
                                                      {'pattern_kind': 'school'}, {'pattern_kind': 'email'},
                                                      {'mode': 'mask', 'pattern_kind': 'phone'}, {'operation': 'replace', 'query': 'x'})]
        self.assertEqual(order, sorted(order))
        self.assertLess(order[4], order[5], 'every mask rule outranks every user rule')
        self.assertEqual(mb._mask_semantics([PHONE, DIGITS]), 'mask_rules_then_user_rules_no_cascade')
        self.assertEqual(mb._mask_semantics([PHONE]), 'original_source_first_rule_wins_no_cascade')
        self.assertEqual(mb._mask_semantics([DIGITS, TERM]), 'original_source_first_rule_wins_no_cascade')


if __name__ == '__main__':
    unittest.main()
