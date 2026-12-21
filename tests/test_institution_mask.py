"""Synthetic school / document-number masking, links, collision and rollback."""
import unittest
from pathlib import Path
import test_note_operations as base
from omniforge import markdown_batch as mb, note_operations as notes, note_path_transaction as tx


def rules():
    return mb._rules([{'mode':'mask','pattern_kind':'school','mask_style':'type','names':['가온고']},
                      {'mode':'mask','pattern_kind':'document_number','mask_style':'type'}])


class InstitutionTests(unittest.TestCase):
    tearDown = base.NotesTests.tearDown
    write = base.NotesTests.write
    call = base.NotesTests.call
    batch = base.NotesTests.batch
    review = base.NotesTests.review
    def setUp(self):
        base.NotesTests.setUp(self)
        self.app._note_backup_root=self.root/'backups'
        self.app._note_backup_root.mkdir(mode=0o700)

    def plan(self,mode='replace'):
        return self.call('rename-preview',job_id=self.batch(rules()),include_body=True,
                         include_filenames=True,include_folders=True,save_mode=mode)

    def publish(self,p):
        ids,r=self.review(p)
        return self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],
                         selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,
                         **({'confirm_replace':True} if p['save_mode']=='replace' else {'output_root':str(self.output)}))

    def test_institution_candidates_exclude_dates_and_plain_numbers(self):
        s='가온고등학교에서 가온고 안내. 문서번호: 교무부-2026-1234. 가온고등학교-1234. 2026-10-18 1234 010-1234-5678'
        school,number=rules()
        self.assertEqual([s[a:b] for a,b in mb._occurrences(s,number)],['교무부-2026-1234','가온고등학교-1234'])
        self.assertIn('가온고등학교',[s[a:b] for a,b in mb._occurrences(s,school)])
        self.assertEqual(list(mb._occurrences('2026-10-18 1234 -1234 010-1234-5678',number)),[])
        self.assertEqual(mb._manifest_rules(rules())[0],{'mode':'mask','operation':'mask','pattern_kind':'school','mask_style':'type'})
        for invalid in (None,[''],['a\nsecret']):
            with self.assertRaises(ValueError):mb._rules([{'mode':'mask','pattern_kind':'school','mask_style':'type','names':invalid}])

    def test_institution_path_only_matches_remain_browsable_and_scope_can_be_disabled(self):
        self.write('가온고등학교/가온고등학교-1234.md','일반 본문\n')
        job=self.batch(rules())
        self.assertEqual(self.app.markdown_batch.matches(job)['total'],0)
        p=self.call('rename-preview',job_id=job,include_body=True,include_filenames=True,include_folders=True,save_mode='copy')
        doc=next(c for c in p['candidates'] if c.get('kind')!='folder')
        folder=next(c for c in p['candidates'] if c.get('kind')=='folder')
        self.assertEqual(doc['path_match_kinds'],['document_number','school'])
        self.assertEqual(folder['path_match_kinds'],['school'])
        off=self.call('rename-preview',job_id=job,include_body=True,include_filenames=False,include_folders=False,save_mode='copy')
        self.assertTrue(all(not c['selectable'] and c['path']==c['target'] and c['path_match_kinds']==[] for c in off['candidates']))

    def test_institution_replace_links_and_rollback(self):
        self.write('가온고등학교/가온고등학교-1234.md','가온고등학교 가온고\n문서번호: 가온고등학교-1234\n![그림](pic.png)\n')
        self.write('index.md','[[가온고등학교/가온고등학교-1234]]\n')
        self.write('가온고등학교/pic.png',b'preserved asset')
        before=tx.snapshot(self.source)
        p=self.plan();self.publish(p)
        content=(self.source/'(학교명)/(문서번호).md').read_text()
        self.assertIn('(학교명) (학교명)',content)
        self.assertIn('문서번호: (문서번호)',content)
        self.assertIn('[[(학교명)/(문서번호)]]',(self.source/'index.md').read_text())
        self.assertEqual((self.source/'(학교명)/pic.png').read_bytes(),b'preserved asset')
        self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        self.assertEqual(tx.snapshot(self.source),before)

    def test_institution_copy_preserves_source_and_collision_blocks(self):
        self.write('가온고등학교/a.md','가온고등학교')
        before=tx.snapshot(self.source);result=self.publish(self.plan('copy'))
        self.assertIn('(학교명)',(Path(result['output_root'])/'(학교명)/a.md').read_text())
        self.assertEqual(tx.snapshot(self.source),before)
        self.write('나래고등학교/a.md','나래고등학교')
        p=self.plan()
        self.assertTrue(any(c['blocked'] for c in p['candidates']))
        self.assertEqual(list(self.app._note_backup_root.iterdir()),[])


if __name__=='__main__':
    suite=unittest.TestSuite(InstitutionTests(name) for name in dir(InstitutionTests) if name.startswith('test_institution_'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
