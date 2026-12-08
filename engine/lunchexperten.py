import os
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import requests

from .instagram_menu import _image_menu


PAGE_ID = '61568058688807'
PAGE_PATH = f'/p/Nya-Lunchexperten-{PAGE_ID}'
TASK_ID = 'KjEgqbqbW6bmkdkyI'


def is_source(url):
    p = urlsplit(url)
    return p.scheme == 'https' and p.netloc == 'www.facebook.com' and p.path.rstrip('/') == PAGE_PATH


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
        earliest = now.date() - timedelta(days=now.weekday() + 1)
        candidates = []
        for post in posts[:5]:
            if not isinstance(post, dict) or str(post.get('facebookId')) != PAGE_ID:
                continue
            post_url = post.get('url') or ''
            p = urlsplit(post_url)
            if not (p.scheme == 'https' and p.netloc == 'www.facebook.com'
                    and p.path == '/permalink.php' and parse_qs(p.query).get('id') == [PAGE_ID]
                    and parse_qs(p.query).get('story_fbid')):
                continue
            try:
                published = datetime.fromisoformat((post.get('time') or '').replace('Z', '+00:00'))
            except ValueError:
                continue
            if (not published.tzinfo or published > now or published.astimezone(now.tzinfo).date() < earliest
                    or not re.search(r'meny|veckans\s+lunch', post.get('text') or '', re.I)):
                continue
            for media in post.get('media') or []:
                if not isinstance(media, dict):
                    continue
                image = (media.get('photo_image') or {}).get('uri') or ''
                target = urlsplit(image)
                if target.scheme == 'https' and re.fullmatch(r'[\w.-]+\.fbcdn\.net', target.netloc):
                    candidates.append((published, post_url, image))
        for _, post_url, image in sorted(candidates, reverse=True)[:2]:
            text = _image_menu(image, post_url, session, now, reasons)
            if text and all(re.search(rf'(?m)^{day}\n[^\n]+', text) for day in
                            ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag')):
                year, week = now.isocalendar()[:2]
                return dict(base, success=True, menu=text, menu_source_url=post_url,
                            menu_year=year, menu_week=week)
    except requests.RequestException as error:
        reasons.append(type(error).__name__)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append(str(error) if isinstance(error, ValueError) and type(error) is ValueError
                       else type(error).__name__)
    return dict(base, success=False, menu='', error='; '.join(reasons) or 'Ingen verifierad Facebook-meny för aktuell vecka')
