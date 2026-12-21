"""Optional backup uses real isolated replacement and retry paths."""
import unittest
from unittest.mock import patch
from test_mask_partial_apply import PartialMaskApplyTests as F
from omniforge import note_operations as notes, note_path_transaction as tx

class OptionalBackupTests(unittest.TestCase):
    setUp=F.setUp;tearDown=F.tearDown;write=F.write;pins=F.pins;call=F.call;review=F.review;wait=F.wait;stopped=F.stopped;plan=F.plan
    def commit(self,plan):
        ids,r=self.review(plan)
        return self.call('apply',preview_id=plan['preview_id'],fingerprint=plan['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,confirm_replace=True,create_backup=False)
    def test_without_backup_original_apply_resume_and_no_retained_tree(self):
        j=self.stopped();p=self.plan(j,save_mode='replace',create_backup=False,include_folders=True)
        with patch.object(tx,'backup_folder',side_effect=AssertionError('backup must not be created')),patch.object(tx,'register_backup',side_effect=AssertionError('backup must not be registered')):
            result=self.commit(p)
        self.assertFalse(result['original_backed_up']);self.assertFalse(result['backup']['registered']);self.assertIsNone(result['backup']['path']);self.assertFalse(result['recovery']['rollback_available'])
        folder=notes.state_root(self.app)/p['preview_id'];self.assertFalse((folder/'replace-work/original').exists())
        self.app.markdown_batch.resume(j['id']);self.assertEqual(self.wait(j['id'])['state'],'preview_ready')
        with self.assertRaisesRegex(ValueError,'RECOVERY_UNAVAILABLE'):self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
    def test_cleanup_interrupted_then_recovered_without_reapplying(self):
        j=self.stopped();p=self.plan(j,save_mode='replace',create_backup=False)
        unlink=tx.os.unlink;seen=[]
        def interrupt(*args,**kwargs):
            unlink(*args,**kwargs)
            if not seen:seen.append(True);raise OSError('synthetic cleanup interruption')
        with patch.object(tx.os,'unlink',side_effect=interrupt):
            with self.assertRaisesRegex(OSError,'synthetic'):self.commit(p)
        pins=self.pins();record=next(r for r in self.call('recovery-list')['records'] if r['preview_id']==p['preview_id'])
        self.assertTrue(record['can_finish']);self.assertFalse(record['can_rollback'])
        result=self.call('recover',preview_id=p['preview_id'],recovery_action='finish',confirm=True)
        self.assertEqual(self.pins(),pins);self.assertFalse(result['backup']['registered'])
        self.assertFalse((notes.state_root(self.app)/p['preview_id']/'replace-work/original').exists())
    def test_backup_option_change_requires_fresh_preview(self):
        j=self.stopped();p=self.plan(j,save_mode='replace',create_backup=True)
        with self.assertRaisesRegex(ValueError,'PREVIEW_STALE'):self.commit(p)

del F
