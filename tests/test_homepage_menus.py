import unittest
from datetime import datetime
from unittest.mock import patch

from bs4 import BeautifulSoup

import app as site


class FirstResponseTests(unittest.TestCase):
    def test_initial_html_not_dependent_on_scripts_or_scraping(self):
        restaurants = [
            dict(name=n, url=f'https://example.org/{i}', enabled=n != 'Disabled')
            for i, n in enumerate(['Divan', 'The Grill', 'Old', 'Daily', 'Disabled'])
        ]
        texts = ['Tisdag\nÄrtsoppa\nOnsdag\nLax 135 kr\nTorsdag\nPasta',
                 'Risotto med svamp 125 kr', 'För gammal meny', 'Gårdagens rätt', 'Hemlig rätt']
        menus = [dict(r, menu=t, success=True, scraped_at='2026-12-16 08:00')
                 for r, t in zip(restaurants, texts)]
        menus[2]['scraped_at'] = '2026-12-01 08:00'
        menus[3]['menu_date'] = '2026-12-15'
        with patch.object(site, 'load_urls', return_value=restaurants), patch.object(site, 'track_visit'), \
                patch.object(site, 'swedish_now', return_value=datetime(2026, 12, 16, tzinfo=site.SWEDISH_TZ)), \
                patch.object(site, 'get_cached_menus', return_value={'menus': menus}) as cache:
            response = site.app.test_client().get('/')
            self.assertEqual(response.status_code, 200)
            grid = BeautifulSoup(response.data, 'html.parser').select_one('#menuGrid')
            cards = grid.select('article')
            self.assertEqual(len(cards), 4)
            self.assertEqual(cards[0].select_one('.lunch-dish h3').text, 'Lax')
            self.assertIn('Fisk', cards[0].select_one('.lunch-tags').text)
            self.assertIn('135 kr', cards[0].text)
            self.assertNotIn('Ärtsoppa', grid.text)
            self.assertEqual(cards[0].time['datetime'], '2026-12-16')
            self.assertEqual(cards[0].a['href'], '/restaurang/divan')
            self.assertIn('Veckomeny', cards[1].text)
            self.assertIn('Risotto', cards[1].select_one('.lunch-dish h3').text)
            self.assertIn('Svamp', cards[1].select_one('.lunch-dish p').text)
            self.assertIn('125 kr', cards[1].text)
            for c in cards[2:]:
                self.assertIn('Ingen aktuell lunchmeny bekräftad.', c.text)
            for stale in texts[2:]:
                self.assertNotIn(stale, grid.text)
            cache.assert_called_once_with()
