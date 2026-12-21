import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from engine import lunchexperten as le


class FacebookMenuTests(unittest.TestCase):
    def setUp(self):
        self.url = 'https://www.facebook.com' + le.PAGE_PATH + '/'
        self.post = dict(facebookId=le.PAGE_ID, time='2026-12-07T10:00:00Z', text='Veckans meny',
                         url=f'https://www.facebook.com/permalink.php?story_fbid=post&id={le.PAGE_ID}',
                         media=[{'photo_image': {'uri': 'https://test.fbcdn.net/menu.jpg'}}])
        self.session = Mock()
        self.session.get.return_value.status_code = 200
        self.session.get.return_value.json.return_value = [self.post]
        self.now = datetime(2026, 12, 8, tzinfo=timezone.utc)

    def read(self):
        with patch.dict(os.environ, {'APIFY_API_TOKEN': 'test'}):
            return le.fetch_menu(self.url, 'Nya Lunchexperten', self.now, self.session)

    def test_weekly_image(self):
        menu = '\n\n'.join(day + '\nEn lunchrätt' for day in
                           ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag'))
        with patch.object(le, '_image_menu', return_value=menu):
            result = self.read()
        self.assertEqual((result['menu'], result['menu_week'], result['menu_source_url']),
                         (menu, 50, self.post['url']))

    def test_sunday_album_without_menu_caption(self):
        self.now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        first = {'image': {'uri': 'https://test.fbcdn.net/catering.jpg'}}
        second = {'image': {'uri': 'https://test.fbcdn.net/menu.jpg'}}
        self.post.update(time='2026-12-13T17:37:27Z', text='Julen kommer med stora steg',
                         media=[{'mediaset_token': 'album'}, first, first, second])
        menu = '\n\n'.join(day + '\nEn lunchrätt' for day in
                           ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag'))
        with patch.object(le, '_image_menu', side_effect=['', menu]) as ocr:
            result = self.read()
        self.assertEqual((result['menu'], result['menu_week']), (menu, 51))
        self.assertEqual([call.args[0] for call in ocr.call_args_list],
                         [first['image']['uri'], second['image']['uri']])

    def test_non_menu_and_partial_images_do_not_pass_or_exceed_budget(self):
        self.post.update(text='', media=[{'image': {'uri': f'https://test.fbcdn.net/{i}.jpg'}} for i in range(3)])
        with patch.object(le, '_image_menu', side_effect=['', 'Måndag\nLunchrätt']) as ocr:
            self.assertFalse(self.read()['success'])
            self.assertEqual(ocr.call_count, 2)

    def test_holiday_short_week_and_friday_advance_post(self):
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        self.post.update(
            time='2026-12-18T14:00:00Z',
            url=f'https://www.facebook.com/{le.PAGE_ID}/posts/pfbid02holiday',
        )
        menu = '\n\n'.join(day + '\nJulbordslunch' for day in ('Måndag', 'Tisdag', 'Onsdag'))
        with patch.object(le, '_image_menu', return_value=menu):
            result = self.read()
        self.assertTrue(result['success'])
        self.assertEqual((result['menu'], result['menu_week']), (menu, 52))

    def test_other_sources_and_old_posts_are_skipped(self):
        for change in ({'facebookId': 'other'}, {'time': '2026-11-30T12:00:00Z'},
                       {'media': [{'photo_image': {'uri': 'https://example.com/image.jpg'}}]},
                       {'media': [{'image': {'uri': 'https://example.com/image.jpg'}}]},
                       {'url': 'https://example.com/'}):
            with self.subTest(change=change), patch.object(le, '_image_menu') as ocr:
                self.session.get.return_value.json.return_value = [dict(self.post, **change)]
                result = self.read()
                self.assertFalse(result['success'])
                self.assertTrue(result['error'])
                ocr.assert_not_called()
