import unittest
from datetime import datetime
from unittest.mock import patch

from bs4 import BeautifulSoup

import app as site


class AreaPagesTest(unittest.TestCase):
    def test_geography_navigation_and_cached_menu_states(self):
        restaurants = [
            dict(p, url='https://example.org/' + slug, enabled=slug != 'conqrete')
            for slug, p in site.RESTAURANT_PROFILES.items()
        ]
        menu = dict(name='Backside', url='https://example.org/backside', success=True,
                    menu_type='weekly', scraped_at='2026-12-16 08:00',
                    menu='Tisdag\nÄrtsoppa\nOnsdag\nLax 135 kr\nTorsdag\nPasta')
        with patch.object(site, 'load_urls', return_value=restaurants), \
                patch.object(site, 'get_cached_menus', return_value={'menus': [menu]}), \
                patch.object(site, 'swedish_now', return_value=datetime(2026, 12, 16, tzinfo=site.SWEDISH_TZ)), \
                patch.object(site, 'track_visit'):
            client = site.app.test_client()
            home = BeautifulSoup(client.get('/').data, 'html.parser')
            groups, guides = site.area_directory(site.public_restaurants())
            self.assertEqual(groups['Göteborg']['count'], 27)
            self.assertEqual(len(groups['Göteborg']['areas']), 21)
            self.assertEqual(groups['Mölndal']['count'], 4)  # Conqrete disabled
            for slug, guide in guides.items():
                name = guide['name']
                path = '/lunch/' + slug
                self.assertIsNotNone(home.find('a', href=path))
                page = BeautifulSoup(client.get(path).data, 'html.parser')
                self.assertEqual(page.h1.text, 'Dagens lunch i ' + name)
                self.assertTrue(page.select_one('link[rel=canonical]')['href'].endswith(path))
                self.assertTrue(page.select('.area-page article h2 a'))
                if slug == 'molndal':
                    self.assertIn('Lax 135 kr', page.get_text())
                    self.assertNotIn('Ärtsoppa', page.get_text())
                    self.assertIn('Ingen aktuell lunchmeny bekräftad.', page.get_text())
                    self.assertIsNotNone(page.find('a', href='/restaurang/tegel'))
                    self.assertIsNone(page.find('a', href='/restaurang/conqrete'))
                else:
                    self.assertIsNone(page.find('a', href='/restaurang/backside'))
            self.assertEqual(client.get('/lunch/okant').status_code, 404)
