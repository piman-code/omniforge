"""python -m omniforge.mask_folder: a masked copy of a whole Markdown folder, and nothing else left behind.

Synthetic notes only. The name list is the app's own template (홍길동, 허준).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from omniforge import mask_folder, xlsx_names

SOURCE = Path(__file__).resolve().parents[1] / 'src'
NAMES = ('홍길동', '허준')
PHONE = '010-1234-5678'
MAIL = 'gildong@example.com'
NOTE = (f'---\ntitle: 홍길동 상담\ntags: [홍길동]\n---\n# 상담 기록\n\n홍길동 학생 보호자 연락처 {PHONE}, 메일 {MAIL}\n'
        f'[[홍길동]] 과 [허준](people/허준.md), `홍길동`\n\n| 이름 | 전화 |\n|---|---|\n| 허준 | {PHONE} |\n')
SECRETS = NAMES + (PHONE, MAIL, 'gildong')


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = mask_folder.main([str(a) for a in argv])
        except SystemExit as stop:   # argparse
            code = stop.code
    return code, out.getvalue(), err.getvalue()


def tree(root):
    """{relative path: bytes} for every file under root, links not followed."""
    result = {}
    for folder, dirs, files in os.walk(root):
        for name in files:
            path = Path(folder) / name
            result[path.relative_to(root).as_posix()] = b'<link>' if path.is_symlink() else path.read_bytes()
        for name in dirs:
            if (Path(folder) / name).is_symlink(): result[(Path(folder) / name).relative_to(root).as_posix()] = b'<link>'
    return result


class MaskFolder(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.src, self.dst = self.root / 'notes', self.root / 'copy'
        (self.src / '상담' / '1학기').mkdir(parents=True)
        (self.src / '상담' / '1학기' / '기록.md').write_text(NOTE, encoding='utf-8')
        (self.src / '빈 문서.md').write_text('가릴 것이 없는 문서\r\n둘째 줄\n', encoding='utf-8', newline='')
        (self.src / '그림.png').write_bytes(b'\x89PNG')
        (self.src / '메모.txt').write_text(PHONE, encoding='utf-8')
        self.xlsx = self.root / 'names.xlsx'
        self.xlsx.write_bytes(xlsx_names.template_bytes())
        self.addCleanup(self.temp.cleanup)

    def summary(self, *extra, code=0):
        got, out, err = call('--src', self.src, '--dst', self.dst, '--json', *extra)
        self.assertEqual(got, code, out + err)
        self.assertEqual(err, '')
        return json.loads(out)

    def test_whole_copy_with_listed_names_masked(self):
        before = tree(self.src)
        result = self.summary('--names-xlsx', self.xlsx, '--apply')
        self.assertEqual(tree(self.src), before)                       # the source is untouched
        copy = tree(self.dst)
        self.assertEqual(sorted(copy), ['빈 문서.md', '상담/1학기/기록.md'])   # every .md, nothing else, no temp file
        self.assertEqual(copy['빈 문서.md'], before['빈 문서.md'])       # written though nothing was masked, bytes kept
        text = copy['상담/1학기/기록.md'].decode('utf-8')
        for secret in SECRETS: self.assertNotIn(secret, text)
        self.assertIn('title: (이름) 상담', text)
        self.assertIn('tags: [(이름)]', text)                          # inside syntax too: tag, wikilink, link, code
        self.assertIn('[[(이름)]] 과 [(이름)](people/(이름).md), `(이름)`', text)
        self.assertIn('| (이름) | 010-****-**** |', text)
        self.assertIn('(이메일)', text)
        self.assertEqual((result['mode'], result['documents'], result['written'], result['unchanged']), ('apply', 2, 2, 0))
        self.assertEqual(result['masked'], {'email': 1, 'name_list': 8, 'phone': 2})
        self.assertEqual(result['names_in_syntax'], 5)
        self.assertEqual((result['skipped'], result['failed'], result['dst_only']), ([], [], []))

    def test_preview_writes_nothing(self):
        before = tree(self.root)
        result = self.summary('--names-xlsx', self.xlsx)
        self.assertEqual(tree(self.root), before)
        self.assertFalse(self.dst.exists())
        self.assertEqual((result['mode'], result['changed'], result['written']), ('preview', 2, 0))
        self.assertEqual(result['masked']['name_list'], 8)

    def test_default_kinds_without_a_list(self):
        result = self.summary('--apply')
        self.assertNotIn('name_list', result['kinds'])
        for risky in ('name', 'school', 'document_number', 'birth_date', 'secret', 'vehicle'):
            self.assertNotIn(risky, result['kinds'])
        text = (self.dst / '상담/1학기/기록.md').read_text(encoding='utf-8')
        self.assertIn('홍길동', text)            # no list: names stay
        self.assertNotIn(PHONE, text)

    def test_kinds_and_style(self):
        result = self.summary('--names-xlsx', self.xlsx, '--kinds', 'phone', '--style', 'all', '--apply')
        self.assertEqual(result['kinds'], ['phone', 'name_list'])
        text = (self.dst / '상담/1학기/기록.md').read_text(encoding='utf-8')
        self.assertIn(MAIL, text)                # e-mail was not asked for
        self.assertIn('[[(가림)]]', text)
        for secret in NAMES + (PHONE,): self.assertNotIn(secret, text)

    def test_rerun_rewrites_only_changed_notes(self):
        self.summary('--names-xlsx', self.xlsx, '--apply')
        stamp = {name: (self.dst / name).stat().st_mtime_ns for name in ('빈 문서.md', '상담/1학기/기록.md')}
        inode = (self.dst / '빈 문서.md').stat().st_ino
        again = self.summary('--names-xlsx', self.xlsx, '--apply')
        self.assertEqual((again['written'], again['unchanged']), (0, 2))
        self.assertEqual({name: (self.dst / name).stat().st_mtime_ns for name in stamp}, stamp)
        (self.src / '빈 문서.md').write_text(f'이제 허준 {PHONE}\n', encoding='utf-8')
        (self.src / '새 문서.md').write_text('새로 생긴 문서\n', encoding='utf-8')
        third = self.summary('--names-xlsx', self.xlsx, '--apply')
        self.assertEqual((third['written'], third['unchanged']), (2, 1))
        self.assertEqual((self.dst / '빈 문서.md').read_text(encoding='utf-8'), '이제 (이름) 010-****-****\n')
        self.assertNotEqual((self.dst / '빈 문서.md').stat().st_ino, inode)   # replaced through a temporary file
        self.assertEqual((self.dst / '상담/1학기/기록.md').stat().st_mtime_ns, stamp['상담/1학기/기록.md'])

    def test_nothing_is_deleted(self):
        self.summary('--apply')
        (self.dst / '손으로 넣은.txt').write_text('keep', encoding='utf-8')
        os.unlink(self.src / '빈 문서.md')
        result = self.summary('--apply')
        self.assertEqual(result['dst_only'], ['빈 문서.md'])
        self.assertTrue((self.dst / '빈 문서.md').is_file())
        self.assertTrue((self.dst / '손으로 넣은.txt').is_file())

    def test_overlap_is_refused(self):
        inside = self.src / 'copy'
        for src, dst in ((self.src, self.src), (self.src, inside), (inside, self.src), (self.src, self.src / '..' / 'notes')):
            if src == inside: inside.mkdir(exist_ok=True)
            before = tree(self.src)
            code, out, err = call('--src', src, '--dst', dst, '--apply')
            self.assertEqual((code, out), (2, ''))
            self.assertIn('SRC_DST_OVERLAP', err)
            self.assertEqual(tree(self.src), before)
        link = self.root / 'alias'
        os.symlink(self.src, link)
        self.assertEqual(call('--src', self.src, '--dst', link / 'out', '--apply')[0], 2)
        self.assertFalse((self.src / 'out').exists())

    def test_bad_arguments_exit_2(self):
        self.assertEqual(call('--src', self.src)[0], 2)
        self.assertEqual(call('--src', self.root / 'none', '--dst', self.dst)[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.xlsx)[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.dst, '--kinds', 'phone,nope')[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.dst, '--kinds', 'literal')[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.dst, '--kinds', 'name_list')[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.dst, '--style', 'first')[0], 2)
        self.assertEqual(call('--src', self.src, '--dst', self.dst, '--names-xlsx', self.root / 'none.xlsx')[0], 2)
        (self.root / 'bad.xlsx').write_bytes('not a workbook 홍길동'.encode('utf-8'))
        code, out, err = call('--src', self.src, '--dst', self.dst, '--names-xlsx', self.root / 'bad.xlsx', '--apply')
        self.assertEqual(code, 2)
        self.assertNotIn('홍길동', out + err)
        self.assertFalse(self.dst.exists())

    def test_links_hidden_folders_and_other_encodings_are_skipped(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / '밖.md').write_text('밖의 문서\n', encoding='utf-8')
        os.symlink(outside, self.src / '링크폴더')
        os.symlink(outside / '밖.md', self.src / '링크.md')
        for hidden in ('.obsidian', '.trash'):
            (self.src / hidden).mkdir()
            (self.src / hidden / '숨김.md').write_text(PHONE, encoding='utf-8')
        (self.src / '.숨김.md').write_text(PHONE, encoding='utf-8')
        (self.src / '옛 문서.md').write_bytes('한글'.encode('cp949'))
        result = self.summary('--apply')
        self.assertEqual({(row['path'], row['reason']) for row in result['skipped']},
                         {('링크폴더', 'symlink'), ('링크.md', 'symlink'), ('.obsidian', 'hidden'), ('.trash', 'hidden'),
                          ('.숨김.md', 'hidden'), ('옛 문서.md', 'not_utf8')})
        self.assertEqual(sorted(tree(self.dst)), ['빈 문서.md', '상담/1학기/기록.md'])
        self.assertEqual(result['documents'], 3)   # the two notes and the one that could not be read as UTF-8

    def test_a_link_in_the_copy_is_never_written_through(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'target.md').write_text('keep', encoding='utf-8')
        self.dst.mkdir()
        os.symlink(outside, self.dst / '상담')
        os.symlink(outside / 'target.md', self.dst / '빈 문서.md')
        result = self.summary('--apply', code=1)
        self.assertEqual({(row['path'], row['reason']) for row in result['failed']},
                         {('상담/1학기/기록.md', 'SYMLINK_IN_COPY'), ('빈 문서.md', 'SYMLINK_IN_COPY')})
        self.assertEqual(tree(outside), {'target.md': b'keep'})
        self.assertEqual(result['written'], 0)

    def test_output_never_holds_a_value_or_a_name(self):
        (self.src / '옛 문서.md').write_bytes('한글'.encode('cp949'))
        for extra in ((), ('--apply',), ('--json',), ('--json', '--apply')):
            code, out, err = call('--src', self.src, '--dst', self.dst, '--names-xlsx', self.xlsx, *extra)
            self.assertEqual(code, 0)
            for secret in SECRETS: self.assertNotIn(secret, out + err)
            self.assertNotIn(str(len(NAMES)) + '명', out)
        code, out, err = call('--src', self.src, '--dst', self.dst, '--names-xlsx', self.xlsx)
        self.assertIn('미리보기', out)
        self.assertIn('옛 문서.md (not_utf8)', out)
        # Nothing but the copies: no state, log or receipt beside them or beside the source.
        self.assertEqual(sorted(tree(self.dst)), ['빈 문서.md', '상담/1학기/기록.md'])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['copy', 'names.xlsx', 'notes'])

    def test_unreadable_folders_and_files_are_failures(self):
        locked, note = self.src / '잠긴 폴더', self.src / '잠긴 문서.md'
        locked.mkdir()
        (locked / '안.md').write_text('안의 문서\n', encoding='utf-8')
        note.write_text('읽을 수 없는 문서\n', encoding='utf-8')
        os.chmod(locked, 0); os.chmod(note, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        if os.access(note, os.R_OK): self.skipTest('this account reads everything')
        result = self.summary('--apply', code=1)
        self.assertEqual({(row['path'], row['reason']) for row in result['failed']},
                         {('잠긴 폴더', 'folder_unreadable'), ('잠긴 문서.md', 'read_failed')})
        self.assertEqual(result['written'], 2)       # the rest is still copied

    def test_unwritable_copy_folder_exits_2(self):
        parent = self.root / 'ro'
        parent.mkdir(); os.chmod(parent, 0o500)
        self.addCleanup(os.chmod, parent, 0o700)
        if os.access(parent, os.W_OK): self.skipTest('this account writes everywhere')
        code, out, err = call('--src', self.src, '--dst', parent / 'new', '--apply', '--json')
        self.assertEqual((code, json.loads(out)), (2, {'error': 'DST_NOT_WRITABLE'}))

    def test_decomposed_hangul_names_are_masked(self):
        import unicodedata
        (self.src / '분해.md').write_text(unicodedata.normalize('NFD', '홍길동 본문 [[홍길동]]\n'), encoding='utf-8')
        self.summary('--names-xlsx', self.xlsx, '--apply')
        self.assertEqual((self.dst / '분해.md').read_text(encoding='utf-8'), '(이름) 본문 [[(이름)]]\n')

    def test_masked_note_keeps_bom_and_line_endings(self):
        (self.src / '윈도.MD').write_bytes(f'\ufeff홍길동 {PHONE}\r\n끝\r'.encode('utf-8'))
        self.summary('--names-xlsx', self.xlsx, '--apply')
        self.assertEqual((self.dst / '윈도.MD').read_bytes(), '\ufeff(이름) 010-****-****\r\n끝\r'.encode('utf-8'))

    def test_a_file_under_the_temporary_name_is_not_ours(self):
        self.dst.mkdir()
        stray = self.dst / (mask_folder.TEMP_NAME % os.getpid())
        stray.write_text('user data', encoding='utf-8')
        result = self.summary('--apply', code=1)
        self.assertEqual(stray.read_text(encoding='utf-8'), 'user data')
        self.assertIn({'path': '빈 문서.md', 'reason': 'write_failed'}, result['failed'])
        self.assertTrue((self.dst / '상담/1학기/기록.md').is_file())
        self.assertEqual([p.name for p in (self.dst / '상담/1학기').iterdir()], ['기록.md'])

    def test_markers_are_not_searched_again(self):
        text, counts, inside = mask_folder.mask_text(
            '이름: 홍길동, 메일 a@example.com (가림) [[이름]]\n',
            mask_folder._rules(('email', 'name_list'), 'type', ['이름', '이메일', '홍길동']), 'type')
        self.assertEqual(text, '(이름): (이름), 메일 (이메일) (가림) [[(이름)]]\n')
        self.assertEqual(counts, {'email': 1, 'name_list': 3})

    def test_a_copy_whose_source_is_now_skipped_is_reported(self):
        self.summary('--apply')
        (self.src / '빈 문서.md').write_bytes('한글'.encode('cp949'))
        result = self.summary('--apply')
        self.assertEqual(result['dst_only'], ['빈 문서.md'])
        self.assertEqual(result['skipped'], [{'path': '빈 문서.md', 'reason': 'not_utf8'}])

    def test_json_errors(self):
        code, out, err = call('--src', self.src, '--dst', self.src, '--json')
        self.assertEqual((code, json.loads(out), err), (2, {'error': 'SRC_DST_OVERLAP'}, ''))
        code, out, err = call('--src', self.src, '--dst', self.dst, '--names-xlsx', self.root / 'none.xlsx', '--json')
        self.assertEqual((code, json.loads(out)), (2, {'error': 'NAMES_XLSX_UNREADABLE'}))

    def test_module_entry_point(self):
        env = dict(os.environ, PYTHONPATH=str(SOURCE), PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.run([sys.executable, '-B', '-m', 'omniforge.mask_folder', '--src', str(self.src), '--dst', str(self.dst),
                               '--names-xlsx', str(self.xlsx), '--apply', '--json'], env=env, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual((proc.returncode, proc.stderr), (0, ''))
        self.assertEqual(json.loads(proc.stdout)['written'], 2)
        self.assertTrue((self.dst / '상담/1학기/기록.md').is_file())


if __name__ == '__main__':
    unittest.main()
