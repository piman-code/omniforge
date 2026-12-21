"""구조 맞추기 1단계: matching of converted notes to a source that was renamed/moved, read-only (synthetic)."""
import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from omniforge import vault_follow as vf
from omniforge import vault_sync as vs


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree(root):
    return {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in root.rglob('*') if p.is_file()}


class World(unittest.TestCase):
    """A source folder, a vault folder below a vault base, and the app's save records."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.source, self.vault = base / '원본', base / 'Vault'
        self.target = self.vault / '노트'
        self.source.mkdir()
        (self.vault / '.obsidian').mkdir(parents=True)
        self.target.mkdir()
        app = type('App', (), {})()
        app.root = base / 'state'
        app.root.mkdir()
        self.service = vs.VaultSync(app)
        self.store = vs.Store(app.root, vs.pair_id(self.source, self.target))
        self.serial = 0
        self.mask = ()

    def doc(self, rel, data, mtime=None):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def note(self, path, data, origin, *, record=True, body='본문\n', converted='2026-12-01T00:00:00+09:00',
             source_name=None, parts=None):
        """A note the app saved for source document `origin` (path below the source) holding `data`."""
        text = ('---\n원본경로: "%s"\n원본sha256: "%s"\n변환시각: "%s"\n볼트동기화: "OmniForge"\n---\n%s'
                % (vs.apply_mask((source_name or self.source.name) + '/' + origin, self.mask), sha(data), converted, body))
        file = self.target / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding='utf-8')
        if record:
            self.serial += 1
            self.store.record_published(f'q-{self.serial}', {
                'schema': vs.SCHEMA, 'rel': origin, 'sha256': sha(data), 'published_at': 'x',
                'result': {'note': '노트/' + path, 'attachments': [], 'note_sha256': sha(text.encode()),
                           **({'notes': ['노트/' + part for part in parts]} if parts else {})}})

    def plan(self, saved=None):
        docs, _excluded, directories = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS)
        index = vs.index_vault(self.target)
        folders = vs.propose_folders(directories, self.source, index['folders'], saved or {}, self.mask)
        hashes = {row['rel']: sha((self.source / row['rel']).read_bytes()) for row in docs}
        return vf.plan_follow(self.source.name, docs, hashes, index, folders, vf.load_published(self.store),
                              mask_names=self.mask, target_rel='노트', note_sha=vf._note_sha(self.target), saved=saved)

    def assertNothing(self, plan, *names):
        for name in names or ('folders', 'moves', 'trash', 'review', 'kept'):
            self.assertEqual(plan[name], [], name)


class Folders(World):
    def test_renamed_source_folder_renames_the_vault_folder_as_a_whole(self):
        self.doc('a/회의록/x.pdf', b'x')
        self.doc('a/회의록/y.pdf', b'y')
        self.note('a/회의/x.md', b'x', 'a/회의/x.pdf')
        self.note('a/회의/y.md', b'y', 'a/회의/y.pdf')
        (self.target / 'a/회의/직접 쓴 메모.md').write_text('메모')
        plan = self.plan()
        self.assertEqual(plan['folders'], [{'from': 'a/회의', 'to': 'a/회의록', 'notes': 2}])
        self.assertEqual(plan['source_folders'], [{'from': 'a/회의', 'to': 'a/회의록'}])
        self.assertNothing(plan, 'moves', 'trash', 'review', 'kept')
        # Every folder a save wrote into is remembered as a link; such a link is not a choice of the user.
        remembered = self.plan(saved={'a': 'a', 'a/회의': 'a/회의'})
        self.assertEqual(remembered['folders'], plan['folders'])
        self.assertEqual(remembered['pinned'], [])

    def test_links_remembered_by_a_real_save_do_not_stop_the_follow(self):
        self.doc('a/회의/x.pdf', b'x')
        self.note('a/회의/x.md', b'x', 'a/회의/x.pdf')
        version, settings, docs, _excluded, index, folders = self.service._scan(self.source, self.target, self.store)
        self.service._remember_folders(self.store, version, settings, folders, {'a/회의/x.pdf'})
        saved = self.store.load()[1]['folders']
        self.assertEqual(saved, {'a/회의': 'a/회의', 'a': 'a'})
        os.rename(self.source / 'a/회의', self.source / 'a/회의록')
        self.assertEqual(self.plan(saved=saved)['folders'], [{'from': 'a/회의', 'to': 'a/회의록', 'notes': 1}])
        os.rename(self.source / 'a/회의록', self.source / '회의')
        self.assertEqual(self.plan(saved=saved)['folders'], [{'from': 'a/회의', 'to': '회의', 'notes': 1}])

    def test_year_first_folder_the_app_named_follows_too(self):
        self.doc('230-연구/(연수) 진학지도 자료/x.pdf', b'x')
        self.note('230-연구/2026 (연수) 진학지도/x.md', b'x', '230-연구/(연수) 진학지도/x.pdf')
        saved = {'230-연구': '230-연구', '230-연구/(연수) 진학지도': '230-연구/2026 (연수) 진학지도'}
        plan = self.plan(saved=saved)
        self.assertEqual([(f['from'], f['to']) for f in plan['folders']],
                         [('230-연구/2026 (연수) 진학지도', '230-연구/(연수) 진학지도 자료')])

    def test_moved_source_folder_keeps_the_vault_folder_name(self):
        self.doc('b/강의/x.pdf', b'x')
        self.doc('b/다른.pdf', b'o')
        self.note('a/2026 강의 (내 이름)/x.md', b'x', 'a/강의/x.pdf')
        self.note('b/다른.md', b'o', 'b/다른.pdf')
        plan = self.plan()
        self.assertEqual(plan['folders'], [{'from': 'a/2026 강의 (내 이름)', 'to': 'b/2026 강의 (내 이름)', 'notes': 1}])
        self.assertNothing(plan, 'moves', 'review')

    def test_renamed_parent_takes_its_subfolders_along(self):
        self.doc('연수2/자료/x.pdf', b'x')
        self.doc('연수2/자료/y.pdf', b'y')
        self.note('연수/자료/x.md', b'x', '연수/자료/x.pdf')
        self.note('연수/자료/y.md', b'y', '연수/자료/y.pdf')
        plan = self.plan()
        self.assertEqual(plan['folders'], [{'from': '연수', 'to': '연수2', 'notes': 2}])
        self.assertNothing(plan, 'moves', 'review')

    def test_folder_shared_with_another_source_folder_moves_only_its_notes(self):
        self.doc('a/새이름/x.pdf', b'x')
        self.doc('a/남음/z.pdf', b'z')
        self.note('a/모음/x.md', b'x', 'a/옛이름/x.pdf')
        self.note('a/모음/z.md', b'z', 'a/남음/z.pdf')
        plan = self.plan()
        self.assertEqual(plan['folders'], [])
        self.assertEqual([(m['note'], m['to']) for m in plan['moves']], [('a/모음/x.md', 'a/새이름/x.md')])

    def test_folder_that_only_lost_a_few_files_is_not_renamed(self):
        for name in 'abcde':
            self.doc(f'p/{name}.pdf', name.encode())
            self.note(f'p/{name}.md', name.encode(), f'p/{name}.pdf')
        self.doc('q/f.pdf', b'f')
        self.note('p/f.md', b'f', 'p/f.pdf')
        (self.target / 'q').mkdir()
        plan = self.plan()
        self.assertEqual(plan['folders'], [])
        self.assertEqual([(m['note'], m['to'], m['basis']) for m in plan['moves']], [('p/f.md', 'q/f.md', 'hash')])


class Notes(World):
    def two_folders(self):
        self.doc('a/둠.pdf', b'stay')
        self.doc('b/있음.pdf', b'there')
        self.note('a/둠.md', b'stay', 'a/둠.pdf')
        self.note('b/있음.md', b'there', 'b/있음.pdf')

    def test_unchanged_source_plans_nothing(self):
        self.two_folders()
        plan = self.plan()
        self.assertNothing(plan)
        self.assertEqual(plan['gone'], [])

    def test_moved_and_edited_file_is_followed_by_its_name(self):
        self.two_folders()
        self.doc('b/계획.hwp', b'version-2')
        self.note('a/계획.md', b'version-1', 'a/계획.hwp')
        plan = self.plan()
        self.assertEqual([(m['note'], m['to'], m['basis']) for m in plan['moves']], [('a/계획.md', 'b/계획.md', 'name')])

    def test_same_name_in_two_new_places_is_a_question(self):
        self.two_folders()
        self.doc('b/계획.hwp', b'version-2')
        self.doc('a/하위/계획.hwp', b'version-3')
        self.note('a/계획.md', b'version-1', 'a/계획.hwp')
        plan = self.plan()
        self.assertEqual(plan['moves'], [])
        self.assertEqual([(r['note'], r['reason']) for r in plan['review']], [('a/계획.md', 'name_ambiguous')])

    def test_changed_in_place_is_not_a_move(self):
        self.two_folders()
        self.doc('a/계획.hwp', b'version-2')
        self.doc('b/계획.hwp', b'other')
        self.note('a/계획.md', b'version-1', 'a/계획.hwp')
        self.assertNothing(self.plan())

    def test_note_moved_by_hand_is_left_alone(self):
        self.two_folders()
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf')
        (self.target / '내 정리').mkdir()
        os.rename(self.target / 'a/x.md', self.target / '내 정리/x.md')
        plan = self.plan()
        self.assertEqual(plan['moves'], [])
        self.assertEqual([k['note'] for k in plan['kept']], ['내 정리/x.md'])

    def test_note_without_a_save_record_is_a_question(self):
        self.two_folders()
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf', record=False)
        plan = self.plan()
        self.assertEqual(plan['moves'], [])
        self.assertEqual([(r['note'], r['reason'], r['candidates']) for r in plan['review']],
                         [('a/x.md', 'no_record', ['b/x.md'])])

    def test_edited_note_still_follows(self):
        self.two_folders()
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf')
        with open(self.target / 'a/x.md', 'a', encoding='utf-8') as out:
            out.write('내가 덧붙인 줄\n')
        self.assertEqual([(m['note'], m['to']) for m in self.plan()['moves']], [('a/x.md', 'b/x.md')])

    def test_document_gone_from_the_source_is_only_counted(self):
        self.two_folders()
        self.note('a/사라짐.md', b'gone', 'a/사라짐.pdf')
        plan = self.plan()
        self.assertNothing(plan)
        self.assertEqual(plan['gone'], ['a/사라짐.md'])

    def test_taken_name_is_marked(self):
        self.two_folders()
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf')
        (self.target / 'b/x.md').write_text('직접 쓴 노트')
        move = self.plan()['moves'][0]
        self.assertEqual((move['to'], move.get('name_taken')), ('b/x.md', True))

    def test_hidden_names_are_matched_hidden(self):
        self.mask = ('김가상',)
        self.two_folders()
        self.doc('b/명단_김가상.pdf', b'names')
        self.note('a/명단_김○상.md', b'names', 'a/명단_김가상.pdf')
        plan = self.plan()
        self.assertEqual([(m['note'], m['to'], m['source']) for m in plan['moves']],
                         [('a/명단_김○상.md', 'b/명단_김○상.md', 'b/명단_김○상.pdf')])
        self.assertNotIn('김가상', repr(plan))


class Copies(World):
    def setUp(self):
        super().setUp()
        self.doc('a/둠.pdf', b'stay')
        self.doc('b/있음.pdf', b'there')
        self.note('a/둠.md', b'stay', 'a/둠.pdf')
        self.note('b/있음.md', b'there', 'b/있음.pdf')

    def test_newest_source_copy_says_where_the_note_goes(self):
        self.doc('b/x.pdf', b'x', mtime=1_700_000_000)
        self.doc('c/x.pdf', b'x', mtime=1_800_000_000)
        self.note('a/x.md', b'x', 'a/x.pdf')
        (self.target / 'c').mkdir()
        self.assertEqual([(m['note'], m['to']) for m in self.plan()['moves']], [('a/x.md', 'c/x.md')])

    def test_newer_copy_elsewhere_does_not_pull_a_note_whose_document_stayed(self):
        self.doc('a/x.pdf', b'x', mtime=1_700_000_000)
        self.doc('b/x.pdf', b'x', mtime=1_800_000_000)
        self.note('a/x.md', b'x', 'a/x.pdf')
        self.assertNothing(self.plan())

    def test_equal_time_copy_elsewhere_leaves_the_note(self):
        self.doc('a/x.pdf', b'x', mtime=1_700_000_000)
        self.doc('b/x.pdf', b'x', mtime=1_700_000_000)
        self.note('a/x.md', b'x', 'a/x.pdf')
        self.assertNothing(self.plan())

    def test_equal_time_copies_with_no_note_at_either_are_a_question(self):
        self.doc('b/x.pdf', b'x', mtime=1_700_000_000)
        self.doc('b/하위/x.pdf', b'x', mtime=1_700_000_000)
        self.note('a/x.md', b'x', 'a/x.pdf')
        plan = self.plan()
        self.assertEqual([(r['note'], r['reason']) for r in plan['review']], [('a/x.md', 'copies_same_time')])
        self.assertNothing(plan, 'moves', 'trash')

    def test_second_note_of_one_document_goes_to_the_bin_list(self):
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf', converted='2026-11-01T00:00:00+09:00')
        self.note('b/x.md', b'x', 'b/x.pdf', converted='2026-12-01T00:00:00+09:00')
        plan = self.plan()
        self.assertEqual(plan['trash'], [{'note': 'a/x.md', 'keep': 'b/x.md', 'source': 'b/x.pdf'}])
        self.assertNothing(plan, 'moves', 'review')

    def test_edited_duplicate_is_kept_and_the_untouched_one_goes(self):
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf')
        self.note('b/x.md', b'x', 'b/x.pdf')
        with open(self.target / 'a/x.md', 'a', encoding='utf-8') as out:
            out.write('손댄 줄\n')
        plan = self.plan()
        # The edited note is the one kept (vault first); it then follows the source to b/, where the name is taken.
        self.assertEqual(plan['trash'], [{'note': 'b/x.md', 'keep': 'a/x.md', 'source': 'b/x.pdf'}])
        self.assertEqual([(m['note'], m['to'], m.get('name_taken')) for m in plan['moves']], [('a/x.md', 'b/x.md', True)])

    def test_two_edited_duplicates_are_a_question(self):
        self.doc('b/x.pdf', b'x')
        self.note('a/x.md', b'x', 'a/x.pdf')
        self.note('b/x.md', b'x', 'b/x.pdf')
        for path in ('a/x.md', 'b/x.md'):
            with open(self.target / path, 'a', encoding='utf-8') as out:
                out.write('손댄 줄\n')
        plan = self.plan()
        self.assertEqual(plan['trash'], [])
        self.assertEqual([r['reason'] for r in plan['review']], ['duplicate_touched'])


class Judge(World):
    """Cases the independent review reproduced (2026-12-13)."""

    def test_notes_of_two_documents_with_one_old_fingerprint_are_not_duplicates(self):
        self.doc('b/보고.pdf', b'Y')
        self.doc('b/사본.pdf', b'Z')
        self.note('a/보고.md', b'same-old', 'a/보고.pdf')
        self.note('a/사본.md', b'same-old', 'a/사본.pdf')
        (self.target / 'b').mkdir()
        plan = self.plan()
        self.assertEqual(plan['trash'], [])
        self.assertEqual([(m['note'], m['to']) for m in plan['moves']], [('a/보고.md', 'b/보고.md'), ('a/사본.md', 'b/사본.md')])

    def test_note_of_another_pair_takes_no_part(self):
        self.doc('a/양식.hwp', b'form')
        self.note('a/양식.md', b'form', 'a/양식.hwp')
        self.note('다른짝/양식.md', b'form', 'x/양식.hwp', record=False, source_name='다른원본')
        self.note('다른짝/딴문서.md', b'else', 'x/딴문서.hwp', record=False, source_name='다른원본')
        plan = self.plan()
        self.assertNothing(plan)
        self.assertEqual(plan['gone'], [])

    def test_note_of_another_pair_keeps_a_folder_from_moving_as_a_whole(self):
        self.doc('a/새이름/x.pdf', b'x')
        self.note('a/옛이름/x.md', b'x', 'a/옛이름/x.pdf')
        self.note('a/옛이름/남의것.md', b'o', 'x/남의것.pdf', record=False, source_name='다른원본')
        plan = self.plan()
        self.assertEqual(plan['folders'], [])
        self.assertEqual([(m['note'], m['to']) for m in plan['moves']], [('a/옛이름/x.md', 'a/새이름/x.md')])

    def test_folder_the_user_chose_stays_when_its_source_folder_is_renamed(self):
        self.doc('a2/b/x.pdf', b'x')
        self.doc('a2/b/c/y.pdf', b'y')
        self.note('내분류/x.md', b'x', 'a/b/x.pdf')
        self.note('내분류/c/y.md', b'y', 'a/b/c/y.pdf')
        plan = self.plan(saved={'a': 'a', 'a/b': '내분류', 'a/b/c': '내분류/c'})
        self.assertNothing(plan)
        self.assertEqual(plan['pinned'], [{'folder': '내분류', 'source': 'a2/b'}])

    def test_copy_of_a_note_that_is_still_in_place_never_bins_it(self):
        self.doc('a/둠.pdf', b'stay')
        self.doc('b/x.pdf', b'x')
        self.note('a/둠.md', b'stay', 'a/둠.pdf')
        self.note('a/x.md', b'x', 'a/x.pdf')
        self.note('옛/x.md', b'x', 'a/x.pdf', record=False)
        (self.target / 'b').mkdir()
        plan = self.plan()
        self.assertEqual(plan['trash'], [])
        self.assertEqual(plan['kept'], [])
        self.assertEqual([(m['note'], m['to']) for m in plan['moves']], [('a/x.md', 'b/x.md')])

    def test_link_without_a_parent_link_is_not_taken_for_a_choice(self):
        self.doc('a/b2/x.pdf', b'x')
        self.note('a/b/x.md', b'x', 'a/b/x.pdf')
        plan = self.plan(saved={'a/b': 'a/b'})
        self.assertEqual(plan['pinned'], [])
        self.assertEqual(plan['folders'], [{'from': 'a/b', 'to': 'a/b2', 'notes': 1}])

    def test_note_of_a_like_named_source_of_another_pair_takes_no_part(self):
        self.doc('a/양식.hwp', b'form')
        self.note('a/양식.md', b'form', 'a/양식.hwp')
        self.note('다른짝/양식.md', b'form', 'x/양식.hwp', record=False)
        self.note('다른짝/딴문서.md', b'else', 'x/딴문서.hwp', record=False)
        plan = self.plan()
        self.assertNothing(plan)
        self.assertEqual(plan['gone'], [])

    def test_same_name_alone_never_moves_a_whole_folder(self):
        self.doc('b/새/계획.hwp', b'other content')
        self.note('a/옛/계획.md', b'old content', 'a/옛/계획.hwp')
        (self.target / 'a/옛/직접 쓴 메모.md').write_text('메모')
        plan = self.plan()
        self.assertEqual(plan['folders'], [])
        self.assertEqual([(m['note'], m['to'], m['basis']) for m in plan['moves']], [('a/옛/계획.md', 'b/새/계획.md', 'name')])

    def test_document_saved_as_several_notes_is_one_row_that_says_so(self):
        self.doc('a/둠.pdf', b'stay')
        self.doc('b/long.pdf', b'long')
        self.note('a/둠.md', b'stay', 'a/둠.pdf')
        (self.target / 'b').mkdir()
        names = ['a/long (1).md', 'a/long (2).md', 'a/long (3).md']
        self.note(names[0], b'long', 'a/long.pdf', parts=names)
        for name in names[1:]:
            (self.target / name).write_text('---\n원본sha256: "%s"\n나눔: "%s/3"\n---\n' % (sha(b'long'), name[8]))
        moves = self.plan()['moves']
        self.assertEqual([(m['note'], m['to'], m.get('parts')) for m in moves], [('a/long (1).md', 'b/long (1).md', 3)])

    def test_copies_in_three_folders_each_with_its_note_are_left_alone(self):
        # User decision 2026-12-13: "원본이 제자리에 있으면 중복으로 보지 말고 그대로 둬".
        for index, folder in enumerate('abc'):
            self.doc(f'{folder}/양식.hwp', b'form', mtime=1_700_000_000 + index)
            self.note(f'{folder}/양식.md', b'form', f'{folder}/양식.hwp')
        self.assertNothing(self.plan())

    def test_note_whose_document_left_follows_the_newest_copy_and_is_then_a_duplicate(self):
        self.doc('b/양식.hwp', b'form', mtime=1_700_000_000)
        self.doc('c/양식.hwp', b'form', mtime=1_700_000_500)
        self.note('a/양식.md', b'form', 'a/양식.hwp')
        self.note('b/양식.md', b'form', 'b/양식.hwp')
        self.note('c/양식.md', b'form', 'c/양식.hwp')
        plan = self.plan()
        self.assertEqual([(t['note'], t['keep']) for t in plan['trash']], [('a/양식.md', 'c/양식.md')])
        self.assertNothing(plan, 'moves', 'review', 'folders')


class Preview(World):
    def test_preview_job_reads_only(self):
        self.doc('a/회의록/x.pdf', b'x')
        self.doc('b/y.pdf', b'y')
        self.note('a/회의/x.md', b'x', 'a/회의/x.pdf')
        self.note('a/y.md', b'y', 'a/y.pdf')
        (self.target / 'b').mkdir()
        before = tree(self.source), tree(self.vault)
        body = {'source_root': str(self.source), 'target_root': str(self.target)}
        job = self.service.operation('follow-preview', body)
        deadline = time.time() + 20
        while job['state'] == 'running' and time.time() < deadline:
            time.sleep(0.02)
            job = self.service.operation('follow-status', {'follow_id': job['id']})
        self.assertEqual(job['state'], 'ready', job)
        result = job['result']
        self.assertEqual(result['folders'], [{'from': 'a/회의', 'to': 'a/회의록', 'notes': 1}])
        self.assertEqual([(m['note'], m['to']) for m in result['moves']], [('a/y.md', 'b/y.md')])
        self.assertEqual(result['counts']['moves'], 1)
        self.assertFalse(result['nothing_to_do'])
        self.assertEqual((tree(self.source), tree(self.vault)), before)

    def test_unknown_preview_and_extra_fields_are_refused(self):
        with self.assertRaises(vs.SyncError):
            self.service.operation('follow-status', {'follow_id': 'nope'})
        with self.assertRaises(vs.SyncError):
            self.service.operation('follow-preview', {'source_root': str(self.source), 'target_root': str(self.target), 'x': 1})


if __name__ == '__main__':
    unittest.main()
