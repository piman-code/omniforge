"""HTML files go through the same queue path as every other format (2026-12-25): a real conversion of synthetic HTML,
with a local server listening on every address the page points at. Nothing may connect to it."""
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from omniforge import convert as core, documents, library_plan, vault_sync
from omniforge.source_formats import detect_source_format

SRC = Path(documents.__file__).resolve().parent


class Listener:
    """Counts every connection made to 127.0.0.1:<port> while it is open."""

    def __init__(self):
        self.server = socket.socket()
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(16)
        self.server.settimeout(0.2)
        self.port = self.server.getsockname()[1]
        self.connections, self.stop = 0, False
        self.thread = threading.Thread(target=self.accept, daemon=True)
        self.thread.start()

    def accept(self):
        while not self.stop:
            try:
                peer, _ = self.server.accept()
            except OSError:
                continue
            self.connections += 1
            peer.close()

    def close(self):
        self.stop = True
        self.thread.join(5)
        self.server.close()


class HtmlConversion(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'
        base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='html-convert-test-', dir=base)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'source'
        self.source.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def put(self, name, data):
        path = self.source / name
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        return path

    def test_the_listener_counts_a_connection(self):
        listener = Listener()
        try:
            socket.create_connection(('127.0.0.1', listener.port), timeout=3).close()
            for _ in range(50):
                if listener.connections:
                    break
                threading.Event().wait(0.05)
        finally:
            listener.close()
        self.assertEqual(listener.connections, 1)

    def test_conversion_fetches_nothing_and_keeps_no_script(self):
        listener = Listener()
        site = f'http://127.0.0.1:{listener.port}'
        source = self.put('가정통신문.html', f'''<!DOCTYPE html><html><head><meta charset="utf-8"><title>창 제목</title>
<base href="{site}/"><link rel="stylesheet" href="{site}/a.css"><link rel="preload" href="{site}/font.woff2" as="font">
<meta http-equiv="refresh" content="0;url={site}/redirect"><style>@import url("{site}/b.css"); body{{background:url({site}/bg.png)}}</style>
<script src="{site}/a.js"></script><script>fetch("{site}/beacon"); document.write("스크립트가 쓴 글")</script></head>
<body onload="fetch('{site}/onload')"><h1>가정통신문</h1><p>학부모님께 <b>안내</b>드립니다. <a href="{site}/page">자세히</a></p>
<img src="{site}/pixel.gif" width="1" height="1"><img src="{site}/photo.png" alt="행사 사진" srcset="{site}/photo2x.png 2x">
<img src="relative.png" alt="옆 그림"><iframe src="{site}/frame"></iframe><object data="{site}/object"></object>
<video src="{site}/v.mp4" poster="{site}/poster.png"></video><svg><image href="{site}/svg.png"/></svg>
<table><tr><th>날짜</th><th>내용</th></tr><tr><td>3월 2일</td><td>입학식</td></tr><tr><td colspan="2">장소: 강당</td></tr></table>
<ul><li>준비물<ul><li>실내화</li></ul></li></ul><div style="display:none">숨긴 글</div><form action="{site}/submit"><input name="q" value="입력값"></form>
</body></html>''')
        before = source.read_bytes()
        try:
            run, record = documents.convert(source, self.root / 'runs', source_root=self.source, timeout=60)
        finally:
            listener.close()
        self.assertEqual(listener.connections, 0)
        markdown = (run / 'results/source.md').read_text(encoding='utf-8')
        self.assertTrue(markdown.startswith('# 가정통신문\n\n학부모님께 **안내**드립니다. [자세히]('))
        self.assertIn('[그림: 행사 사진](' + site + '/photo.png)', markdown)
        self.assertIn('(그림: 옆 그림 · 원본 옆 파일 relative.png)', markdown)
        self.assertIn('<tr><td colspan="2">장소: 강당</td></tr>', markdown)
        self.assertIn('- 준비물\n  - 실내화', markdown)
        for gone in ('![', 'script', '스크립트가 쓴 글', '숨긴 글', '입력값', 'pixel.gif', 'beacon', 'a.css', 'onload', '창 제목', 'frame', 'v.mp4'):
            self.assertNotIn(gone, markdown, gone)
        self.assertEqual(record['engine']['name'], 'Local HTML adapter')
        self.assertEqual(record['input_format'], 'html')
        self.assertEqual(record['processing']['actual_engine'], 'local-html')
        self.assertEqual(record['options']['html_policy'], 'no-fetch-no-script-v2')
        self.assertEqual(record['result_kind'], 'markdown')
        self.assertTrue(record['source_unchanged'])
        self.assertEqual(source.read_bytes(), before)
        quality = record['quality']
        self.assertEqual(quality['dimensions']['text_integrity']['missing_fragments'], 0)
        self.assertGreater(quality['dimensions']['text_integrity']['fragments_checked'], 8)
        for reason in ('html_hidden_elements_removed', 'html_images_not_copied', 'html_stylesheet_hidden_text_not_evaluated'):
            self.assertIn(reason, quality['review_reasons'])
        self.assertEqual(record['reference']['method'], 'local_html_visible_text_runs')
        document = json.loads((run / 'results/source.json').read_text(encoding='utf-8'))
        evidence = document['adapter_metadata']['html']
        self.assertEqual((evidence['network_access'], evidence['remote_resources_fetched'], evidence['scripts_executed']), (False, 0, False))
        self.assertEqual(evidence['title'], '창 제목')
        # The page itself is not kept beside the result: its scripts and hidden text must not travel with the note.
        names = [artifact['path'] for artifact in record['artifacts']]
        self.assertEqual(sorted(names), ['quality.json', 'source-reference.local.json', 'source.json', 'source.md'])
        for name in names:
            self.assertNotIn('숨긴 글', (run / 'results' / name).read_text(encoding='utf-8'), name)
        command = json.loads((run / 'logs/command.json').read_text())
        self.assertIn('local_document_worker.py', [Path(part).name for part in command])
        self.assertIn('html', command)

    def test_korean_encoded_htm_file(self):
        source = self.put('옛문서.htm', '<html><head><meta http-equiv="Content-Type" content="text/html; charset=euc-kr"></head>'
                                      '<body><h2>알림</h2><p>한글 인코딩 문서</p></body></html>'.encode('euc-kr'))
        detection = detect_source_format(source)
        self.assertEqual((detection['detected_format'], detection['engine'], detection['extension_mismatch']), ('html', 'local-html', False))
        run, record = documents.convert(source, self.root / 'runs', source_root=self.source, timeout=60)
        self.assertEqual((run / 'results/source.md').read_text(encoding='utf-8'), '## 알림\n\n한글 인코딩 문서\n')
        self.assertEqual(record['source_format'], 'htm')

    def test_unreadable_and_empty_pages_fail_with_a_named_reason(self):
        with self.assertRaisesRegex(ValueError, 'HTML_ENCODING_UNKNOWN'):
            documents.convert(self.put('깨짐.html', b'<p>\xff\xfe\xfd\x80\x81</p>'), self.root / 'runs', source_root=self.source, timeout=60)
        with self.assertRaisesRegex(ValueError, 'EMPTY_MARKDOWN'):
            documents.convert(self.put('빈화면.html', '<html><body><script>x()</script><div hidden>숨김</div></body></html>'),
                              self.root / 'runs', source_root=self.source, timeout=60)
        with self.assertRaisesRegex(RuntimeError, 'HTML_NESTING_LIMIT'):
            documents.convert(self.put('깊음.html', '<div>' * 5000 + 'x'), self.root / 'runs', source_root=self.source, timeout=60)

    def test_a_pdf_named_html_is_not_read_as_html(self):
        source = self.put('사실은.html', b'%PDF-1.4\n%synthetic\n')
        detection = detect_source_format(source)
        self.assertEqual((detection['detected_format'], detection['extension_mismatch']), ('pdf', True))

    def test_the_html_worker_runs_through_the_network_denied_call(self):
        text = (SRC / 'documents.py').read_text(encoding='utf-8')
        self.assertEqual(text.count('deny_network=True'), 1)
        self.assertIn("if detection['detected_format'] in {'png', 'ppt', 'xls', 'txt','md','html'}:", text)

    def test_format_lists(self):
        self.assertLessEqual({'.html', '.htm'}, documents.EXTENSIONS)
        self.assertEqual((library_plan.ENGINES['html'], library_plan.ENGINES['htm']), ('local-html', 'local-html'))
        self.assertLessEqual({'html', 'htm'}, set(vault_sync.SUPPORTED))
        # On by default in the vault screen (2026-12-26); a saved page's own pieces are left out by the scan.
        self.assertTrue({'html', 'htm'} <= set(vault_sync.DEFAULT_EXTENSIONS))
        self.assertLessEqual({'html', 'htm'}, vault_sync.TEXT_IN_CODE)
        self.assertIn("'local-html':'내장 HTML 변환'", (SRC / 'web_static/workspace.js').read_text(encoding='utf-8'))
        readme = (SRC.parent.parent / 'README.md').read_text(encoding='utf-8')
        self.assertIn('EPUB, HTML, TXT', readme)


if __name__ == '__main__':
    unittest.main()
