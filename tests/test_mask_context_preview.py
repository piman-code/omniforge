"""Synthetic context fidelity: previews and saved files, with no real documents."""
import unittest
import test_mask_protection as protection
from omniforge import markdown_batch as mb

class MaskContextPreviewTests(unittest.TestCase):
    setUp=protection.MaskProtectionTests.setUp
    tearDown=protection.MaskProtectionTests.tearDown
    write=protection.MaskProtectionTests.write
    call=protection.MaskProtectionTests.call
    review=protection.MaskProtectionTests.review
    apply=protection.MaskProtectionTests.apply
    preview=protection.MaskProtectionTests.preview
    saved=protection.MaskProtectionTests.saved
    def rules(self,secret=True):
        rules=[{'mode':'mask','pattern_kind':'school','mask_style':'type'},
               {'mode':'mask','pattern_kind':'document_number','mask_style':'type'}]
        if secret:rules.append({'mode':'mask','pattern_kind':'secret','mask_style':'all'})
        return rules
    def test_secret_rule_without_secret_keeps_sentence_and_selection(self):
        original='안내: 가온고등학교-1234 학생 여러분의 활동을 기록합니다.\n'
        self.write('example.md',original)
        for secret in (False,True):
            key=self.preview(rules=self.rules(secret));manager=self.app.markdown_batch
            rows=manager.matches(key)['items']
            expected=original.replace('가온고등학교-1234','(문서번호)')
            for row in rows:
                self.assertEqual(row['effective_result']['after'],expected)
                self.assertFalse(row['effective_result']['excerpt_only'])
            self.assertEqual((self.saved(key)/'example.md').read_text(),expected)
            number=next(r for r in rows if r['pattern_kind']=='document_number')
            manager.exclude(key,[number['id']],True)
            expected=original.replace('가온고등학교','(학교명)')
            for row in manager.matches(key)['items']:self.assertEqual(row['effective_result']['after'],expected)
            self.assertEqual((self.saved(key)/'example.md').read_text(),expected)
        self.assertEqual((self.source/'example.md').read_text(),original)
    def test_real_secret_context_is_safe_and_saved_context_exact(self):
        token='sk-proj-'+('Ab3D'*20)
        original='시작 문장 가온고등학교 key: '+token+' 끝 문장입니다.\n'
        self.write('token.md',original);manager=self.app.markdown_batch
        key=self.preview(rules=self.rules());rows=manager.matches(key)['items']
        secret=next(r for r in rows if r['pattern_kind']=='secret')
        expected=original.replace('가온고등학교','(학교명)').replace(token,secret['replacement'])
        self.assertFalse(secret['effective_result']['safety_redacted'])
        result=secret['effective_result']['after']
        self.assertEqual(result,expected)
        self.assertIn('끝 문장입니다.',result);self.assertIn('시작 문장',result)
        self.assertNotIn(token,str(rows));self.assertNotIn('Ab3D',str(rows))
        self.assertEqual((self.saved(key)/'token.md').read_text(),expected)
        # Deselection is respected in saved data; preview still never reveals a secret.
        manager.exclude(key,[secret['id']],True)
        safe=manager.matches(key)['items'];self.assertNotIn('Ab3D',str(safe))
        self.assertTrue(next(r for r in safe if r['id']==secret['id'])['effective_result']['safety_redacted'])
        self.assertIn('끝 문장입니다.',next(r for r in safe if r['id']==secret['id'])['effective_result']['after'])
        self.assertEqual((self.saved(key)/'token.md').read_text(),original.replace('가온고등학교','(학교명)'))
        self.assertEqual((self.source/'token.md').read_text(),original)
    def test_long_utf8_context_crossing_edges_and_overlap_union(self):
        original='앞문장🙂 '+('가나다 '*30)+'가온고등학교 안내 '+('라마바 '*30)+' 끝문장\n'
        self.write('long.md',original)
        rules=self.rules()+[{'mode':'mask','pattern_kind':'literal','needle':'라마바 '*24,'mask_style':'marker'}]
        key=self.preview(rules=rules);manager=self.app.markdown_batch
        rows=manager.matches(key)['items'];school=next(r for r in rows if r['pattern_kind']=='school')
        preview=school['effective_result']['after']
        self.assertTrue(preview.startswith('가나다 '));self.assertIn('(학교명) 안내 (가림)',preview)
        self.assertFalse(school['effective_result']['excerpt_only']);self.assertNotEqual(preview,'(학교명)')
        expected=original.replace('가온고등학교','(학교명)').replace('라마바 '*24,'(가림)')
        self.assertEqual((self.saved(key)/'long.md').read_text(),expected)
        self.assertEqual((self.source/'long.md').read_text(),original)
    def test_legacy_secret_snippet_rebuild_verifies_source_without_choice_changes(self):
        token='sk-proj-'+('Ab3D'*20)
        original='주변문장 '+('가나다 '*20)+'가온고등학교 key: '+token+' 끝문장\n'
        self.write('legacy.md',original);key=self.preview(rules=self.rules());manager=self.app.markdown_batch
        with manager._db() as db:
            db.execute('UPDATE matches SET snippet_segments=NULL WHERE job=?',(key,))
            before=[tuple(r) for r in db.execute('SELECT id,hard,excluded FROM matches WHERE job=?',(key,))]
        rows=manager.matches(key)['items']
        secret=next(r for r in rows if r['pattern_kind']=='secret')
        self.assertIn('끝문장',secret['effective_result']['after'])
        for row in rows:
            self.assertEqual(row['before'].split('가온고등학교')[0],row['effective_result']['after'].split('(학교명)')[0])
            self.assertLessEqual(len(row['before']),1200)
        self.assertNotIn('Ab3D',str(rows))
        with manager._db() as db:self.assertEqual(before,[tuple(r) for r in db.execute('SELECT id,hard,excluded FROM matches WHERE job=?',(key,))])
        self.write('legacy.md',original+'changed')
        unavailable=manager.matches(key)['items']
        self.assertTrue(all(r['effective_result']['unavailable'] and not r['effective_result']['after'] for r in unavailable))
        self.assertNotIn('Ab3D',str(unavailable))
        (self.source/'legacy.md').rename(self.source/'legacy-preserved.md')
        unavailable=manager.matches(key)['items']
        self.assertTrue(all(r['before'] and r['effective_result']['unavailable'] for r in unavailable))
    def test_page_offset_not_overwritten_by_snippet_character_offset(self):
        self.write('pages.md','앞 가온고등학교\n다음 가온고등학교\n')
        key=self.preview(rules=self.rules())
        page=self.app.markdown_batch.matches(key,offset=1,limit=1)
        self.assertEqual(page['offset'],1);self.assertFalse(page['has_more'])

if __name__=='__main__':unittest.main()
