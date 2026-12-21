"""Structure candidates ignore the section titles the converter writes into every converted note
("검증 범위", "자료와 확인할 점" …): two notes sharing only those are not paired. A real shared
title still pairs them. Synthetic notes only."""
import tempfile, time, unittest
from pathlib import Path
from test_note_operations import App
from omniforge import structure_jobs as s

CONVERTED = '# {title}\n\n# 텍스트 원문\n\n```text\n{body}\n```\n\n---\n\n## 자료와 확인할 점\n\n안내\n\n# 검토와 품질 안내\n\n## 검증 범위\n\n내용\n\n## 형식 공통 제한 · 실제 검출 코드와 구분\n\n내용\n'


class BoilerplateHeadingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='structure-boilerplate-'); self.root = Path(self.temp.name).resolve()
        self.app = App(self.root); self.source = self.root / 'notes'; self.source.mkdir()

    def tearDown(self):
        s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()

    def scan(self):
        key = s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': True})['scan_job_id']
        for _ in range(2000):
            value = s.status(self.app, key)
            if not value['worker_active']: break
            time.sleep(.01)
        self.assertEqual(value['state'], 'completed', value.get('error'))
        return value['result']

    def pairs(self, preview):
        return {(c['path'], c.get('related_path')) for c in preview['candidates']}

    def test_converted_notes_are_not_paired_by_converter_titles(self):
        # Two converted notes beside four hand-written ones: too few for the "most notes share it" rule.
        for name, title in (('상담.md', '상담 기록'), ('수업.md', '수업 계획')):
            (self.source / name).write_text(CONVERTED.format(title=title, body='본문 ' + title))
        for i in range(4):
            (self.source / f'메모 {i}.md').write_text(f'# 메모 {i}\n\n내용\n')
        preview = self.scan()
        self.assertEqual(preview['candidate_count'], 0, preview['candidates'])

    def test_a_real_shared_title_still_pairs(self):
        (self.source / '상담.md').write_text(CONVERTED.format(title='상담 기록', body='본문') + '\n## 3월 진로 상담\n')
        (self.source / '진로.md').write_text(CONVERTED.format(title='진로 메모', body='본문') + '\n## 3월 진로 상담\n')
        preview = self.scan()
        self.assertGreater(preview['candidate_count'], 0)
        evidence = {e for c in preview['candidates'] for e in (c.get('evidence') or [])}
        self.assertNotIn('검증 범위', evidence)
