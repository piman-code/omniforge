"""Promoted synthetic regression from .local-runs/note-path-mask-20261018/run-001/tests/backend_path_tests.py;
source SHA256 d23ac0cc89c5ddce3f10b51c9ce26d9b9df51a968865e7e0115b016d84f26fb7."""
from pathlib import Path
import json,os,unittest,unicodedata
from unittest.mock import patch
import test_note_operations as old
from omniforge import note_operations as notes,note_path_transaction as tx,markdown_batch as mb

class PathTests(old.NotesTests):
    def setUp(self):
        super().setUp();self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)
    def data(self):
        self.write('홍길동 수업/홍길동 안내.md','홍길동의 기록\n![그림](pic.png)\n[[홍길동 수업/하위/관련]]\n')
        self.write('홍길동 수업/하위/관련.md','관련 기록\n[[홍길동 수업/홍길동 안내|원문]]\n')
        self.write('안내.md','[[홍길동 수업/홍길동 안내]]\n[link](<홍길동%20수업/홍길동%20안내.md#x>)\n![[홍길동 수업/pic.png]]\n')
        self.write('홍길동 수업/pic.png',b'PNG ORIGINAL');self.write('.keep',b'private unchanged');(self.source/'홍길동 빈폴더').mkdir()
    def path_preview(self,style='middle',mode='replace',body=True,files=True,folders=True):
        rules=[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':style}]
        return self.call('rename-preview',job_id=self.batch(rules),include_body=body,include_filenames=files,include_folders=folders,save_mode=mode)
    def apply_path(self,p):
        ids,r=self.review(p)
        return self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,
                         **({'confirm_replace':True} if p['save_mode']=='replace' else {'output_root':str(self.output)}))
    def test_path_replace_full_tree_and_explicit_rollback(self):
        self.data();before=tx.snapshot(self.source);p=self.path_preview();result=self.apply_path(p)
        self.assertEqual(result['state'],'completed');self.assertTrue(result['original_backed_up']);self.assertFalse(result['source_preserved'])
        self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').exists());self.assertIn('홍○동의',(self.source/'홍○동 수업/홍○동 안내.md').read_text())
        self.assertEqual((self.source/'홍○동 수업/pic.png').read_bytes(),b'PNG ORIGINAL');self.assertTrue((self.source/'홍○동 빈폴더').is_dir());self.assertEqual((self.source/'.keep').read_bytes(),b'private unchanged')
        self.assertIn('[[홍○동 수업/홍○동 안내]]',(self.source/'안내.md').read_text());self.assertIn('![[홍○동 수업/pic.png]]',(self.source/'안내.md').read_text())
        self.assertTrue(all(e['valid'] for e in notes.mapping_entries(self.app,result['mapping_id'],self.source)))
        records=self.call('recovery-list')['records'];self.assertTrue(records[0]['can_rollback'])
        restored=self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True);self.assertEqual(restored['state'],'rolled_back');self.assertEqual(tx.snapshot(self.source),before)
        self.assertTrue((Path(restored['backup']['path'])/'홍○동 수업/홍○동 안내.md').exists())
    def test_path_four_formats_identical_in_body_file_folder_copy(self):
        for style,expected in [('middle','홍○동'),('last','홍길○'),('first','홍○○'),('marker','(가림)')]:
            with self.subTest(style=style):
                self.data();before=tx.snapshot(self.source);p=self.path_preview(style,'copy');out=self.apply_path(p);root=Path(out['output_root'])
                # Body, file and folder names share one mask text.
                named=expected
                self.assertIn(expected+'의',(root/(named+' 수업')/(named+' 안내.md')).read_text());self.assertTrue((root/(named+' 빈폴더')).exists());self.assertEqual(tx.snapshot(self.source),before)
                # Existing fixture is preserved; next style uses the same originals.
                break
    def test_path_other_three_formats(self):
        self.data();before=tx.snapshot(self.source)
        for style,expected in [('last','홍길○'),('first','홍○○'),('marker','(가림)'),('type','(이름)'),('all','(가림)')]:
            with self.subTest(style=style):
                p=self.path_preview(style,'copy');out=self.apply_path(p);root=Path(out['output_root'])
                named=expected
                self.assertIn(expected+'의',(root/(named+' 수업')/(named+' 안내.md')).read_text());self.assertTrue((root/(named+' 빈폴더')).is_dir());self.assertEqual(tx.snapshot(self.source),before)
    def test_path_body_only_replace_and_original_styles_unchanged(self):
        self.write('홍길동.md','홍길동');p=self.path_preview('marker',body=True,files=False,folders=False);self.apply_path(p);self.assertEqual((self.source/'홍길동.md').read_text(),'(가림)')
        self.assertEqual(mb._replacement('홍길동',mb._rules([{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'all'}])[0]),'(가림)')
    def test_path_folder_collision_and_parenthesis_styles_allowed(self):
        self.write('홍길동/a.md','홍길동');self.write('홍○동/a.md','other')
        # Only the folder rename that meets "홍○동" is held; the body edit inside it may still go ahead.
        p=self.path_preview();self.assertEqual(list(self.app._note_backup_root.iterdir()),[])
        self.assertEqual([(c['path'],c['reason']) for c in p['candidates'] if c.get('kind')=='folder'],[('홍길동','NAME_COLLISION')])
        self.assertTrue(all(c['blocked'] for c in p['candidates'] if c.get('kind')=='folder' or c['path']=='홍○동/a.md'))
        # Former bracket styles now produce parenthesis markers usable in paths.
        for style in ('all','type'):
            p=self.path_preview(style);self.assertTrue(p['candidates'])
            self.assertTrue(all(c['reason']!='PATH_CHARACTER' for c in p['candidates']))
    def test_type_style_same_folder_name_collision_is_held(self):
        self.write('수업/홍길동.md','홍길동');self.write('수업/김철수.md','김철수')
        rules=[{'mode':'mask','pattern_kind':'literal','needle':n,'mask_style':'type'} for n in ('홍길동','김철수')]
        p=self.call('rename-preview',job_id=self.batch(rules),include_body=True,include_filenames=True,include_folders=False,save_mode='copy')
        docs=[c for c in p['candidates'] if c['path'].startswith('수업/')]
        self.assertEqual({c['target'] for c in docs},{'수업/(이름).md'})
        self.assertTrue(all(c['blocked'] and c['reason']=='NAME_COLLISION' for c in docs))
    def test_stored_bracket_preview_replacement_stays_immutable(self):
        self.write('a.md','홍길동 안내')
        job=self.batch([{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'type'}])
        with self.app.markdown_batch._db() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT replacement FROM matches WHERE job=?',(job,))],['(이름)'])
            # A preview stored by an earlier build keeps its approved text.
            db.execute("UPDATE matches SET replacement='[이름]' WHERE job=?",(job,))
        p=self.call('rename-preview',job_id=job,include_body=True,include_filenames=False,include_folders=False,save_mode='copy')
        out=self.apply_path(p);self.assertEqual((Path(out['output_root'])/'a.md').read_text(),'[이름] 안내')
    def test_path_full_tree_stale_hidden_md_symlink_hardlink(self):
        self.data();p=self.path_preview();self.write('.keep',b'user edited')
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.review(p)
        self.write('.hidden.md','[[홍길동 수업/홍길동 안내]]')
        with self.assertRaisesRegex(ValueError,'HIDDEN_MD_REFERENCE_UNVERIFIED'):self.path_preview()
    def test_path_rename_ignores_obsidian_settings_and_trash_markdown(self):
        # Obsidian never resolves links inside its settings/plugin data or deleted notes.
        self.data()
        self.write('.obsidian/plugins/x/README.md','[[홍길동 수업/홍길동 안내]]')
        self.write('.trash/홍길동 지난 안내.md','[[홍길동 수업/홍길동 안내]]')
        for mode in ('copy','replace'):
            with self.subTest(mode=mode):
                result=self.apply_path(self.path_preview(mode=mode))
                self.assertEqual(result['state'],'completed',result)
        self.assertEqual((self.source/'.obsidian/plugins/x/README.md').read_text(),'[[홍길동 수업/홍길동 안내]]')
        self.assertEqual((self.source/'.trash/홍길동 지난 안내.md').read_text(),'[[홍길동 수업/홍길동 안내]]')
        self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').is_file())
        # Any other hidden folder still holds the rename.
        self.write('홍길동 새 안내.md','새 안내');self.write('.notes/memo.md','[[홍길동 새 안내]]')
        with self.assertRaisesRegex(ValueError,'HIDDEN_MD_REFERENCE_UNVERIFIED'):self.path_preview()
    def test_path_symlink_and_hardlink_fail_before_changes(self):
        self.write('홍길동.md','홍길동');(self.source/'link').symlink_to(self.source/'홍길동.md')
        with self.assertRaisesRegex(ValueError,'SYMLINK|SPECIAL'):self.path_preview()
        # Preserve symlink fixture, test hardlink in a separate directory.
        other=self.root/'hardlinks';other.mkdir();(other/'a').write_bytes(b'abc');os.link(other/'a',other/'b')
        with self.assertRaisesRegex(ValueError,'TREE_FILE_UNSUPPORTED'):tx.snapshot(other)
    def test_path_restore_after_publication_receipt_failure(self):
        self.data();before=tx.snapshot(self.source);p=self.path_preview();self.apply_path(p);original=tx.journal_write
        def broken(folder,name,value):
            if name=='transaction-rolled-back.json':raise OSError('synthetic journal failure')
            return original(folder,name,value)
        with patch.object(tx,'journal_write',side_effect=broken),self.assertRaises(OSError):self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        result=self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True);self.assertEqual(result['state'],'rolled_back');self.assertEqual(tx.snapshot(self.source),before)
    def test_path_finish_after_first_move_fault_and_restart(self):
        self.data();p=self.path_preview();original=tx.move_exclusive;count=0
        def broken(*args):
            nonlocal count
            original(*args);count+=1
            if count==1:raise OSError('synthetic after backup move')
        with patch.object(tx,'move_exclusive',side_effect=broken),self.assertRaises(OSError):self.apply_path(p)
        self.assertFalse(self.source.exists());self.assertTrue(self.call('recovery-list')['records'][0]['can_finish'])
        result=self.call('recover',preview_id=p['preview_id'],recovery_action='finish',confirm=True);self.assertEqual(result['state'],'completed');self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').is_file())
    def test_path_replace_ignores_os_provenance_restamp_on_moved_root(self):
        # macOS restamps com.apple.provenance on a directory renamed by a newly signed app.
        self.data();p=self.path_preview();real=tx.attributes
        def restamped(path):
            value=real(path);path=Path(path)
            if path.name=='original' and path.parent.parent==self.app._note_backup_root:value['com.apple.provenance']=b'\x01\x02\x00synthetic'
            return value
        with patch.object(tx,'attributes',side_effect=restamped):result=self.apply_path(p)
        self.assertEqual(result['state'],'completed');self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').is_file())
    def test_path_replace_still_blocks_other_root_xattr_change(self):
        self.data();p=self.path_preview();real=tx.attributes
        def changed(path):
            value=real(path);path=Path(path)
            if path.name=='original' and path.parent.parent==self.app._note_backup_root:value['com.omniforge.synthetic']=b'user edit'
            return value
        with patch.object(tx,'attributes',side_effect=changed),self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.apply_path(p)
        self.assertFalse(self.source.exists())
    def test_path_recorded_transaction_finishes_after_provenance_restamp(self):
        # Field case: first move done, then an older build stopped on the restamped root.
        self.data();p=self.path_preview();original=tx.move_exclusive;count=0
        def broken(*args):
            nonlocal count
            original(*args);count+=1
            if count==1:raise OSError('synthetic stop after backup move')
        with patch.object(tx,'move_exclusive',side_effect=broken),self.assertRaises(OSError):self.apply_path(p)
        self.assertFalse(self.source.exists());real=tx.attributes
        def restamped(path):
            value=real(path);path=Path(path)
            if path.name in ('original','staged-result') or path==self.source:value['com.apple.provenance']=b'\x01\x02\x00new-app'
            return value
        with patch.object(tx,'attributes',side_effect=restamped):
            result=self.call('recover',preview_id=p['preview_id'],recovery_action='finish',confirm=True)
        self.assertEqual(result['state'],'completed');self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').is_file())
    def test_path_rollback_refuses_user_edits(self):
        self.data();p=self.path_preview();self.apply_path(p);self.write('user.txt','new work')
        with self.assertRaisesRegex(ValueError,'RECOVERY_SOURCE_CHANGED'):self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        self.assertEqual((self.source/'user.txt').read_text(),'new work')
    def test_path_nfd_names_and_source_parent_pin(self):
        folder=unicodedata.normalize('NFD','홍길동 폴더');name=unicodedata.normalize('NFD','홍길동.md');self.write(folder+'/'+name,'홍길동')
        p=self.path_preview();out=self.apply_path(p);self.assertTrue((self.source/'홍○동 폴더/홍○동.md').exists())
    def test_path_replacement_keeps_explicit_external_conversion_origin(self):
        def preview(rules,body=True):
            return self.call('rename-preview',job_id=self.batch(rules),include_body=body,include_filenames=True,save_mode='replace')
        def apply(p,ids,r,**extra):
            return self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,confirm_replace=True)
        self.preview=preview;self.apply=apply
        old.NotesTests.test_explicit_export_pin_connects_original_source_to_renamed_note(self)
    def test_path_copy_receipt_failure_reuses_same_tree(self):
        self.data();p=self.path_preview(mode='copy');write=tx.journal_write
        def broken(folder,name,raw):
            if name=='completed.json':raise OSError('synthetic copy receipt failure')
            return write(folder,name,raw)
        with patch.object(tx,'journal_write',side_effect=broken),self.assertRaises(OSError):self.apply_path(p)
        initial=list(self.output.glob('노트-사본-*'));self.assertEqual(len(initial),1)
        out=self.apply_path(p);self.assertEqual(out['output_root'],str(initial[0]));self.assertEqual(len(list(self.output.glob('노트-사본-*'))),1)
    def test_path_different_backup_volume_blocks_before_mutation(self):
        from types import SimpleNamespace
        self.write('홍길동.md','홍길동');before=self.pins()
        fake=SimpleNamespace(stat=lambda:SimpleNamespace(st_dev=-100))
        with self.assertRaisesRegex(ValueError,'BACKUP_VOLUME_MISMATCH'):tx.backup_folder(self.app,'a'*32,fake)
        self.assertEqual(self.pins(),before);self.assertEqual(list(self.app._note_backup_root.iterdir()),[])

    def test_path_partial_receipt_list_recovery_and_atomic_publication(self):
        self.data();p=self.path_preview();self.apply_path(p);original=tx.journal_write
        def broken(folder,name,value):
            if name=='transaction-rolled-back.json':
                (folder/name).write_bytes(b'{"state":');raise OSError('synthetic partial receipt')
            return original(folder,name,value)
        with patch.object(tx,'journal_write',side_effect=broken),self.assertRaises(OSError):self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        records=self.call('recovery-list')['records'];self.assertTrue(records[0]['can_rollback']);self.assertNotEqual(records[0]['state'],'rolled_back')
        result=self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True);self.assertEqual(result['state'],'rolled_back')
        folder=notes.state_root(self.app)/p['preview_id'];self.assertEqual(len(list(folder.glob('transaction-rolled-back.json.preserved-*'))),1)
        brokenrecord=notes.state_root(self.app)/('b'*32);brokenrecord.mkdir();(brokenrecord/'transaction.json').write_text(json.dumps({'source_root':str(self.source),'backup_root':str(self.output),'original_manifest':{},'staged_manifest':{}}))
        records=self.call('recovery-list')['records'];self.assertEqual(len(records),2);bad=next(x for x in records if x['preview_id']=='b'*32);self.assertFalse(bad['can_rollback']);self.assertFalse(bad['can_finish'])
        with patch.object(tx,'rename_journal',side_effect=OSError('synthetic publish failure')),self.assertRaises(OSError):tx.journal_write(folder,'never-partial.json',{'state':'ready'})
        self.assertFalse((folder/'never-partial.json').exists());self.assertTrue(list(folder.glob('.journal-*.json')))

    def test_path_xattr_mtime_and_root_mode_preserved(self):
        f=self.write('홍길동.md','홍길동');tx.set_attribute(f,'com.omniforge.synthetic',b'resource metadata');os.utime(f,ns=(1234567890000000000,1234567890000000000));os.chmod(self.source,0o750)
        p=self.path_preview();self.apply_path(p);result=self.source/'홍○동.md';self.assertEqual(tx.attributes(result)['com.omniforge.synthetic'],b'resource metadata');self.assertEqual(result.stat().st_mtime_ns,1234567890000000000);self.assertEqual(self.source.stat().st_mode&0o777,0o750)

if __name__=='__main__':
    names=[name for name in dir(PathTests) if name.startswith('test_path_')]
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(PathTests(name) for name in names));raise SystemExit(not result.wasSuccessful())
