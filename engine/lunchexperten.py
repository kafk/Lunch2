import os
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import requests

from .instagram_menu import _image_menu


PAGE_ID = '61568058688807'
PAGE_PATH = f'/p/Nya-Lunchexperten-{PAGE_ID}'
TASK_ID = 'KjEgqbqbW6bmkdkyI'
_WEEKDAYS = ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')


def is_source(url):
    p = urlsplit(url)
    return p.scheme == 'https' and p.netloc == 'www.facebook.com' and p.path.rstrip('/') == PAGE_PATH


def _is_page_post_url(post_url):
    p = urlsplit(post_url)
    if p.scheme != 'https' or p.netloc != 'www.facebook.com':
        return False
    if p.path == '/permalink.php':
        q = parse_qs(p.query)
        return q.get('id') == [PAGE_ID] and bool(q.get('story_fbid'))
    return p.path.startswith((f'/{PAGE_ID}/posts/', f'{PAGE_PATH}/posts/'))


def fetch_menu(url, name, now, session):
    base = dict(url=url, name=name, source='Apify Facebook image OCR',
                scraped_at=now.strftime('%Y-%m-%d %H:%M'))
    reasons = []
    try:
        token = os.environ.get('APIFY_API_TOKEN', '').strip()
        if not token:
            raise ValueError('Apify-token saknas')
        response = session.get(
            f'https://api.apify.com/v2/actor-tasks/{TASK_ID}/runs/last/dataset/items',
            headers={'Authorization': 'Bearer ' + token}, timeout=12, allow_redirects=False,
            params={'status': 'SUCCEEDED', 'clean': 'true', 'limit': 5},
        )
        if response.status_code != 200:
            raise ValueError(f'Apify dataset HTTP {response.status_code}')
        posts = response.json()
        if not isinstance(posts, list):
            raise ValueError('Ogiltigt Facebook-dataset')
        earliest = now.date() - timedelta(days=now.weekday() + 3)
        candidates = []
        latest_page_date = None
        for post in posts[:5]:
            if not isinstance(post, dict) or str(post.get('facebookId')) != PAGE_ID:
                continue
            post_url = post.get('url') or ''
            if not _is_page_post_url(post_url):
                continue
            try:
                published = datetime.fromisoformat((post.get('time') or '').replace('Z', '+00:00'))
            except ValueError:
                continue
            if not published.tzinfo or published > now:
                continue
            local_date = published.astimezone(now.tzinfo).date()
            if latest_page_date is None or local_date > latest_page_date:
                latest_page_date = local_date
            if local_date < earliest:
                continue
            for media in post.get('media') or []:
                if not isinstance(media, dict):
                    continue
                for field in ('photo_image', 'image'):
                    data = media.get(field)
                    if not isinstance(data, dict) or not isinstance(data.get('uri'), str):
                        continue
                    image = data['uri']
                    target = urlsplit(image)
                    if target.scheme == 'https' and re.fullmatch(r'[\w.-]+\.fbcdn\.net', target.netloc):
                        candidates.append((published, post_url, image))
                        break
        if not candidates:
            if latest_page_date is not None:
                reasons.append(f'Senaste Facebook-inlägg i Apify är från {latest_page_date.isoformat()}')
            else:
                reasons.append(f'Inga matchande bildinlägg i Apify ({len(posts)} poster)')
        seen = set()
        for _, post_url, image in sorted(candidates, key=lambda item: item[0], reverse=True):
            if image in seen:
                continue
            if len(seen) == 2:
                break
            seen.add(image)
            try:
                text = _image_menu(image, post_url, session, now, reasons)
            except (requests.RequestException, ValueError, KeyError, TypeError, IndexError) as error:
                reasons.append(f'Facebook image OCR: {type(error).__name__}')
                continue
            day_count = sum(1 for day in _WEEKDAYS if re.search(rf'(?m)^{day}\n[^\n]+', text)) if text else 0
            if day_count >= 2:
                year, week = now.isocalendar()[:2]
                return dict(base, success=True, menu=text, menu_source_url=post_url,
                            menu_year=year, menu_week=week)
            if text:
                reasons.append(f'Facebook OCR: bara {day_count} vardagar hittades')
    except requests.RequestException as error:
        reasons.append(type(error).__name__)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append(str(error) if isinstance(error, ValueError) and type(error) is ValueError
                       else type(error).__name__)
    return dict(base, success=False, menu='', error='; '.join(reasons) or 'Ingen verifierad Facebook-meny för aktuell vecka')
