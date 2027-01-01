"""The name model beside the rules: where its places go, what is ticked, and what happens when it cannot be used.

Most tests put a stand-in worker (a few lines of Python speaking the same protocol) in place of the real one, so
they need no model. RealModelTests runs the real model when OMNIFORGE_TEST_NAME_MODEL names its folder. Synthetic only."""
import hashlib
import os
from array import array
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import test_note_operations as fixtures
from omniforge import name_model, name_model_worker, name_score

NAME = [{'mode': 'mask', 'pattern_kind': 'name', 'needle': '', 'mask_style': 'middle'}]
# Finds every one of WORDS; a note that holds a trigger word makes it misbehave instead.
STAND_IN = '''
import json,sys,time
WORDS=%r
print(json.dumps(%s),flush=True)
while True:
    head=sys.stdin.buffer.readline()
    if not head: break
    data=sys.stdin.buffer.read(json.loads(head)['bytes'])
    if '멈춰라'.encode() in data: time.sleep(600)
    if '죽어라'.encode() in data: sys.exit(3)
    if '실패해라'.encode() in data: print(json.dumps({'error':'NOTE_FAILED'}),flush=True);continue
    if '헛소리'.encode() in data: print('[[1,2]]',flush=True);continue
    spans=[]
    for word in WORDS:
        w=word.encode();at=data.find(w)
        while at>=0: spans.append([at,at+len(w)]);at=data.find(w,at+1)
    print(json.dumps({'spans':sorted(spans)}),flush=True)
'''


def reset():
    if name_model._worker: name_model._worker.close()
    name_model._worker = None; name_model._kept.clear()


class StandIn:
    """Mixed into tests: self.use(words) makes the stand-in the installed model."""

    def use(self, words, ready="{'ready':True}"):
        folder = Path(tempfile.mkdtemp(prefix='name-model-')); self.addCleanup(shutil.rmtree, folder, True)
        script = folder / 'worker.py'; script.write_text(STAND_IN % (list(words), ready), 'utf-8')
        self.started = 0
        def command(_):
            self.started += 1; return [sys.executable, '-I', '-S', '-B', str(script)]
        for change in (patch.object(name_model, 'network_denied', command), patch.object(name_model, 'installed', lambda: True)):
            change.start(); self.addCleanup(change.stop)
        reset(); self.addCleanup(reset)


class PreviewTests(StandIn, unittest.TestCase):
    write = fixtures.NotesTests.write

    def setUp(self): fixtures.NotesTests.setUp(self)
    def tearDown(self): fixtures.NotesTests.tearDown(self)

    def job(self, rules=NAME): return fixtures.NotesTests.batch(self, rules)
    def rows(self, job): return [(m['text'], bool(m['excluded'])) for m in self.app.markdown_batch.matches(job)['items']]

    def test_a_name_in_prose_becomes_an_unticked_candidate(self):
        self.use(['윤하늘']); self.write('노트/a.md', '이름: 김가상\n\n어제는 윤하늘 덕분에 😀 일찍 끝났다. 윤하늘도 웃었다.\n')
        manager = self.app.markdown_batch; job = self.job()
        self.assertEqual(self.rows(job), [('김가상', False), ('윤하늘', True), ('윤하늘', True)])
        groups = {g['name']: g for g in manager.name_groups(job)['groups']}
        self.assertEqual((groups['윤하늘']['reasons'], groups['윤하늘']['tier'], groups['김가상']['tier']), ({'model': 2}, 'check', 'sure'))
        found = manager.status(job)['name_detection']
        self.assertEqual((found['method'], found['model']), ('offline_context_rules_and_model', {'read': 1, 'rules_only': 0, 'reasons': {}}))
        self.assertIsNone(name_model._worker, 'the worker ends with the last preview')

    def test_places_of_a_name_the_rules_also_found_are_ticked_in_every_note(self):
        self.use(['김가상']); self.write('노트/a.md', '본문의 김가상 이야기.\n'); self.write('노트/b.md', '이름: 김가상\n'); self.write('노트/c.md', '또 김가상 이야기.\n')
        self.assertEqual(sorted(self.rows(self.job())), [('김가상', False)] * 3)

    def test_one_place_found_twice_is_one_match_with_the_rules_reason(self):
        self.use(['김가상']); self.write('노트/a.md', '이름: 김가상\n'); job = self.job()
        self.assertEqual(self.app.markdown_batch.name_groups(job)['groups'][0]['reasons'], {'field': 1})

    def test_places_are_right_across_the_windows_of_a_long_paragraph(self):
        self.use(['윤하늘']); line = '가나다라 마바사 ' * 20 + '윤하늘 이야기 😀\n'; count = 3000
        self.write('노트/긴.md', line * count); job = self.job(); manager = self.app.markdown_batch
        with manager._db() as db: rows = db.execute('SELECT start,end,text FROM matches WHERE job=? ORDER BY start', (job,)).fetchall()
        size = len(line.encode()); first = line.encode().index('윤하늘'.encode())
        self.assertEqual([r['start'] for r in rows], [i * size + first for i in range(count)]); self.assertEqual({r['text'] for r in rows}, {'윤하늘'})

    def test_short_long_and_spaced_names_are_grouped_and_a_given_name_names_its_owner(self):
        self.use(['이준', '남궁민수', '김 서윤', '서윤']); self.write('노트/a.md', '어제 이준 말이 남궁민수 말보다 낫다. 김 서윤 말도. 그래서 서윤 말.\n')
        manager = self.app.markdown_batch; job = self.job()
        self.assertEqual({g['name']: g['part_of'] for g in manager.name_groups(job)['groups']}, {'이준': [], '남궁민수': [], '김서윤': [], '서윤': ['김서윤']})
        manager.name_skip('add', ['김서윤'])  # who is left out owns nothing
        self.assertEqual({g['name']: g['part_of'] for g in manager.name_groups(job)['groups']}['서윤'], [])

    def test_an_unticked_candidate_never_takes_a_place_from_a_typed_rule(self):
        self.use(['윤하늘']); self.write('노트/a.md', '어제 윤하늘 공원에 갔다.\n'); manager = self.app.markdown_batch
        job = self.job(NAME + [{'operation': 'replace', 'query': '하늘', 'replacement': '바다'}])
        self.assertEqual([(m['text'], bool(m['excluded']), bool(m['hard'])) for m in manager.matches(job)['items']], [('윤하늘', True, True), ('하늘', False, False)])
        self.assertEqual([g['name'] for g in manager.name_groups(job)['groups']], ['윤하늘'], 'still a candidate to pick')

    def test_a_typed_rule_meets_a_name_the_rules_know_the_same_way_in_every_order(self):
        rules = NAME + [{'operation': 'replace', 'query': '하늘', 'replacement': '바다'}]; prose, field = '어제 윤하늘 공원에 갔다.\n', '이름: 윤하늘\n'
        for notes in ((field + '\n' + prose,), (prose + '\n' + field,), (prose, field), (field, prose), (prose, field, prose)):
            with self.subTest(notes):
                self.use(['윤하늘']); [p.unlink() for p in self.source.rglob('*.md')]
                for i, text in enumerate(notes): self.write('노트/%d.md' % i, text)
                found = [(m['text'], bool(m['excluded'])) for m in self.app.markdown_batch.matches(self.job(rules))['items']]
                places = ''.join(notes).count('윤하늘')
                self.assertEqual(sorted(found), [('윤하늘', False)] * places + [('하늘', True)] * places)

    def test_a_picked_name_keeps_the_places_shown_with_every_syllable_apart(self):
        self.use(['김 가 상']); self.write('노트/a.md', '이름: 김가상\n'); self.write('노트/b.md', '| 4 | 김 가 상 | 음악 |\n')
        self.assertEqual(sorted(self.rows(self.job())), [('김 가 상', False), ('김가상', False)])
        picked = self.job([{'mode': 'mask', 'pattern_kind': 'name_list', 'needle': '', 'mask_style': 'middle', 'names': ['김가상'], 'variants': True}])
        self.assertEqual(sorted(self.rows(picked)), [('김 가 상', False), ('김가상', False)], 'the preview of the picked names loses none')

    def test_every_name_the_rules_tick_can_be_picked(self):
        """이준 and 남궁민수 beside 김가상: a ticked name that is no candidate would be lost with the next preview."""
        self.write('노트/a.md', '이름: 남궁민수\n\n이름: 김철\n\n이름: 김가상\n\n| 이름 | 비고 |\n|---|---|\n| 황보가람 | |\n')
        job = self.job(); ticked = {text for text, out in self.rows(job) if not out}
        self.assertEqual(ticked, {'남궁민수', '김철', '김가상', '황보가람'})
        groups = {g['name']: g['tier'] for g in self.app.markdown_batch.name_groups(job)['groups']}
        self.assertEqual(groups, {'남궁민수': 'sure', '김철': 'check', '김가상': 'sure', '황보가람': 'sure'}, '김철 would also mask 김철수')

    def test_a_note_that_fails_names_nobody(self):
        self.use(['김가상']); self.write('노트/a.md', '본문의 김가상 이야기.\n'); self.write('노트/c.md', '또 김가상 이야기.\n')
        self.write('노트/b.md', '이름: 김가상\n'); bad = next(self.source.rglob('b.md')); bad.write_bytes('이름: 김가상\n\n'.encode() + b'\xff\xfe\n')
        manager = self.app.markdown_batch
        def scan():
            scope = manager.open(str(self.source), True); job = manager.preview(scope['id'], {'all': True}, NAME)['id']; manager.threads[job].join(30); return job
        job = scan(); self.assertEqual((manager.status(job)['failed_documents'], self.rows(job)), (1, [('김가상', True)] * 2))
        self.write('노트/d.md', '이름: 김가상\n'); self.assertEqual({x for _, x in self.rows(scan())}, {False}, 'a later note the rules read ticks them all')

    def test_a_spaced_place_is_ticked_with_the_name_the_rules_found(self):
        self.use(['김 서윤']); self.write('노트/a.md', '그날 김 서윤 이야기.\n'); self.write('노트/b.md', '이름: 김서윤\n\n또 김 서윤 이야기.\n')
        self.assertEqual({x for _, x in self.rows(self.job())}, {False})

    def test_a_note_saved_while_the_model_reads_it_is_read_again(self):
        self.use(['윤하늘']); self.write('노트/a.md', '아무도 없다.\n'); note = next(self.source.rglob('a.md')); real = name_model.Session.spans; seen = []
        def spans(session, sha, data):
            found = real(session, sha, data); seen.append(found)
            if len(seen) == 1: note.write_text('어제 윤하늘 이야기.\n', 'utf-8')
            return found
        with patch.object(name_model.Session, 'spans', spans): job = self.job()
        self.assertEqual((len(seen), self.rows(job)), (2, [('윤하늘', True)]))

    def test_a_word_told_to_skip_stays_out(self):
        self.use(['윤하늘']); self.write('노트/a.md', '어제 윤하늘 이야기.\n'); manager = self.app.markdown_batch
        manager.name_skip('add', ['윤하늘'])
        self.assertEqual([(g['name'], g['skipped']) for g in manager.name_groups(self.job())['groups']], [('윤하늘', True)])

    def test_the_model_is_asked_only_for_the_automatic_search_and_once_per_text(self):
        self.use(['윤하늘']); self.write('노트/a.md', '어제 윤하늘 이야기.\n')
        job = self.job([{'mode': 'mask', 'pattern_kind': 'phone', 'needle': '', 'mask_style': 'all'}])
        self.assertEqual((self.started, self.app.markdown_batch.status(job)['name_detection']), (0, None))
        self.job(); self.job(); self.assertEqual(self.started, 1, 'the second preview of the same text starts nothing')

    def test_without_a_model_the_rules_go_on_and_the_status_says_so(self):
        reset(); self.write('노트/a.md', '이름: 김가상\n어제 윤하늘 이야기.\n'); self.write('노트/b.md', '이름: 박서연\n')
        with patch.object(name_model, 'installed', lambda: False): job = self.job()
        status = self.app.markdown_batch.status(job)
        self.assertEqual(status['state'], 'preview_ready'); self.assertEqual(sorted(self.rows(job)), [('김가상', False), ('박서연', False)])
        self.assertEqual((status['name_detection']['method'], status['name_detection']['model']),
                         ('offline_context_rules', {'read': 0, 'rules_only': 2, 'reasons': {'NOT_INSTALLED': 2}}))

    def test_a_worker_that_refuses_is_asked_once(self):
        for code in ('NETWORK_OPEN', 'FILES_CHANGED', 'LOAD_FAILED'):
            with self.subTest(code):
                self.use([], repr({'error': code})); self.write('노트/a.md', '이름: 김가상\n'); self.write('노트/b.md', '이름: 박서연\n')
                self.assertEqual(self.app.markdown_batch.status(self.job())['name_detection']['model']['reasons'], {code: 2}); self.assertEqual(self.started, 1)

    def test_one_bad_note_does_not_take_the_others(self):
        for word, code in (('죽어라', 'STOPPED'), ('실패해라', 'NOTE_FAILED'), ('헛소리', 'STOPPED')):
            with self.subTest(word):
                self.use(['윤하늘']); self.write('노트/a.md', '어제 윤하늘 이야기.\n'); self.write('노트/b.md', word + '\n\n이름: 김가상\n'); self.write('노트/c.md', '그제 윤하늘 이야기.\n')
                job = self.job(); model = self.app.markdown_batch.status(job)['name_detection']['model']
                self.assertEqual((model['read'], model['reasons']), (2, {code: 1})); self.assertIn(('김가상', False), self.rows(job))

    def test_a_note_that_takes_too_long_is_left_to_the_rules(self):
        self.use(['윤하늘']); self.write('노트/a.md', '멈춰라\n\n이름: 김가상\n')
        with patch.object(name_model, 'NOTE_SECONDS', 0.5): job = self.job()
        self.assertEqual(self.app.markdown_batch.status(job)['name_detection']['model']['reasons'], {'TIMEOUT': 1}); self.assertEqual(self.rows(job), [('김가상', False)])

    def test_a_very_large_note_is_left_to_the_rules(self):
        self.use(['윤하늘']); self.write('노트/a.md', '이름: 김가상\n')
        with patch.object(name_model, 'MAX_NOTE_BYTES', 5): job = self.job()
        self.assertEqual(self.app.markdown_batch.status(job)['name_detection']['model']['reasons'], {'NOTE_TOO_LARGE': 1}); self.assertEqual(self.started, 0)

    def test_cancelling_ends_the_worker_at_once(self):
        self.use([]); self.write('노트/a.md', '멈춰라\n'); manager = self.app.markdown_batch
        scope = manager.open(str(self.source), recursive=True); job = manager.preview(scope['id'], {'all': True}, NAME)['id']
        until = time.monotonic() + 10
        while name_model._worker is None and time.monotonic() < until: time.sleep(0.02)
        process = name_model._worker.process; manager.cancel(job); manager.threads[job].join(10)
        self.assertEqual(manager.status(job)['state'], 'cancelled'); self.assertIsNotNone(process.poll())

    def test_two_previews_share_one_worker(self):
        self.use(['윤하늘']); done = []
        def read(text):
            data = text.encode()
            with name_model.Session(lambda: False) as model: ready.wait(5); done.append(model.spans(hashlib.sha256(data).hexdigest(), data))
        ready = threading.Barrier(4); threads = [threading.Thread(target=read, args=('%d 윤하늘' % i,)) for i in range(4)]
        for t in threads: t.start()
        for t in threads: t.join(10)
        self.assertEqual(done, [((2, 11),)] * 4); self.assertIsNone(name_model._worker); self.assertLessEqual(self.started, 2)


class PlaceTests(unittest.TestCase):
    def test_what_stands_behind_a_name_is_left_out_and_what_is_no_korean_name_is_dropped(self):
        for text, name in (('김가상', '김가상'), ('김가상은', '김가상'), ('김가상 선생님께서', '김가상'), ('김 서윤', '김 서윤'), ('이준', '이준'), ('서은', '서은'),
                           ('남궁민수', '남궁민수'), ('남궁다은', '남궁다은'), ('김가상에게는', '김가상'), ('김가상에서', '김가상'), ('김가상 교장선생님께서는', '김가상'), ('김가상 담임선생님', '김가상'), ('작성자', ''), ('Kim', ''), ('김', ''), ('김가상\n박서연', ''), ('가나다라마바사', '')):
            with self.subTest(text): self.assertEqual(text[:name_model.tidy(text)], name)

    def test_a_place_past_the_end_of_a_block_belongs_to_another_block(self):
        text = '가 윤하늘'; offsets = array('Q', [0])
        for char in text: offsets.append(offsets[-1] + len(char.encode()))
        self.assertEqual(name_model.merge(text, 100, offsets, [], ((0, 9), (104, 113), (113, 122))), [(2, 5, 'model')])
        self.assertEqual(name_model.merge(text, 100, offsets, [(2, 5, 'line')], ((104, 113),)), [(2, 5, 'line')])

    def test_the_model_alone_never_makes_a_name_sure(self):
        self.assertEqual(name_score.score('김가상', {'model': 90}, 90, 40)[1], 'check')
        self.assertEqual(name_score.score('김가상', {'model': 3, 'honorific': 1}, 4, 2)[1], 'sure')


class FolderTests(unittest.TestCase):
    def test_a_built_app_uses_only_the_model_in_its_checked_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve(); module = root / 'candidate/omniforge/name_model.py'
            with patch.object(name_model, '__file__', str(module)), patch.dict(os.environ, OMNIFORGE_NAME_MODEL='/elsewhere'):
                self.assertEqual(name_model.folder(), Path('/elsewhere'), 'development')
                (root / 'portable-payload.json').write_text('{}')
                self.assertEqual(name_model.folder(), root / 'runtime/name-model')


class WorkerTests(unittest.TestCase):
    def test_bytes_pieces_and_pins(self):
        self.assertEqual(name_model_worker.in_bytes('a😀윤하늘 b', [(2, 5), (6, 7)]), [[5, 14], [15, 16]])
        text = '한 줄\r\n' * 500; cut = list(name_model_worker.pieces(text))
        self.assertEqual(''.join(p for _, p in cut), text); self.assertTrue(all(text[a:a + len(p)] == p and len(p) <= 600 for a, p in cut))
        folder = Path(tempfile.mkdtemp(prefix='name-model-')); self.addCleanup(shutil.rmtree, folder, True)
        self.assertFalse(name_model_worker.verified(folder), 'missing files are not verified')
        for name in name_model_worker.MODEL_FILES: (folder / name).write_bytes(b'x')
        self.assertFalse(name_model_worker.verified(folder), 'changed files are not verified')

    def test_the_telemetry_switch_is_set_before_the_library_can_load(self):
        source = Path(name_model_worker.__file__).read_text('utf-8')
        self.assertEqual(os.environ.get('ORT_DISABLE_TELEMETRY'), '1'); self.assertLess(source.index("os.environ['ORT_DISABLE_TELEMETRY'] = '1'"), source.index('import onnxruntime'))
        self.assertLess(source.index('if not network_closed()'), source.index('finder = Finder('))


@unittest.skipUnless(os.environ.get('OMNIFORGE_TEST_NAME_MODEL'), 'OMNIFORGE_TEST_NAME_MODEL names no model folder')
class RealModelTests(unittest.TestCase):
    def setUp(self):
        change = patch.dict(os.environ, OMNIFORGE_NAME_MODEL=os.environ['OMNIFORGE_TEST_NAME_MODEL']); change.start(); self.addCleanup(change.stop)
        reset(); self.addCleanup(reset)

    def test_the_real_model_reads_prose_with_the_network_denied(self):
        data = '# 연수 후기 😀\r\n\r\n이번 연수에서는 박서연 선생님이 먼저 발표했고, 점심에는 최민호와 이야기를 나누었다.\r\n'.encode()
        with name_model.Session(lambda: False) as model: spans = model.spans(hashlib.sha256(data).hexdigest(), data)
        self.assertEqual([data[a:b].decode()[:3] for a, b in spans], ['박서연', '최민호'])

    def test_with_the_network_open_the_worker_loads_nothing(self):
        with patch.object(name_model, 'network_denied', lambda command: command), name_model.Session(lambda: False) as model:
            with self.assertRaisesRegex(name_model.Unavailable, 'NETWORK_OPEN'): model.spans('x', b'x')


if __name__ == '__main__':
    unittest.main()
