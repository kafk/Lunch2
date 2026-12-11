from bs4 import BeautifulSoup

from app import extract_mr_tomato_dishes, enrich_menu_languages, _menu_cache_usable


def test_lunch_titles_and_optional_descriptions_stay_together():
    def dish(title, desc=''):
        return (f'<div class="elementor-image-box-content"><h3 class="elementor-image-box-title">{title}</h3>'
                f'<div class="wi-menu-ingredients">{desc}</div></div>')

    html = '<div class="elementor-shortcode">' + dish('Risotto Venezia', 'Risotto med oxfilé.') + dish('Pizza') + '</div>' + dish('À la carte')
    dishes = extract_mr_tomato_dishes(BeautifulSoup(html, 'html.parser'))
    assert dishes == [{'title': 'Risotto Venezia', 'description': 'Risotto med oxfilé.'},
                      {'title': 'Pizza', 'description': ''}]
    text = 'Risotto Venezia\nRisotto med oxfilé.\n\nPizza'
    menu = enrich_menu_languages(dict(menu=text, lunch_dishes=dishes, success=True))
    assert menu['menu_sv'] == text
    assert not _menu_cache_usable(dict(url='https://mistertomato.se/', menu='Vegetariskt: Risotto Venezia'))
