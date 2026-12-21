"""Promoted synthetic regression from .local-runs/note-path-mask-20261018/run-001/tests/test_note_operations.py;
source SHA256 7cd40a6b8b657c5e901f7bd3c4c111abe8e7f980816a3edec0c27adaa35171ca."""
"""New synthetic copy transactions only; no operating app/state/documents."""
from pathlib import Path
import hashlib
import json
import sys
import threading
import time
import unittest
import uuid
import sqlite3
import unicodedata
from types import SimpleNamespace
from contextlib import contextmanager
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
PRODUCT_SRC=HERE.parent/'src'
sys.path.insert(0,str(PRODUCT_SRC))
from omniforge import note_operations as notes, workspace_tools as w
from omniforge.markdown_batch import BatchWorkspace
assert Path(notes.__file__).resolve().is_relative_to(PRODUCT_SRC.resolve()), notes.__file__
import tempfile


class App:
    def __init__(self,root):
        self.base=root;self.root=root/'state';self.root.mkdir()
        self.lock=threading.RLock();self.closing=False
        self.markdown_batch=BatchWorkspace(self.root/'markdown-batch',forbidden_outputs=[self.root])
    def _native_md_path(self,p,output=False):
        if not Path(p).is_relative_to(self.base):raise ValueError('SCOPE_REJECTED')
        return p


class NotesTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='omniforge-product-notes-')).resolve()
        self.app=App(self.root);self.source=self.root/'source';self.source.mkdir();self.output=self.root/'output';self.output.mkdir()
    def tearDown(self):self.app.markdown_batch.close()
    def write(self,name,text):
        p=self.source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(text if isinstance(text,bytes) else text.encode());return p
    def pins(self):return {p.relative_to(self.source).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in self.source.rglob('*') if p.is_file()}
    def call(self,action,**body):return w.workspace_tools_operation(self.app,'notes/'+action,body)
    def batch(self,rules):
        scope=self.app.markdown_batch.open(str(self.source),True)
        value=self.app.markdown_batch.preview(scope['id'],{'all':True},rules)
        for _ in range(500):
            value=self.app.markdown_batch.status(value['id'])
            if value['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(value['state'],'preview_ready',value['error']);return value['id']
    def preview(self,rules,body=True):
        return self.call('rename-preview',job_id=self.batch(rules),include_body=body,include_filenames=True)
    def review(self,p,ids=None):
        ids=ids or [c['id'] for c in p['candidates'] if c['selectable']]
        return ids,self.call('review',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids)
    def apply(self,p,ids,r,**extra):
        return self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,
            selection_fingerprint=r['selection_fingerprint'],output_root=str(self.output),confirm_references=True,**extra)
    def test_structure_links_and_dependencies_are_copied_without_original_changes(self):
        self.write('lesson/a.md','# Common\nOriginal A\n![img](pic.png)\n');self.write('lesson/b.md','# Common\nOriginal B\n');self.write('lesson/pic.png',b'PNG SYNTHETIC')
        before=self.pins();p=self.call('structure-preview',root=str(self.source),parent_guidance=False)
        c=next(c for c in p['candidates'] if c['path']=='lesson/a.md');ids,r=self.review(p,[c['id']]);out=self.apply(p,ids,r);target=Path(out['output_root'])
        self.assertIn('[[lesson/b]]',(target/'lesson/a.md').read_text());self.assertTrue((target/'lesson/b.md').is_file());self.assertEqual((target/'lesson/pic.png').read_bytes(),b'PNG SYNTHETIC');self.assertEqual(self.pins(),before)
        with self.assertRaisesRegex(ValueError,'ALREADY_APPLIED'):self.apply(p,ids,r)
        again=self.call('structure-preview',root=str(self.source),parent_guidance=False)
        self.assertEqual(next(v for v in again['candidates'] if v['id']==c['id'])['reason'],'ALREADY_APPLIED')
    def test_structure_explicit_common_root_preserves_sibling_assets_and_analysis_scope(self):
        self.write('notes/lesson/a.md','# Common\n![img](../../assets/pic.png)\n[[lesson/c|C]]\n![[lesson/chart.png]]\n')
        self.write('notes/lesson/b.md','# Common\n')
        self.write('notes/lesson/c.md','# Other\n')
        self.write('outside.md','# Common\nOUTSIDE ANALYSIS')
        self.write('assets/pic.png',b'SYNTHETIC IMAGE')
        self.write('notes/lesson/chart.png',b'WIKI IMAGE')
        before=self.pins()
        with self.assertRaisesRegex(ValueError,'ASSET_OUTSIDE_ROOT'):
            self.call('structure-preview',root=str(self.source/'notes'))
        p=self.call('structure-preview',root=str(self.source/'notes'),dependency_root=str(self.source))
        self.assertEqual(p['analysis_root'],str(self.source/'notes'))
        self.assertTrue(all(c['path'].startswith('notes/') for c in p['candidates']))
        c=next(c for c in p['candidates'] if c['path']=='notes/lesson/a.md')
        ids,r=self.review(p,[c['id']]);out=self.apply(p,ids,r);target=Path(out['output_root'])
        self.assertEqual((target/'assets/pic.png').read_bytes(),b'SYNTHETIC IMAGE')
        text=(target/'notes/lesson/a.md').read_text()
        self.assertIn('[[notes/lesson/c|C]]',text)
        self.assertIn('![[notes/lesson/chart.png]]',text)
        self.assertEqual((target/'notes/lesson/chart.png').read_bytes(),b'WIKI IMAGE')
        self.assertIn('[[notes/lesson/b]]',text)
        self.assertFalse((target/'outside.md').exists())
        self.assertEqual(self.pins(),before)

    def test_structure_common_root_generated_links_are_not_rebased_twice(self):
        self.write('notes/a.md','# Common\n[[b|Original B]]\n')
        self.write('notes/b.md','# Common\n')
        self.write('notes/c.md','# Common\n')
        self.write('notes/notes/b.md','# Different\n')
        self.write('notes/notes/c.md','# Different\n')
        before=self.pins()
        p=self.call('structure-preview',root=str(self.source/'notes'),dependency_root=str(self.source),parent_guidance=True)
        c=next(c for c in p['candidates'] if c['path']=='notes/a.md' and c.get('related_path')=='notes/c.md')
        guide=next(c for c in p['candidates'] if c.get('new_file') and c['path']=='안내.md')
        ids,r=self.review(p,[c['id'],guide['id']]);out=self.apply(p,ids,r);target=Path(out['output_root'])
        text=(target/'notes/a.md').read_text()
        self.assertIn('[[notes/b|Original B]]',text)
        self.assertIn('[[notes/c]]',text)
        self.assertNotIn('[[notes/notes/c]]',text)
        guidance=(target/'안내.md').read_text()
        self.assertIn('[[notes/b]]',guidance)
        self.assertNotIn('[[notes/notes/b]]',guidance)
        self.assertEqual(self.pins(),before)

    def test_structure_common_root_rejects_nonancestor_escape_and_symlink(self):
        self.write('notes/a.md','# Common\n![x](../../outside.png)')
        self.write('notes/b.md','# Common')
        with self.assertRaisesRegex(ValueError,'DEPENDENCY_ROOT_NOT_ANCESTOR'):
            self.call('structure-preview',root=str(self.source/'notes'),dependency_root=str(self.output))
        with self.assertRaisesRegex(ValueError,'ASSET_OUTSIDE_ROOT'):
            self.call('structure-preview',root=str(self.source/'notes'),dependency_root=str(self.source))
        self.write('notes/a.md','# Common\n![x](../alias.png)')
        (self.source/'alias.png').symlink_to(self.root/'outside.png')
        with self.assertRaisesRegex(ValueError,'SYMLINK'):
            self.call('structure-preview',root=str(self.source/'notes'),dependency_root=str(self.source))

    def test_filename_body_and_wiki_markdown_embeds_update_in_copies(self):
        self.write('one/Alice.md','# Alice\nBody Alice\n');self.write('one/ref.md','# Reference\n[[one/Alice]]\n[A](Alice.md)\n![[one/Alice]]\n')
        before=self.pins();p=self.preview([{'query':'Alice','replacement':'Student','operation':'replace'}]);ids,r=self.review(p);out=self.apply(p,ids,r);target=Path(out['output_root'])
        self.assertIn('Body Student',(target/'one/Student.md').read_text());ref=(target/'one/ref.md').read_text();self.assertIn('[[one/Student]]',ref);self.assertIn('Student.md',ref);self.assertNotIn('[[one/Alice]]',ref);self.assertEqual(self.pins(),before)
        mapping=notes.mapping_entries(self.app,out['mapping_id'],target);self.assertTrue(all(e['valid'] for e in mapping));self.assertFalse(any('mapping' in p.name for p in target.rglob('*')))
    def test_filenames_only_keeps_body_and_detects_inbound_original(self):
        self.write('Alice.md','# Unrelated body\n');self.write('incoming.md','[[Alice]]\n')
        p=self.preview([{'query':'Alice','replacement':'Student','operation':'replace'}],False)
        c=next(c for c in p['candidates'] if c['path']=='Alice.md');ids,r=self.review(p,[c['id']]);self.assertEqual(r['reference_warnings'][0]['reason'],'INBOUND_ORIGINAL_UNCHANGED')
        out=self.apply(p,ids,r);self.assertEqual((Path(out['output_root'])/'Student.md').read_text(),'# Unrelated body\n')
    def test_same_heading_existing_link_no_duplicate_and_parent_guide_copy(self):
        self.write('sub/a.md','# Shared\n[[sub/b]]\n');self.write('sub/b.md','# Shared\n')
        p=self.call('structure-preview',root=str(self.source),parent_guidance=True)
        self.assertFalse(any(c['path']=='sub/a.md' and c.get('related_path')=='sub/b.md' for c in p['candidates']))
        c=next(c for c in p['candidates'] if c['reason']=='parent_guidance_new');ids,r=self.review(p,[c['id']]);out=self.apply(p,ids,r);self.assertTrue((Path(out['output_root'])/'안내.md').is_file());self.assertFalse((self.source/'안내.md').exists())
    def test_collision_reserved_and_path_names_are_blocked(self):
        for name in ('','../x','a/b','NUL','COM1','..','x\\y'):
            self.assertIsNotNone(notes.valid_name(name),name)
        self.write('a.md','a');self.write('B.md','b')
        p=self.preview([{'query':'a','replacement':'b','operation':'replace'}],False)
        self.assertEqual(next(c for c in p['candidates'] if c['path']=='a.md')['reason'],'NAME_COLLISION')
    def test_stale_source_and_selection_require_new_preview(self):
        f=self.write('a.md','body a');p=self.preview([{'query':'a','replacement':'b','operation':'replace'}]);ids,r=self.review(p)
        f.write_text('changed')
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.apply(p,ids,r)
        self.assertEqual(list(self.output.iterdir()),[])
    def test_asset_change_after_preview_blocks_publication(self):
        self.write('a.md','# Shared\n![image](pic.png)');self.write('b.md','# Shared');asset=self.write('pic.png',b'old')
        p=self.call('structure-preview',root=str(self.source));ids,r=self.review(p);asset.write_bytes(b'new')
        with self.assertRaisesRegex(ValueError,'ASSET_CHANGED'):self.apply(p,ids,r)
        self.assertFalse(any(p.name.startswith('노트-사본-') for p in self.output.iterdir()))
    def test_symlink_and_output_overlap_blocked(self):
        self.write('a.md','# Shared');self.write('b.md','# Shared');p=self.call('structure-preview',root=str(self.source));ids,r=self.review(p)
        with self.assertRaisesRegex(ValueError,'OUTPUT_OVERLAP'):
            self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],output_root=str(self.source),confirm_references=True)
        (self.source/'alias.md').symlink_to(self.source/'a.md')
        with self.assertRaisesRegex(ValueError,'SYMLINK'):self.call('structure-preview',root=str(self.source))

    def test_private_payload_tamper_and_changed_selection_fail(self):
        self.write('a.md','body a');p=self.preview([{'query':'a','replacement':'b','operation':'replace'}]);ids,r=self.review(p)
        bad={**r,'selection_fingerprint':'0'*64}
        with self.assertRaisesRegex(ValueError,'SELECTION_STALE'):self.apply(p,ids,bad)
        private=notes.state_root(self.app)/p['preview_id']/'payload/a.md';private.write_text('tampered')
        with self.assertRaisesRegex(ValueError,'PREVIEW_CHANGED'):self.apply(p,ids,r)

    def test_filename_mask_delete_and_nfc_collisions(self):
        self.write('Alice.md','Private Alice')
        p=self.preview([{'operation':'mask','mode':'mask','pattern_kind':'literal','needle':'Alice','mask_style':'all'}],False)
        c=next(c for c in p['candidates'] if c['path']=='Alice.md');self.assertEqual(c['target'],'(가림).md');ids,r=self.review(p,[c['id']]);out=self.apply(p,ids,r)
        self.assertEqual((Path(out['output_root'])/'(가림).md').read_text(),'Private Alice')
        p2=self.preview([{'operation':'delete','query':'Alice'}],False);self.assertEqual(p2['candidates'][0]['reason'],'EMPTY_NAME')
        self.assertEqual(notes.normalized('é.md'),notes.normalized('e\u0301.md'))

    def test_mapping_detects_changed_output_and_source_and_matches_compare(self):
        self.write('Alice.md','Public synthetic');p=self.preview([{'query':'Alice','replacement':'Student','operation':'replace'}],False);ids,r=self.review(p);out=self.apply(p,ids,r);target=Path(out['output_root'])
        cfg={'id':'a'*32,'input_root':str(self.source),'output_root':str(target),'recursive':True}
        docs=[{'id':'b'*32,'name':'Alice.md','bytes':10}]
        compare={'target_root':str(target),'mapping':'plain','mode':'stem','anonymization_mapping_id':out['mapping_id']}
        w._comparison(self.app,cfg,docs,compare,'plain');self.assertEqual(docs[0]['comparison']['reason'],'LOCAL_MAPPING_VERIFIED')
        (target/'Student.md').write_text('edited')
        w._comparison(self.app,cfg,docs,compare,'plain');self.assertEqual(docs[0]['comparison']['reason'],'MAPPING_STALE')

    def test_ui_default_name_list_type_mask_preserves_body_format(self):
        self.write('수업/김가람.md','# 김가람\n연락 010-1234-5678\n')
        before=self.pins()
        # Exact workspace.js maskRules shape: no pre-normalized operation.
        p=self.preview([{'mode':'mask','pattern_kind':'name_list','needle':'','mask_style':'type','names':['김가람']},
                        {'mode':'mask','pattern_kind':'phone','needle':'','mask_style':'type'}])
        c=next(c for c in p['candidates'] if c['path']=='수업/김가람.md')
        self.assertEqual(c['target'],'수업/(이름).md');self.assertTrue(c['selectable'])
        ids,r=self.review(p,[c['id']]);out=self.apply(p,ids,r)
        copied=(Path(out['output_root'])/'수업/(이름).md').read_text()
        self.assertIn('(이름)',copied);self.assertIn('010-****-****',copied)
        self.assertEqual(before,self.pins())

    def test_literal_replace_brackets_remains_blocked(self):
        self.write('Alice.md','Alice')
        p=self.preview([{'query':'Alice','replacement':'[이름]','operation':'replace'}])
        self.assertTrue(p['candidates'][0]['blocked']);self.assertEqual(p['candidates'][0]['reason'],'PATH_CHARACTER')

    def test_atomic_publication_never_overwrites_existing_directory(self):
        stage=self.output/'stage';target=self.output/'target';stage.mkdir();target.mkdir();(target/'user.txt').write_text('keep')
        with self.assertRaises(OSError):notes.publish(stage,target)
        self.assertEqual((target/'user.txt').read_text(),'keep');self.assertTrue(stage.is_dir())

    def test_wiki_root_path_and_vault_root_attachment_are_exact(self):
        self.assertEqual(notes.resolve_wiki('a/source.md','a/target',{'a/target.md':{},'a/a/target.md':{}}),'a/target.md')
        self.assertEqual(notes.resolve_wiki('a/source.md','./a/target',{'a/target.md':{},'a/a/target.md':{}}),'a/a/target.md')
        self.write('a/source.md','# Shared\n![[첨부/pic.png]]\n');self.write('a/target.md','# Shared\n');self.write('첨부/pic.png',b'picture')
        p=self.call('structure-preview',root=str(self.source));ids,r=self.review(p);out=self.apply(p,ids,r)
        self.assertEqual((Path(out['output_root'])/'첨부/pic.png').read_bytes(),b'picture')

    def test_unanalyzed_link_target_is_not_a_successful_copy(self):
        self.write('a.md','# Shared\n[[missing]]');self.write('b.md','# Shared')
        p=self.call('structure-preview',root=str(self.source))
        with self.assertRaisesRegex(ValueError,'REFERENCE_OUTSIDE_ANALYZED_SCOPE'):self.review(p)

    def test_completion_receipt_failure_recovers_same_published_tree(self):
        self.write('a.md','# Shared');self.write('b.md','# Shared');p=self.call('structure-preview',root=str(self.source));ids,r=self.review(p)
        original=notes.write
        def inject(root,name,raw):
            if name=='completed.json':raise OSError('synthetic receipt failure')
            return original(root,name,raw)
        with patch.object(notes,'write',side_effect=inject),self.assertRaises(OSError):self.apply(p,ids,r)
        outputs=list(self.output.glob('노트-사본-*'));self.assertEqual(len(outputs),1)
        recovered=self.apply(p,ids,r);self.assertTrue(recovered['recovered']);self.assertEqual(recovered['output_root'],str(outputs[0]));self.assertEqual(len(list(self.output.glob('노트-사본-*'))),1)

    def test_other_source_root_never_uses_unproven_mapping(self):
        self.write('Alice.md','Public synthetic');p=self.preview([{'query':'Alice','replacement':'Student','operation':'replace'}],False);ids,r=self.review(p);out=self.apply(p,ids,r)
        other=self.root/'other';other.mkdir();(other/'Alice.md').write_text('different original')
        cfg={'id':'a'*32,'input_root':str(other),'output_root':out['output_root'],'recursive':True}
        docs=[{'id':'b'*32,'name':'Alice.md','bytes':18}]
        w._comparison(self.app,cfg,docs,{'target_root':out['output_root'],'mapping':'plain','anonymization_mapping_id':out['mapping_id']},'plain')
        self.assertEqual(docs[0]['comparison']['reason'],'MAPPING_SOURCE_MISMATCH')

    def test_explicit_export_pin_connects_original_source_to_renamed_note(self, unicode_paths=False):
        from omniforge import library
        if unicode_paths:
            self.source=self.root/'변환'/'변환 결과';self.source.mkdir(parents=True)
            self.output=self.root/'사본 출력';self.output.mkdir()
        raw=b'Original conversion source';original_root=self.root/('원본' if unicode_paths else 'A');(original_root/'topic').mkdir(parents=True);(original_root/'topic/original.pdf').write_bytes(raw)
        note=self.write('노트/topic/original_omniforge.md','# Converted content\n')
        queue=self.app.root/'queue';(queue/'export-pins').mkdir(parents=True);qid='a'*32
        receipt={'note_path':'노트/topic/original_omniforge.md','source_sha256':notes.digest(raw),'files':[{'path':'노트/topic/original_omniforge.md','sha256':notes.digest(note.read_bytes()),'bytes':note.stat().st_size}]}
        pin_file=queue/'export-pins/DOC000001.json';pin_file.write_bytes(notes.encoded({'receipt':receipt,'run_path':'synthetic-run','profile_key':'synthetic-profile'}));receipt['_library_pin_sha256']=notes.digest(pin_file.read_bytes())
        db=sqlite3.connect(queue/'queue.sqlite');db.execute('CREATE TABLE library_items(job_id,relative_path,export_json,run_path,profile_key)');db.execute('INSERT INTO library_items VALUES(?,?,?,?,?)',('DOC000001','topic/original.pdf',json.dumps(receipt),'synthetic-run','synthetic-profile'));db.commit();db.close()
        registry=self.app.root/'registry.sqlite';db=sqlite3.connect(registry);db.execute('CREATE TABLE queues(id,path)');db.execute('INSERT INTO queues VALUES(?,?)',(qid,str(queue)));db.commit();db.close()
        @contextmanager
        def registry_db():
            db=sqlite3.connect(registry);db.row_factory=sqlite3.Row
            try:yield db
            finally:db.close()
        from omniforge.web import Application
        self.app.db=registry_db;self.app.provenance_queues=lambda:Application.provenance_queues(self.app);self.app.queue=lambda value:queue;self.app.libraries=object()
        binding={'config':{'input_root':str(original_root),'output_root':str(self.source)},'output_layout':'notes'}
        if unicode_paths:
            self.source=Path(unicodedata.normalize('NFD',str(self.source)))
            self.assertEqual(self.source.stat().st_ino,Path(binding['config']['output_root']).stat().st_ino)
        with patch.object(library,'load_binding',return_value=binding):
            p=self.preview([{'query':'original','replacement':'hidden','operation':'replace'}],False);ids,r=self.review(p);out=self.apply(p,ids,r)
            root_spelling=unicodedata.normalize('NFD',str(original_root)) if unicode_paths else str(original_root)
            target_spelling=unicodedata.normalize('NFD',out['output_root']) if unicode_paths else out['output_root']
            cfg={'id':'a'*32,'input_root':root_spelling,'output_root':target_spelling,'recursive':True};docs=[{'id':'b'*32,'name':'topic/original.pdf','bytes':len(raw)}]
            co={'target_root':target_spelling,'mapping':'plain','mode':'stem','anonymization_mapping_id':out['mapping_id']}
            w._comparison(self.app,cfg,docs,co,'plain');self.assertEqual(docs[0]['comparison']['reason'],'LOCAL_MAPPING_VERIFIED')
            (original_root/'topic/original.pdf').write_bytes(b'changed original')
            w._comparison(self.app,cfg,docs,co,'plain');self.assertEqual(docs[0]['comparison']['reason'],'MAPPING_SOURCE_MISMATCH')

    @unittest.skipUnless(sys.platform=='darwin','actual macOS canonical-equivalent pathname regression')
    def test_nfd_picker_roots_match_nfc_receipt_only_with_same_inode(self):
        self.test_explicit_export_pin_connects_original_source_to_renamed_note(True)

    def test_unicode_identity_guard_rejects_distinct_inodes_and_symlinks(self):
        left=self.source/'이름';left.mkdir();right=Path(unicodedata.normalize('NFD',str(left)))
        with patch.object(notes,'directory_fd',return_value=100),patch.object(notes.os,'close'),patch.object(notes.os,'fstat',side_effect=[SimpleNamespace(st_dev=1,st_ino=10),SimpleNamespace(st_dev=1,st_ino=11)]):
            self.assertFalse(notes.same_directory(left,right))
        link=self.root/'alias';link.symlink_to(self.source,target_is_directory=True)
        self.assertFalse(notes.same_directory(link,link))
        self.write('one.md','same');self.write('two.md','same')
        self.assertFalse(notes.same_relative_file(self.source,'one.md',self.source,'two.md'))


if __name__=='__main__':unittest.main(verbosity=2)
