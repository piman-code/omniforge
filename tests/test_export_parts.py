"""Page-range parts of a result too large for one export package (synthetic; sizes only, no assets)."""
import re
import unittest

from omniforge import export_parts as parts

MB = 1024**2


def document(pages, pictures=1):
    text = 'title\n\n'
    for page in range(1, pages + 1):
        text += '<!-- page: %d -->\n\ntext %d\n\n' % (page, page)
        text += ''.join('![](source_images/p%d-%d.png)\n\n' % (page, index) for index in range(pictures))
    return text


def shown(text):
    return re.findall(r'!\[\]\(([^)]+)\)', text)


def plan(text, sizes, **options):
    return parts.plan(text, sizes, references=shown, budget=64 * MB, **options)


class PageSlices(unittest.TestCase):
    def test_slices_cover_the_text_and_keep_the_head_with_page_one(self):
        text = document(3)
        slices = parts.page_slices(text)
        self.assertEqual([number for number, _, _ in slices], [1, 2, 3])
        self.assertEqual(''.join(text[start:end] for _, start, end in slices), text)
        self.assertTrue(text[slices[0][1]:slices[0][2]].startswith('title'))

    def test_a_marker_inside_code_is_not_a_page(self):
        text = '<!-- page: 1 -->\n\n```\n<!-- page: 2 -->\n```\n\n<!-- page: 3 -->\n\nend\n'
        self.assertEqual([number for number, _, _ in parts.page_slices(text)], [1, 3])

    def test_text_that_cannot_be_cut_by_pages(self):
        self.assertIsNone(parts.page_slices('no pages at all\n'))
        self.assertIsNone(parts.page_slices('<!-- page: 1 -->\n\nonly one\n'))
        self.assertIsNone(parts.page_slices('<!-- page: 2 -->\n\na\n\n<!-- page: 1 -->\n\nb\n'))


class Plan(unittest.TestCase):
    def test_one_package_is_enough(self):
        text = document(10)
        self.assertIsNone(plan(text, {name: MB for name in shown(text)}))

    def test_whole_pages_in_order_each_part_within_the_limit(self):
        text = document(30)
        sizes = {name: 5 * MB for name in shown(text)}          # 150 MiB of pictures
        planned = plan(text, sizes)
        self.assertGreaterEqual(len(planned), 3)
        self.assertEqual(planned[0]['first'], 1)
        self.assertEqual(planned[-1]['last'], 30)
        for before, after in zip(planned, planned[1:]):
            self.assertEqual(after['first'], before['last'] + 1)
            self.assertEqual(after['start'], before['end'])
        self.assertEqual(''.join(text[part['start']:part['end']] for part in planned), text)
        for part in planned:
            self.assertLessEqual(sum(sizes[name] for name in part['assets']), 64 * MB)
            self.assertEqual(part['assets'], shown(text[part['start']:part['end']]))

    def test_a_picture_shown_in_two_parts_travels_with_both_and_is_counted_in_both(self):
        text = document(30).replace('p20-0.png', 'p1-0.png').replace('p2-0.png', 'p1-0.png')
        sizes = {name: 5 * MB for name in shown(text)}
        planned = plan(text, sizes)
        holders = [index for index, part in enumerate(planned) if 'source_images/p1-0.png' in part['assets']]
        self.assertEqual(len(holders), 2)
        for part in planned:
            self.assertEqual(len(part['assets']), len(set(part['assets'])))      # once inside one part
            self.assertEqual(set(part['assets']), set(shown(text[part['start']:part['end']])))
            self.assertLessEqual(sum(sizes[name] for name in part['assets']), 64 * MB)

    def test_document_wide_files_take_room_in_the_first_part(self):
        text = document(20)
        sizes = {name: 5 * MB for name in shown(text)}
        free = plan(text, sizes)
        loaded = plan(text, sizes, fixed=30 * MB)
        self.assertLess(loaded[0]['last'], free[0]['last'])

    def test_pictures_no_page_shows_go_where_there_is_room(self):
        text = document(30)
        sizes = {name: 5 * MB for name in shown(text)}
        sizes['source_images/unshown.png'] = 3 * MB
        planned = plan(text, sizes, loose=['source_images/unshown.png'])
        self.assertEqual(sum('source_images/unshown.png' in part['assets'] for part in planned), 1)

    def test_one_page_heavier_than_a_package_is_refused(self):
        text = document(4)
        sizes = {name: 5 * MB for name in shown(text)}
        sizes['source_images/p3-0.png'] = 70 * MB
        with self.assertRaises(ValueError) as caught:
            plan(text, sizes)
        self.assertEqual(str(caught.exception), 'LIBRARY_OUTPUT_PAGE_LIMIT')

    def test_text_without_pages_or_with_reference_pictures_is_not_cut(self):
        heavy = {'source_images/a.png': 70 * MB}
        self.assertIsNone(plan('![](source_images/a.png)\n', heavy))
        text = document(3) + '![x][one]\n\n[one]: source_images/a.png\n'
        self.assertIsNone(plan(text, {**{name: MB for name in shown(text)}, **heavy}))


if __name__ == '__main__':
    unittest.main()
