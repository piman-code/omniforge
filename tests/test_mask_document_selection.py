"""Masking only some notes of a folder: what is checked, and what a copy then holds.

Only invented names (김가상 등) and synthetic folders under a temporary root are used.
No server, real state folder, real backup folder or AI transport is touched.
"""
from pathlib import Path
import time,unicodedata,unittest
import test_mask_scope_gaps as gaps
from omniforge import markdown_batch as mb
from omniforge.markdown_privacy import PrivacyError

NAME=gaps.NAME


class Selection(gaps.Fixture):
    def setUp(self):
        super().setUp()
        self.write('a.md','# 상담\n학생 김가상 상담. [[b]] 와 [[sub/c]] 참고.\n')
        self.write('b.md','# 기록\n학생 이허구 기록.\n')
        self.write('sub/c.md','# 일지\n학생 박지어 일지.\n')
        self.write('sub/pic.png',b'PNG SYNTHETIC')
        self.manager=self.app.markdown_batch
        self.scope=self.manager.open(str(self.source),True)
        self.ids={d['name']:d['id'] for d in self.scope['documents']}

    def run_job(self,selection,rules=NAME):
        job=self.manager.preview(self.scope['id'],selection,rules)
        for _ in range(500):
            state=self.manager.status(job['id'])
            if state['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(state['state'],'preview_ready',state.get('error'));return state

    def names(self,job_id):
        return sorted(r['name'] for r in self.manager._iter_docs(job_id))

    def save(self,selection,folders=False):
        state=self.run_job(selection)
        p=self.call('rename-preview',job_id=state['id'],include_body=True,include_filenames=True,include_folders=folders,save_mode='copy')
        return p,Path(self.apply(p)['output_root'])

    def test_ids_check_only_the_chosen_notes(self):
        state=self.run_job({'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]})
        self.assertEqual(self.names(state['id']),['a.md'])
        self.assertEqual((state['selected_documents'],state['scope_total']),(1,3))
        self.assertEqual(state['selection'],{'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]})

    def test_all_with_excluded_ids_checks_the_rest(self):
        state=self.run_job({'all':True,'ids':[],'excluded_ids':[self.ids['b.md']]})
        self.assertEqual(self.names(state['id']),['a.md','sub/c.md'])
        self.assertEqual((state['selected_documents'],state['scope_total']),(2,3))

    def test_whole_folder_reports_itself_as_before(self):
        state=self.run_job({'all':True})
        self.assertEqual((state['selected_documents'],state['scope_total'],state['selection']),(3,3,{'all':True}))

    def test_selections_that_are_no_choice_are_refused(self):
        a,b,c=self.ids['a.md'],self.ids['b.md'],self.ids['sub/c.md']
        for selection in ({'all':True,'ids':[],'excluded_ids':[a,b,c]},   # nothing left
                          {'all':True,'ids':[a],'excluded_ids':[]},      # ids used to be dropped silently
                          {'all':False,'ids':[a],'excluded_ids':[a]},    # picked and left out at once
                          {'all':False,'ids':[],'excluded_ids':[]},
                          {'all':False,'ids':['0'*32],'excluded_ids':[]}):
            with self.subTest(selection=selection),self.assertRaisesRegex(PrivacyError,'MD_BATCH_SELECTION_INVALID'):
                self.manager.preview(self.scope['id'],selection,NAME)

    def test_documents_search_by_name(self):
        page=self.manager.documents(self.scope['id'],query='SUB/')
        self.assertEqual(([d['name'] for d in page['items']],page['total'],page['scope_total']),(['sub/c.md'],1,3))
        self.assertEqual(self.manager.documents(self.scope['id'],query='%')['total'],0)   # no wildcard
        self.assertEqual(self.manager.documents(self.scope['id'])['total'],3)
        with self.assertRaisesRegex(PrivacyError,'MD_BATCH_PAGE_INVALID'):self.manager.documents(self.scope['id'],query=3)

    def test_discard_forgets_only_a_scope_no_job_was_made_from(self):
        spare=self.manager.open(str(self.source),True)
        self.assertEqual(self.manager.discard(spare['id']),{'discarded':True})
        with self.assertRaisesRegex(PrivacyError,'MD_BATCH_SCOPE_NOT_FOUND'):self.manager.documents(spare['id'])
        self.assertEqual(self.manager.discard(spare['id']),{'discarded':False})
        state=self.run_job({'all':True})
        self.assertEqual(self.manager.discard(self.scope['id']),{'discarded':False})
        self.assertEqual(self.manager.status(state['id'])['scope_total'],3)

    def test_the_page_requests_pass_through_dispatch(self):
        # The exact bodies mask_documents.js and workspace.js send.
        page=self.manager.dispatch('documents',{'scope_id':self.scope['id'],'offset':0,'limit':100,'query':'상담'})
        self.assertEqual((page['total'],page['scope_total'],page['has_more']),(0,3,False))
        job=self.manager.dispatch('preview',{'scope_id':self.scope['id'],'selection':{'all':False,'ids':[self.ids['b.md']],'excluded_ids':[]},'rules':NAME,'protect_syntax':True})
        self.assertEqual(job['scope_total'],3)
        spare=self.manager.open(str(self.source),True)
        self.assertEqual(self.manager.dispatch('discard',{'scope_id':spare['id']}),{'discarded':True})
        with self.assertRaisesRegex(PrivacyError,'MD_BATCH_REQUEST_INVALID'):self.manager.dispatch('discard',{})

    def test_copy_leaves_out_the_notes_that_were_not_chosen(self):
        p,out=self.save({'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]})
        self.assertEqual((p['excluded_notes'],p['links_to_excluded']),(2,2))
        saved=sorted(unicodedata.normalize('NFC',k) for k in self.files(out) if k.endswith('.md'))
        self.assertEqual(saved,['a.md'])
        for needle in ('김가상','이허구','박지어'):self.assert_no_text(out,needle)
        # The originals are untouched.
        self.assertIn('이허구',(self.source/'b.md').read_text())

    def test_tree_copy_leaves_them_out_too_and_keeps_attachments(self):
        p,out=self.save({'all':True,'ids':[],'excluded_ids':[self.ids['b.md']]},folders=True)
        self.assertEqual(p['excluded_notes'],1)
        files=sorted(unicodedata.normalize('NFC',k) for k in self.files(out))
        self.assertEqual(files,['a.md','sub/c.md','sub/pic.png'])
        for needle in ('김가상','이허구','박지어'):self.assert_no_text(out,needle)

    def test_tree_copy_makes_no_folder_for_notes_left_out(self):
        self.write('학생/d.md','# 메모\n학생 최꾸민 메모.\n')
        self.scope=self.manager.open(str(self.source),True)
        self.ids={d['name']:d['id'] for d in self.scope['documents']}
        p,out=self.save({'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]},folders=True)
        self.assertEqual(p['excluded_notes'],3)
        self.assertEqual(sorted(k for k in self.files(out)),['a.md','sub/pic.png'])
        self.assertFalse((out/'학생').exists())

    def linked(self):
        """a.md links to a note whose file name holds a student's name; only a.md is chosen."""
        self.write('a.md','# 상담\n학생 김가상 상담.\n[[이허구 상담]] · [이허구 기록](이허구%20상담.md) · ![[이허구 상담|이허구 별칭]]\n')
        self.write('이허구 상담.md','# 기록\n학생 이허구 기록.\n')
        self.scope=self.manager.open(str(self.source),True)
        self.ids={d['name']:d['id'] for d in self.scope['documents']}
        return {'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]}

    def test_a_link_to_a_left_out_note_does_not_keep_the_name_in_its_file_name(self):
        for folders in (False,True):
            with self.subTest(tree=folders):
                rules=NAME+[{'mode':'mask','pattern_kind':'name_list','mask_style':'type','names':['이허구']}]
                state=self.run_job(self.linked(),rules)
                p=self.call('rename-preview',job_id=state['id'],include_body=True,include_filenames=True,include_folders=folders,save_mode='copy')
                out=Path(self.apply(p)['output_root'])
                self.assertEqual(sorted(k for k in self.files(out) if k.endswith('.md')),['a.md'])
                for needle in ('김가상','이허구','박지어'):self.assert_no_text(out,needle)
                self.assertIn('이허구',(self.source/'a.md').read_text())

    def test_tree_copy_with_an_empty_folder_under_a_left_out_note(self):
        self.write('학생/d.md','# 메모\n학생 최꾸민 메모.\n');(self.source/'학생/빈폴더').mkdir();self.write('학생/.DS_Store',b'\0')
        (self.source/'남는 빈폴더').mkdir()
        self.scope=self.manager.open(str(self.source),True)
        self.ids={d['name']:d['id'] for d in self.scope['documents']}
        p,out=self.save({'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]},folders=True)
        self.assertEqual(sorted(k for k in self.files(out)),['a.md','sub/pic.png'])
        self.assertFalse((out/'학생').exists());self.assertTrue((out/'남는 빈폴더').is_dir())

    def test_tree_review_does_not_call_left_out_notes_supporting(self):
        state=self.run_job({'all':False,'ids':[self.ids['a.md']],'excluded_ids':[]})
        p=self.call('rename-preview',job_id=state['id'],include_body=True,include_filenames=True,include_folders=True,save_mode='copy')
        ids,r=self.review(p)
        self.assertEqual((r['supporting_documents'],r['documents']),([],1))

    def test_search_finds_a_decomposed_korean_name(self):
        nfd=unicodedata.normalize('NFD','가나 상담.md');self.write(nfd,'# 메모\n')
        scope=self.manager.open(str(self.source),True)
        for query in ('가나',unicodedata.normalize('NFD','가나'),'가나 상담.MD'):
            page=self.manager.documents(scope['id'],query=query)
            self.assertEqual([unicodedata.normalize('NFC',d['name']) for d in page['items']],['가나 상담.md'],query)
        self.assertEqual(self.manager.documents(scope['id'],offset=1,limit=1,query='.md')['has_more'],True)

    def test_whole_folder_copy_is_unchanged(self):
        p,out=self.save({'all':True})
        self.assertNotIn('excluded_notes',p)
        self.assertEqual(sorted(k for k in self.files(out) if k.endswith('.md')),['a.md','b.md','sub/c.md'])
        for needle in ('김가상','이허구','박지어'):self.assert_no_text(out,needle)


if __name__=='__main__':unittest.main()
