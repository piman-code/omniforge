"""Files inside a folder the app wrote earlier results into are listed as excluded, not offered as documents."""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import vault_sync as vs


def pin(path):
    info = os.stat(path)
    return (info.st_dev, info.st_ino)


class ResultFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name).resolve() / '원본'
        for rel in ('수업/계획.txt', '변환 결과/노트/수업/계획.md', '변환 결과/노트/회의.md', '내 정리/변환 결과/메모.md'):
            path = self.source / rel; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('본문', encoding='utf-8')
        self.results = {pin(self.source / '변환 결과')}

    def scan(self, **options):
        docs, excluded, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS, **options)
        return [d['rel'] for d in docs], {e['rel']: e['reason'] for e in excluded}, dirs

    def test_without_a_known_result_folder_nothing_changes(self):
        docs, excluded, _ = self.scan()
        self.assertEqual(len(docs), 4); self.assertEqual(excluded, {})

    def test_files_below_a_result_folder_are_excluded_at_any_depth(self):
        docs, excluded, dirs = self.scan(result_folders=self.results)
        self.assertEqual(docs, ['내 정리/변환 결과/메모.md', '수업/계획.txt'], 'a folder that only shares the name stays')
        self.assertEqual(excluded, {'변환 결과/노트/수업/계획.md': 'earlier_result', '변환 결과/노트/회의.md': 'earlier_result'})
        self.assertFalse(any(d.startswith('변환 결과') for d in dirs), 'no vault folder is proposed for it')

    def test_picking_inside_the_result_folder_is_excluded_too(self):
        for scope in (['변환 결과/노트'], ['변환 결과/노트/회의.md'], ['변환 결과']):
            docs, excluded, _ = self.scan(scope=vs.validate_scope(scope), result_folders=self.results)
            self.assertEqual(docs, [], scope); self.assertTrue(excluded and set(excluded.values()) == {'earlier_result'}, scope)

    def test_the_service_asks_the_conversion_side_and_survives_no_answer(self):
        class Libraries:
            def __init__(self, roots): self.roots, self.asked = roots, []
            def _generated_output_roots(self, cfg): self.asked.append(cfg); return self.roots
        target = Path(self.tmp.name).resolve() / '볼트'; target.mkdir()
        app = type('App', (), {})(); app.root = Path(self.tmp.name) / 'state' / 'app'
        app.libraries = Libraries({self.source / '변환 결과', Path(self.tmp.name) / '없는 폴더'})
        service = vs.VaultSync.__new__(vs.VaultSync); service.app = app
        self.assertEqual(service._result_folders(self.source, target), frozenset(self.results))
        self.assertEqual(app.libraries.asked[0]['input_root'], str(self.source))
        app.libraries = object()
        self.assertEqual(service._result_folders(self.source, target), frozenset())

    def test_the_screen_names_the_reason(self):
        js = (Path(__file__).resolve().parents[1] / 'src/omniforge/web_static/vault_sync.js').read_text(encoding='utf-8')
        self.assertIn("earlier_result:'앱이 예전에 만든 변환 결과 폴더의 파일'", js)


class WithTheRealConversionSide(unittest.TestCase):
    """The preview must never offer a document the conversion scan leaves out: that start could not succeed."""

    def test_a_registered_result_folder_inside_the_source_is_excluded_by_both(self):
        from omniforge import convert as core, library
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='vault-result-folder-', dir=base); self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        source, target, state = root / '원본', root / '볼트', root / 'state'
        for rel in ('수업/계획.txt', '변환 결과/노트/수업/계획.md', '깊은/곳/변환 결과/메모.md'):
            path = source / rel; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('본문\n', encoding='utf-8')
        target.mkdir(); state.mkdir()
        app = type('App', (), {})(); app.root = state; app.libraries = library.Libraries(state)
        # An earlier 문서 변환 run wrote its results into a folder inside the source.
        app.libraries.register(str(source), str(source / '변환 결과'), True)
        service = vs.VaultSync.__new__(vs.VaultSync); service.app = app
        self.assertEqual(service._result_folders(source, target), frozenset({pin(source / '변환 결과')}))
        docs, excluded, _ = vs.scan_source(source, vs.DEFAULT_EXTENSIONS, result_folders=service._result_folders(source, target))
        offered = {d['rel'] for d in docs}
        self.assertEqual(offered, {'수업/계획.txt', '깊은/곳/변환 결과/메모.md'}, 'only the registered folder is left out, not its name')
        self.assertEqual({e['rel']: e['reason'] for e in excluded}, {'변환 결과/노트/수업/계획.md': 'earlier_result'})
        # What the save then asks the conversion side for: every offered document must be there.
        staging = vs.staging_root(app) / vs.pair_id(source, target)
        scanned = app.libraries.scan(app.libraries.register(str(source), str(staging), True)['id'])
        with library.database(app.libraries.db_path(scanned['id'])) as db:
            entries = {vs.nfc(r['relative_path']) for r in db.execute(
                'SELECT relative_path FROM entries WHERE generation=?', (scanned['generation'],))}
        self.assertEqual(entries, {vs.nfc(rel) for rel in offered}, 'preview and conversion see the same documents')


if __name__ == '__main__':
    unittest.main()
