"""Synthetic reproductions of the 2026-10-21 full-pass privacy-scope findings (1-4, 1-5, 1-9, 1-10).

Only invented names (김가상 등) and synthetic folders under a temporary root are used.
No server, real state folder, real backup folder or AI transport is touched.
"""
from pathlib import Path, PurePosixPath
import json,posixpath,re,threading,time,unicodedata,unittest
from unittest.mock import Mock
from urllib.parse import unquote
import test_note_operations as base
from omniforge import markdown_batch as mb, note_path_transaction as tx
from omniforge.text_masking import mask_rules, sanitize, spread_names

NAME=[{'mode':'mask','pattern_kind':'name','mask_style':'type'}]
NAME_PHONE=NAME+[{'mode':'mask','pattern_kind':'phone','mask_style':'type'}]
NFD=lambda s:unicodedata.normalize('NFD',s)


class Fixture(unittest.TestCase):
    setUp=base.NotesTests.setUp;tearDown=base.NotesTests.tearDown;write=base.NotesTests.write
    call=base.NotesTests.call;review=base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self)
        # Never the real ~/Backups: replacement backups stay inside the synthetic root.
        self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)

    def job(self,rules,protect=True):
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True)
        job=manager.preview(scope['id'],{'all':True},rules,protect_syntax=protect)
        for _ in range(500):
            state=manager.status(job['id'])
            if state['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(state['state'],'preview_ready',state.get('error'));return job['id']

    def mask(self,rules=NAME,mode='replace',folders=True,filenames=True,attachments=False,protect=True):
        return self.call('rename-preview',job_id=self.job(rules,protect),include_body=True,include_filenames=filenames,include_folders=folders,
                         save_mode=mode,**({'include_attachments':True} if attachments else {}))

    def apply(self,p,root=None):
        ids,r=self.review(p)
        extra={'confirm_replace':True} if p['save_mode']=='replace' else {'output_root':str(self.output)}
        result=self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,
                         selection_fingerprint=r['selection_fingerprint'],confirm_references=True,**extra)
        self.assertEqual(result['state'],'completed',result);return result

    def files(self,root):
        return {p.relative_to(root).as_posix():p for p in root.rglob('*') if p.is_file()}

    def assert_no_text(self,root,needle,skip=()):
        for rel,path in self.files(root).items():
            if any(rel.startswith(s) for s in skip):continue
            self.assertNotIn(needle,unicodedata.normalize('NFC',rel),rel)
            if path.suffix in ('.md','.txt','.json'):
                self.assertNotIn(needle,unicodedata.normalize('NFC',path.read_text()),rel)

    def assert_links_resolve(self,root):
        files={unicodedata.normalize('NFC',k) for k in self.files(root)}
        for note in [f for f in files if f.endswith('.md')]:
            text=unicodedata.normalize('NFC',(root/note).read_text())
            for target in re.findall(r'(?<!!)\[[^\]\n]*\]\(<?([^)>]+)>?\)',text):
                path=posixpath.normpath(posixpath.join(posixpath.dirname(note),unicodedata.normalize('NFC',unquote(target))))
                self.assertIn(path,files,(note,target))
            for target in re.findall(r'\[\[([^\]|#\n]+)',text):
                wanted=target if target.endswith(('.md','.png')) else target+'.md'
                if '/' in target:self.assertIn(wanted,files,(note,target))
                else:self.assertEqual(len([f for f in files if PurePosixPath(f).name==wanted]),1,(note,target))


class DetectedNamesReachPathsTests(Fixture):
    """1-4: a name found in the body is masked in file/folder names, titles and link text too."""
    def data(self):
        self.write('상담/2026-03-14 김가상 상담.md','---\ntitle: "김가상 상담 1차"\ntags: [상담]\n---\n# 김가상 상담 (1차)\n\n학생 김가상과 상담함.\n\n'
                   '관련: [[2026-04-02 김가상 상담]], [[학급 운영 메모|김가상 메모]]\n\n김가상 학생은 다음 시간에 발표 예정.\n')
        self.write('상담/2026-04-02 김가상 상담.md','# 김가상 상담 (2차)\n\n이전 기록: [[2026-03-14 김가상 상담]]\n\n김가상 학생 진로 고민.\n')
        self.write('김가상 (2학년 3반) 개인 기록/메모.md','김가상 학생 메모. [기록 보기](../상담/2026-04-02%20김가상%20상담.md)\n')
        self.write('학급 운영 메모.md','# 학급 운영\n\n회의 메모.\n\n```python\nprint("code stays")\n```\n')

    def test_replace_masks_paths_titles_and_link_text_and_links_still_resolve(self):
        self.data();before=tx.snapshot(self.source)
        p=self.mask()
        self.assertEqual(p['confirmed_names']['count'],1)
        self.apply(p)
        self.assert_no_text(self.source,'김가상')
        self.assert_links_resolve(self.source)
        self.assertTrue((self.source/'(이름) (2학년 3반) 개인 기록/메모.md').is_file())
        self.assertIn('# (이름) 상담 (1차)',(self.source/'상담/2026-03-14 (이름) 상담.md').read_text())
        self.assertIn('print("code stays")',(self.source/'학급 운영 메모.md').read_text())
        # Structure after masking must not reattach the name through a new link.
        s=self.call('structure-preview',root=str(self.source),recursive=True)
        for c in s['candidates']:self.assertNotIn('김가상',json.dumps(c,ensure_ascii=False))
        restored=self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        self.assertEqual(restored['state'],'rolled_back');self.assertEqual(tx.snapshot(self.source),before)

    def test_copy_masks_paths_and_keeps_the_original(self):
        self.data();before=tx.snapshot(self.source)
        result=self.apply(self.mask(mode='copy'))
        out=Path(result['output_root'])
        self.assertEqual(tx.snapshot(self.source),before)
        self.assert_no_text(out,'김가상');self.assert_links_resolve(out)

    def test_middle_style_follows_the_body_marker(self):
        self.data()
        self.apply(self.mask(rules=[{'mode':'mask','pattern_kind':'name','mask_style':'middle'}]))
        self.assert_no_text(self.source,'김가상')
        self.assertTrue((self.source/'김○상 (2학년 3반) 개인 기록/메모.md').is_file())
        self.assert_links_resolve(self.source)

    def test_user_excluded_name_is_not_spread(self):
        self.data()
        job=self.job(NAME);manager=self.app.markdown_batch
        # The teacher unchecked every body hit of this name: it is not spread to paths.
        with manager._db() as db:db.execute("UPDATE matches SET excluded=1 WHERE job=? AND text='김가상' AND hard=0",(job,))
        p=self.call('rename-preview',job_id=job,include_body=True,include_filenames=True,include_folders=True,save_mode='replace')
        self.assertEqual(p['confirmed_names']['count'],0)
        self.assertFalse([c for c in p['candidates'] if c.get('kind')=='folder'])


    def test_only_colliding_renames_are_held(self):
        # Two students' folders both become "(이름) (1반) 기록"; only those two wait.
        self.write('김가상 (1반) 기록/메모.md','김가상 학생 메모.\n')
        self.write('이가상 (1반) 기록/메모.md','이가상 학생 메모.\n')
        self.write('학급/2026 박가상 상담.md','# 박가상 상담\n\n박가상 학생과 상담함.\n')
        p=self.mask()
        held={c['path'] for c in p['candidates'] if c['reason']=='NAME_COLLISION'}
        self.assertEqual(held,{'김가상 (1반) 기록','이가상 (1반) 기록'})
        self.apply(p)
        self.assertTrue((self.source/'학급/2026 (이름) 상담.md').is_file())
        self.assertEqual((self.source/'김가상 (1반) 기록/메모.md').read_text(),'(이름) 학생 메모.\n')

    def test_role_word_false_positive_is_not_spread(self):
        self.write('a.md','보호자 연락처 010-1234-5678\n\n김가상 학생과 상담함.\n')
        self.write('연락처 모음.md','# 연락처 모음\n\n연락처를 정리함.\n')
        p=self.mask()
        self.assertEqual(p['confirmed_names']['count'],1)
        self.apply(p)
        self.assertTrue((self.source/'연락처 모음.md').is_file())
        self.assertIn('연락처를 정리함',(self.source/'연락처 모음.md').read_text())


    def test_front_matter_links_and_indented_prose(self):
        # Review counterexamples: a property link keeps its target, list/footnote/heading-fragment text is masked.
        self.write('2026 김가상 상담.md','# 기록\n\n## 김가상 진로\n\n김가상 학생과 상담함.\n')
        self.write('목록.md','---\nup: "[[2026 김가상 상담]]"\ntitle: 김가상 목록\naliases: [김가상]\ncover: "첨부/김가상.png"\n---\n'
                   '- 상위\n\t- 김가상 발표\n    - 김가상 2차\n\n본문[^1]\n\n[^1]: 김가상 관련\n\n[[2026 김가상 상담#김가상 진로]]\n\n    code 김가상\n')
        for mode,filenames in (('copy',False),('replace',True)):
            # folders=True keeps the copy on the path transaction: a footnote line is
            # read as a link definition by the copy asset scan (existing behaviour).
            p=self.mask(mode=mode,filenames=filenames,folders=True)
            result=self.apply(p)
            root=Path(result['output_root']) if mode=='copy' else self.source
            root=next(r.parent for r in root.rglob('목록.md'))
            text=(root/'목록.md').read_text()
            self.assertIn('title: (이름) 목록',text);self.assertIn('aliases: [(이름)]',text)
            self.assertIn('cover: "첨부/김가상.png"',text,'path-like property values keep their bytes')
            self.assertIn('\t- (이름) 발표',text);self.assertIn('    - (이름) 2차',text);self.assertIn('[^1]: (이름) 관련',text)
            self.assertIn('    code 김가상',text,'indented code stays')
            note=next(root.glob('2026 * 상담.md')).read_text();self.assertIn('## (이름) 진로',note)
            if filenames:
                self.assertIn('up: "[[2026 (이름) 상담]]"',text);self.assertIn('[[2026 (이름) 상담#(이름) 진로]]',text)
            else:
                # The file keeps its name, so the property link still points at it.
                self.assertIn('up: "[[2026 김가상 상담]]"',text);self.assertIn('[[2026 김가상 상담#(이름) 진로]]',text)

    def test_step_check_counts_names_left_in_link_targets(self):
        self.write('2026 김가상 상담.md','김가상 학생과 상담함.\n');self.write('목록.md','[[2026 김가상 상담]]\n![[김가상 사진.png]]\n')
        value=self.call('attachment-check',job_id=self.job(NAME))
        self.assertEqual(value['confirmed_names'],{'count':1,'link_targets':2})

    def test_dollar_amounts_do_not_hide_names(self):
        from omniforge import name_spread
        rule={'mode':'mask','operation':'mask','pattern_kind':'name_list','names':['김가상'],'mask_style':'type','spread':True}
        self.assertEqual(name_spread.spread('$5 김가상 $10 a < 김가상 > b\n',rule)[0],'$5 (이름) $10 a < (이름) > b\n')
        self.assertEqual(name_spread.spread('수식 $x+김가상$ 끝\n',rule)[0],'수식 $x+김가상$ 끝\n')


class ConvertedNotesTests(Fixture):
    """1-5: a converted TXT note's literal text block and escaped DOCX phone numbers are masked."""
    TXT=('---\ntitle: "상담 기록 (김가상 학생) 1차"\noriginal_filename: "상담 기록 (김가상 학생) 1차.txt"\ndetected_format: "txt"\n'
         'engine: "Local strict text adapter"\nquality_status: "needs_review"\n---\n\n# 상담 기록 (김가상 학생) 1차\n\n'
         '출처: 상담 기록 (김가상 학생) 1차.txt · 감지 형식: txt\n\n# 텍스트 원문\n\n```text\n상담 일지\n\n학생: 김가상 (2학년 3반)\n'
         '보호자: 이가짜 010-1234-5678\n\n상담 내용: 김가상 학생은 수학 시간에 집중이 어렵다고 함.\n```\n\n'
         '[보존한 원본](../첨부/기록_/aa/bb/_attachments/cc.txt)\n\n## 형식 공통 제한\n\n```json\n{"label": "본문"}\n```\n')
    DOCX=('---\ntitle: "학부모 연락 (2반)"\ndetected_format: "docx"\nengine: "x"\n---\n\n# 학부모 연락 (2반)\n\n'
          '학생 한가상 보호자 한예시 님께 010\\-9876\\-5432로 연락함.\n')

    def data(self):
        self.write('노트/상담 기록 (김가상 학생) 1차.md',self.TXT)
        self.write('노트/학급 운영/학부모 연락 (2반).md',self.DOCX)
        self.write('첨부/기록_/aa/bb/_attachments/cc.txt','학생: 김가상\n보호자: 이가짜 010-1234-5678\n')
        self.write('첨부/기록_/aa/bb/_attachments/dd.json','{"text": "김가상 010-1234-5678"}')
        self.write('첨부/기록_/aa/bb/EXPORT.json','{"schema": "x"}')

    def test_converted_text_block_and_escaped_phone_are_masked(self):
        self.data()
        p=self.mask(rules=NAME_PHONE)
        self.apply(p)
        txt=(self.source/'노트/상담 기록 ((이름) 학생) 1차.md').read_text()
        self.assertNotIn('김가상',txt);self.assertNotIn('1234-5678',txt)
        self.assertIn('{"label": "본문"}',txt,'ordinary code blocks stay protected')
        docx=(self.source/'노트/학급 운영/학부모 연락 (2반).md').read_text()
        self.assertNotIn('9876',docx);self.assertNotIn('한가상',docx)

    def test_unmasked_text_files_are_counted_with_a_reason(self):
        self.data()
        p=self.mask(rules=NAME_PHONE)
        left=p['unmasked_files']
        self.assertEqual(left['count'],2,left)
        self.assertEqual(sorted(f['path'] for f in left['files']),['첨부/기록_/aa/bb/_attachments/cc.txt','첨부/기록_/aa/bb/_attachments/dd.json'])
        self.assertTrue(all(f['reason']=='CONVERSION_RECORD_ORIGINAL' for f in left['files']))
        self.assertGreaterEqual(left['candidates'],4)

    def test_escaped_separators_are_phone_numbers(self):
        for text in ('010\\-9876\\-5432','010\\.9876\\.5432','010 9876 5432'):
            self.assertTrue(list(mb.PATTERNS['phone'].finditer(text)),text)
        for text in ('010\\\\-9876','2026\\-03\\-14'):self.assertFalse(list(mb.PATTERNS['phone'].finditer(text)),text)


class DecomposedNamesTests(Fixture):
    """1-9: a macOS (NFD) file name renamed by masking keeps NFC-spelled links working."""
    def test_nfd_note_renamed_and_nfc_links_follow(self):
        self.write(NFD('상담/김가상 상담.md'),'# 기록\n\n김가상 학생 상담.\n')
        self.write('목록.md','# 목록\n\n- [[김가상 상담]]\n- [[상담/김가상 상담|기록]]\n- [보기](상담/김가상%20상담.md)\n\n김가상 학생 목록.\n')
        self.write('그대로.md','# 그대로\n\n[[목록]]\n')
        before=tx.snapshot(self.source)
        out=Path(self.apply(self.mask(mode='copy'))['output_root'])
        self.assertEqual(tx.snapshot(self.source),before)
        self.assert_links_resolve(out);self.assert_no_text(out,'김가상')
        self.apply(self.mask())
        self.assert_links_resolve(self.source)
        self.assert_no_text(self.source,'김가상')
        # A file that keeps its name keeps its original bytes and spelling.
        self.assertEqual((self.source/'그대로.md').read_text(),'# 그대로\n\n[[목록]]\n')

    def test_nfd_copy_without_folders_follows_links(self):
        # Copy with file names only takes the non-transaction path.
        self.write(NFD('김가상 상담.md'),'# 기록\n\n김가상 학생 상담.\n')
        self.write('목록.md','- [[김가상 상담]]\n- [보기](김가상%20상담.md)\n\n김가상 학생 목록.\n')
        out=self.output
        self.apply(self.mask(mode='copy',folders=False))
        copied=[p for p in out.rglob('*.md')]
        self.assertTrue(copied)
        root=copied[0].parent
        self.assert_links_resolve(root);self.assert_no_text(root,'김가상')

    def test_unchanged_nfd_name_is_not_respelled(self):
        self.write(NFD('수업/한글 메모.md'),'# 메모\n\n김가상 학생.\n')
        self.write('목록.md','[[한글 메모]]\n')
        self.apply(self.mask())
        names=[p.name for p in (self.source/'수업').iterdir()]
        self.assertEqual(names,[NFD('한글 메모.md')])
        self.assertEqual((self.source/'목록.md').read_text(),'[[한글 메모]]\n')


class SpreadNameTests(unittest.TestCase):
    """1-10: a name the detector finds once is hidden in every text of the same request, bare spellings too."""
    TEXTS=['# 상담\n\n김가상 학생과 상담함.\n연락처 010-1234-5678 (김가상)\n담임: 박허구 선생님\n','김가상 상담 내용을 요약해 줘']

    def test_detected_name_is_masked_everywhere(self):
        rules=spread_names(self.TEXTS,mask_rules(dict(name=True,phone=True,rrn=True,card=True,email=True,names=[])))
        shown=[sanitize(t,rules)[0] for t in self.TEXTS]
        self.assertNotIn('김가상',json.dumps(shown,ensure_ascii=False))
        self.assertNotIn('010-1234-5678',shown[0])

    def test_name_off_keeps_names(self):
        rules=spread_names(self.TEXTS,mask_rules(dict(name=False,phone=True,rrn=True,card=True,email=True,names=[])))
        self.assertIn('김가상',sanitize(self.TEXTS[1],rules)[0])


if __name__=='__main__':unittest.main()
