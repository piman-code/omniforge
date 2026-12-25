"""The built-in HTML → Markdown converter (2026-12-25), on synthetic HTML only: structure is kept, scripts, styles and
hidden elements are dropped, no image is embedded, and document text cannot turn into Obsidian or Markdown syntax."""
import ast
import unittest
from pathlib import Path
from unittest.mock import patch

from omniforge import html_markdown as hm
from omniforge.quality import markdown_body, normalized


def md(html):
    return hm.convert(html.encode() if isinstance(html, str) else html)[0]


class Structure(unittest.TestCase):
    def test_headings_paragraphs_and_inline_marks(self):
        out = md('<h1>제목 <em>하나</em></h1><h3>셋째</h3><p>문단 <b> 굵게 </b><i>기울임</i> <del>지움</del><br>다음 줄</p>')
        self.assertEqual(out, '# 제목 *하나*\n\n### 셋째\n\n문단 **굵게** *기울임* ~~지움~~  \n다음 줄\n')

    def test_unclosed_tags_still_make_separate_blocks(self):
        out = md('<p>하나<p>둘<h2>머리<p>셋<ul><li>가<li>나</ul>넷')
        self.assertEqual(out, '하나\n\n둘\n\n## 머리\n\n셋\n\n- 가\n- 나\n\n넷\n')

    def test_nested_and_numbered_lists(self):
        out = md('<ul><li>하나<li>둘<ul><li>둘-가<li>둘-나</ul><li><p>셋</p><p>이어서</p></ul><ol start="3"><li>셋<li>넷</ol>')
        self.assertEqual(out, '- 하나\n- 둘\n  - 둘-가\n  - 둘-나\n- 셋\n\n  이어서\n\n3. 셋\n4. 넷\n')

    def test_a_list_put_straight_inside_a_list_joins_the_item_before_it(self):
        self.assertEqual(md('<ul><li>하나</li><ul><li>속</li></ul></ul>'), '- 하나\n  - 속\n')

    def test_simple_table_is_a_pipe_table(self):
        out = md('<table><caption>성적</caption><thead><tr><th>이름<th>점수</tr></thead><tr><td>가|나<td>90</tr><tr><td>다</tr></table>')
        self.assertEqual(out, '**성적**\n\n| 이름 | 점수 |\n| --- | --- |\n| 가\\|나 | 90 |\n| 다 |  |\n')

    def test_table_cells_written_as_paragraphs_stay_in_the_pipe_table(self):
        out = md('<table><tr><td><p>가</p><p>나</p></td><td><p>1</p></td></tr><tr><td>다</td><td>2</td></tr></table>')
        self.assertEqual(out, '| 가<br>나 | 1 |\n| --- | --- |\n| 다 | 2 |\n')

    def test_merged_cells_keep_their_spans_in_an_html_table(self):
        out = md('<table><tr><th>이름<th>점수</tr><tr><td colspan=2>병합 <b>굵게</b></td></tr><tr><td rowspan="2">가</td><td>90</td></tr></table>')
        self.assertEqual(out, '<table>\n<tr><th>이름</th><th>점수</th></tr>\n<tr><td colspan="2">병합 <b>굵게</b></td></tr>\n'
                              '<tr><td rowspan="2">가</td><td>90</td></tr>\n</table>\n')

    def test_a_list_inside_a_cell_keeps_the_table(self):
        out = md('<table><tr><td><ul><li>a<li>b</ul></td><td>x &lt;b&gt; [[y]] %%z%%</td></tr></table>')
        self.assertIn('<td>• a<br>• b</td>', out)
        self.assertIn('x &lt;b&gt; &#91;&#91;y&#93;&#93; &#37;&#37;z&#37;&#37;', out)
        self.assertNotIn('\n\n', out.strip())   # a blank line would end the HTML block

    def test_one_cell_table_is_layout_and_is_unwrapped(self):
        self.assertEqual(md('<table><tr><td><h2>안내</h2><p>본문</p></td></tr></table>'), '## 안내\n\n본문\n')

    def test_code_quote_and_rule(self):
        out = md('<pre><code class="language-dataviewjs">x = 1 &lt; 2\n  y ``` z</code></pre><blockquote><p>인용</p><p>둘째</p></blockquote><hr><p>끝</p>')
        self.assertEqual(out, '````\nx = 1 < 2\n  y ``` z\n````\n\n> 인용\n>\n> 둘째\n\n***\n\n끝\n')

    def test_definition_list_and_details(self):
        out = md('<dl><dt>용어<dd>뜻</dl><details><summary>더 보기</summary><p>속</p></details>')
        self.assertEqual(out, '**용어**\n\n뜻\n\n**더 보기**\n\n속\n')


class LinksAndImages(unittest.TestCase):
    def test_links_keep_safe_targets_only(self):
        out = md('<p><a href="https://example.com/a?b=1">웹</a> <a href="mailto:a@example.com">편지</a> <a href="page two(1).html">상대</a> '
                 '<a href="#top">위로</a> <a href="javascript:alert(1)">나쁜</a> <a href=" java\tscript:alert(1)">탭</a> '
                 '<a href="obsidian://open?vault=x">옵시디언</a> <a href="file:///etc/passwd">파일</a> <a href="data:text/html,x">데이터</a></p>')
        self.assertEqual(out, '[웹](https://example.com/a?b=1) [편지](mailto:a@example.com) [상대](page%20two%281%29.html) 위로 나쁜 탭 옵시디언 파일 데이터\n')
        self.assertEqual(hm.convert('<a href="vbscript:x">a</a><a href="javascript:y">b</a>'.encode())[1]['links_removed'], 2)

    def test_no_image_is_ever_embedded(self):
        html = ('<p><img src="https://img.example/a.png" alt="원격"><img src="img/b.png" alt="로컬"><img src="data:image/png;base64,AAAA" alt="박힘">'
                '<img src="https://t.example/p.gif" width="1" height="1"><img src="//cdn.example/c.png" alt="주소만"><img alt="주소 없음">'
                '<a href="https://example.com"><img src="https://img.example/d.png" alt="링크 속"></a>'
                '<picture><source srcset="https://img.example/e.webp"><img src="e.png"></picture></p>')
        out, evidence, _ = hm.convert(html.encode())
        self.assertNotIn('![', out)
        self.assertIn('[그림: 원격](https://img.example/a.png)', out)
        self.assertIn('(그림: 로컬 · 원본 옆 파일 img/b.png)', out)
        self.assertIn('(그림: 박힘 · 문서에 박힌 그림은 옮기지 않았습니다)', out)
        self.assertIn('(그림: 주소만 · 인터넷 그림은 받지 않았습니다)', out)
        self.assertIn('[(그림: 링크 속 · 인터넷 그림은 받지 않았습니다)](https://example.com)', out)
        self.assertNotIn('t.example', out)
        self.assertNotIn('AAAA', out)
        self.assertEqual(evidence['images'], {'inline_data_not_copied': 1, 'local_not_copied': 2, 'remote_not_fetched': 3,
                                              'tracking_pixel_dropped': 1, 'without_source': 1})
        self.assertIn('html_images_not_copied', evidence['review_reasons'])
        self.assertEqual((evidence['network_access'], evidence['remote_resources_fetched'], evidence['scripts_executed']), (False, 0, False))


class Removed(unittest.TestCase):
    def test_scripts_styles_frames_forms_and_comments_leave_nothing(self):
        html = ('<html><head><title>창 제목</title><style>.x{display:none} 스타일글</style><script>var a="스크립트글</div>";</script>'
                '<link rel="stylesheet" href="https://cdn.example/a.css"><meta http-equiv="refresh" content="0;url=https://evil.example">'
                '<base href="https://evil.example/"></head><body><div><p>보이는 글</p><script/>자기닫힘스크립트</script>'
                '<script type="text/template"><p>틀글</p></script><noscript>노스크립트글</noscript><template><p>템플릿글</p></template>'
                '<iframe src="https://evil.example">프레임글</iframe><object data="x.swf">개체글</object><svg><text>그림글</text></svg>'
                '<form>폼 안의 글<input type="hidden" value="숨은값"><input value="입력값"><textarea>글상자</textarea>'
                '<select><option>고름</option></select><button>단추</button></form><!-- 주석글 --><![CDATA[시데이터]]>'
                '<p onclick="alert(1)" style="color:red" class="x">끝 글</p></div></body></html>')
        out, evidence, _ = hm.convert(html.encode())
        self.assertEqual(out, '보이는 글\n\n폼 안의 글\n\n끝 글\n')
        self.assertEqual(evidence['title'], '창 제목')
        removed = evidence['removed']
        self.assertEqual((removed['script'], removed['style'], removed['noscript'], removed['template'], removed['comment']), (3, 1, 1, 1, 1))
        self.assertEqual((removed['stylesheet_link'], removed['meta_refresh'], removed['base_href'], removed['form_control']), (1, 1, 1, 5))
        self.assertIn('html_stylesheet_hidden_text_not_evaluated', evidence['review_reasons'])

    def test_elements_hidden_by_their_own_attributes_are_removed(self):
        html = ('<p>보임</p><p hidden>히든</p><div style="display:none">디스플레이</div><div style="color:red; DISPLAY : NONE !important">대문자</div>'
                '<span style="visibility:hidden">비지빌리티</span><span style="font-size:0">글자크기</span><span style="opacity:0;">투명</span>'
                '<div style="/* x */display:/**/none">주석 낀</div><div hidden><p>속 문단<p>둘째</div><p style="opacity:0.5">반투명</p>'
                '<p style="font-size:10px">보통</p><p aria-hidden="true">화면에는 보임</p>')
        out, evidence, _ = hm.convert(html.encode())
        self.assertEqual(out, '보임\n\n반투명\n\n보통\n\n화면에는 보임\n')
        self.assertEqual(evidence['removed']['hidden_element'], 8)
        self.assertIn('html_hidden_elements_removed', evidence['review_reasons'])

    def test_an_end_tag_inside_dropped_content_does_not_close_what_is_outside(self):
        self.assertEqual(md('<div><p>앞</p><noscript></div></noscript><p>뒤</p></div><p>밖</p>'), '앞\n\n뒤\n\n밖\n')

    def test_head_without_an_end_tag_does_not_swallow_the_body(self):
        self.assertEqual(md('<html><head><title>창</title><meta charset="utf-8"><h1>본문 제목</h1><p>글</p>'), '# 본문 제목\n\n글\n')
        self.assertEqual(md('<head><title>창</title>머리 밖 글'), '머리 밖 글\n')


class TextStaysText(unittest.TestCase):
    def test_markup_written_as_text_is_escaped(self):
        out = md('<p>&lt;script&gt;alert(1)&lt;/script&gt; &amp;lt; 2*3 a_b _c_ [x](y) `코드` |막대|</p>')
        self.assertEqual(out, '\\<script\\>alert(1)\\</script\\> &amp;lt; 2\\*3 a_b \\_c\\_ \\[x\\](y) \\`코드\\` \\|막대\\|\n')
        self.assertEqual(normalized(markdown_body(out)), normalized('scriptalert(1)script lt 23 a_b _c_ xy 코드 막대'))

    def test_obsidian_syntax_in_text_is_escaped(self):
        out = md('<p>![[비밀 노트]] [[링크]] #태그 %%숨김%% $x$ ==강조== ~~줄~~</p>')
        self.assertEqual(out, '\\!\\[\\[비밀 노트\\]\\] \\[\\[링크\\]\\] \\#태그 \\%\\%숨김\\%\\% \\$x\\$ \\=\\=강조\\=\\= \\~\\~줄\\~\\~\n')

    def test_a_line_cannot_start_a_block_it_was_not(self):
        out = md('<p>---</p><p># 제목 아님</p><p>1. 목록 아님<br>- 이것도<br>+ 이것도</p><p>&gt; 인용 아님</p><p>===</p>')
        self.assertEqual(out, '\\---\n\n\\# 제목 아님\n\n1\\. 목록 아님  \n\\- 이것도  \n\\+ 이것도\n\n\\> 인용 아님\n\n\\=\\==\n')

    def test_a_rule_at_the_top_is_not_front_matter(self):
        self.assertTrue(md('<hr><p>a: b</p><hr>').startswith('***\n'))

    def test_inline_code_cannot_become_a_plugin_query(self):
        out = md('<p><code>=this.file.name</code> <code>$= dv.pages()</code> <code>a`b</code> <code>평범</code></p>')
        self.assertEqual(out, '=this.file.name \\$= dv.pages() ``a`b`` `평범`\n')

    def test_code_block_carries_no_language_label(self):
        for name in ('dataviewjs', 'query', 'mermaid'):
            self.assertTrue(md(f'<pre class="{name}"><code class="language-{name}">x</code></pre>').startswith('```\n'))

    def test_every_text_run_is_found_in_the_result(self):
        html = ('<h1>제목</h1><p>문단 <b>굵게</b> <a href="https://example.com">링크</a></p><ul><li>하나<li>둘</ul>'
                '<table><tr><th>이름<th>점수</tr><tr><td colspan=2>병합 [[x]] $y$</td></tr></table><pre>코드 &lt;b&gt;</pre><blockquote>인용</blockquote>')
        out, _, reference = hm.convert(html.encode())
        body = normalized(markdown_body(out))
        self.assertEqual(reference['method'], 'local_html_visible_text_runs')
        self.assertEqual(len(reference['fragments']), 11)
        self.assertEqual([f['text'] for f in reference['fragments'] if normalized(f['text']) not in body], [])


class Encoding(unittest.TestCase):
    def test_utf8_with_and_without_a_mark(self):
        self.assertEqual(hm.decode('<p>한글</p>'.encode())[1]['encoding_basis'], 'strict_utf8')
        self.assertEqual(hm.decode(b'\xef\xbb\xbf' + '<p>한글</p>'.encode())[1]['encoding_basis'], 'declared_bom')
        self.assertEqual(hm.decode(b'<p>ascii</p>')[1]['encoding_basis'], 'ascii_compatible')
        self.assertEqual(md(b'\xff\xfe' + '<p>한글</p>'.encode('utf-16-le')), '한글\n')

    def test_declared_korean_charset(self):
        for label in ('euc-kr', 'EUC-KR', 'ks_c_5601-1987', 'cp949'):
            data = f'<html><head><meta charset="{label}"></head><body><p>가정통신문 똠방각하</p></body></html>'.encode('cp949')
            text, info = hm.decode(data)
            self.assertIn('가정통신문 똠방각하', text)
            self.assertEqual((info['encoding'], info['encoding_basis']), ('cp949', 'declared_meta_charset'))
        old = '<meta http-equiv="Content-Type" content="text/html; charset=euc-kr"><p>옛 방식</p>'.encode('euc-kr')
        self.assertEqual(md(old), '옛 방식\n')

    def test_korean_without_a_label_is_inferred_and_flagged(self):
        out, evidence, _ = hm.convert('<p>한글 문서</p>'.encode('cp949'))
        self.assertEqual(out, '한글 문서\n')
        self.assertEqual(evidence['encoding_basis'], 'inferred_korean_encoding')
        self.assertIn('html_encoding_inferred_requires_source_check', evidence['review_reasons'])

    def test_a_wrong_label_does_not_garble_utf8(self):
        out, evidence, _ = hm.convert('<meta charset="euc-kr"><p>실제로는 UTF-8</p>'.encode('utf-8'))
        self.assertEqual(out, '실제로는 UTF-8\n')
        self.assertIn('html_declared_charset_differs_from_content', evidence['review_reasons'])

    def test_bytes_that_decode_nowhere_are_refused(self):
        for data, code in ((b'<p>\xff\xfe\xfd\x80\x81</p>', 'HTML_ENCODING_UNKNOWN'), (b'<p>a\x00b</p>', 'HTML_BINARY_OR_UNMARKED_WIDE_ENCODING'),
                           (b'<meta charset="rot13"><p>\xe9\xe8</p>', 'HTML_ENCODING_UNKNOWN'), (b'\xef\xbb\xbf\xff', 'HTML_ENCODING_UNKNOWN')):
            with self.assertRaisesRegex(ValueError, code):
                hm.convert(data)


class Limits(unittest.TestCase):
    def test_deep_nesting_is_refused_not_crashed(self):
        with self.assertRaisesRegex(ValueError, 'HTML_NESTING_LIMIT'):
            hm.convert(('<div>' * 5000 + 'x').encode())
        self.assertEqual(md('<div>' * 150 + '깊은 글' + '</div>' * 150), '깊은 글\n')
        self.assertEqual(md('<b>' * 150 + '굵은 글'), '**굵은 글**\n')

    def test_size_node_and_table_limits(self):
        with patch.object(hm, 'MAX_BYTES', 10), self.assertRaisesRegex(ValueError, 'HTML_INPUT_RESOURCE_LIMIT'):
            hm.convert(b'<p>0123456789</p>')
        with patch.object(hm, 'MAX_NODES', 50), self.assertRaisesRegex(ValueError, 'HTML_RESOURCE_LIMIT'):
            hm.convert(('<p>x</p>' * 100).encode())
        with patch.object(hm, 'MAX_TABLE_CELLS', 5), self.assertRaisesRegex(ValueError, 'HTML_TABLE_RESOURCE_LIMIT'):
            hm.convert(('<table>' + '<tr><td>a<td>b</tr>' * 3 + '</table>').encode())
        self.assertIn('rowspan="1000"', md('<table><tr><td rowspan="99999999">a<td colspan="-3">b</tr><tr><td>c</tr></table>'))

    def test_many_text_runs_are_sampled_for_the_reference(self):
        with patch.object(hm, 'MAX_FRAGMENTS', 10):
            reference = hm.convert(('<p>글</p>' * 95).encode())[2]
        self.assertLessEqual(len(reference['fragments']), 10)
        self.assertIn('text_runs_sampled_10_of_95', reference['limitations'])

    def test_no_visible_text_gives_an_empty_result(self):
        self.assertEqual(md('<html><head><script>x</script></head><body><div hidden>숨김</div></body></html>'), '')

    def test_same_input_same_output(self):
        html = '<h1>가</h1><table><tr><td>1<td>2</tr><tr><td>3<td>4</tr></table>'.encode()
        self.assertEqual(hm.convert(html), hm.convert(html))


class NoNetworkCode(unittest.TestCase):
    def test_the_converter_imports_nothing_that_can_reach_out_or_run_a_program(self):
        tree = ast.parse(Path(hm.__file__).read_text(encoding='utf-8'))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(('.' * node.level) + (node.module or ''))
        self.assertEqual(imported, {'collections', 'codecs', 'html', 'html.parser', 're', 'sys', 'unicodedata'})
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        self.assertFalse(names & {'open', 'exec', 'eval', '__import__', 'urlopen', 'socket', 'system', 'Popen'})



class IndependentReviewFindings(unittest.TestCase):
    """Cases an independent reviewer broke on 2026-12-25. Each one was reproduced before it was fixed."""

    def test_an_exclamation_mark_before_a_link_or_image_never_makes_an_embed(self):
        for html in ('<p>Hello!<img src="https://e.example/p.png" alt="e"></p>', '<p>Wow!<a href="https://e.example/t.png">x</a></p>',
                     '<h1>Title!<img src="https://e.example/p.png" alt="logo"></h1>', '<p>!<a href="Secret Note.md">x</a></p>',
                     '<ul><li>a!<a href="https://e.example/">x</a></ul>', '<table><tr><td>a!<a href="https://e.example/">x</a><td>b</table>',
                     '<p>x<i>!</i><a href="https://e.example/">l</a></p>'):
            out = md(html)
            self.assertNotRegex(out, r'(?<!\\)!\[', html)

    def test_two_code_spans_side_by_side_cannot_let_their_content_out(self):
        out = md('<p><code>![e](https://e.example/p.png) [[Secret]]`y</code><code>c</code></p>')
        self.assertEqual(out, '``![e](https://e.example/p.png) [[Secret]]`y`` `c`\n')
        out = md('<p><code>x</code><code>y`![[Secret]] [c](obsidian://x)``</code></p>')
        self.assertEqual(out, '`x` ``` y`![[Secret]] [c](obsidian://x)`` ```\n')

    def test_marks_split_across_tags_or_comments_stay_text(self):
        self.assertEqual(md('<p>a #<!-- -->secret-tag b</p>'), 'a \\#secret-tag b\n')
        self.assertEqual(md('<p>#<span>tag</span></p>'), '\\#tag\n')
        self.assertEqual(md('<p>%<!---->% 가림 %<span>%</span> 뒤</p>'), '%\\% 가림 %\\% 뒤\n')
        self.assertEqual(md('<p>=<!---->=hl=<!---->=</p>'), '=\\=hl=\\=\n')
        self.assertEqual(md('<p>~<i></i>~x~<i></i>~</p>'), '~\\~x~\\~\n')
        self.assertEqual(md('<p>제목처럼<br>=</p><p>둘째<br>--</p>'), '제목처럼  \n\\=\n\n둘째  \n\\--\n')

    def test_a_merged_cell_table_writes_note_marks_as_entities_and_no_query_code(self):
        out = md('<table><tr><td colspan=2>[<span></span>[Note]] !<i></i>[<i></i>[Emb]] %<b></b>% #tag '
                 '<code>=this.file.name</code> <code>$= dv.el("b","x")</code> <code>&#xFEFF;=q</code></td></tr><tr><td>a</td><td>b</td></tr></table>')
        row = out.split('\n')[1]
        for mark in ('[[', '%%', '#tag', '<code>', '$=', '!['):
            self.assertNotIn(mark, row)
        self.assertIn('&#35;tag', row)

    def test_a_hidden_element_left_open_does_not_swallow_what_follows(self):
        self.assertEqual(md('<p hidden>S<p>보임1</p><p>보임2</p>'), '보임1\n\n보임2\n')
        self.assertEqual(md('<ul><li hidden>S<li>보임1<li>보임2</ul><p>뒤</p>'), '- 보임1\n- 보임2\n\n뒤\n')
        self.assertEqual(md('<table><tr style="display:none"><td>S<tr><td>보임1<td>x<tr><td>보임2<td>y</table><p>뒤</p>'),
                         '| 보임1 | x |\n| --- | --- |\n| 보임2 | y |\n\n뒤\n')
        self.assertEqual(md('<p>a<span hidden>S</p><p>보임</p>'), 'a\n\n보임\n')
        self.assertEqual(md('<div><button>B</div><p>보임</p>'), '보임\n')
        self.assertEqual(md('<p>a</p><svg width="1"/><p>보임</p>'), 'a\n\n보임\n')
        _, evidence, _ = hm.convert('<p hidden>가나다 라<p>보임</p>'.encode())
        self.assertEqual(evidence['hidden_text_characters'], 4)

    def test_rows_behind_a_wrapper_and_text_loose_in_a_table_are_kept(self):
        self.assertEqual(md('<table><form action="x"><tr><td>1A</td><td>1B</td></tr><tr><td>2A</td><td>2B</td></tr></form></table>'),
                         '| 1A | 1B |\n| --- | --- |\n| 2A | 2B |\n')
        self.assertEqual(md('<table><tr><form><td>A</td><td>B</td></form></tr><tr><td>C</td><td>D</td></tr></table>'),
                         '| A | B |\n| --- | --- |\n| C | D |\n')
        out = md('<table>밖글1<tr>밖글2<td>a</td><td>b</td></tr><caption>표 이름</caption><caption>둘째 이름</caption></table>')
        for text in ('밖글1', '밖글2', '표 이름', '둘째 이름', '| a | b |'):
            self.assertIn(text, out)

    def test_script_like_content_in_the_head_and_unrendered_fallbacks_stay_out(self):
        for html in ('<html><head><noscript><p>비밀</p><img src="https://t.example/p.gif" alt="t"></noscript></head><body><p>v</p></body></html>',
                     '<head><template><p>비밀</p></template></head><body>v</body>',
                     '<noembed>비밀</noembed><noframes><p>비밀</p></noframes><p>v</p>'):
            self.assertEqual(md(html), 'v\n', html)
        for html in ('<div hidden><title>비밀</title></div><p>v</p>', '<svg><title>비밀</title></svg><p>v</p>'):
            _, evidence, _ = hm.convert(html.encode())
            self.assertEqual(evidence['title'], '', html)
        self.assertEqual(hm.convert('<title>창 제목</title><p>v</p>'.encode())[1]['title'], '창 제목')

    def test_other_spellings_of_the_same_inline_hiding_are_removed_and_visible_styles_are_not(self):
        for style in ('display:\\6eone', 'd\\isplay:none', 'display:none /*', 'opacity:.0', 'opacity:0%', 'opacity:0e0', 'opacity:+0',
                      'opacity:-1', 'font-size:.0px', 'font-size:0vw', 'font:0/0 a', 'DISPLAY : NONE !important', 'content-visibility:hidden'):
            self.assertEqual(md('<div style="%s">비밀</div><p>v</p>' % style), 'v\n', style)
        for style in ('color:red', 'opacity:0.5', 'font-size:12px', 'font:12px/1.5 a', 'display:block', 'margin:0'):
            self.assertEqual(md('<div style="%s">보임</div><p>v</p>' % style), '보임\n\nv\n', style)

    def test_link_addresses_cannot_carry_a_note_comment(self):
        self.assertEqual(md('<p><a href="https://a.example/?a%%b">하나</a> 사이 <a href="https://a.example/?c%%d">둘</a></p>'),
                         '[하나](https://a.example/?a%25%25b) 사이 [둘](https://a.example/?c%25%25d)\n')

    def test_inputs_that_took_seconds_now_take_a_moment(self):
        import time
        cases = ('<p style="' + '/* ' * 40000 + '">x</p>',
                 '<table><tr><td colspan=2><img src="https://e.example/a.png" alt="' + '[' * 40000 + '"></td></tr><tr><td>a<td>b</table>',
                 '<table><tr><td colspan=2><table><tr>' + '<td>' * 20000 + '<td>x</table></td></tr><tr><td>a<td>b</table>')
        for html in cases:   # 11 s, 7.6 s and 31.8 s before the fix; the bound is loose on purpose
            started = time.monotonic()
            hm.convert(html.encode())
            self.assertLess(time.monotonic() - started, 3)


if __name__ == '__main__':
    unittest.main()
