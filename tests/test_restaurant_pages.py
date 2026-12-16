from datetime import datetime
from unittest.mock import patch

from bs4 import BeautifulSoup

import app as site


def test_directory_and_profiles_are_readable_without_javascript():
    active = dict(site.RESTAURANT_PROFILES['tildas-restaurang'], url='https://www.tildasrestaurang.com/')
    urls = [active, dict(name='Hidden', id='hidden', enabled=False, url='https://example.org')]
    current = datetime(2026, 12, 16, 11, tzinfo=site.SWEDISH_TZ)
    menu = dict(active, success=True, menu_type='weekly', scraped_at='2026-12-16 08:00',
                menu='Tisdag\nTisdagsrätt\nOnsdag\nOnsdagsrätt 135 kr\nTorsdag\nTorsdagsrätt')
    with patch.object(site, 'load_urls', return_value=urls), patch.object(site, 'swedish_now', return_value=current), \
            patch.object(site, 'track_visit'), patch.object(site, 'get_cached_menus', return_value={'menus': [menu]}):
        client = site.app.test_client()
        home = BeautifulSoup(client.get('/').data, 'html.parser')
        path = home.select_one('.restaurant-directory a')['href']
        assert path == '/restaurang/tildas-restaurang'
        page = BeautifulSoup(client.get(path).data, 'html.parser')
        today, week = page.select('.profile-menu')
        assert 'Onsdagsrätt 135 kr' in today.text and 'Tisdagsrätt' not in today.text
        assert 'Tisdagsrätt' in week.text and 'Torsdagsrätt' in week.text
        assert 'Herkulesgatan' in page.article.text and '11–15 vardagar' in page.article.text
        assert page.select_one('link[rel=canonical]')['href'].endswith(path)
        assert client.get('/restaurang/id-hidden').status_code == 404
        active['name'] = 'Nytt namn'
        assert 'Nytt namn' in BeautifulSoup(client.get(path).data, 'html.parser').h1.text
        with patch.object(site, 'get_cached_menus', return_value=None):
            assert 'Ingen dagsmeny bekräftad' in client.get(path).get_data(as_text=True)
