"""Vault sync: web documents are on by default, a saved page's own pieces are left out, old settings get html once (synthetic)."""
import json
import tempfile
import unittest
from pathlib import Path
from omniforge import vault_sync as vs


class HtmlDefault(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name) / '원본'
        self.source.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def put(self, rel, text='<p>가상 본문</p>'):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_html_is_on_by_default_and_a_new_pair_starts_with_it(self):
        self.assertLessEqual({'html', 'htm'}, set(vs.DEFAULT_EXTENSIONS))
        _, settings = vs.Store(Path(self.temp.name) / 'store', 'a' * 32).load()
        self.assertLessEqual({'html', 'htm'}, set(settings['extensions']))

    def test_a_saved_pages_own_pieces_are_listed_as_excluded(self):
        self.put('수업/안내.html')
        self.put('수업/안내_files/frame.html')
        self.put('수업/안내_files/깊은/ad.htm')
        self.put('기사.files/part.html')
        self.put('수업/안내_files/첨부.txt', '가상 글')
        self.put('내_files_목록/진짜.html')
        docs, excluded, _ = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        self.assertEqual(sorted(r['rel'] for r in docs), ['내_files_목록/진짜.html', '수업/안내.html', '수업/안내_files/첨부.txt'])
        self.assertEqual(sorted((r['rel'], r['reason']) for r in excluded),
                         [('기사.files/part.html', 'web_page_parts'), ('수업/안내_files/frame.html', 'web_page_parts'),
                          ('수업/안내_files/깊은/ad.htm', 'web_page_parts')])

    def test_html_switched_off_reads_as_not_selected_even_inside_a_page_folder(self):
        self.put('안내_files/frame.html')
        _, excluded, _ = vs.scan_source(self.source, ('pdf',))
        self.assertEqual([(r['rel'], r['reason']) for r in excluded], [('안내_files/frame.html', 'not_selected')])

    def test_settings_saved_before_get_html_once_and_a_later_off_stays_off(self):
        store = vs.Store(Path(self.temp.name) / 'store', 'b' * 32)
        old = {'schema': vs.SCHEMA, 'version': 1, 'saved_at': '2026-12-01T00:00:00+09:00',
               'settings': {'folders': {}, 'pairs': {}, 'extensions': ['pdf', 'hwp']}}
        (store.folder / 'settings-0001.json').write_text(json.dumps(old), encoding='utf-8')
        version, settings = store.load()
        self.assertEqual((version, settings['extensions']), (1, ['pdf', 'hwp', 'html', 'htm']))
        # The person switches html off and saves: the new file carries the mark and html stays off.
        store.save(1, vs.validate_settings({**settings, 'extensions': ['pdf', 'hwp']}))
        version, settings = store.load()
        self.assertEqual((version, settings['extensions']), (2, ['pdf', 'hwp']))
        self.assertIs(json.loads((store.folder / 'settings-0002.json').read_text())['html_offered'], True)

    def test_the_screen_names_the_new_reason(self):
        text = (Path(vs.__file__).parent / 'web_static/vault_sync.js').read_text(encoding='utf-8')
        self.assertIn("web_page_parts:'저장한 웹페이지의 부속 파일(…_files 폴더)'", text)


if __name__ == '__main__':
    unittest.main()
