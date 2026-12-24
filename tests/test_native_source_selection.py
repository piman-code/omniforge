"""Picking several source folders and files in the system Finder panel (OmniForge.swift, SourceSelectionRules):
the marked block is compiled on its own with a small Swift driver and run against synthetic temporary folders.
One folder is used whole; several items become the folder they share and each item's path below it; an item
outside the allowed root, reached through a link, or missing refuses the whole pick. The panel itself (NSOpenPanel)
is checked by source reading only; a real click is left to the built app."""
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
for paths in cases {
    let plan = SourceSelectionRules.plan(paths, root: root)
    out.append(["parent": plan.parent ?? NSNull(), "items": plan.items, "error": plan.error ?? NSNull()])
}
print(String(data: try! JSONSerialization.data(withJSONObject: out, options: []), encoding: .utf8)!)
'''


def std(path):
    """Swift's standardized path drops the /private prefix of /tmp and /var and may spell Hangul in the
    decomposed form (the server compares in NFC); compare without either difference."""
    text = unicodedata.normalize('NFC', str(path))
    return text[len('/private'):] if text.startswith('/private/') else text


def block():
    text = SWIFT.read_text(encoding='utf-8')
    found = re.search(r'// BEGIN SourceSelectionRules[^\n]*\n(.*?)// END SourceSelectionRules', text, re.S)
    assert found, 'SourceSelectionRules block missing'
    return found.group(1)


class NativeSourceSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            swiftc = subprocess.check_output(['/usr/bin/xcrun', '--find', 'swiftc'], text=True).strip()
            sdk = subprocess.check_output(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('Swift toolchain not available; SourceSelectionRules not compiled')
        cls.work = tempfile.TemporaryDirectory(prefix='omniforge-source-selection-')
        work = Path(cls.work.name)
        (work / 'rules.swift').write_text('import Foundation\n' + block(), encoding='utf-8')
        (work / 'main.swift').write_text(DRIVER, encoding='utf-8')
        cls.binary = work / 'rules'
        subprocess.run([swiftc, str(work / 'rules.swift'), str(work / 'main.swift'), '-o', str(cls.binary), '-sdk', sdk,
                        '-module-cache-path', str(work / 'cache')], check=True, capture_output=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omniforge-source-selection-root-')
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / '홈'
        for folder in ('활동/1학기', '활동/2학기/회의', '다른 곳'):
            (self.root / folder).mkdir(parents=True)
        for name in ('활동/계획.hwp', '활동/1학기/보고.pdf', '활동/2학기/회의/회의록.hwp', '다른 곳/메모.txt', '홈파일.txt'):
            (self.root / name).write_bytes(b'x')
        self.outside = self.base / '밖'
        self.outside.mkdir()
        (self.outside / '밖 문서.hwp').write_bytes(b'x')

    def tearDown(self):
        self.temp.cleanup()

    def plan(self, *cases):
        paths = [[str(self.root / p) if not os.path.isabs(p) else p for p in case] for case in cases]
        done = subprocess.run([str(self.binary), str(self.root), json.dumps(paths)], check=True, capture_output=True,
                              text=True, timeout=60)
        results = json.loads(done.stdout)
        for result in results:
            if result['parent'] is not None:
                result['parent'] = std(result['parent'])
            result['items'] = [unicodedata.normalize('NFC', item) for item in result['items']]
        return results

    def test_one_folder_is_used_whole(self):
        result, = self.plan(['활동'])
        self.assertEqual((result['parent'], result['items'], result['error']), (std(self.root / '활동'), [], None))

    def test_one_file_is_picked_inside_its_folder(self):
        result, = self.plan(['활동/계획.hwp'])
        self.assertEqual((result['parent'], result['items']), (std(self.root / '활동'), ['계획.hwp']))

    def test_folders_and_files_share_their_folder(self):
        result, = self.plan(['활동/2학기', '활동/계획.hwp', '활동/1학기', '활동/1학기'])
        self.assertEqual(result['parent'], std(self.root / '활동'))
        self.assertEqual(result['items'], ['1학기', '2학기', '계획.hwp'])

    def test_items_at_different_depths_meet_at_the_shared_folder(self):
        result, = self.plan(['활동/1학기/보고.pdf', '활동/2학기/회의/회의록.hwp'])
        self.assertEqual((result['parent'], result['items']),
                         (std(self.root / '활동'), ['1학기/보고.pdf', '2학기/회의/회의록.hwp']))

    def test_files_directly_in_the_root_are_allowed_but_far_apart_items_are_not(self):
        direct, apart = self.plan(['홈파일.txt'], ['활동/계획.hwp', '다른 곳/메모.txt'])
        self.assertEqual((direct['parent'], direct['items']), (std(self.root), ['홈파일.txt']))
        self.assertIsNone(apart['parent'])
        self.assertIn('서로 다른 위치', apart['error'])

    def test_outside_missing_and_empty_picks_are_refused(self):
        outside, mixed, missing, empty = self.plan([str(self.outside / '밖 문서.hwp')],
                                                   ['활동/계획.hwp', str(self.outside)], ['활동/없는 문서.hwp'], [])
        for result in (outside, mixed, missing, empty):
            self.assertIsNone(result['parent'])
            self.assertEqual(result['items'], [])
            self.assertTrue(result['error'])
        self.assertIn('홈 폴더 안', outside['error'])
        self.assertIn('홈 폴더 안', mixed['error'])

    def test_item_reached_through_a_link_is_refused(self):
        os.symlink(self.outside, self.root / '활동/밖으로')
        os.symlink(self.root / '활동/계획.hwp', self.root / '활동/계획 링크.hwp')
        through, link, folder = self.plan(['활동/밖으로/밖 문서.hwp'], ['활동/계획 링크.hwp'], ['활동/밖으로'])
        for result in (through, link, folder):
            self.assertIsNone(result['parent'])
            self.assertIn('링크', result['error'])

    def test_hidden_items_and_backslash_names_are_refused(self):
        (self.root / '활동/.숨김').mkdir()
        (self.root / '활동/.숨김/문서.hwp').write_bytes(b'x')
        (self.root / '활동/역\\슬래시.hwp').write_bytes(b'x')
        hidden, below, slash = self.plan(['활동/.숨김'], ['활동/계획.hwp', '활동/.숨김/문서.hwp'], ['활동/역\\슬래시.hwp'])
        for result in (hidden, below, slash):
            self.assertIsNone(result['parent'])
            self.assertEqual(result['items'], [])
            self.assertIn('고를 수 없어요', result['error'])

    def test_dotdot_spelling_cannot_leave_the_root(self):
        result, = self.plan([str(self.root / '활동/../../밖/밖 문서.hwp')])
        self.assertIsNone(result['parent'])

    def test_panel_wiring_in_the_app_source(self):
        text = SWIFT.read_text(encoding='utf-8')
        sources = text[text.index('func chooseSources(id: String, startPath: String)'):text.index('func chooseFolder(id: String, inputId: String')]
        self.assertIn('panel.canChooseFiles = true; panel.allowsMultipleSelection = true', sources)
        self.assertIn('SourceSelectionRules.plan(panel.urls.map { $0.path }, root: root)', sources)
        folder = text[text.index('func chooseFolderInFinder'):text.index('func chooseSources(id: String, startPath: String)')]
        self.assertIn('panel.canChooseFiles = false; panel.allowsMultipleSelection = false; panel.canCreateDirectories = true', folder)
        self.assertIn('SourceSelectionRules.problem(url.path, root: root) == nil', folder)
        # Finder refuses an item outside the home folder before the panel closes.
        self.assertIn('func panel(_ sender: Any, validate url: URL) throws', text)
        # The fixed-root modes keep the app's own picker.
        self.assertIn('guard usesFinderPanel else { chooseFolder(id: id, inputId: "of-vault-source-native", startPath: startPath, asSources: true); return }', sources)
        # A panel that cannot open answers the page instead of leaving it waiting.
        self.assertIn('window.attachedSheet == nil else { answerSources(id, ["parent":"","items":[String]()]); return }', sources)
        self.assertIn('var usesFinderPanel: Bool { config?.user_folder_selection == true && !args.contains("--self-test") }', text)


if __name__ == '__main__':
    unittest.main()
