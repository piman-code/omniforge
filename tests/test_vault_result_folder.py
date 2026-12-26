"""Files inside a folder the app wrote earlier results into, and files the app wrote beside its notes, are
listed as excluded, not offered as documents."""
import contextlib, hashlib, json, os, sys, tempfile, unittest
from unittest.mock import patch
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
        self.assertIn("earlier_result_part:'앱이 변환하면서 함께 만든 부속 파일'", js)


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


def stamp(path):
    info = os.stat(path)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class ResultParts(unittest.TestCase):
    """The source is a folder of earlier results: what the app wrote beside its notes is not a document."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name).resolve() / '결과'
        for rel in ('노트/회의.md', '첨부/기록_/_attachments/추출.txt', '첨부/기록_/_attachments/기록.json', '내 글.txt'):
            path = self.source / rel; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('본문', encoding='utf-8')
        self.parts = {vs.nfc(rel): {stamp(self.source / rel)} for rel in
                      ('첨부/기록_/_attachments/추출.txt', '첨부/기록_/_attachments/기록.json')}

    def scan(self, **options):
        docs, excluded, _ = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS, **options)
        return sorted(d['rel'] for d in docs), {e['rel']: e['reason'] for e in excluded}

    def test_a_file_that_still_is_the_app_s_own_is_excluded(self):
        docs, excluded = self.scan(result_parts=self.parts)
        self.assertEqual(docs, ['내 글.txt', '노트/회의.md'])
        self.assertEqual(excluded, {'첨부/기록_/_attachments/추출.txt': 'earlier_result_part',
                                    '첨부/기록_/_attachments/기록.json': 'earlier_result_part'})
        self.assertEqual(self.scan()[0], ['내 글.txt', '노트/회의.md', '첨부/기록_/_attachments/추출.txt'], 'unknown: as before')

    def test_an_edited_or_unlisted_file_stays_a_document(self):
        (self.source / '첨부/기록_/_attachments/추출.txt').write_text('사용자가 고친 본문', encoding='utf-8')
        docs, excluded = self.scan(result_parts=self.parts)
        self.assertIn('첨부/기록_/_attachments/추출.txt', docs)
        self.assertIn('내 글.txt', docs)
        self.assertEqual(excluded, {'첨부/기록_/_attachments/기록.json': 'earlier_result_part'})

    def test_the_service_asks_the_conversion_side_and_survives_no_answer(self):
        from omniforge import library_export
        app = type('App', (), {})(); app.libraries = type('L', (), {'state': Path(self.tmp.name) / 'state'})()
        service = vs.VaultSync.__new__(vs.VaultSync); service.app = app
        with patch.object(library_export, 'authenticated_generated_assets', return_value=self.parts) as asked:
            self.assertEqual(service._result_parts(self.source), self.parts)
        asked.assert_called_once_with(app.libraries.state, self.source)
        with patch.object(library_export, 'authenticated_generated_assets', side_effect=OSError):
            self.assertEqual(service._result_parts(self.source), {})
        app.libraries = object()
        self.assertEqual(service._result_parts(self.source), {})

    def test_the_screen_s_own_read_passes_both_answers_on(self):
        """open, preview and start all read through _scan: what the service learns must reach the walk."""
        target = Path(self.tmp.name).resolve() / '볼트'; target.mkdir()
        (self.source / '예전 결과').mkdir(); (self.source / '예전 결과/옛 노트.md').write_text('본문', encoding='utf-8')
        service = vs.VaultSync.__new__(vs.VaultSync); service.app = None
        service._result_folders = lambda source, target: frozenset({pin(self.source / '예전 결과')})
        service._result_parts = lambda source: self.parts
        store = type('Store', (), {'load': lambda self: (0, {'extensions': vs.DEFAULT_EXTENSIONS, 'folders': {}, 'mask_names': []})})()
        _, _, docs, excluded, _, _ = service._scan(self.source, target, store)
        self.assertEqual(sorted(d['rel'] for d in docs), ['내 글.txt', '노트/회의.md'])
        self.assertEqual({e['rel']: e['reason'] for e in excluded}, {
            '예전 결과/옛 노트.md': 'earlier_result', '첨부/기록_/_attachments/추출.txt': 'earlier_result_part',
            '첨부/기록_/_attachments/기록.json': 'earlier_result_part'})


class ResultPartsWithTheRealConversionSide(unittest.TestCase):
    """Preview and conversion scan read one receipt (injected as tests/test_generated_assets_scan.py does)."""

    def test_the_result_folder_as_source_offers_what_conversion_takes(self):
        from omniforge import convert as core, library, library_export
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='vault-result-parts-', dir=base); self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        source, target, state = root / '결과', root / '볼트', root / 'state'
        target.mkdir(); (state / 'queues' / 'run-001').mkdir(parents=True)
        def file(rel, data):
            path = source / rel; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
            return {'path': rel, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        files = [file('노트/회의.md', '회의 노트\n'.encode()), file('첨부/기록_/_attachments/추출.txt', '추출한 글\n'.encode()),
                 file('첨부/기록_/_attachments/고친 것.txt', '처음 글\n'.encode())]
        file('첨부/기록_/_attachments/고친 것.txt', '사용자가 고친 글\n'.encode()); file('내 글.txt', '내가 쓴 글\n'.encode())
        rows = [{'job_id': 'DOC000001', 'run_path': 'run', 'profile_key': 'profile', 'export_json': json.dumps(
            {'schema': library_export.SCHEMA, 'note_path': '노트/회의.md', 'files': files})}]
        class DB:
            def execute(db, *args): return db
            def fetchall(db): return rows
        @contextlib.contextmanager
        def database(queue): yield DB()
        for fake in (patch.object(library, 'load_binding', return_value={'config': {'output_root': str(source)}}),
                     patch.object(library, 'provenance_database', database),
                     patch.object(library, 'verified_export_pin', lambda *args: None)):
            fake.start(); self.addCleanup(fake.stop)
        app = type('App', (), {})(); app.root = state; app.libraries = library.Libraries(state)
        service = vs.VaultSync.__new__(vs.VaultSync); service.app = app
        parts = service._result_parts(source)
        self.assertEqual(set(parts), {'첨부/기록_/_attachments/추출.txt'}, 'the note and the edited file are not parts')
        docs, excluded, _ = vs.scan_source(source, vs.DEFAULT_EXTENSIONS, result_parts=parts)
        offered = {d['rel'] for d in docs}
        self.assertEqual(offered, {'노트/회의.md', '첨부/기록_/_attachments/고친 것.txt', '내 글.txt'})
        self.assertEqual({e['rel']: e['reason'] for e in excluded}, {'첨부/기록_/_attachments/추출.txt': 'earlier_result_part'})
        staging = vs.staging_root(app) / vs.pair_id(source, target)
        scanned = app.libraries.scan(app.libraries.register(str(source), str(staging), True)['id'])
        with library.database(app.libraries.db_path(scanned['id'])) as db:
            entries = {vs.nfc(r['relative_path']) for r in db.execute(
                'SELECT relative_path FROM entries WHERE generation=?', (scanned['generation'],))}
        self.assertEqual(entries, {vs.nfc(rel) for rel in offered}, 'preview and conversion see the same documents')


if __name__ == '__main__':
    unittest.main()
