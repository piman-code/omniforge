"""구조 정리: request text for an outside AI and its answer back as candidates.

Synthetic folders only. No AI is called anywhere: the "answers" are strings written here.
"""
import json, tempfile, time, unittest
from pathlib import Path
from test_note_operations import App
from omniforge import document_grades as g, note_operations as n, structure_ai as ai, structure_jobs as s


class StructureAITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='structure-ai-'); self.root = Path(self.temp.name).resolve()
        self.app = App(self.root); self.source = self.root / 'input'; self.source.mkdir(); self.output = self.root / 'output'; self.output.mkdir()
    def tearDown(self): s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()
    def write(self, name, text):
        path = self.source / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
    def scan(self):
        key = s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': True})['scan_job_id']
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            value = s.status(self.app, key)
            if not value['worker_active']:
                self.assertEqual(value['phase'], 'ready', value.get('error')); return key, value['result']
            time.sleep(.01)
        self.fail('worker timeout')
    def call(self, action, **body): return n.operation(self.app, action, body)
    def rows(self, key):
        with s.db(s.folder_for(self.app, key)) as c: return s.candidates(c, 0, 100)
    def notes(self):
        # 3등급 folder; one 2등급 and one 1등급 note by front matter.
        g.save(self.app.root, self.source, 3)
        self.write('수업/광합성 실험.md', '# 준비물\n본문 비밀문장 가\n## 절차\n[[수업/평가 기준]]\n')
        self.write('수업/평가 기준.md', '# 채점\n본문 비밀문장 나\n')
        self.write('수업/가상초등학교 김가상 학생 상담 기록.md', '# 상담 내용\n본문 비밀문장 다\n')
        self.write('수업/민감 메모.md', '---\n등급: 2\n---\n# 민감 제목\n')
        self.write('수업/생활기록부 원본.md', '---\n등급: 1\n---\n# 식별 제목\n')
        self.write('수업/식물 관찰.md', '# 관찰 일지\n')

    def prompt(self, key, preview, **more):
        return self.call('notes/structure-prompt', preview_id=key, fingerprint=preview['fingerprint'], **more)

    def test_prompt_holds_structure_only_and_masks_names(self):
        self.notes(); key, preview = self.scan()
        value = self.prompt(key, preview)
        text = value['prompt']
        self.assertEqual((value['total'], value['included'], value['held']), (6, 4, 2))
        self.assertEqual(value['grade_counts'], {'1': 1, '2': 1, '3': 4})
        self.assertFalse(value['ai_used']); self.assertFalse(value['body_included'])
        for absent in ('비밀문장', '민감', '생활기록부', '식별 제목', '가상초등학교', '김가상', str(self.source), str(self.root)):
            self.assertNotIn(absent, text)
        self.assertIn('[학교] [이름] 학생 상담 기록', text); self.assertGreaterEqual(value['masked_count'], 2)
        data = json.loads(text.split('--- 자료 JSON 시작 ---\n')[1].split('\n--- 자료 JSON 끝 ---')[0])
        self.assertEqual(data['scan'], value['scan']); self.assertEqual(len(data['notes']), 4)
        by_title = {x['title']: x for x in data['notes']}
        self.assertEqual(set(by_title['광합성 실험']), {'id', 'folder', 'title', 'headings', 'links'})
        self.assertEqual(by_title['광합성 실험']['headings'], ['절차', '준비물'])
        self.assertEqual(by_title['광합성 실험']['links'], [by_title['평가 기준']['id']])
        # A word the detector cannot know is hidden when the user names it.
        self.assertNotIn('광합성', self.prompt(key, preview, names=['광합성'])['prompt'])
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_OPTIONS_INVALID'): self.prompt(key, preview, names=[''])
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_PREVIEW_STALE'): self.call('notes/structure-prompt', preview_id=key, fingerprint='0' * 64)

    def test_default_grade_two_folder_gives_no_prompt(self):
        self.write('a.md', '# 가\n'); self.write('b.md', '# 나\n')
        key, preview = self.scan()
        value = self.prompt(key, preview)
        self.assertEqual((value['prompt'], value['included'], value['held']), ('', 0, 2))

    def tokens(self, key, preview):
        data = self.prompt(key, preview)['prompt'].split('--- 자료 JSON 시작 ---\n')[1].split('\n--- 자료 JSON 끝 ---')[0]
        return {x['title']: x['id'] for x in json.loads(data)['notes']}, json.loads(data)['scan']

    def test_answer_becomes_candidates_and_applies_through_the_usual_copy(self):
        self.notes(); key, preview = self.scan()
        t, code = self.tokens(key, preview)
        before = {r['id'] for r in self.rows(key)}
        answer = {'scan': code, 'links': [
            {'from': t['식물 관찰'], 'to': t['광합성 실험'], 'reason': '관찰과 실험이\n이어짐 [[다른 노트]] <b>'},
            {'from': t['식물 관찰'], 'to': t['광합성 실험'], 'reason': '반복'},            # duplicate
            {'from': t['광합성 실험'], 'to': t['평가 기준']},                              # already linked
            {'from': t['평가 기준'], 'to': t['평가 기준']},                                # self
            {'from': 'N0003', 'to': t['평가 기준']},                                        # 2등급 note: never in the request
            {'from': 'N9999', 'to': t['평가 기준']}]}                                       # unknown number
        result = self.call('notes/structure-import', preview_id=key, fingerprint=preview['fingerprint'],
                           answer='설명입니다.\n```json\n' + json.dumps(answer, ensure_ascii=False) + '\n```\n')
        self.assertEqual((result['received'], result['added']), (6, 1))
        self.assertEqual(result['skipped'], {'not_in_request': 2, 'self': 1, 'already_linked': 1, 'duplicate': 1, 'grade': 0, 'name': 0})
        new = result['status']['preview']
        self.assertNotEqual(new['fingerprint'], preview['fingerprint']); self.assertEqual(new['reason_counts']['ai_suggestion'], 1)
        added = [r for r in self.rows(key) if r['id'] not in before]
        self.assertEqual(len(added), 1)
        row = added[0]
        self.assertEqual((row['path'], row['links'], row['reason'], row['addition']), ('수업/식물 관찰.md', ['수업/광합성 실험'], 'ai_suggestion', '\n\n- [[수업/광합성 실험]]\n'))
        self.assertEqual(row['evidence'], ['관찰과 실험이 이어짐 [[다른 노트]] <b>'], 'the AI wording is evidence on screen only')
        # The old fingerprint is stale; the same answer again adds nothing.
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_PREVIEW_STALE'):
            self.call('notes/structure-import', preview_id=key, fingerprint=preview['fingerprint'], answer=json.dumps(answer))
        again = self.call('notes/structure-import', preview_id=key, fingerprint=new['fingerprint'], answer=json.dumps(answer))
        self.assertEqual(again['added'], 0); self.assertEqual(again['status']['preview']['fingerprint'], new['fingerprint'])
        # Leaving the kind out, as the screen does at first, selects nothing of it.
        body = {'preview_id': key, 'fingerprint': new['fingerprint'], 'selected_ids': ['*'], 'excluded_reasons': ['ai_suggestion']}
        self.assertNotIn(row['id'], {r['id'] for r in n.review(self.app, body)['candidates']})
        # Chosen, it goes through the ordinary copy: the note gains the app's own line and nothing of the AI's text.
        body = {'preview_id': key, 'fingerprint': new['fingerprint'], 'selected_ids': [row['id']]}
        review = n.review(self.app, body)
        s.operation(self.app, 'notes/structure-start-apply', {**body, 'selection_fingerprint': review['selection_fingerprint'], 'output_root': str(self.output), 'confirm_references': True})
        deadline = time.monotonic() + 120
        while s.status(self.app, key)['worker_active'] and time.monotonic() < deadline: time.sleep(.01)
        done = s.status(self.app, key)
        self.assertEqual(done['state'], 'completed', done.get('error'))
        copied = (Path(done['result']['output_root']) / '수업/식물 관찰.md').read_text()
        self.assertEqual(copied, '# 관찰 일지\n\n\n- [[수업/광합성 실험]]\n')
        self.assertEqual((self.source / '수업/식물 관찰.md').read_text(), '# 관찰 일지\n', 'the original is untouched')

    def test_answers_outside_the_agreed_shape_change_nothing(self):
        self.notes(); key, preview = self.scan()
        t, code = self.tokens(key, preview)
        folder = s.folder_for(self.app, key); sealed = s.sha_file(folder / 'scan.sqlite')
        link = {'from': t['식물 관찰'], 'to': t['광합성 실험']}
        cases = {
            'AI_ANSWER_FORMAT': ['', '표로 정리했습니다', '[1,2]', json.dumps({'scan': code}), json.dumps({'scan': code, 'links': [link], 'extra': 1}),
                                 json.dumps({'scan': code, 'links': [{**link, 'note': 'x'}]}), json.dumps({'scan': code, 'links': [{'from': '수업/식물 관찰', 'to': t['광합성 실험']}]}),
                                 json.dumps({'scan': code, 'links': [{**link, 'reason': 5}]}), '```json\n{}\n```\n```json\n{}\n```', '{"scan": "' + code + '", "links": ['],
            'AI_ANSWER_OTHER_SCAN': [json.dumps({'scan': 'f' * 12, 'links': [link]})],
            'AI_ANSWER_LIMIT': [json.dumps({'scan': code, 'links': [link] * (ai.MAX_LINKS + 1)}), '{' + ' ' * ai.MAX_ANSWER + '}'],
        }
        for code_name, answers in cases.items():
            for answer in answers:
                with self.subTest(answer=answer[:60]), self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_' + code_name):
                    self.call('notes/structure-import', preview_id=key, fingerprint=preview['fingerprint'], answer=answer)
        self.assertEqual(s.sha_file(folder / 'scan.sqlite'), sealed)
        self.assertEqual(s.status(self.app, key)['preview']['fingerprint'], preview['fingerprint'])

    def test_import_refused_after_folder_grade_changes(self):
        self.notes(); key, preview = self.scan()
        t, code = self.tokens(key, preview)
        g.save(self.app.root, self.source, 2)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_GRADES_CHANGED'):
            self.call('notes/structure-import', preview_id=key, fingerprint=preview['fingerprint'],
                      answer=json.dumps({'scan': code, 'links': [{'from': t['식물 관찰'], 'to': t['광합성 실험']}]}))


if __name__ == '__main__':
    unittest.main()
