"""Visible-text extraction for fragment checks: inline HTML in indented body
paragraphs is markup, while fenced and inline code stay literal."""
import unittest

from omniforge.quality import markdown_body, normalized

FRAGMENT = '    - 준 비 물: 직무연수 실행학습 운영을 위하여 연수생 개인용 노트북 지참 \r'


class BodyTextTests(unittest.TestCase):
    def test_indented_paragraph_with_inline_html_matches_source_fragment(self):
        # Kordoc 4.24 emits indented HWP5 list paragraphs with bold/underline markup.
        markdown = ('목)\n\n    - **준 비 물:** 직무연수 실행학습 운영을 위하여 '
                    '<u>**연수생 개인용 노트북 지참**</u> \n\n    - **연수 문의:** 다음\n')
        body = markdown_body(markdown)
        self.assertNotIn('<u>', body)
        self.assertNotIn('</u>', body)
        self.assertIn(normalized(FRAGMENT), normalized(body))

    def test_indented_block_without_fence_keeps_its_text_but_drops_known_tags(self):
        body = markdown_body('    <sup>[온라인]</sup> ZOOM <br> 회의실\n')
        self.assertEqual(normalized(body), normalized('[온라인] ZOOM 회의실'))

    def test_fenced_and_inline_code_remain_literal(self):
        markdown = 'text\n\n```\n<u>literal</u> ![x](a.png)\n```\n\ninline `<u>code</u>` end\n\n   ~~~\n<sup>t</sup>\n   ~~~\n'
        body = markdown_body(markdown)
        for literal in ('<u>literal</u>', '![x](a.png)', '<u>code</u>', '<sup>t</sup>'):
            self.assertIn(literal, body)

    def test_unindented_markup_images_and_page_comments_are_not_document_text(self):
        body = markdown_body('<!-- page: 1 -->\n<u>밑줄</u> **굵게** ![img](source_images/a.png) <sup>2</sup>\n')
        self.assertEqual(normalized(body), normalized('밑줄 굵게 2'))
        self.assertNotIn('page', body)


if __name__ == '__main__':
    unittest.main()
