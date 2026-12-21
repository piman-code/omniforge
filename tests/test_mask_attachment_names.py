"""Synthetic: escaped converter brackets are not math, and optional attachment-name masking."""
from pathlib import Path, PurePosixPath
import io,posixpath,re,unittest
from urllib.parse import unquote
import test_note_operations as base
from omniforge import markdown_batch as mb, note_operations as notes, note_path_transaction as tx

SCHOOL=[{'mode':'mask','pattern_kind':'school','mask_style':'type'}]
# The converter's literal() escapes brackets and underscores in the title and source lines.
CONVERTED=('---\ntitle: "x"\n---\n\n# 가나초등학교-5517 (본문) \\[출장\\] 2026 연구회\n\n'
           '출처: 가나초등학교-5517 \\[출장\\] 계획.pdf · 감지 형식: pdf\n\n'
           '> 품질 상태: needs\\_review. 원문 대조가 필요한 자동 변환 결과입니다.\n\n본문 가나초등학교 안내.\n')
MATH=('\\[ x^2 \\]\n\n\\[\n\\begin{pmatrix} 가나초등학교 & 2 \\\\ 3 & 4 \\end{pmatrix}\n\\]\n\n'
      '분수 \\(\\frac{a}{b}\\) 가나초등학교\n\n$$\ny = \\frac{1}{2} 가나초등학교\n$$\n\n`가나초등학교` 코드\n')


def blocks(text):
    return [(t,p) for t,_,_,p,_ in mb._blocks(io.BytesIO(text.encode()),lambda:False)]


class EscapedMathTests(unittest.TestCase):
    def test_escaped_brackets_in_converter_lines_are_editable(self):
        for line in ('# 가나초등학교-5517 (본문) \\[출장\\] 2026\n','출처: 가나초등학교 \\[출장\\_2026\\].pdf · 감지 형식: pdf\n',
                     '> 품질 상태: needs\\_review.\n','참고 \\(가나초등학교 별첨\\) 안내\n',
                     '# 가나초등학교 \\[2026\\] 계획\n','# 가나초등학교 \\[Final\\] \\[Q1\\]\n','Report \\[Q1 가나초등학교\n'):
            [(text,protected)]=blocks(line)
            self.assertFalse(protected,line)
            self.assertFalse([s for s in mb._protected(text,False) if s[2]=='protected_syntax'],line)

    def test_real_latex_stays_protected(self):
        for line in ('\\[ x^2 \\]\n','\\[\\frac{1}{2}\\]\n','분수 \\(\\frac{a}{b}\\) 가나초등학교\n','\\(x\\) 값\n','$$ y=1 $$\n'):
            [(text,protected)]=blocks(line)
            self.assertTrue(protected,line)
        rows=blocks('\\[\n\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}\n\\]\n\n문단\n')
        self.assertEqual([p for _,p in rows],[True,True,True,False,False])
        self.assertTrue(blocks('\\[ x \\]\n')[0][1],'a whole-line display keeps an ASCII body')
        self.assertEqual([p for _,p in blocks('\\[ x\ny \\]\n')],[True,True])
        # An unclosed bracket after prose does not open math for the rest of the note.
        self.assertEqual([p for _,p in blocks('Report \\[Q1 가나초등학교\n\n가나초등학교 안내\n')],[False,False,False])

    def test_code_fence_lines_never_open_math(self):
        rows=blocks("```\ngrep '\\[' f\n```\n\n가나초등학교 안내\n")
        self.assertEqual([p for _,p in rows],[True,True,True,False,False])
        # Inline math in an ordinary paragraph keeps its own span protected.
        text='가나초등학교 값 \\(x^2\\) 끝'
        self.assertIn((text.index('\\('),text.index('끝')-1,'protected_syntax'),mb._protected(text,False))


class AttachmentNameTests(unittest.TestCase):
    setUp=base.NotesTests.setUp;tearDown=base.NotesTests.tearDown;write=base.NotesTests.write
    call=base.NotesTests.call;batch=base.NotesTests.batch;review=base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self);self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)

    def masked_job(self):
        manager=self.app.markdown_batch;scope=manager.open(str(self.source),True)
        job=manager.preview(scope['id'],{'all':True},SCHOOL,protect_syntax=True)
        import time
        for _ in range(500):
            state=manager.status(job['id'])
            if state['state'] not in ('queued','reading'):break
            time.sleep(.01)
        self.assertEqual(state['state'],'preview_ready');return job['id']

    def data(self):
        self.write('공문/가나초등학교 계획.md',CONVERTED+'\n![](<../images/가나초등학교-5517%20(1).png>)\n![[가나초등학교 배치도.png]]\n'
                   '[첨부](../images/가나초등학교%20안내.pdf)\n![밖](../../첨부/가나초등학교%20사진.png)\n'+MATH)
        self.write('다른.md','![[images/가나초등학교-5517 (1).png]]\n![그림](images/보통.png)\n')
        self.write('images/가나초등학교-5517 (1).png',b'PNG ONE');self.write('images/가나초등학교 안내.pdf',b'PDF TWO')
        self.write('공문/가나초등학교 배치도.png',b'PNG THREE');self.write('images/보통.png',b'PNG PLAIN')

    def preview(self,attachments=True,mode='replace'):
        return self.call('rename-preview',job_id=self.masked_job(),include_body=True,include_filenames=True,include_folders=True,
                         include_attachments=attachments,save_mode=mode)

    def apply(self,p):
        ids,r=self.review(p)
        return ids,r,self.call('apply',preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],
                               confirm_references=True,**({'confirm_replace':True} if p['save_mode']=='replace' else {'output_root':str(self.output)}))

    def assert_links_resolve(self,root):
        files={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
        for note in [f for f in files if f.endswith('.md')]:
            text=(root/note).read_text()
            for target in re.findall(r'!?\[[^\]\n]*\]\(<?([^)>]+)>?\)',text):
                path=posixpath.normpath(posixpath.join(posixpath.dirname(note),unquote(target)))
                if path.startswith('../'):continue
                self.assertIn(path,files,(note,target))
            for target in re.findall(r'\[\[([^\]|#\n]+)',text):
                if '/' in target:self.assertIn(target,files,(note,target))
                else:self.assertEqual(len([f for f in files if PurePosixPath(f).name==target]),1,(note,target))

    def test_attachment_names_and_links_change_together_then_roll_back(self):
        self.data();before=tx.snapshot(self.source)
        p=self.preview()
        attachments=[c for c in p['candidates'] if c.get('kind')=='attachment']
        self.assertEqual(sorted(c['path'] for c in attachments),['images/가나초등학교 안내.pdf','images/가나초등학교-5517 (1).png','공문/가나초등학교 배치도.png'])
        self.assertTrue(all(not c['blocked'] for c in attachments))
        self.assertEqual(p['attachment_renames'],3);self.assertEqual(p['attachment_links'],4);self.assertEqual(p['outside_attachment_count'],1)
        _,_,result=self.apply(p);self.assertEqual(result['state'],'completed')
        names=[q.relative_to(self.source).as_posix() for q in self.source.rglob('*') if q.is_file()]
        self.assertFalse([n for n in names if '가나초' in n],names)
        self.assertEqual((self.source/'images/(학교명)-5517 (1).png').read_bytes(),b'PNG ONE')
        self.assertEqual((self.source/'images/보통.png').read_bytes(),b'PNG PLAIN')
        note=(self.source/'공문/(학교명) 계획.md').read_text()
        # Converter title/source lines are masked; links follow renamed files; the outside link keeps its bytes.
        self.assertIn('# (학교명)-5517 (본문) \\[출장\\] 2026 연구회',note);self.assertIn('출처: (학교명)-5517 \\[출장\\] 계획.pdf',note)
        self.assertIn('![[(학교명) 배치도.png]]',note);self.assertIn('![밖](../../첨부/가나초등학교%20사진.png)',note)
        # Real math and code are untouched.
        for value in ('\\begin{pmatrix} 가나초등학교 & 2','분수 \\(\\frac{a}{b}\\) 가나초등학교','y = \\frac{1}{2} 가나초등학교','`가나초등학교`'):self.assertIn(value,note)
        self.assertIn('![[images/(학교명)-5517 (1).png]]',(self.source/'다른.md').read_text())
        self.assert_links_resolve(self.source)
        restored=self.call('recover',preview_id=p['preview_id'],recovery_action='rollback',confirm=True)
        self.assertEqual(restored['state'],'rolled_back');self.assertEqual(tx.snapshot(self.source),before)

    def test_attachment_names_in_a_copy_keep_images_working(self):
        self.data();before=tx.snapshot(self.source)
        _,_,result=self.apply(self.preview(mode='copy'))
        out=Path(result['output_root']);self.assertEqual(tx.snapshot(self.source),before)
        self.assertTrue((out/'공문/(학교명) 배치도.png').is_file());self.assert_links_resolve(out)

    def test_off_by_default_shows_remaining_attachment_names(self):
        self.data()
        p=self.call('rename-preview',job_id=self.masked_job(),include_body=True,include_filenames=True,include_folders=False,save_mode='copy')
        self.assertFalse([c for c in p['candidates'] if c.get('kind')=='attachment'])
        self.assertFalse(p['include_attachments']);self.assertEqual(p['attachment_name_matches'],5);self.assertEqual(p['outside_attachment_count'],1)
        with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):
            self.call('rename-preview',job_id=self.masked_job(),include_body=True,include_attachments='yes',save_mode='copy')

    def test_step_card_check_counts_without_changing_files(self):
        self.data();before=tx.snapshot(self.source);job=self.masked_job()
        off=self.call('attachment-check',job_id=job)
        self.assertEqual((off['attachment_name_matches'],off['attachment_renames'],off['outside_attachment_count']),(5,0,1))
        on=self.call('attachment-check',job_id=job,include_attachments=True)
        self.assertEqual((on['attachment_renames'],on['attachment_links'],on['attachment_held']),(3,4,0))
        self.assertIn({'path':'공문/가나초등학교 배치도.png','target':'공문/(학교명) 배치도.png','links':1,'held':None},on['attachments'])
        self.assertEqual(tx.snapshot(self.source),before)
        with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):self.call('attachment-check',job_id=job,include_attachments=1)

    def test_differently_normalized_link_holds_that_attachment(self):
        import unicodedata
        nfd=unicodedata.normalize('NFD','가나초등학교 지도.png')
        self.write('지도.md','가나초등학교 안내\n![[가나초등학교 지도.png]]\n');self.write('images/'+nfd,b'NFD');self.write('images/가나초등학교 메모',b'NO EXTENSION')
        p=self.preview()
        held=[c for c in p['candidates'] if c.get('kind')=='attachment']
        self.assertEqual([(c['path'],c['reason'],c['blocked']) for c in held],[('images/'+nfd,'ATTACHMENT_LINK_UNVERIFIED',True)])
        self.apply(p);self.assertEqual((self.source/'images'/nfd).read_bytes(),b'NFD');self.assertTrue((self.source/'images/가나초등학교 메모').is_file())

    def test_attachment_name_collision_is_held_alone(self):
        self.data();self.write('images/(학교명) 안내.pdf',b'EXISTING')
        p=self.preview()
        held=[c for c in p['candidates'] if c.get('kind')=='attachment' and c['blocked']]
        self.assertEqual([(c['path'],c['reason']) for c in held],[('images/가나초등학교 안내.pdf','NAME_COLLISION')])
        self.assertEqual(p['attachment_held'],1);self.assertEqual(p['attachment_renames'],2)
        self.assertTrue([c for c in p['candidates'] if c.get('kind')!='attachment' and not c['blocked']])
        self.apply(p)
        self.assertEqual((self.source/'images/(학교명) 안내.pdf').read_bytes(),b'EXISTING')
        self.assertEqual((self.source/'images/가나초등학교 안내.pdf').read_bytes(),b'PDF TWO')
        self.assert_links_resolve(self.source)


if __name__=='__main__':unittest.main()
