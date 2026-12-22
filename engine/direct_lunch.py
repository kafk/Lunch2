import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from bs4 import BeautifulSoup


_WEEK = re.compile(r'Vecka\s*:\s*(\d{1,2})\b', re.IGNORECASE)
_DATE_LINE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_DISH_LINE = re.compile(r'^\s*\d+\s*[-.)]\s*(.+?)\s*$')
_DAYS = ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')
ALBATROSS_LUNCH = 'https://albatrossgolfkrog.se/lunch/'


def direct_lunch_site(url):
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https'):
        return None

    host = parsed.hostname.lower() if parsed.hostname else ''
    path = parsed.path.rstrip('/')
    if host in ('madeinchina.se', 'www.madeinchina.se') and path == '/lunch':
        return 'made-in-china'
    if ((host in ('albatrossgolfklubb.se', 'www.albatrossgolfklubb.se') and path == '/aeta')
            or (host in ('albatrossgolfkrog.se', 'www.albatrossgolfkrog.se') and path == '/lunch')):
        return 'albatross'
    if host in ('malins-skafferi.se', 'www.malins-skafferi.se') and path == '/lunch-35617798':
        return 'malins'
    if host in ('storaholmssateri.se', 'www.storaholmssateri.se') and path == '/kok-kafe':
        return 'stora-holm'
    if host in ('starbowling.se', 'www.starbowling.se') and path == '/lunch':
        return 'star-bowling'
    if host in ('sultangrill.se', 'www.sultangrill.se') and path == '/lunch.html':
        return 'sultan-grill'
    return None


def canonical_lunch_url(url):
    return ALBATROSS_LUNCH if direct_lunch_site(url) == 'albatross' else url


def extract_made_in_china(soup):
    def text(node, selector):
        element = node.select_one(selector)
        return ' '.join(element.stripped_strings) if element else ''

    dishes, sections = [], []
    for section in soup.select('main .sqs-block-menu .menu-section'):
        heading = text(section, '.menu-section-title')
        note = text(section, '.menu-section-description')
        rows = []
        for item in section.select('.menu-item'):
            title = text(item, '.menu-item-title')
            if not title:
                raise ValueError('Made In China: lunchrätt utan namn')
            description = text(item, '.menu-item-description')
            price = text(item, '.menu-item-price-top') or text(item, '.menu-item-price-bottom')
            price = re.sub(r'^¥?\s*(\d+(?:[,.]\d+)?)\s*(?:kr)?$', r'\1 kr', price, flags=re.I)
            dishes.append(dict(title=title, description=description, price=price,
                               section=heading, section_note=note))
            rows.append('\n'.join(filter(None, (' · '.join(filter(None, (title, price))), description))))
        if rows:
            sections.append('\n'.join(filter(None, (heading, note, *rows))))
    if not dishes:
        raise ValueError('Made In China: inga rätter i lunchsidans menyblock')
    return '\n\n'.join(sections), dishes


def extract_albatross_menu(html, now):
    """Read the krog's weekly lunch column, not the golf club's navigation."""
    week = now.isocalendar().week
    soup = BeautifulSoup(html, 'lxml')
    heading = next((h for h in soup.select('.lunch-menu h1, .lunch-menu h2, .lunch-menu h3')
                    if re.fullmatch(rf'Lunchmeny\s+v(?:ecka)?\.?\s*{week}', h.get_text(' ', strip=True), re.I)), None)
    if not heading:
        raise ValueError('Albatross: aktuell veckorubrik saknas')
    days, notes = {}, []
    in_note = False
    for node in heading.find_next_siblings():
        line = ' '.join(node.get_text(' ', strip=True).split())
        if not line:
            continue
        if node.name in ('h1', 'h2', 'h3') or re.match(r'I priset ingår|Lunchen serveras', line, re.I):
            break
        day = line.rstrip(':').capitalize()
        if day in _DAYS:
            if day in days:
                raise ValueError('Albatross: dubblerad veckodag')
            days[day] = []
        elif (line.casefold() == 'julbord' and list(days) == list(_DAYS)
              and (days['Fredag'] or line == 'JULBORD' and not all(days[d] for d in _DAYS[:-1]))):
            in_note = True
        elif in_note:
            notes.append(line)
        elif days:
            days[next(reversed(days))].append(re.sub(r':--+$', ':-', line))
    if tuple(days) != _DAYS or not any(days.values()):
        raise ValueError('Albatross: veckomenyn saknar dagar eller rätter')
    menu = '\n\n'.join('\n'.join([day, *(dishes or ['Ingen lunchmeny publicerad'])]) for day, dishes in days.items())
    note = ' '.join(notes)
    # The booking block can list earlier December sittings independently of this week's dishes.
    dates = re.match(r'^((?:\d{1,2}[ea]?\s*(?:,|samt|och)\s*)*\d{1,2}[ea]?)\s+december\s*[.:]', note, re.I)
    if dates and now.month == 12 and max(map(int, re.findall(r'\d+', dates[1]))) < now.day:
        return menu
    return menu + ('\n\nJulbord: ' + note if note else '')


def extract_malins_menu(html, now):
    week_number = now.isocalendar().week
    soup = BeautifulSoup(html, 'lxml')
    heading = next(
        (node for node in soup.find_all(['h1', 'h2', 'h3'])
         if re.fullmatch(r'Lunch\s+v\.?\s*\d{1,2}', node.get_text(' ', strip=True), re.I)),
        None,
    )
    match = re.fullmatch(r'Lunch\s+v\.?\s*(\d{1,2})', heading.get_text(' ', strip=True) if heading else '', re.I)
    if not match:
        raise ValueError('Malins Skafferis meny är inte märkt med aktuell vecka')

    section = heading.find_parent(class_='h24_collection')
    if not section:
        raise ValueError('Malins Skafferis aktuella veckomeny saknar innehållssektion')
    lines = [' '.join(line.split()) for line in section.get_text('\n', strip=True).splitlines()]
    lines = [line for line in lines if line]
    start = next((index for index, line in enumerate(lines) if line == heading.get_text(' ', strip=True)), None)
    end = next(
        (index for index in range((start or 0) + 1, len(lines))
         if lines[index].casefold().startswith(('skafferiets plocksalladsbuff', 'öppettider',
                                                'välkomna önskar', 'prenumerera på vår lunchmeny'))),
        len(lines),
    )
    if start is None:
        raise ValueError('Malins Skafferis aktuella veckomeny kunde inte avgränsas')
    menu = lines[start:end]
    if (int(match.group(1)) == week_number and len(menu) >= 2
            and re.match(r'^Vi har (?:nu )?stängt för jul', menu[1], re.I)):
        return '\n'.join(menu[:2])
    if not all(re.search(rf'(?im)^{day}\b', '\n'.join(menu)) for day in _DAYS):
        raise ValueError('Malins Skafferis meny saknar en eller flera vardagar')
    if int(match.group(1)) != week_number or not (
        end < len(lines) and lines[end].casefold().startswith('skafferiets plocksalladsbuff')
    ):
        months = ('januari', 'februari', 'mars', 'april', 'maj', 'juni', 'juli',
                  'augusti', 'september', 'oktober', 'november', 'december')
        monday = now.date() - timedelta(days=now.weekday())
        dates = [monday + timedelta(days=i) for i in range(5)]
        expected = [f'{day} {date.day} {months[date.month - 1]}'.casefold()
                    for day, date in zip(_DAYS, dates)]
        headings = [line.casefold() for line in menu if line.split()[0].capitalize() in _DAYS]
        if headings != expected:
            raise ValueError('Malins Skafferis meny är inte märkt med aktuell vecka')
        menu[0] = f'Lunch v {week_number}'
    return '\n'.join(menu)


def extract_stora_holm_menu(html, now):
    text = BeautifulSoup(html, 'lxml').get_text('\n', strip=True)
    heading = re.search(r'(?im)^\s*VECKA\s+(\d{1,2})\s*,[^\n]*', text)
    if not heading or int(heading.group(1)) != now.isocalendar().week:
        raise ValueError('Stora Holm Säteris meny är inte märkt med aktuell vecka')

    end = re.search(r'(?im)^\s*MED RESERVATION\b', text[heading.end():])
    if not end:
        raise ValueError('Stora Holm Säteris aktuella veckomeny saknar avslut')

    menu = text[heading.start():heading.end() + end.start()].strip()
    menu = re.sub(r'(?im)^Macktossda\s*:', 'Torsdag:', menu)
    service = re.search(r'(?im)^\s*Sallad,\s*smör\b', menu)
    if service:
        menu = menu[:service.start()].rstrip()
    closure = re.search(r'(?i)\b(JULSTÄNGT\s+(\d{1,2}/\d{1,2})\s*[-–]\s*(\d{1,2}/\d{1,2}))\s+DAGENS LUNCH\s*$',
                        text[:heading.start()])
    closed_dates = set()
    if closure:
        monday = now.date() - timedelta(days=now.weekday())
        # Only use a closure beginning in this menu week, including across New Year.
        for offset in range(5):
            start = monday + timedelta(days=offset)
            if f'{start.day}/{start.month}' == closure[2]:
                end_day, end_month = map(int, closure[3].split('/'))
                end_date = start.replace(year=start.year + (end_month < start.month), month=end_month, day=end_day)
                closed_dates = {i for i in range(offset, 5) if monday + timedelta(days=i) <= end_date}
    for i, day in enumerate(_DAYS):
        if not re.search(rf'(?im)^{re.escape(day)}\s*:', menu):
            if i in closed_dates:
                menu += f'\n{day}: {closure[1]}'
                continue
            raise ValueError(f'Stora Holm Säteris meny saknar {day.lower()}')
    return menu


def extract_star_bowling_menu(html, now):
    text = BeautifulSoup(html, 'lxml').get_text('\n', strip=True)
    lines = [' '.join(line.split()) for line in text.splitlines()]
    day_heading = re.compile(r'(' + '|'.join(_DAYS) + r')\s+vecka\s+(\d{1,2})', re.I)
    start = next(
        (index for index, line in enumerate(lines)
         if day_heading.fullmatch(line)),
        None,
    )
    if start is None:
        raise ValueError('Star Bowling saknar en daterad dagsmeny')
    heading = day_heading.fullmatch(lines[start])
    if int(heading.group(2)) != now.isocalendar().week:
        raise ValueError('Star Bowlings meny är inte märkt med aktuell vecka')
    if now.weekday() >= len(_DAYS) or heading.group(1).casefold() != _DAYS[now.weekday()].casefold():
        raise ValueError('Star Bowlings meny gäller inte dagens veckodag')

    end = next((index for index in range(start + 1, len(lines))
                if lines[index].casefold() == 'varje vecka'), len(lines))
    menu_lines = [line for line in lines[start:end] if line]
    if len(menu_lines) == 2 and re.fullmatch(r'Idag serverar vi\b[^.!?]*\bjulbord\w*[.!]?', menu_lines[1], re.I):
        return '\n'.join(menu_lines)
    category_names = {
        'kött': 'Kött',
        'fisk': 'Fisk',
        'pasta': 'Pasta',
        'vegetariskt': 'Vegetariskt',
    }
    categories = {line.casefold() for line in menu_lines}
    if not category_names.keys() <= categories:
        raise ValueError('Star Bowlings dagsmeny saknar en eller flera rättskategorier')

    categorized_lines = []
    category = None
    for line in menu_lines:
        if line.casefold() in category_names:
            category = category_names[line.casefold()]
            categorized_lines.append(line)
        elif category:
            categorized_lines.append(f'{category}: {line}')
        else:
            categorized_lines.append(line)
    return '\n'.join(categorized_lines)


def parse_sultan_menu(text, now):
    lines = [line.strip() for line in text.lstrip('\ufeff').replace('\r\n', '\n').splitlines()]
    week_line = next((line for line in lines if line.casefold().startswith('vecka:')), '')
    week_match = _WEEK.fullmatch(week_line)
    current_week = now.isocalendar().week
    if not week_match or int(week_match.group(1)) != current_week:
        raise ValueError('Sultan Grills meny är inte märkt med aktuell vecka')

    dates = []
    for index, line in enumerate(lines):
        if _DATE_LINE.fullmatch(line):
            try:
                dates.append((index, datetime.strptime(line, '%Y-%m-%d').date()))
            except ValueError as error:
                raise ValueError('Sultan Grills meny innehåller ett ogiltigt datum') from error

    monday = now.date() - timedelta(days=now.weekday())
    thursday = monday + timedelta(days=3)
    friday = monday + timedelta(days=4)
    groups = []
    for index, line in enumerate(lines):
        label = line.casefold()
        if label not in ('måndag till torsdag', 'fredag'):
            continue
        previous_dates = [(date_index, day) for date_index, day in dates if date_index < index]
        if label == 'måndag till torsdag':
            if len(previous_dates) < 2 or previous_dates[-2][1] != monday or previous_dates[-1][1] != thursday:
                raise ValueError('Sultan Grills vardagsmeny har inte aktuella datum')
            day_names = _DAYS[:4]
        else:
            if not previous_dates or previous_dates[-1][1] != friday:
                raise ValueError('Sultan Grills fredagsmeny har inte aktuellt datum')
            day_names = (_DAYS[4],)

        next_date = next((date_index for date_index, _ in dates if date_index > index), len(lines))
        dishes = _extract_numbered_dishes(lines[index + 1:next_date])
        if not dishes:
            raise ValueError(f'Sultan Grills meny saknar rätter för {day_names[0].lower()}')
        groups.append((day_names, dishes))

    if len(groups) != 2 or groups[0][0] != _DAYS[:4] or groups[1][0] != (_DAYS[4],):
        raise ValueError('Sultan Grills meny saknar vardags- eller fredagsmenyn')

    menu = []
    for day_names, dishes in groups:
        for day in day_names:
            menu.append(f'{day} v.{current_week}')
            menu.extend(dishes)
    return '\n'.join(menu)


def _extract_numbered_dishes(lines):
    dishes = []
    for line in lines:
        if line.casefold().startswith(('dricka', 'pris:')):
            break
        match = _DISH_LINE.match(line)
        if match:
            dishes.append(match.group(1))
        elif line and dishes:
            dishes[-1] += ' ' + line
    return dishes
