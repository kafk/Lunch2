import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from engine.direct_lunch import (
    direct_lunch_site, extract_stora_holm_menu, extract_star_bowling_menu, parse_sultan_menu,
    extract_malins_menu, extract_albatross_menu, extract_made_in_china, ALBATROSS_LUNCH, canonical_lunch_url,
)

with patch.dict('os.environ', {
    'FIREBASE_CREDENTIALS': '',
    'FIREBASE_PROJECT_ID': '',
    'GOOGLE_APPLICATION_CREDENTIALS': '__test_no_credentials__.json',
}):
    import app


NOW = datetime(2026, 12, 4, 10)


class DirectLunchTests(unittest.TestCase):
    def test_made_in_china_only_reads_lunch_items_and_one_price(self):
        url = 'https://madeinchina.se/lunch'
        self.assertEqual(direct_lunch_site(url), 'made-in-china')
        html = '''<main><nav>Book a table</nav><div class="sqs-block-menu"><div class="menu-section">
            <h2 class="menu-section-title">Bowls</h2><div class="menu-item">
            <span class="menu-item-price-top"><span>¥</span>165</span><h3 class="menu-item-title">Lunch bowl</h3>
            <p class="menu-item-description">Rice and vegetables</p><span class="menu-item-price-bottom">165</span>
            </div></div></div></main>'''
        menu, dishes = extract_made_in_china(BeautifulSoup(html, 'html.parser'))
        self.assertEqual(menu, 'Bowls\nLunch bowl · 165 kr\nRice and vegetables')
        self.assertEqual(dishes[0]['price'], '165 kr')
        self.assertFalse(app._menu_cache_usable(dict(url=url, success=True, menu='Reservations', source='HTML')))
        with self.assertRaisesRegex(ValueError, 'inga rätter'):
            extract_made_in_china(BeautifulSoup('<main>Reservations · Lunch</main>', 'html.parser'))

    def test_known_pages_are_scraped_directly(self):
        cases = (
            ('https://www.malins-skafferi.se/lunch-35617798', 'malins'),
            ('https://www.storaholmssateri.se/kok-kafe', 'stora-holm'),
            ('https://starbowling.se/lunch/', 'star-bowling'),
            ('https://www.sultangrill.se/lunch.html', 'sultan-grill'),
            ('https://starbowling.se/about/', None),
        )
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(direct_lunch_site(url), expected)

    def test_albatross_uses_krog_weekdays_and_separates_booking_notes(self):
        old = 'https://www.albatrossgolfklubb.se/aeta/'
        self.assertEqual(canonical_lunch_url(old), ALBATROSS_LUNCH)
        self.assertFalse(app._menu_cache_usable(dict(url=old, success=True, menu='Klubben\nShop')))
        days = ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')
        html = ('<nav>Klubben</nav><div class="lunch-menu"><h2>Lunchmeny v 51</h2>'
                + ''.join(f'<p><strong> {d} </strong></p><p>Julbord 299:--</p>' for d in days)
                + '<p><strong>JULBORD</strong></p><p>Förboka gärna</p></div>')
        self.assertEqual(extract_albatross_menu(html, datetime(2026, 12, 15)),
                         '\n\n'.join(d + '\nJulbord 299:-' for d in days) + '\n\nJulbord: Förboka gärna')
        for invalid in [html.replace('v 51', 'v 50'), html.replace('Fredag', 'Torsdag'), '<nav>Klubben</nav>']:
            with self.assertRaises(ValueError):
                extract_albatross_menu(invalid, datetime(2026, 12, 15))

    def test_malins_extracts_the_current_week_without_page_footer(self):
        html = (
            '<div class="h24_collection"><h2>Lunch v 49</h2>'
            '<h3>Måndag 30 november</h3><p>Stängt</p>'
            '<h3>Tisdag 1 december</h3><p>Stekt sejfilé med potatis</p>'
            '<h3>Onsdag 2 december</h3><p>Kycklinggryta med ris</p>'
            '<h3>Torsdag 3 december</h3><p>Laxroulad med potatispuré</p>'
            '<h3>Fredag 4 december</h3><p>Ugnsbakad karré med potatis</p>'
            '<h3>Veckans vegetariska</h3><p>Gratinerad cannelloni</p>'
            '<h3>Skafferiets plocksalladsbuffe</h3><p>Buffésallad</p></div>'
        )
        menu = extract_malins_menu(html, NOW)
        self.assertIn('Stekt sejfilé med potatis', menu)
        self.assertIn('Veckans vegetariska', menu)
        self.assertNotIn('Buffésallad', menu)
        mislabeled = html.replace('49', '48')
        self.assertEqual(extract_malins_menu(mislabeled, NOW), menu)
        with self.assertRaisesRegex(ValueError, 'aktuell vecka'):
            extract_malins_menu(mislabeled.replace('4 december', '3 december'), NOW)

    def test_malins_julbord_without_salad_buffet(self):
        now = NOW.replace(month=12, day=15)
        html = ('<div class="h24_collection"><h2>Lunch v 50</h2>'
                '<p>Måndag 14 december</p><p>Stängt</p>'
                '<p>Tisdag 15 december</p><p>Julbord</p><p>Pris 350 kr</p>'
                '<p>Onsdag 16 december</p><p>Julbord</p><p>Pris 350 kr <b>FULLBOKAT</b></p>'
                '<p>Torsdag 17 december</p><p>Julbord</p><p>Pris 350 kr</p>'
                '<p>Fredag 18 december</p><p>Julbord</p><p>Pris 350 kr</p>'
                '<p>FULLBOKAT EFTER KL 13.00</p><p>Öppettider 11.00-13.30</p></div>')
        menu = extract_malins_menu(html, now)
        self.assertTrue(menu.startswith('Lunch v 51\nMåndag 14 december\nStängt'))
        self.assertIn('Onsdag 16 december\nJulbord\nPris 350 kr\nFULLBOKAT\nTorsdag', menu)
        self.assertTrue(menu.endswith('Fredag 18 december\nJulbord\nPris 350 kr\nFULLBOKAT EFTER KL 13.00'))
        with self.assertRaisesRegex(ValueError, 'aktuell vecka'):
            extract_malins_menu(html.replace('18 december', '11 december'), now)

    def test_stora_holm_extracts_only_current_week_and_all_weekdays(self):
        html = (
            '<main><h2>VECKA 49, 30 november-4 december</h2>'
            '<h3>VECKANS SOPPA</h3><p>Rostad grönkålssoppa</p>'
            '<h3>DAGENS KÖTT</h3>'
            '<p>Måndag: Gryta</p><p>Tisdag: Stroganoff</p><p>Onsdag: Lasagne</p>'
            '<p>Macktossda: Enchiladas</p><p>Fredag: Pluma</p>'
            '<p>Sallad, smör och bröd samt kaffe ingår.</p>'
            '<p>MED RESERVATION FÖR ÄNDRING</p><p>FIKA</p></main>'
        )
        menu = extract_stora_holm_menu(html, NOW)
        self.assertIn('VECKANS SOPPA\nRostad grönkålssoppa', menu)
        self.assertIn('Torsdag: Enchiladas', menu)
        self.assertNotIn('Sallad, smör', menu)
        self.assertNotIn('FIKA', menu)
        with self.assertRaisesRegex(ValueError, 'aktuell vecka'):
            extract_stora_holm_menu(html, NOW + timedelta(weeks=1))

    def test_holiday_menus_keep_confirmed_service_separate_from_missing_days(self):
        now = datetime(2026, 12, 22)
        html = ('<div class="lunch-menu"><h2>Lunchmeny v 52</h2>'
                '<p>Måndag</p><p>Julbord 299:-</p><p>Tisdag</p><p>Julbord 299:-</p>'
                '<p>Onsdag</p><p>Torsdag</p><p>Fredag</p><p>JULBORD</p><p>Förbokning</p></div>')
        self.assertIn('Fredag\nIngen lunchmeny publicerad\n\nJulbord: Förbokning', extract_albatross_menu(html, now))
        dated = html.replace('Förbokning', '16e, 17e, 18e samt 21e december. Förbokning')
        self.assertIn('21e december', extract_albatross_menu(dated, now - timedelta(days=1)))
        after = extract_albatross_menu(dated, now)
        self.assertNotIn('Förbokning', after)
        self.assertIn('Tisdag\nJulbord 299:-', after)
        html = '<div class="h24_collection"><h2>Lunch v 52</h2><p>Vi har nu stängt för julledigheter och öppnar åter den 12/1.</p></div>'
        self.assertIn('öppnar åter den 12/1', extract_malins_menu(html, now))
        with self.assertRaises(ValueError):
            extract_malins_menu(html, now + timedelta(weeks=1))
        html = ('<p>JULSTÄNGT 23/12-8/1</p><p>DAGENS LUNCH</p><h2>VECKA 52, 21-22</h2>'
                '<p>Måndag: Soppa</p><p>Tisdag: Gratäng</p><p>MED RESERVATION</p>')
        self.assertIn('Onsdag: JULSTÄNGT 23/12-8/1', extract_stora_holm_menu(html, now))
        with self.assertRaisesRegex(ValueError, 'onsdag'):
            extract_stora_holm_menu(html.replace('23/12', '24/12'), now)
        html = '<h2>Tisdag vecka 52</h2><p>Idag serverar vi klassisk svensk julbordsbuffé.</p><h2>Varje vecka</h2>'
        self.assertIn('julbordsbuffé', extract_star_bowling_menu(html, now))
        with self.assertRaisesRegex(ValueError, 'veckodag'):
            extract_star_bowling_menu(html, now + timedelta(days=1))

    def test_star_bowling_extracts_categories_without_weekly_footer(self):
        html = (
            '<main><h1>Dagens lunch</h1><p>11–14 | 145 kr</p>'
            '<h1>Fredag vecka 49</h1><h2>Kött</h2><p>Koreansk karré</p>'
            '<h2>Fisk</h2><p>Fiskgratäng med räkor</p>'
            '<h2>Pasta</h2><p>Biff i pesto</p>'
            '<h2>Vegetariskt</h2><p>Nudelwok med halloumi</p>'
            '<h1>Varje vecka</h1><p>Pannkakor</p></main>'
        )
        menu = extract_star_bowling_menu(html, NOW)
        self.assertIn('Koreansk karré', menu)
        self.assertIn('Nudelwok med halloumi', menu)
        self.assertIn('Pasta: Biff i pesto', menu)
        self.assertNotIn('Pannkakor', menu)
        with self.assertRaisesRegex(ValueError, 'aktuell vecka'):
            extract_star_bowling_menu(html.replace('vecka 49', 'vecka 48'), NOW)
        for day, name in enumerate(('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')):
            date = NOW + timedelta(days=day - 4)
            daily = html.replace('Fredag', name)
            self.assertTrue(extract_star_bowling_menu(daily, date).startswith(name))
            with self.assertRaisesRegex(ValueError, 'veckodag'):
                extract_star_bowling_menu(daily, date + timedelta(days=1))

    def test_star_bowling_does_not_reuse_yesterdays_menu(self):
        menu = dict(url='https://starbowling.se/lunch/', name='Star Bowling', menu='Tisdag vecka 50',
                    menu_week=50, menu_date='2026-12-08', scraped_at='2026-12-08 09:00')
        with patch.object(app, 'swedish_now', return_value=datetime(2026, 12, 8, 10)):
            self.assertTrue(app._menu_cache_usable(menu))
        with patch.object(app, 'swedish_now', return_value=datetime(2026, 12, 9, 10)):
            self.assertFalse(app._menu_cache_usable(menu))

    def test_sultan_menu_applies_shared_dishes_monday_to_thursday(self):
        text = """VECKANS LUNCH
Vecka: 49
2026-11-30
2026-12-03
Måndag till Torsdag
1-Kolgrillad Entrecote
Serveras med pommes och bearnaisesås.
2-Kolgrillad Lax
Serveras med ris.
Dricka, kaffe & kaka ingår.
Pris:155
2026-12-04
Fredag
1-Kolgrillad Mix
Serveras med ris och tzatziki.
Pris:155
"""
        menu = parse_sultan_menu(text, NOW)
        for day in ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag'):
            self.assertIn(f'{day} v.49\nKolgrillad Entrecote Serveras med pommes och bearnaisesås.', menu)
        self.assertIn('Fredag v.49\nKolgrillad Mix Serveras med ris och tzatziki.', menu)
        with self.assertRaisesRegex(ValueError, 'aktuell vecka'):
            parse_sultan_menu(text.replace('Vecka: 49', 'Vecka: 48'), NOW)

    def test_sultan_rejects_menus_from_another_datespan(self):
        text = """Vecka: 49
2026-11-23
2026-11-26
Måndag till Torsdag
1-Rätt
2026-11-27
Fredag
1-Rätt
"""
        with self.assertRaisesRegex(ValueError, 'aktuella datum'):
            parse_sultan_menu(text, NOW)

    def test_scraper_dispatches_direct_pages_without_following_irrelevant_links(self):
        cases = (
            (
                'https://www.storaholmssateri.se/kok-kafe',
                'Stora Holm Säteri',
                '<main><h2>VECKA 49, 30 november-4 december</h2>'
                '<h3>VECKANS SOPPA</h3><p>Rostad grönkålssoppa</p>'
                '<h3>DAGENS KÖTT</h3><p>Måndag: Gryta</p><p>Tisdag: Stroganoff</p>'
                '<p>Onsdag: Lasagne</p><p>Macktossda: Enchiladas</p>'
                '<p>Fredag: Pluma</p><p>MED RESERVATION FÖR ÄNDRING</p></main>',
                None,
                ('VECKANS SOPPA', 'Torsdag:'),
            ),
            (
                'https://starbowling.se/lunch/',
                'Star Bowling',
                '<main><h1>Fredag vecka 49</h1><h2>Kött</h2><p>Koreansk karré</p>'
                '<h2>Fisk</h2><p>Fiskgratäng</p><h2>Pasta</h2><p>Biff i pesto</p>'
                '<h2>Vegetariskt</h2><p>Nudelwok</p><h1>Varje vecka</h1></main>',
                None,
                ('Koreansk karré', 'Nudelwok'),
            ),
            (
                'https://www.sultangrill.se/lunch.html',
                'Sultan Grill',
                '<main><p>Veckans meny laddas…</p></main>',
                """VECKANS LUNCH
Vecka: 49
2026-11-30
2026-12-03
Måndag till Torsdag
1-Kolgrillad Entrecote
Serveras med pommes och bearnaisesås.
Dricka, kaffe & kaka ingår.
Pris:155
2026-12-04
Fredag
1-Kolgrillad Mix
Serveras med ris och tzatziki.
Pris:155
""".encode('utf-8'),
                ('Torsdag v.49', 'Fredag v.49'),
            ),
            (
                'https://www.malins-skafferi.se/lunch-35617798',
                'Malins Skafferi',
                '<main><a href="/catering/lunchsallader">Lunchsallader</a>'
                '<div class="h24_collection"><h2>Lunch v 49</h2>'
                '<h3>Måndag 30 november</h3><p>Stängt</p>'
                '<h3>Tisdag 1 december</h3><p>Stekt sejfilé med rödbetor och potatis</p>'
                '<h3>Onsdag 2 december</h3><p>Kycklinggryta med ris</p>'
                '<h3>Torsdag 3 december</h3><p>Fisk med potatis</p>'
                '<h3>Fredag 4 december</h3><p>Kött med potatis</p>'
                '<h3>Veckans vegetariska</h3><p>Gratinerad cannelloni</p>'
                '<h3>Skafferiets plocksalladsbuffe</h3></div></main>',
                None,
                ('Stekt sejfilé', 'Kycklinggryta'),
            ),
        )
        for url, name, html, menu_file, expected in cases:
            with self.subTest(name=name):
                responses = [Mock(text=html)]
                if menu_file is not None:
                    responses.append(Mock(content=menu_file))
                session = Mock()
                session.get.side_effect = responses
                with patch.object(app.requests, 'Session', return_value=session), patch.object(
                    app, 'swedish_now', return_value=NOW.replace(tzinfo=app.SWEDISH_TZ)
                ):
                    result = app._scrape_url_raw(url, name)
                self.assertTrue(result['success'], result)
                for phrase in expected:
                    self.assertIn(phrase, result['menu'])
                self.assertEqual(session.get.call_count, 2 if menu_file is not None else 1)


if __name__ == '__main__':
    unittest.main()
