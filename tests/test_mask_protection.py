"""Synthetic selection/union masking with actual saved files; no user documents."""
import time
import unittest
import threading
from unittest.mock import patch
from pathlib import Path
import test_note_operations as base
from omniforge import markdown_batch as mb, note_operations as notes

class MaskProtectionTests(unittest.TestCase):
    setUp=base.NotesTests.setUp
    tearDown=base.NotesTests.tearDown
    write=base.NotesTests.write
    call=base.NotesTests.call
    review=base.NotesTests.review
    apply=base.NotesTests.apply
    def preview(self,protect=False,rules=None):
        manager=self.app.markdown_batch
        scope=manager.open(str(self.source),True)
        job=manager.preview(scope['id'],{'all':True},rules or [
            {'mode':'mask','pattern_kind':'school','mask_style':'type'},
            {'mode':'mask','pattern_kind':'document_number','mask_style':'type'}],protect_syntax=protect)
        for _ in range(500):
            state=manager.status(job['id'])
            if state['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(state['state'],'preview_ready')
        self.assertEqual(state['protect_syntax'],protect)
        return job['id']
    def saved(self,job,filenames=False):
        p=self.call('rename-preview',job_id=job,include_body=True,include_filenames=filenames,include_folders=False,save_mode='copy')
        ids,review=self.review(p);result=self.apply(p,ids,review)
        return Path(result['output_root'])
    def test_title_overlapping_checkboxes_recompute_actual_selected_output(self):
        original='---\ntitle: 가온고등학교-1234\n---\n가온고등학교\n'
        name='가온고등학교-1234.md';self.write(name,original)
        manager=self.app.markdown_batch
        protected=self.preview(True)
        title=[m for m in manager.matches(protected)['items'] if m['line']==2]
        self.assertTrue(all(m['warning']=='protected_block' and m['excluded'] for m in title))
        with self.assertRaisesRegex(ValueError,'PROTECTED_MATCH'):manager.exclude(protected,[title[0]['id']],False)
        job=self.preview(False)
        title=[m for m in manager.matches(job)['items'] if m['line']==2]
        self.assertEqual(len(title),2)
        self.assertTrue(all(not m['protected'] and not m['excluded'] for m in title))
        school=next(m for m in title if m['pattern_kind']=='school')
        number=next(m for m in title if m['pattern_kind']=='document_number')
        self.assertEqual(school['effective_result']['after'],'title: (문서번호)\n')
        self.assertEqual(school['effective_result']['selected_overlap_count'],2)
        self.assertEqual((self.saved(job)/name).read_text(),'---\ntitle: (문서번호)\n---\n(학교명)\n')
        manager.exclude(job,[number['id']],True)
        school=next(m for m in manager.matches(job)['items'] if m['id']==school['id'])
        self.assertFalse(school['protected']);self.assertFalse(school['excluded'])
        self.assertEqual(school['effective_result']['after'],'title: (학교명)-1234\n')
        self.assertIn('title: (학교명)-1234',(self.saved(job)/name).read_text())
        manager.exclude(job,[school['id']],True)
        self.assertIn('title: 가온고등학교-1234',(self.saved(job)/name).read_text())
        manager.exclude(job,[school['id']],False)
        self.assertIn('title: (학교명)-1234',(self.saved(job)/name).read_text())
        manager.exclude(job,[number['id']],False)
        self.assertEqual((self.saved(job,True)/'(문서번호).md').read_text(),'---\ntitle: (문서번호)\n---\n(학교명)\n')
        self.assertEqual((self.source/name).read_text(),original)
    def test_disjoint_three_identifiers_all_mask_in_title_filename_and_body(self):
        value='가온고등학교-1234 홍길동'
        original='---\ntitle: '+value+'\n---\n'+value+'\n'
        name=value+'.md';self.write(name,original)
        rules=[{'mode':'mask','pattern_kind':k,'mask_style':'type'} for k in ['school','document_number']]
        rules.append({'mode':'mask','pattern_kind':'name_list','mask_style':'marker','names':['홍길동']})
        job=self.preview(rules=rules)
        title=[m for m in self.app.markdown_batch.matches(job)['items'] if m['line']==2]
        self.assertEqual(len(title),3)
        self.assertTrue(all(m['effective_result']['after']=='title: (문서번호) (가림)\n' for m in title))
        output=self.saved(job,True);files=list(output.glob('*.md'));self.assertEqual(len(files),1)
        self.assertEqual(files[0].name,'(문서번호) (가림).md')
        text=files[0].read_text();self.assertEqual(text,'---\ntitle: (문서번호) (가림)\n---\n(문서번호) (가림)\n')
        for original_value in ('가온고','1234','홍길동'):self.assertNotIn(original_value,text+files[0].name)
        self.assertEqual((self.source/name).read_text(),original)
    def test_partial_overlap_union_covers_every_selected_tail(self):
        self.write('가나다라마.md','가나다라마\n')
        rules=[{'mode':'mask','pattern_kind':'literal','needle':x,'mask_style':'marker'} for x in ['가나다','다라마']]
        job=self.preview(rules=rules)
        rows=self.app.markdown_batch.matches(job)['items']
        self.assertTrue(all(not m['protected'] and not m['excluded'] for m in rows))
        self.assertTrue(all(m['effective_result']['after']=='(가림)\n' for m in rows))
        out=self.saved(job,True)
        self.assertEqual((out/'(가림).md').read_text(),'(가림)\n')
        self.assertEqual(notes.rename('가나다라마',mb._rules(rules)),('(가림)',2))
    def test_legacy_ready_preview_upgrades_without_unlocking_true_protection(self):
        self.write('sample.md','가온고등학교-1234\n')
        job=self.preview();manager=self.app.markdown_batch
        with manager._db() as db:
            db.execute('UPDATE jobs SET overlap_selection=0 WHERE id=?',(job,))
            db.execute("UPDATE matches SET hard=1,excluded=1,warning='overlap_first_rule_wins' WHERE job=? AND rule=0",(job,))
        manager.close()
        self.app.markdown_batch=mb.BatchWorkspace(self.app.root/'markdown-batch',forbidden_outputs=[self.app.root])
        rows=self.app.markdown_batch.matches(job)['items']
        school=next(m for m in rows if m['pattern_kind']=='school')
        self.assertFalse(school['protected']);self.assertTrue(school['excluded'])
        self.assertEqual((self.saved(job)/'sample.md').read_text(),'(문서번호)\n')
    def test_legacy_cancelled_preview_resume_preserves_ids_choices_and_true_protection(self):
        original='---\ntitle: 가온고등학교-1234\n---\n가온고등학교-1234\n'
        self.write('a.md',original);self.write('b.md',original)
        key=self.preview(True);manager=self.app.markdown_batch
        with manager._db() as db:
            docs=db.execute('SELECT id,name FROM job_documents WHERE job=? ORDER BY name',(key,)).fetchall()
            checked,pending=docs[0]['id'],docs[1]['id']
            db.execute('DELETE FROM matches WHERE job=? AND document=?',(key,pending))
            db.execute("UPDATE job_documents SET state='queued',sha='' WHERE job=? AND id=?",(key,pending))
            db.execute("UPDATE matches SET hard=1,excluded=1,warning='overlap_first_rule_wins' WHERE job=? AND rule=0 AND warning='overlap_mask_union'",(key,))
            db.execute("UPDATE matches SET excluded=1,warning='' WHERE job=? AND rule=1 AND hard=0",(key,))
            db.execute("UPDATE jobs SET state='cancelled',resume_phase='preview',fingerprint='legacy-preview',overlap_selection=0 WHERE id=?",(key,))
            old=[dict(r) for r in db.execute('SELECT * FROM matches WHERE job=? ORDER BY id',(key,))]
        manager.close()
        # Existing installations did not yet have the version column.
        import sqlite3
        with sqlite3.connect(manager.db_path) as db:db.execute('ALTER TABLE jobs DROP COLUMN overlap_selection')
        manager=self.app.markdown_batch=mb.BatchWorkspace(self.app.root/'markdown-batch',forbidden_outputs=[self.app.root])
        self.assertEqual(manager._job(key)['overlap_selection'],0)
        manager.resume(key)
        for _ in range(500):
            status=manager.status(key)
            if status['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(status['state'],'preview_ready');self.assertEqual(status['checked_documents'],2)
        self.assertEqual(manager._job(key)['overlap_selection'],1)
        self.assertEqual(manager._job(key)['fingerprint'],manager._fingerprint(key))
        self.assertNotEqual(manager._job(key)['fingerprint'],'legacy-preview')
        current={int(m['id']):m for m in manager.matches(key)['items'] if m['name']=='a.md'}
        self.assertEqual(set(current),{r['id'] for r in old})
        for row in old:
            now=current[row['id']]
            self.assertEqual(now['excluded'],bool(row['excluded']))
            if row['warning']=='protected_block':self.assertTrue(now['protected'])
            elif row['warning']=='overlap_first_rule_wins':self.assertFalse(now['protected'])
        school=next(m for m in current.values() if m['warning']=='overlap_mask_union')
        self.assertTrue(school['excluded']);manager.exclude(key,[school['id']],False)
        self.assertFalse(next(m for m in manager.matches(key)['items'] if m['id']==school['id'])['excluded'])
        target=self.root/'rendered';target.mkdir()
        doc=next(dict(d) for d in manager._iter_docs(key) if d['name']=='a.md')
        manager._render_document(key,doc,self.source,target,'a.md',threading.Event())
        self.assertEqual((target/'a.md').read_text(),'---\ntitle: 가온고등학교-1234\n---\n(학교명)-1234\n')
        self.assertEqual((self.source/'a.md').read_text(),original)
        self.assertEqual((self.source/'b.md').read_text(),original)
    def test_legacy_apply_resume_does_not_change_selection_or_semantics(self):
        self.write('a.md','가온고등학교-1234\n');key=self.preview();manager=self.app.markdown_batch
        with manager._db() as db:
            db.execute("UPDATE matches SET hard=1,excluded=1,warning='overlap_first_rule_wins' WHERE job=? AND rule=0",(key,))
            db.execute("UPDATE jobs SET state='cancelled',resume_phase='apply',overlap_selection=0,fingerprint='pinned-apply',apply_args=? WHERE id=?",('{"save_mode":"copy","suffix":"_masked","include_assets":false,"output_root":""}',key))
            before=[tuple(r) for r in db.execute('SELECT id,hard,excluded FROM matches WHERE job=? ORDER BY id',(key,))]
        manager.close();manager=self.app.markdown_batch=mb.BatchWorkspace(self.app.root/'markdown-batch',forbidden_outputs=[self.app.root])
        with patch.object(manager,'_start') as start:
            manager.resume(key);self.assertEqual(start.call_count,1)
        self.assertEqual(manager._job(key)['overlap_selection'],0)
        self.assertEqual(manager._job(key)['fingerprint'],'pinned-apply')
        with manager._db() as db:self.assertEqual([tuple(r) for r in db.execute('SELECT id,hard,excluded FROM matches WHERE job=? ORDER BY id',(key,))],before)
    def test_selected_secret_remains_full_value_masked_with_nested_literal(self):
        token='sk-proj-'+('Ab3D'*20)
        self.write('secret.md','key: '+token+'\n')
        rules=[{'mode':'mask','pattern_kind':'secret','mask_style':'all'},
               {'mode':'mask','pattern_kind':'literal','needle':'Ab3DAb3D','mask_style':'first'}]
        job=self.preview(rules=rules)
        rows=self.app.markdown_batch.matches(job)['items']
        self.assertTrue(any(m['pattern_kind']=='secret' for m in rows))
        text=(self.saved(job)/'secret.md').read_text()
        self.assertNotIn('sk-proj-',text);self.assertNotIn('Ab3D',text)
    def test_prose_between_two_inline_code_spans_is_a_candidate(self):
        # Each code span closes with its own backtick; the phone number between two spans is prose.
        self.write('codes.md','`010-1111-2222` 글 010-2222-3333 `코드` 글 010-3333-4444\n')
        job=self.preview(True,rules=[{'mode':'mask','pattern_kind':'phone','mask_style':'type'}])
        rows=sorted(self.app.markdown_batch.matches(job)['items'],key=lambda m:m['start'])
        self.assertEqual([(m['warning'],m['protected']) for m in rows],[('protected_code',True),('',False),('',False)])
        self.assertEqual((self.saved(job)/'codes.md').read_text(),'`010-1111-2222` 글 010-****-**** `코드` 글 010-****-****\n')

class CodeSpanPairingTests(unittest.TestCase):
    def code(self,text):
        return [(a,b) for a,b,why in mb._protected(text,False) if why=='protected_code']
    def test_spans_pair_in_reading_order(self):
        text='`a` 글 `b` 글'
        self.assertEqual(self.code(text),[(0,3),(6,9)])
        self.assertEqual(mb._code_spans(text),[(0,3),(6,9)])
    def test_a_longer_run_encloses_shorter_ones(self):
        text='`` a ` b `` 글 `c`'
        self.assertEqual(self.code(text),[(0,11),(14,17)])
    def test_an_unclosed_run_is_literal_and_later_spans_still_pair(self):
        text='값은 ` 그대로 `` 둘 `` 끝'
        self.assertEqual(self.code(text),[(text.index('`` 둘'),text.index('`` 둘')+7)])
        self.assertEqual(self.code('짝 없는 ` 하나'),[])
        # Two single runs still pair with each other across prose, as in CommonMark.
        self.assertEqual(self.code('값은 ` 그대로, `코드` 뒤'),[(3,11)])
    def test_fenced_blocks_pair_like_the_preview_always_did(self):
        text='글\n```python\nx = 1\n```\n뒤 `a`\n'
        self.assertEqual(self.code(text),[(text.index('```'),text.index('```\n뒤')+3),(text.index('`a`'),text.index('`a`')+3)])

if __name__=='__main__':unittest.main()
