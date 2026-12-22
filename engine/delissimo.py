import re
from io import BytesIO
from urllib.parse import urljoin, urlsplit, urlunsplit

from pypdf import PdfReader


HOME = 'https://delissimo.se/'
_UPLOAD_PDF_PATH = re.compile(r'/wp-content/uploads/\d{4}/\d{2}/[^/]+\.pdf', re.I)
_PDF_PATH = re.compile(
    r'/wp-content/uploads/\d{4}/\d{2}/(?:gamle(?:stan|staden)?)(?:[-_][^/]+)?\.pdf',
    re.I,
)
_WEEKDAYS = ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')
_DISH = re.compile(r'^(kött|fågel|kyckling|fisk|vegetariskt|pasta\b[^:]*|dessert)\s*:\s*(\S.*)', re.I)
_WEEK = re.compile(r'\b(?:vecka|week|v\.?)[ \t]*\d{1,2}\b', re.I)


def upload_pdf_url(href):
    """Accept any lunch PDF uploaded on Delissimo's own site."""
    parsed = urlsplit(urljoin(HOME, href))
    if (parsed.scheme in ('http', 'https')
            and parsed.netloc in ('delissimo.se', 'www.delissimo.se')
            and _UPLOAD_PDF_PATH.fullmatch(parsed.path)):
        return urlunsplit(('https', parsed.netloc, parsed.path, '', ''))
    return None


def gamlestaden_pdf_url(href):
    """Accept Gamlestaden lunch PDFs on Delissimo's own site, including numbered WordPress uploads."""
    url = upload_pdf_url(href)
    if url and _PDF_PATH.fullmatch(urlsplit(url).path):
        return url
    return None


def _join_row(items):
    ordered = sorted(items, key=lambda item: item[0])
    # Canva can repeat the page title at the last glyph of a weekday heading.
    glyph_positions = {x for x, text in ordered if len(text) == 1}
    ordered = [(x, text) for x, text in ordered
               if not (x in glyph_positions and text.strip().upper() == 'VECKANS LUNCH')]
    if all(len(text) == 1 for _, text in ordered):
        line = ''.join(text for _, text in ordered)
    else:
        line = ' '.join(text.strip() for _, text in ordered if text.strip())
    line = re.sub(r'\s+', ' ', line).strip()
    return re.sub(r'\s+:', ':', line)


def extract_layout_menu(content):
    """Read Delissimo's single-page weekday blocks in visual order."""
    pages = PdfReader(BytesIO(content)).pages
    if len(pages) != 1:
        return ''
    raw_rows = {}

    def collect(text, cm, tm, _font, _size):
        if not text or '\n' in text:
            return
        if abs(cm[1]) > 1e-3 or abs(cm[2]) > 1e-3:
            return
        if not text.strip() and text != ' ':
            return
        x, y = tm[4:6]
        page_y = cm[1] * x + cm[3] * y + cm[5]
        page_x = cm[0] * x + cm[2] * y + cm[4]
        raw_rows.setdefault(round(page_y), []).append((page_x, text))

    pages[0].extract_text(visitor_text=collect)
    headings = {}
    for ry, items in raw_rows.items():
        day = re.sub(r'\s+', '', _join_row(items)).capitalize()
        if day in _WEEKDAYS:
            if day in headings:
                return ''
            headings[day] = (ry, min(x for x, _ in items))
    if len(headings) != len(_WEEKDAYS):
        return ''
    direction = 1 if headings['Fredag'][0] > headings['Måndag'][0] else -1
    left_margin = min(x for _, x in headings.values()) - 1

    result = []
    seen = []
    has_dish = False
    has_entry = False
    dish_days = 0
    for ry, items in sorted(raw_rows.items(), key=lambda pair: direction * pair[0]):
        # Ignore the diagonal branding to the left of the weekday headings.
        visible = [(x, text) for x, text in items if x >= left_margin]
        if not visible:
            continue
        line = re.sub(r'^[•\-\*]\s*', '', _join_row(visible)).strip()
        if not line:
            continue
        collapsed = re.sub(r'\s+', '', line)
        day = collapsed.capitalize()
        if day in _WEEKDAYS:
            if seen and not has_entry:
                return ''
            seen.append(day)
            result.append(day)
            has_dish = False
            has_entry = False
        elif not seen:
            result.extend(match.group() for match in _WEEK.finditer(line))
        else:
            if collapsed.upper().startswith(('VECKANS', 'VIDSPECIALKOST')):
                break
            if dish := _DISH.match(line):
                if not has_dish:
                    dish_days += 1
                has_dish = True
                has_entry = True
                label, description = dish.groups()
                label = label.strip().capitalize()
                if label.startswith('Pasta '):
                    description = f'{label} – {description}'
                    label = 'Pasta'
                elif label == 'Fågel':
                    label = 'Kyckling'
                result.append(f'{label}: {description}')
            elif has_dish and ':' not in line and not line.isupper():
                result[-1] += ' ' + line
            elif not has_dish and len(line) >= 3:
                if has_entry:
                    result[-1] += ' ' + line
                else:
                    result.append(line)
                    has_entry = True
    if tuple(seen) != _WEEKDAYS or not has_entry or dish_days < 2:
        return ''
    return '\n'.join(result)
