"""Privacy original replacement preserves outside link bytes without outside I/O."""
import hashlib, unittest, os
from pathlib import Path
from unittest.mock import patch
import test_mask_partial_apply as fixtures
from omniforge import note_operations as notes, markdown_batch as mb

class MaskExternalReferencesTests(unittest.TestCase):
    for _name in ('setUp','tearDown','write','pins','call','review','wait','plan','replace'):
        locals()[_name]=getattr(fixtures.PartialMaskApplyTests,_name)

    def prepare(self,paused=False,sensitive_destination=False):
        outside=self.root/'outside';outside.mkdir();self.external=outside
        (outside/'private.bin').write_bytes(b'OUTSIDE SYNTHETIC NEVER OPEN')
        (outside/'other.md').write_bytes(b'OUTSIDE MD SYNTHETIC NEVER OPEN')
        self.reference_text=('[attachment](../../outside/private.bin)\r\n'
            '[outside doc](../../outside/other.md#section)\r\n'
            '![[../../outside/private.bin|alias]]\r\n'
            '[[../../outside/other.md#head|alias]]\r\n'
            '<a href="../../outside/other.md?x=1&amp;y=2">outside</a>\r\n'
            '<img src="../../outside/private.bin">\r\n'
            '[absolute]('+str(outside/'other.md')+')\r\n')
        if sensitive_destination:self.reference_text+='[홍길동](../../outside/홍길동.md)\r\n'
        for i in range(3):self.write(f'홍길동 자료/{i}.md','앞 홍길동 뒤\r\n'+self.reference_text+'[internal](pic.png)\r\n')
        self.write('홍길동 자료/pic.png',b'INTERNAL SYNTHETIC')
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True);real=mb._blocks;seen=[]
        def stop(*args,**kwargs):
            yield from real(*args,**kwargs)
            if not seen:
                seen.append(True)
                for event in manager.events.values():event.set()
        context=patch.object(mb,'_blocks',side_effect=stop) if paused else __import__('contextlib').nullcontext()
        with context:
            job=manager.preview(scope['id'],{'all':True},[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}],protect_syntax=not sensitive_destination)
            return self.wait(job['id'])

    def test_original_path_mask_preserves_external_links_and_never_reads_outside(self):
        job=self.prepare();stamp={p.name:(p.stat().st_mtime_ns,p.stat().st_ino,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.external.iterdir()}
        real=os.open
        def guarded(path,*args,**kwargs):
            if isinstance(path,(str,bytes,Path)):self.assertNotIn(str(self.external),str(path),'outside open attempted')
            return real(path,*args,**kwargs)
        with patch('os.open',side_effect=guarded):
            plan=self.plan(job,include_folders=True,save_mode='replace')
            self.assertGreaterEqual(plan['preserved_external_reference_count'],6)
            out=self.replace(plan)
        self.assertGreaterEqual(out['preserved_external_reference_count'],6)
        self.assertTrue(out['external_files_untouched'])
        for i in range(3):
            expected=('앞 홍○동 뒤\r\n'+self.reference_text+'[internal](pic.png)\r\n').encode()
            self.assertEqual((self.source/f'홍○동 자료/{i}.md').read_bytes(),expected)
        self.assertEqual(stamp,{p.name:(p.stat().st_mtime_ns,p.stat().st_ino,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.external.iterdir()})

    def test_partial_original_with_external_refs_resumes_remaining(self):
        job=self.prepare(paused=True);self.assertEqual(job['checked_documents'],1)
        plan=self.plan(job,include_folders=True,save_mode='replace');self.replace(plan)
        self.app.markdown_batch.resume(job['id']);final=self.wait(job['id'])
        self.assertEqual(final['state'],'preview_ready');self.assertEqual(final['checked_documents'],3)
        self.assertEqual(final['included_matches'],2)
        for doc in self.app.markdown_batch._iter_docs(job['id']):self.assertIn(self.reference_text.encode(),(self.source/doc['name']).read_bytes())

    def test_explicit_selected_destination_masks_without_touching_external_target(self):
        job=self.prepare(sensitive_destination=True)
        plan=self.plan(job,include_folders=True,save_mode='replace')
        out=self.replace(plan)
        self.assertFalse(out['external_link_strings_preserved'])
        self.assertEqual(out['external_reference_selected_edits'],3)
        for i in range(3):
            actual=(self.source/f'홍○동 자료/{i}.md').read_text()
            # Unprotected link destinations are masked in their path form (○), the link text as prose (*).
            self.assertIn('[홍○동](../../outside/홍○동.md)',actual)
            self.assertIn('[outside doc](../../outside/other.md#section)',actual)
        self.assertEqual((self.external/'other.md').read_bytes(),b'OUTSIDE MD SYNTHETIC NEVER OPEN')

    def test_missing_targets_are_preserved_and_unsafe_paths_stay_strict(self):
        names={'a.md':'a.md'};record={'kind':'rename','save_mode':'replace','preserve_external_references':True,'preserved_external_references':[]}
        text='[missing](missing.png) [[없는 노트]] [[sub/none]] ![[gone.png]]'
        unresolved=[]
        self.assertEqual(notes.rewrite_tree(text,'a.md',names,{},['a.md'],record,unresolved),text)
        self.assertEqual(len(unresolved),4)
        with self.assertRaises(ValueError):notes.rewrite_tree('[bad](..\\\\private.bin)','a.md',names,{},[],record)
        with self.assertRaisesRegex(ValueError,'ASSET_OUTSIDE_ROOT'):notes.rewrite_tree('[new](../not-in-preview.bin)','a.md',names,{},[],record)

    def test_unresolved_wiki_link_does_not_block_original_apply(self):
        # Reproduces the 2026-10-19 field failure: one note with links to notes that
        # do not exist blocked original replacement for every document.
        self.write('강의/0.md','앞 홍길동 뒤\r\n[[아직 없는 노트]] [[다른 폴더/없음|별칭]]\r\n![그림](../../첨부/그림.png)\r\n')
        for i in range(1,4):self.write(f'강의/{i}.md',f'홍길동 {i}\r\n[[0]]\r\n![그림](../../첨부/그림{i}.png)\r\n')
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True)
        job=self.wait(manager.preview(scope['id'],{'all':True},[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}],protect_syntax=False)['id'])
        plan=self.plan(job,save_mode='replace')
        out=self.replace(plan)
        self.assertEqual(out['state'],'completed',out)
        self.assertEqual((self.source/'강의/0.md').read_bytes().decode(),'앞 홍○동 뒤\r\n[[아직 없는 노트]] [[다른 폴더/없음|별칭]]\r\n![그림](../../첨부/그림.png)\r\n')
        for i in range(1,4):self.assertEqual((self.source/f'강의/{i}.md').read_bytes().decode(),f'홍○동 {i}\r\n[[0]]\r\n![그림](../../첨부/그림{i}.png)\r\n')

    def test_existing_bracket_names_allow_body_mask_and_new_bad_chars_stay_blocked(self):
        self.write('[강의] 0213 자료/[강의] 홍길동 수업.md','홍길동 선생님\r\n')
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True)
        job=self.wait(manager.preview(scope['id'],{'all':True},[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}],protect_syntax=False)['id'])
        plan=self.plan(job,save_mode='replace')
        self.assertEqual([c.get('reason') for c in plan['candidates'] if c.get('blocked')],[])
        self.replace(plan)
        self.assertEqual((self.source/'[강의] 0213 자료/[강의] 홍길동 수업.md').read_bytes(),'홍○동 선생님\r\n'.encode())
        self.assertIsNone(notes.changed_name_error('[강의] 홍길동','[강의] 홍*동'))
        self.assertEqual(notes.changed_name_error('강의 홍길동','강의 #홍*동'),'PATH_CHARACTER')
        self.assertEqual(notes.changed_name_error('[강의] 홍길동','[강의]/홍*동'),'PATH_CHARACTER')

    def test_many_outside_references_prepare_quickly(self):
        # Converted notes link every image into the sibling attachment folder.
        refs=''.join(f'![p{k}](../../첨부/p{k}.png)\r\n' for k in range(400))
        for i in range(30):self.write(f'노트/{i}.md',f'홍길동 {i}\r\n'+refs)
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True)
        job=self.wait(manager.preview(scope['id'],{'all':True},[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}],protect_syntax=False)['id'])
        started=__import__('time').monotonic()
        plan=self.plan(job,save_mode='replace');ids,review=self.review(plan)
        self.assertLess(__import__('time').monotonic()-started,20)
        self.assertEqual(plan['preserved_external_reference_count'],12000)
        self.assertEqual(len(ids),30)

if __name__=='__main__':unittest.main()
