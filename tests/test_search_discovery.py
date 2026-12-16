import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import app as site


class SearchDiscoveryTest(unittest.TestCase):
    def test_sitemap_contains_only_canonical_public_pages(self):
        restaurants = [
            dict(name='Tildas Restaurang', url='https://example.org/', enabled=True),
            dict(name='Hidden', url='https://example.org/hidden', enabled=False),
        ]
        with patch.object(site, 'load_urls', return_value=restaurants):
            client = site.app.test_client()
            response = client.get('/sitemap.xml', base_url='https://example.org')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, 'application/xml')
            ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
            locations = [el.text for el in ET.fromstring(response.data).findall(f'{ns}url/{ns}loc')]
            expected = ['/', '/restaurang/tildas-restaurang', '/lunch/kvillebacken', '/lunch/lindholmen', '/lunch/molndal']
            self.assertCountEqual(locations, ['https://www.lunchdejt.se' + path for path in expected])
            robots = client.get('/robots.txt')
            self.assertEqual(robots.mimetype, 'text/plain')
            self.assertIn(b'Sitemap: https://www.lunchdejt.se/sitemap.xml', robots.data)
            for path in ['/admin/login', '/demo', '/admin']:
                self.assertEqual(client.get(path).headers.get('X-Robots-Tag'), 'noindex')
            self.assertNotIn('X-Robots-Tag', response.headers)
