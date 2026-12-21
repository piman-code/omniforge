"""[새 폴더] in the native folder picker (OmniForge.swift, NewFolderRules): the marked block is compiled on its own
with a small Swift driver and run against synthetic temporary folders. Names are checked (empty, '/', ':', '.',
'..', hidden, control characters, too long), the folder is made only inside the allowed root, a parent reached
through a link is refused, and nothing that already exists is replaced. The AppKit button and sheet are checked
by source reading only; a real click is left to the installed app."""
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile
import unicodedata
import unittest

SWIFT = Path(__file__).resolve().parents[1] / 'native/OmniForge.swift'

DRIVER = r'''
import Foundation
let args = CommandLine.arguments
let root = args[1], cases = try! JSONSerialization.jsonObject(with: Data(args[2].utf8)) as! [[String]]
var out: [[String: Any]] = []
for c in cases {
    if c[0] == "name" { out.append(["error": NewFolderRules.nameError(c[1]) as Any]) }
    else { let r = NewFolderRules.create(name: c[1], in: c[2], root: root); out.append(["path": r.path as Any, "error": r.error as Any]) }
}
let data = try! JSONSerialization.data(withJSONObject: out.map { $0.mapValues { $0 is NSNull ? NSNull() : $0 } }, options: [])
print(String(data: data, encoding: .utf8)!)
'''


def block():
    text = SWIFT.read_text(encoding='utf-8')
    found = re.search(r'// BEGIN NewFolderRules[^\n]*\n(.*?)// END NewFolderRules', text, re.S)
    assert found, 'NewFolderRules block missing'
    return found.group(1)


class NativeNewFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            swiftc = subprocess.check_output(['/usr/bin/xcrun', '--find', 'swiftc'], text=True).strip()
            sdk = subprocess.check_output(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('Swift toolchain not available; NewFolderRules not compiled')
        cls.work = tempfile.TemporaryDirectory(prefix='omniforge-new-folder-')
        work = Path(cls.work.name)
        (work / 'rules.swift').write_text('import Foundation\nimport Darwin\n' + block(), encoding='utf-8')
        (work / 'main.swift').write_text(DRIVER, encoding='utf-8')
        cls.binary = work / 'rules'
        subprocess.run([swiftc, str(work / 'rules.swift'), str(work / 'main.swift'), '-o', str(cls.binary), '-sdk', sdk,
                        '-module-cache-path', str(work / 'cache')], check=True, capture_output=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omniforge-new-folder-root-')
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / '허용 폴더'; (self.root / '수업' / '1학기').mkdir(parents=True)
        self.outside = self.base / '밖'; self.outside.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def run_cases(self, cases):
        proc = subprocess.run([str(self.binary), str(self.root), json.dumps(cases)], capture_output=True, text=True, timeout=30, check=True)
        return json.loads(proc.stdout)

    def tree(self):
        return sorted(str(p.relative_to(self.base)) for p in self.base.rglob('*'))

    def test_names_are_checked_before_anything_is_made(self):
        bad = ['', '   ', 'a/b', 'a:b', '.', '..', '.숨김', '줄\n바꿈', 'tab\there', 'nul\u0000x', 'del\u007fx', '가' * 86]
        before = self.tree()
        results = self.run_cases([['name', n] for n in bad] + [['create', n, str(self.root)] for n in bad])
        self.assertTrue(all(r['error'] for r in results), results)
        self.assertEqual(self.tree(), before, 'a refused name makes nothing')
        self.assertIsNone(self.run_cases([['name', '  2학기 자료 (복사본) ']])[0]['error'])
        self.assertIn('/ 나 :', self.run_cases([['name', 'a/b']])[0]['error'])

    def test_made_inside_the_folder_on_screen_and_only_inside_the_root(self):
        r = self.run_cases([['create', ' 2학기 ', str(self.root / '수업')], ['create', '새 폴더', str(self.root)]])
        # Foundation's standardized paths drop /private from /private/var (the temp folder); the picker shows the same form.
        # It may also hand back Korean in decomposed form; the file system treats both forms as one name.
        std = lambda p: unicodedata.normalize('NFC', str(p)[len('/private'):] if str(p).startswith('/private/var/') else str(p))
        self.assertEqual([std(x['path']) for x in r], [std(self.root / '수업' / '2학기'), std(self.root / '새 폴더')])
        self.assertTrue((self.root / '수업' / '2학기').is_dir() and (self.root / '새 폴더').is_dir())
        before = self.tree()
        refused = self.run_cases([['create', 'x', str(self.outside)], ['create', 'x', str(self.base)], ['create', 'x', str(self.root) + '/../밖'],
                                  ['create', 'x', str(self.root) + '-형제'], ['create', 'x', '/'], ['create', 'x', str(self.root / '없는 폴더')]])
        self.assertTrue(all(x['path'] is None and x['error'] for x in refused), refused)
        self.assertEqual(self.tree(), before, 'nothing made outside or in a missing folder')

    def test_existing_names_and_links_are_never_used(self):
        (self.root / '수업' / '기존').mkdir(); (self.root / '수업' / '파일').write_text('그대로')
        os.symlink(self.outside, self.root / '바로가기')
        os.symlink(self.outside / '없음', self.root / '수업' / '끊긴 링크')
        r = self.run_cases([['create', '기존', str(self.root / '수업')], ['create', '파일', str(self.root / '수업')],
                            ['create', 'x', str(self.root / '바로가기')], ['create', '끊긴 링크', str(self.root / '수업')]])
        self.assertTrue(all(x['path'] is None for x in r), r)
        self.assertIn('이미 있어요', r[0]['error']); self.assertIn('이미 있어요', r[1]['error'])
        self.assertIn('바로가기', r[2]['error'])
        self.assertEqual((self.root / '수업' / '파일').read_text(), '그대로')
        self.assertEqual(list(self.outside.iterdir()), [], 'nothing made through a link')

    def test_picker_wiring_offers_create_but_no_delete(self):
        text = SWIFT.read_text(encoding='utf-8')
        selector = text[text.index('final class FolderSelector'):text.index('final class XlsxSelector')]
        self.assertIn('let newFolderButton = NSButton(title:"새 폴더"', selector)
        self.assertIn('NewFolderRules.create(name:name,in:parentPath,root:allowedRoot)', selector)
        self.assertIn('keepOnFailure:true', selector)
        rules = block()
        for word in ('remove', 'unlink', 'rmdir', 'trash', 'removeItem', 'rename'):
            self.assertNotIn(word, rules + selector.split('func newFolder')[1].split('@objc func cancel')[0])


if __name__ == '__main__':
    unittest.main()
