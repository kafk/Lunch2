import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from engine import saras


class SarasTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 23, 10, tzinfo=ZoneInfo('Europe/Stockholm'))
        self.html = (
            '<h2>Veckans matsedel v.48</h2><p>Vi serverar from vecka 47 endast lunch!</p>'
            '<div id="veckansmeny">'
            + ''.join(f'<h3>{day}:</h3><p>A: Första rätten {day}<br>B: Andra rätten {day}</p>'
                      for day in ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag'))
            + '</div><h2>Öppettider</h2><h3>Måndag</h3>'
        )
        self.elementor_html = (
            '<h2>Veckans matsedel v.48</h2>'
            '<div class="elementor-element veckansmeny">'
            + ''.join(
                f'<div><h3>{day}:</h3><p>A: Första rätten {day}<br>'
                f'B Andra rätten {day}</p></div>'
                for day in ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')
            )
            + '</div><h2>Öppettider</h2><h3>Måndag</h3>'
        )

    def test_extracts_only_menu_and_all_days(self):
        result = saras.parse_menu(self.html, self.now)
        self.assertEqual((result['menu_year'], result['menu_week']), (2026, 48))
        self.assertIn('Måndag\nFörsta rätten Måndag\nAndra rätten Måndag', result['menu'])
        self.assertEqual(result['menu'].count('\nFredag\n'), 1)
        self.assertNotIn('Öppettider', result['menu'])
        self.assertNotIn('vecka 47', result['menu'])

    def test_extracts_new_elementor_menu_without_page_metadata(self):
        result = saras.parse_menu(self.elementor_html, self.now)
        self.assertIn('Måndag\nFörsta rätten Måndag\nAndra rätten Måndag', result['menu'])
        self.assertEqual(result['menu'].count('\nFredag\n'), 1)
        self.assertNotIn('Öppettider', result['menu'])

    def test_rejects_bad_week_and_ambiguous_headings(self):
        for html in (
            self.html.replace('v.48', 'v.47'),
            self.html.replace('v.48', ''),
            self.html.replace('<h2>Öppettider', '<h2>Veckans matsedel v.48</h2><h2>Öppettider'),
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                saras.parse_menu(html, self.now)

    def test_rejects_empty_missing_and_duplicate_days(self):
        for html in (
            self.html.replace('Fredag:', 'Lördag:'),
            self.html.replace('A: Första rätten Tisdag<br>B: Andra rätten Tisdag', ''),
            self.html.replace('<h3>Fredag:', '<h3>Onsdag:</h3><h3>Fredag:'),
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                saras.parse_menu(html, self.now)

    def test_year_boundary_accepts_recent_previous_year_modification(self):
        now = datetime(2027, 1, 4, 10, tzinfo=ZoneInfo('Europe/Stockholm'))
        html = self.html.replace('v.48', 'v.1')
        self.assertEqual(saras.parse_menu(html, now)['menu_year'], 2027)

    def test_only_expected_sources_are_accepted(self):
        self.assertTrue(saras.is_saras(saras.MENU_URL))
        self.assertTrue(saras.is_saras(saras.LEGACY_MENU_URL))
        self.assertTrue(saras.is_saras('https://www.kvartersmenyn.se/index.php/rest/16722'))
        self.assertFalse(saras.is_saras('https://evil.example/kolgruvegatan1/'))
        self.assertFalse(saras.is_saras('https://www.kvartersmenyn.se/index.php/rest/15855'))

    def test_apify_integration_and_original_url(self):
        with patch.dict(os.environ, {'FIREBASE_CREDENTIALS': '', 'FIREBASE_PROJECT_ID': '',
                                     'GOOGLE_APPLICATION_CREDENTIALS': '__test_no_credentials__.json'}):
            import app
        url = 'https://sarashusmanskost.com/ringon-lunch/'
        with patch.object(app, '_apify_saved_html', return_value=self.elementor_html.encode()) as fetch, \
                patch.object(app, 'swedish_now', return_value=self.now):
            result = app._scrape_saras(url, 'Saras Husmanskost', Mock())
        self.assertTrue(result['success'])
        self.assertEqual(result['url'], url)
        self.assertEqual(result['menu_source_url'], saras.MENU_URL)
        self.assertEqual(result['source'], saras.MENU_SOURCE)
        self.assertEqual(result['menu_week'], 48)
        self.assertEqual(fetch.call_args.args[0], saras.MENU_URL)

    def test_apify_legacy_url_is_used_when_current_path_is_missing(self):
        import app
        url = 'https://sarashusmanskost.com/ringon-lunch/'
        with patch.object(app, '_apify_saved_html',
                          side_effect=['', self.elementor_html.encode()]) as fetch, \
                patch.object(app, 'swedish_now', return_value=self.now):
            result = app._scrape_saras(url, 'Saras Husmanskost', Mock())
        self.assertTrue(result['success'])
        self.assertEqual(fetch.call_args_list[0].args[0], saras.MENU_URL)
        self.assertEqual(fetch.call_args_list[1].args[0], saras.LEGACY_MENU_URL)

    def test_invalid_apify_html_does_not_succeed(self):
        import app
        with patch.object(app, '_apify_saved_html',
                          return_value=self.elementor_html.replace('v.48', 'v.47').encode()), \
                patch.object(app, 'swedish_now', return_value=self.now):
            self.assertIsNone(app._scrape_saras(saras.MENU_URL, 'Saras', Mock()))

    def test_actual_saras_dispatch_precedes_old_scraper(self):
        import app
        result = {'success': True, 'menu': 'test menu'}
        with patch.object(app, '_scrape_saras', return_value=result) as scrape:
            self.assertIs(app._scrape_url_raw(saras.MENU_URL, 'Saras Husmanskost'), result)
        self.assertEqual(scrape.call_args.args[:2], (saras.MENU_URL, 'Saras Husmanskost'))

    def test_old_saras_source_still_uses_direct_scraper(self):
        import app
        result = {'success': True, 'menu': 'test menu'}
        old_url = 'https://sarashusmanskost.com/kolgruvegatan1/'
        with patch.object(app, '_scrape_saras', return_value=result) as scrape:
            self.assertIs(app._scrape_url_raw(old_url, 'Saras Kolgruvegatan'), result)
        self.assertEqual(scrape.call_args.args[:2], (old_url, 'Saras Kolgruvegatan'))

    def test_dataset_html_is_matched_to_expected_source(self):
        import app
        url = 'https://api.apify.com/v2/key-value-stores/store/records/html-123'
        expected_url = 'https://ferrariskok.kvartersmenyn.se/'
        dataset = Mock(status_code=200, json=lambda: [
            {'url': expected_url, 'htmlUrl': url}])
        html = Mock(status_code=200, content=self.html.encode())
        session = Mock()
        session.get.side_effect = [dataset, html]
        with patch.dict(os.environ, {'APIFY_API_TOKEN': 'test-token',
                                     'APIFY_KVARTERSMENYN_TASK_ID': 'test-task'}):
            self.assertEqual(app._apify_saved_html(expected_url, session, []), self.html.encode())

    def test_saras_apify_requires_recent_run_and_reads_that_run_dataset(self):
        import app
        expected_url = saras.MENU_URL
        dataset_url = 'https://api.apify.com/v2/key-value-stores/store/records/html-123'
        run = Mock(status_code=200, json=lambda: {
            'data': {'defaultDatasetId': 'recent-data-123', 'finishedAt': '2026-11-23T08:30:00.000Z'}
        })
        dataset = Mock(status_code=200, json=lambda: [
            {'url': expected_url, 'htmlUrl': dataset_url}
        ])
        html = Mock(status_code=200, content=self.elementor_html.encode())
        session = Mock()
        session.get.side_effect = [run, dataset, html]
        with patch.dict(os.environ, {'APIFY_API_TOKEN': 'test-token',
                                     'APIFY_KVARTERSMENYN_TASK_ID': 'test-task'}):
            content = app._apify_saved_html(
                expected_url, session, [], max_run_age=timedelta(days=7), now=self.now,
            )

        self.assertEqual(content, self.elementor_html.encode())
        self.assertIn('/actor-tasks/test-task/runs/last', session.get.call_args_list[0].args[0])
        self.assertIn('/datasets/recent-data-123/items',
                      session.get.call_args_list[1].args[0])

    def test_saras_apify_rejects_stale_run_before_fetching_dataset(self):
        import app
        run = Mock(status_code=200, json=lambda: {
            'data': {'defaultDatasetId': 'stale-data-123', 'finishedAt': '2026-11-15T08:30:00.000Z'}
        })
        session = Mock()
        session.get.return_value = run
        reasons = []
        with patch.dict(os.environ, {'APIFY_API_TOKEN': 'test-token',
                                     'APIFY_KVARTERSMENYN_TASK_ID': 'test-task'}):
            content = app._apify_saved_html(
                saras.MENU_URL, session, reasons,
                max_run_age=timedelta(days=7), now=self.now,
            )

        self.assertEqual(content, '')
        self.assertEqual(session.get.call_count, 1)
        self.assertIn('Apify: Saras successful run is stale', reasons)

    def test_actual_saras_dispatch_precedes_old_scraper(self):
        import app
        result = {'success': True, 'menu': 'test menu'}
        with patch.object(app, '_scrape_saras', return_value=result) as scrape:
            self.assertIs(app._scrape_url_raw(saras.MENU_URL, 'Saras Husmanskost'), result)
        self.assertEqual(scrape.call_args.args[:2], (saras.MENU_URL, 'Saras Husmanskost'))


if __name__ == '__main__':
    unittest.main()
