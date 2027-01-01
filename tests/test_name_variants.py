"""Other ways a listed name is written (김하나 → 김 하나, 하나야, 하나 어머니, 하나): what is found, what starts
unticked, ticking a variant everywhere at once, and file names following the body. Synthetic names and notes only."""
from pathlib import Path
import unittest

import test_note_operations as fixtures
from omniforge import markdown_batch as mb, name_variants as nv
from omniforge.markdown_privacy import PrivacyError

PRACTICE = Path(__file__).resolve().parents[1] / 'docs/practice/name-variants/연습-이름변형'


def rule(names, variants=True, style='middle'):
    return [{'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': style, 'names': names, **({'variants': True} if variants else {})}]


class ShapeTests(unittest.TestCase):
    def found(self, text, names):
        return [(why, text[a:b]) for a, b, why in nv.occurrences(text, names)]

    def test_the_three_shapes(self):
        text = '김 하나는 왔다. 하나야, 이리 와. 하나 어머니와 통화. 하나의 방법. 서연이는 웃었다. 서연아! 서연은 갔다. 서연이 왔다. 서연님께.'
        self.assertEqual(self.found(text, ['김하나', '박서연']), [
            ('v_spaced', '김 하나'), ('v_call', '하나'), ('v_call', '하나'), ('v_given', '하나'),
            ('v_call', '서연'), ('v_call', '서연'), ('v_given', '서연'), ('v_given', '서연'), ('v_given', '서연')])

    def test_everyday_endings_after_a_name_are_found(self):
        for tail in ('예요', '입니다', '라고', '처럼', '보다', '까지', '부터', '였다', '이다', '이에요', '에게서', ''):
            self.assertEqual(self.found('오늘 도윤' + tail + ' 했다', ['박도윤']), [('v_given', '도윤')], tail)
        self.assertEqual(self.found('도윤_상담', ['박도윤']), [('v_given', '도윤')], "a file name joins words with '_'")

    def test_words_that_only_begin_like_the_name_are_not_found(self):
        for text in ('하나씩 하자', '하나같이 웃었다', '우리하나야', '하나아', '서연야', 'a하나는', '9하나는', '김하나', '도윤이네요일'):
            self.assertEqual(self.found(text, ['김하나', '박서연', '박도윤']), [], text)

    def test_a_noun_with_a_particle_is_not_taken_for_someone_being_called(self):
        """A bare 이, 학생, 님 after an everyday word is the weaker shape, which starts unticked for such words."""
        names = ['김수정', '박일정', '최우리', '강지원', '김하나']
        text = '계획서는 수정이 필요합니다. 일정이 바뀌었다. 우리 엄마가 왔다. 지원 학생 명단. 하나님.'
        found = self.found(text, names)
        self.assertEqual(found, [('v_given', '수정'), ('v_given', '일정'), ('v_given', '우리'), ('v_given', '지원'), ('v_given', '하나')])
        for why, word in found: self.assertEqual(nv.doubt(why, word), 'common', word)

    def test_a_spaced_name_needs_the_edges_of_a_word(self):
        for text, names in (('선생님이 준비한 자료. 학생이 준 선물', ['이준']), ('칠판이 지우개로. 같이 지우고.', ['이지우']), ('성적이 나은 편', ['이나은']),
                            ('박김 하나', ['김하나']), ('김 하나로마트', ['김하나']), ('김   하나', ['김하나'])):
            self.assertNotIn('v_spaced', [why for why, _ in self.found(text, names)], text)
        self.assertEqual(self.found('이 나은 방법이다. 김 하나, 남궁 민수가 왔다.', ['이나은', '김하나', '남궁민수']), [('v_spaced', '이 나은'), ('v_spaced', '김 하나'), ('v_spaced', '남궁 민수')])
        self.assertEqual((nv.doubt('v_spaced', '이 나은'), nv.doubt('v_spaced', '김 하나'), nv.doubt('v_spaced', '남궁 민수')), ('word', '', ''))

    def test_a_name_with_every_syllable_apart_is_that_name(self):
        """How forms and table columns set a name. Unlike 이 나은 방법 it is no sentence, so it starts ticked."""
        self.assertEqual(self.found('| 4 | 김 하 나 | 음악 |\n확인: 이  나  은 (인), 남 궁 민 수는', ['김하나', '이나은', '남궁민수']),
                         [('v_spaced', '김 하 나'), ('v_spaced', '이  나  은'), ('v_spaced', '남 궁 민 수')])
        for text in ('김 하 나무', '이 하 나', '박 김 하 늘', '김 하\n나', '이 책 은'): self.assertEqual(self.found(text, ['김하나', '이나은']), [], text)
        self.assertEqual(self.found('김하 나, 남 궁민수, 남궁 민 수', ['김하나', '남궁민수']), [('v_spaced', '김하 나'), ('v_spaced', '남 궁민수'), ('v_spaced', '남궁 민 수')])
        for tail in ('선생님', '학생', '부장님', '담임선생님께서는', '한테는', '까지도', '에게서는', '에게까지', '께도', '처럼은', '보고', '이라서'):
            for name in ('김 가상', '김 가 상'): self.assertEqual(self.found('어제 ' + name + tail + ' 왔다', ['김가상']), [('v_spaced', name)], tail)
        for name in ('이 한 주', '이 두 리', '이수 정', '김하 나'): self.assertEqual(nv.doubt('v_spaced', name), 'word', name)  # 이 한 주는 바빴다
        for name in ('김 하 나', '이 나 은', '이 수 정', '남궁 민 수'): self.assertEqual((nv.doubt('v_spaced', name), nv.beside('v_spaced', name)), ('', False), name)
        self.assertEqual(mb._replacement('김 하 나', mb._rules(rule(['김하나']))[0]), '김 ○ 나')

    def test_which_names_have_variants(self):
        self.assertEqual(nv.split('남궁민수'), ('남궁', '민수')); self.assertEqual(nv.split('탁보름'), ('탁', '보름'))
        self.assertIsNone(nv.split('학보름'), 'not a known surname'); self.assertIsNone(nv.split('Kim Hana'))
        self.assertEqual(nv.given_names(['김하나', '이하나', '김솔', '박서연', '서연']), {'하나': ['김하나', '이하나']},
                         'a one-syllable given name has none; a given name that is itself listed is that entry')
        self.assertEqual(self.found('김 솔은 왔다. 솔은 갔다.', ['김솔']), [('v_spaced', '김 솔')])
        self.assertEqual(self.found('김하나 하나야', ['Kim Hana', '학보름']), [])

    def test_what_starts_unticked_wherever_it_is(self):
        self.assertEqual((nv.doubt('v_given', '하나'), nv.doubt('v_given', '서연'), nv.doubt('v_call', '하나'), nv.doubt('v_spaced', '김 수정')), ('common', '', '', ''))
        for word in nv.GIVEN_COMMON: self.assertRegex(word, '^[가-힣]{2}$')
        self.assertGreater(len(nv.GIVEN_COMMON), 100)

    def test_a_long_list_is_searched_about_as_fast_as_a_short_one(self):
        import time
        first = '김이박최정강조윤장임'; syllables = '가나다라마바사아자차카타파하거너더러머버서어저처'
        names = [a + b + c for a in first for b in syllables for c in syllables][:5000]
        text = '오늘 수업에서 학생들은 모둠 활동을 했다. 나다는 발표를 맡았다. ' * 2000
        started = time.monotonic(); found = sum(1 for _ in nv.occurrences(text, names)); spent = time.monotonic() - started
        self.assertEqual(found, 2000); self.assertLess(spent, 1.5)
        started = time.monotonic(); found = sum(1 for _ in nv.occurrences('이 그 저 김 가 나 ' * 20000, names)); spent = time.monotonic() - started
        self.assertEqual(found, 20000); self.assertLess(spent, 1.5)

    def test_a_spaced_name_is_masked_like_the_name_and_keeps_its_blanks(self):
        only = mb._rules(rule(['김하나', '남궁민수']))[0]
        self.assertEqual(mb._replacement('김 하나', only), '김 ○나'); self.assertEqual(mb._replacement('남궁  민수', only), '남○  ○수')
        self.assertEqual(mb._replacement('하나', only), '하○'); self.assertEqual(mb._replacement('김하나', only), '김○나')
        self.assertEqual(mb._replacement('김 하나', mb._rules(rule(['김하나'], style='type'))[0]), '(이름)')
        self.assertEqual(mb._replacement('김 하나', mb._rules(rule(['김 하나'], variants=False))[0]), '김○○나', 'a list without variants is as before')


class RuleTests(unittest.TestCase):
    def test_a_list_without_the_option_is_exactly_as_before(self):
        plain = mb._rules(rule(['김하나'], variants=False))[0]
        self.assertNotIn('variants', plain); self.assertNotIn('variant_allow', plain)
        self.assertEqual(mb._rules([dict(rule(['김하나'], variants=False)[0], variants=False)])[0], plain, 'an explicit false adds no field')
        text = '김하나 하나야 김 하나 하나의'
        self.assertEqual([text[a:b] for a, b in mb._occurrences(text, plain)], ['김하나'])
        self.assertEqual([(text[a:b], why) for a, b, why in mb._occurrences_why(text, plain)], [('김하나', '')])

    def test_outside_the_body_only_the_variants_handed_over_are_looked_for(self):
        on = mb._rules(rule(['김하나']))[0]; text = '김하나 하나야 김 하나 하나의'
        self.assertEqual([(text[a:b], why) for a, b, why in mb._occurrences_why(text, on)],
                         [('김하나', ''), ('하나', 'v_call'), ('김 하나', 'v_spaced'), ('하나', 'v_given')])
        self.assertEqual([text[a:b] for a, b in mb._occurrences(text, on)], ['김하나'], 'file names and 변환하면서 가리기 get no variant by default')
        some = dict(on, variant_allow=[['v_call', '하나'], ['v_spaced', '김 하나']])
        self.assertEqual([text[a:b] for a, b in mb._occurrences(text, some)], ['김하나', '하나', '김 하나'])
        self.assertEqual(mb.apply_mask_rules(text, [on])[0], '김○나 하나야 김 하나 하나의')

    def test_a_context_before_the_window_is_read_but_never_returned(self):
        on = mb._rules(rule(['김하나']))[0]
        self.assertEqual(list(mb._occurrences_why('하나는 왔다', on, prefix='김')), [], 'the surname is in the context: this is 김하나 cut in two, not a variant')
        self.assertEqual(list(mb._occurrences_why('하나는 왔다', on, prefix='오늘 ')), [(0, 2, 'v_given')])

    def test_the_option_is_saved_with_the_step_and_an_older_record_still_loads(self):
        base = {'types': ['name_list'], 'literal': '', 'phrases': '', 'schools': '', 'nameStyle': 'middle', 'maskStyle': 'type', 'maskAll': False, 'protect': True,
                'names': ['김가상'], 'mode': 'replace', 'rules': [], 'bundleId': '', 'find': '', 'replace': '', 'whitespace': False}
        self.assertIs(mb._view_settings('mask', {**base, 'variants': False})['variants'], False)
        self.assertNotIn('variants', mb._view_settings('mask', base))
        with self.assertRaisesRegex(PrivacyError, 'VIEW_INVALID'): mb._view_settings('mask', {**base, 'variants': 'yes'})

    def test_bad_requests_are_refused_and_which_variants_reach_paths_is_never_taken_from_a_request(self):
        base = rule(['김하나'])[0]
        for bad in ({'variants': 1}, {'variants': 'yes'}, {'variant_allow': [['v_given', '하나']]}, {'variant_allow': []}, {'variants': False, 'variant_allow': []}):
            with self.assertRaisesRegex(PrivacyError, 'MASK_RULE_INVALID', msg=bad): mb._rules([{**base, **bad}])
        with self.assertRaisesRegex(PrivacyError, 'MASK_RULE_INVALID'): mb._rules([{'mode': 'mask', 'pattern_kind': 'phone', 'mask_style': 'type', 'variants': True}])


class PreviewTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call

    def job(self, rules):
        return fixtures.NotesTests.batch(self, rules)

    def practice(self):
        for path in sorted(PRACTICE.glob('*.md')): self.write(path.name, path.read_bytes())

    def variants(self, job):
        return {(v['kind'], v['text']): v for v in self.app.markdown_batch.name_variants(job)['variants']}

    def included(self, job):
        with self.app.markdown_batch._db() as db:
            return sorted((r['text'], r['reason'] or '') for r in db.execute('SELECT text,reason FROM matches WHERE job=? AND excluded=0', (job,)))

    def test_the_practice_folder_shows_what_its_guide_says(self):
        """docs/practice/name-variants: the numbers in 연습-이름변형-따라하기.md."""
        self.practice(); manager = self.app.markdown_batch
        first = self.job([{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}])
        sure = sorted(g['name'] for g in manager.name_groups(first)['groups'] if g['tier'] == 'sure')
        self.assertEqual(sure, ['김하나', '박서연'], 'step 2: two names are ticked')
        job = self.job(rule(sure)); found = self.variants(job)
        self.assertEqual({k: (v['places'], v['notes'], v['included'], v['risk']) for k, v in found.items()}, {
            ('v_spaced', '김 하나'): (1, 1, 1, ''), ('v_call', '하나'): (2, 1, 2, ''), ('v_call', '서연'): (1, 1, 1, ''),
            ('v_given', '하나'): (3, 2, 0, 'common')})
        self.assertEqual([(v['kind'], v['text']) for v in manager.name_variants(job)['variants']],
                         [('v_call', '서연'), ('v_spaced', '김 하나'), ('v_call', '하나'), ('v_given', '하나')], 'one person together, in the order of the guide')
        self.assertEqual(found[('v_given', '하나')]['bases'], ['김하나'])
        before = manager.status(job)['fingerprint']
        ticked = manager.dispatch('name-variant-pick', {'job_id': job, 'kind': 'v_given', 'text': '하나', 'include': True})
        self.assertEqual(next(v for v in ticked['variants'] if v['kind'] == 'v_given')['included'], 3)
        self.assertNotEqual(manager.status(job)['fingerprint'], before, 'a saved choice is a different preview')
        manager.name_variant_pick(job, 'v_given', '하나', False)
        self.assertEqual(manager.status(job)['fingerprint'], before); self.assertEqual(self.variants(job)[('v_given', '하나')]['included'], 0)
        preview = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)
        by_path = {c['path']: c for c in preview['candidates']}
        self.assertEqual(by_path['하나의 방법.md']['target'], '하나의 방법.md', 'an unticked 하나 leaves this file name alone')
        ids, review = fixtures.NotesTests.review(self, preview); out = fixtures.NotesTests.apply(self, preview, ids, review)
        saved = (Path(out['output_root']) / '상담기록.md').read_text(encoding='utf-8')
        untouched = Path(out['output_root']) / '하나의 방법.md'
        if untouched.exists(): self.assertEqual(untouched.read_bytes(), (PRACTICE / '하나의 방법.md').read_bytes())
        self.assertEqual(sorted(p.name for p in Path(out['output_root']).rglob('*.md') if '하' in p.name or '○' in p.name), ['하나의 방법.md'] if untouched.exists() else [])
        for line in ('이름: 김○나', '김○나 학생이 발표를 맡았다. 김 ○나는 준비를 많이 했다.', '"하○야, 잘했어." 하고 칭찬했다.', '하○ 어머니와 통화함.',
                     '하나의 방법만 있는 것이 아니라고', '박○연 학생은 전입생이다. 서○이는 금방 적응했다.'):
            self.assertIn(line, saved)

    def test_a_ticked_variant_reaches_file_names_and_an_unticked_one_does_not(self):
        self.write('하나 상담.md', '김하나 학생. 하나는 왔다.\n'); self.write('서연 상담.md', '박서연 학생. 서연은 왔다.\n'); self.write('박 서연 기록.md', '박 서연은 왔다.\n'); self.write('김 하나 기록.md', '김 하나는 왔다.\n')
        job = self.job(rule(['김하나', '박서연']))
        self.assertEqual(self.variants(job)[('v_given', '하나')]['included'], 0)
        targets = lambda: {c['path']: c['target'] for c in self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)['candidates']}
        self.assertEqual(targets(), {'하나 상담.md': '하나 상담.md', '서연 상담.md': '서○ 상담.md', '박 서연 기록.md': '박 ○연 기록.md', '김 하나 기록.md': '김 하나 기록.md'},
                         'an everyday word spaced after a surname needs the name as listed in the same note')
        self.app.markdown_batch.name_variant_pick(job, 'v_given', '하나', True)
        self.assertEqual(targets()['하나 상담.md'], '하○ 상담.md')

    def test_a_file_name_with_every_syllable_apart_follows_the_name_in_its_note(self):
        self.write('박 서 연 기록.md', '박서연 학생.\n'); job = self.job(rule(['박서연']))
        self.assertEqual([c['target'] for c in self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)['candidates']], ['박 ○ 연 기록.md'])

    def test_a_given_name_alone_is_ticked_only_in_a_note_that_holds_the_full_name(self):
        self.write('a.md', '박서연 학생.\n' + '서연은 왔다.\n' * 11); self.write('b.md', '서연은 왔다. 도윤 교육. 민준은 학생.\n'); self.write('c.md', '오도윤 학생. 도윤은 왔다.\n')
        job = self.job(rule(['박서연', '오도윤', '한민준'])); found = self.variants(job)
        self.assertEqual({k[1]: (v['places'], v['included'], v['apart'], v['risk']) for k, v in found.items()},
                         {'서연': (12, 11, 1, 'apart'), '도윤': (2, 1, 1, 'apart'), '민준': (1, 0, 1, 'apart')})
        self.app.markdown_batch.name_variant_pick(job, 'v_given', '서연', True)
        self.assertEqual(self.variants(job)[('v_given', '서연')]['included'], 12, 'a tick still takes every place')

    def test_a_stopped_preview_never_holds_a_doubtful_variant_ticked(self):
        """The doubt is settled as each place is stored and each note finishes, not at the end of the scan."""
        self.write('a.md', '김하나 학생.\n'); self.write('b.md', '하나의 방법. 서연은 왔다.\n'); manager = self.app.markdown_batch
        from unittest.mock import patch
        with patch.object(manager, '_fingerprint', side_effect=PrivacyError('MD_BATCH_STATE_DISK_BUDGET')):
            scope = manager.open(str(self.source), True); job = manager.preview(scope['id'], {'all': True}, rule(['김하나', '박서연']))['id']
            for _ in range(500):
                if manager.status(job)['state'] not in ('queued', 'reading'): break
                fixtures.time.sleep(.01)
        self.assertNotEqual(manager.status(job)['state'], 'preview_ready')
        self.assertEqual(self.included(job), [('김하나', '')])

    def test_an_everyday_word_that_looks_called_or_spaced_is_ticked_only_beside_the_full_name(self):
        self.write('a.md', '또 수정이네, 수정이야 가능하지만 수정이랑 보완이 필요하다. 수정 보호자 확인란. 문제는 하나야. 문 하나를 열었다. 준수하고 있다.\n')
        self.write('b.md', '김하나 학생. 하나야, 잘했어. 하나 어머니와 통화. 박 서연은 왔다. 서연은 웃었다.\n')
        job = self.job(rule(['김수정', '김하나', '문하나', '박준수', '박서연']))
        self.assertEqual(self.included(job), [('김하나', ''), ('박 서연', 'v_spaced'), ('서연', 'v_given'), ('하나', 'v_call'), ('하나', 'v_call')],
                         'nothing in the note without a full name; a spaced name that is no everyday word is a full name')
        found = self.variants(job)
        self.assertEqual((found[('v_call', '수정')]['included'], found[('v_call', '수정')]['risk'], found[('v_spaced', '문 하나')]['risk']), (0, 'apart', 'apart'))

    def test_a_note_file_name_follows_that_note_and_a_folder_takes_no_name_alone(self):
        self.write('학급일지.md', '한민준 학생, 박도윤 학생. 민준은 왔다.\n'); self.write('칠판 민준은 방법.md', '사람 이름이 없는 노트.\n')
        self.write('도윤 자료/도윤_상담.md', '박도윤 학생.\n'); self.write('도윤 자료/그림.png', b'x')
        job = self.job(rule(['한민준', '박도윤']))
        preview = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True, include_folders=True)
        targets = {c['path']: c['target'] for c in preview['candidates']}
        self.assertEqual(targets['칠판 민준은 방법.md'], '칠판 민준은 방법.md', 'a name alone ticked in another note does not rename this one')
        self.assertEqual(targets['도윤 자료/도윤_상담.md'].rsplit('/', 1)[-1], '도○_상담.md', 'the note holds the full name')
        self.assertNotIn('도○ 자료', ' '.join(str(c.get('target', '')) + str(c.get('folder_basename', '')) for c in preview['candidates']))

    def test_a_ticked_name_alone_is_also_ticked_where_a_file_name_calls_it(self):
        self.write('서연이는.md', '박서연 학생. 서연은 왔다.\n'); self.write('도윤_상담.md', '박도윤 학생. 도윤은 왔다.\n')
        job = self.job(rule(['박서연', '박도윤']))
        self.assertEqual({c['path']: c['target'] for c in self.call('rename-preview', job_id=job, include_body=True, include_filenames=True)['candidates']},
                         {'서연이는.md': '서○이는.md', '도윤_상담.md': '도○_상담.md'})

    def test_blank_runs_are_one_variant_and_protected_places_stay_out(self):
        self.write('a.md', '김하나 학생. 김 하나, 김  하나, 김\t하나. `하나야` 하나야\n')
        job = self.job(rule(['김하나'])); found = self.variants(job)
        self.assertEqual((found[('v_spaced', '김 하나')]['places'], found[('v_call', '하나')]['places']), (3, 1), 'the one inside code is protected')
        with self.app.markdown_batch._db() as db: self.assertEqual(db.execute("SELECT COUNT(*) FROM matches WHERE job=? AND hard=1 AND reason='v_call'", (job,)).fetchone()[0], 1)
        self.app.markdown_batch.name_variant_pick(job, 'v_spaced', '김 하나', False)
        self.assertEqual(self.included(job), [('김하나', ''), ('하나', 'v_call')])

    def test_a_preview_without_the_option_has_no_variants_and_requests_are_checked(self):
        self.write('a.md', '김하나 학생. 하나야.\n'); manager = self.app.markdown_batch
        plain = self.job(rule(['김하나'], variants=False))
        self.assertEqual(manager.name_variants(plain), {'variants': [], 'total': 0}); self.assertEqual(self.included(plain), [('김하나', '')])
        job = self.job(rule(['김하나']))
        for bad in (('v_none', '하나', True), ('v_call', '', True), ('v_call', '하나', 1), ('v_call', 7, True), ('v_call', '가' * 65, True)):
            with self.assertRaisesRegex(PrivacyError, 'REQUEST_INVALID'): manager.name_variant_pick(job, *bad)
        with self.assertRaisesRegex(PrivacyError, 'MATCH_NOT_FOUND'): manager.name_variant_pick(job, 'v_given', '하나', True)
        with manager._db() as db: db.execute("UPDATE jobs SET state='stale' WHERE id=?", (job,))
        with self.assertRaisesRegex(PrivacyError, 'PREVIEW_NOT_READY'): manager.name_variants(job)
        with self.assertRaisesRegex(PrivacyError, 'PREVIEW_NOT_READY'): manager.name_variant_pick(job, 'v_call', '하나', False)


if __name__ == '__main__':
    unittest.main()
