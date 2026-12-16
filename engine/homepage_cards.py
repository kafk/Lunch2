"""First-paint cards use the browser's renderer, without a DOM or network access."""
from functools import lru_cache

import quickjs
from flask import render_template


@lru_cache(maxsize=4)
def render_cards(payload, weekday):
    js = quickjs.Context()
    js.set_memory_limit(32 * 1024 * 1024)
    js.set_max_stack_size(1024 * 1024)
    js.set_time_limit(2)
    js.set('renderDay', weekday)
    js.eval("""
        const currentLang = 'sv', isFavorite = () => false, menuWeekday = () => renderDay;
        const I18N = {sv: {noMenu:'Ingen meny tillgänglig', noTodayMenu:'Ingen meny för idag tillgänglig'}};
        const profileLinks = new Map(), restaurantAreas = new Map();
    """)
    for template in ('menu_days.js', 'menu_raw.js', 'menu_format.js', 'menu_card.js'):
        js.eval(render_template(template))
    js.set('entries', js.parse_json(payload))
    return js.eval("""
        entries.map(({menu, initial, path, area}) => {
            profileLinks.set(menu.name, path);
            restaurantAreas.set(menu.name, area);
            return cardHtml(menu, menu, initial);
        }).join('')
    """)
