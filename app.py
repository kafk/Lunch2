from flask import Flask, render_template, request, jsonify, session, redirect, url_for, abort, Response
from xml.etree import ElementTree as ET
import requests
from bs4 import BeautifulSoup
import json
import os
import re
import time
import threading
import contextvars
import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
import base64
from urllib.parse import urljoin, urlsplit
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from engine import barrique, saras
from engine.direct_lunch import (
    direct_lunch_site, extract_made_in_china, extract_malins_menu, extract_stora_holm_menu, extract_star_bowling_menu,
    parse_sultan_menu, ALBATROSS_LUNCH, canonical_lunch_url, extract_albatross_menu,
)
from engine.delissimo import (
    HOME as DELISSIMO_HOME, extract_layout_menu, gamlestaden_pdf_url,
    upload_pdf_url as delissimo_upload_pdf_url,
)
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

# Svensk tidszon
SWEDISH_TZ = ZoneInfo('Europe/Stockholm')

def swedish_now():
    """Returnera aktuell tid i svensk tidszon."""
    return datetime.now(SWEDISH_TZ)

# Firebase imports
try:
    import firebase_admin
    from firebase_admin import credentials, firestore
    from google.api_core.exceptions import AlreadyExists, GoogleAPICallError
    from google.cloud.firestore_v1.base_query import FieldFilter
    FIREBASE_AVAILABLE = True
except ImportError:
    FIREBASE_AVAILABLE = False

# Import modular engine
try:
    from engine.pipeline import scrape_restaurant
    from engine.models import WeeklyMenuResult, DayMenu, MenuItem
    from engine.normalizer import normalize_text_to_days
    from engine.validator import validate_menu_result
    ENGINE_AVAILABLE = True
except ImportError:
    ENGINE_AVAILABLE = False

try:
    from engine.translation import translate_culinary_text, detect_language
    TRANSLATION_AVAILABLE = True
except ImportError:
    TRANSLATION_AVAILABLE = False
    def translate_culinary_text(t): return t or ''
    def detect_language(t): return 'sv'

try:
    from engine.classifier import classifier
    CLASSIFIER_AVAILABLE = True
except ImportError:
    CLASSIFIER_AVAILABLE = False
    classifier = None

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'lunch-monitor-secret-key-2026')

ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', '0126')

VERSION = '4.10'
BUILD_ID = os.environ.get('VERCEL_GIT_COMMIT_SHA') or VERSION
app.jinja_env.globals['build_id'] = BUILD_ID
URLS_FILE = 'urls.json'
RESTAURANTS_CONFIG_FILE = os.path.join('config', 'restaurants.json')
with open(os.path.join(os.path.dirname(__file__), 'config', 'restaurant_profiles.json'), encoding='utf-8') as _profiles_file:
    RESTAURANT_PROFILES = json.load(_profiles_file)
COLLECTION_NAME = 'restaurants'
STAGING_FILE = 'staging.json'
VERSIONS_FILE = 'versions.json'

# Firebase initialization
db = None

def init_firebase():
    """Initialize Firebase if credentials are available."""
    global db

    if not FIREBASE_AVAILABLE:
        print("Firebase Admin SDK not installed, using local JSON file")
        return False

    # Check for Firebase credentials
    firebase_creds = os.environ.get('FIREBASE_CREDENTIALS')
    firebase_project = os.environ.get('FIREBASE_PROJECT_ID')

    if firebase_creds:
        try:
            # Parse JSON credentials from environment variable
            cred_dict = json.loads(firebase_creds)
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
            db = firestore.client()
            print("Firebase initialized from FIREBASE_CREDENTIALS env var")
            return True
        except Exception as e:
            print(f"Failed to initialize Firebase from env var: {e}")

    # Try using default credentials (for local development with gcloud CLI)
    if firebase_project:
        try:
            firebase_admin.initialize_app(options={'projectId': firebase_project})
            db = firestore.client()
            print(f"Firebase initialized with project: {firebase_project}")
            return True
        except Exception as e:
            print(f"Failed to initialize Firebase with project ID: {e}")

    # Try loading from local service account file
    service_account_path = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS', 'serviceAccountKey.json')
    if os.path.exists(service_account_path):
        try:
            cred = credentials.Certificate(service_account_path)
            firebase_admin.initialize_app(cred)
            db = firestore.client()
            print(f"Firebase initialized from {service_account_path}")
            return True
        except Exception as e:
            print(f"Failed to initialize Firebase from file: {e}")

    print("No Firebase credentials found, using local JSON file")
    return False

# Initialize Firebase on startup
firebase_enabled = init_firebase()

def _restaurant_display_name(name):
    if name == 'AE - Nordic Test Lab':
        return 'AE - Nordic Taste Lab'
    if name == 'Delissimo':
        return 'Delissimo Gamlestan'
    return name


def load_urls():
    """Ladda sparade URL:er från Firebase eller lokal fil."""
    if db:
        try:
            docs = db.collection(COLLECTION_NAME).order_by('created_at').stream()
            urls = []
            for doc in docs:
                data = doc.to_dict()
                urls.append({
                    'url': canonical_lunch_url(data.get('url', '')),
                    'name': _restaurant_display_name(data.get('name', '')),
                    'enabled': data.get('enabled', True),  # Default enabled
                    'id': doc.id
                })
            if urls:
                return urls
            # If Firestore is empty, try to load from JSON and migrate
            if os.path.exists(URLS_FILE):
                with open(URLS_FILE, 'r', encoding='utf-8') as f:
                    local_urls = json.load(f)
                    if local_urls:
                        # Migrate to Firestore - check for duplicates
                        migrated = []
                        for url_data in local_urls:
                            # Check if URL already exists
                            existing = db.collection(COLLECTION_NAME).where('url', '==', url_data['url']).limit(1).get()
                            if not list(existing):
                                doc_ref = db.collection(COLLECTION_NAME).add({
                                    'url': url_data['url'],
                                    'name': url_data['name'],
                                    'enabled': url_data.get('enabled', True),
                                    'created_at': firestore.SERVER_TIMESTAMP
                                })
                                migrated.append(url_data)
                        if migrated:
                            print(f"Migrated {len(migrated)} URLs to Firestore")
                        # Re-fetch to get proper IDs
                        return load_urls()
            return []
        except Exception as e:
            print(f"Firebase error, falling back to local file: {e}")

    # Fallback to local JSON file
    if os.path.exists(URLS_FILE):
        with open(URLS_FILE, 'r', encoding='utf-8') as f:
            urls = json.load(f)
            # Ensure enabled field exists
            for url in urls:
                url['url'] = canonical_lunch_url(url['url'])
                url['name'] = _restaurant_display_name(url.get('name', ''))
                if 'enabled' not in url:
                    url['enabled'] = True
            return urls
    return []

def save_urls(urls):
    """Spara URL:er till Firebase eller lokal fil."""
    if db:
        try:
            # Clear existing and add new (for full sync)
            # Note: This is called after individual add/delete, so we skip full sync
            return True
        except Exception as e:
            print(f"Firebase save error: {e}")

    # Fallback to local JSON file
    with open(URLS_FILE, 'w', encoding='utf-8') as f:
        json.dump(urls, f, ensure_ascii=False, indent=2)

def add_url_to_db(url, name, enabled=True):
    """Lägg till en URL i databasen."""
    if db:
        try:
            doc_ref = db.collection(COLLECTION_NAME).add({
                'url': url,
                'name': name,
                'enabled': enabled,
                'created_at': firestore.SERVER_TIMESTAMP
            })
            return True
        except Exception as e:
            print(f"Firebase add error: {e}")
    return False

def toggle_url_enabled(index):
    """Växla enabled-status för en URL."""
    urls = load_urls()
    if 0 <= index < len(urls):
        current_enabled = urls[index].get('enabled', True)
        new_enabled = not current_enabled

        if db and 'id' in urls[index]:
            try:
                db.collection(COLLECTION_NAME).document(urls[index]['id']).update({
                    'enabled': new_enabled
                })
                return new_enabled
            except Exception as e:
                print(f"Firebase toggle error: {e}")
        else:
            # Local JSON
            urls[index]['enabled'] = new_enabled
            save_urls(urls)
            return new_enabled
    return None

def delete_url_from_db(index):
    """Ta bort en URL från databasen."""
    if db:
        try:
            urls = load_urls()
            if 0 <= index < len(urls) and 'id' in urls[index]:
                db.collection(COLLECTION_NAME).document(urls[index]['id']).delete()
                return True
        except Exception as e:
            print(f"Firebase delete error: {e}")
    return False

def get_storage_info():
    """Returnera information om lagring."""
    return {
        'firebase_enabled': db is not None,
        'storage_type': 'Firebase Firestore' if db else 'Local JSON'
    }

def get_restaurant_info(url):
    """Hämta kontakt- och öppettidsuppgifter från restaurangens webbplats."""
    response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    info = {'opening_hours': [], 'phone': '', 'email': '', 'address': ''}

    for script in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(script.string or script.get_text())
        except (TypeError, json.JSONDecodeError):
            continue
        entries = data if isinstance(data, list) else data.get('@graph', [data]) if isinstance(data, dict) else []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            hours = entry.get('openingHours') or entry.get('openingHoursSpecification')
            if isinstance(hours, list):
                for item in hours:
                    if isinstance(item, str):
                        info['opening_hours'].append(item)
                    elif isinstance(item, dict):
                        days = item.get('dayOfWeek', [])
                        days = ', '.join(days) if isinstance(days, list) else days
                        opens = item.get('opens', '')
                        closes = item.get('closes', '')
                        info['opening_hours'].append(f'{days}: {opens}-{closes}'.strip(': -'))
            elif isinstance(hours, str):
                info['opening_hours'].append(hours)
            info['phone'] = info['phone'] or entry.get('telephone', '')
            info['email'] = info['email'] or entry.get('email', '')
            address = entry.get('address')
            if isinstance(address, dict):
                info['address'] = info['address'] or ', '.join(
                    value for value in [address.get('streetAddress'), address.get('postalCode'), address.get('addressLocality')] if value
                )
            elif isinstance(address, str):
                info['address'] = info['address'] or address

    if not info['opening_hours']:
        text = soup.get_text(' ', strip=True)
        match = re.search(r'(?:Öppettider|Öppet)\s*:?\s*(.{0,300}?)(?=Kontakt|Telefon|Adress|$)', text, re.IGNORECASE)
        if match:
            info['opening_hours'] = [re.sub(r'\s+', ' ', match.group(1)).strip(' .,:')]

    info['opening_hours'] = list(dict.fromkeys(hour for hour in info['opening_hours'] if hour))
    return info

def get_cached_menus(allow_previous=False):
    """Hämta cachade menyer om de är från idag."""
    today = swedish_now().strftime('%Y-%m-%d')

    if db:
        try:
            cache_doc = db.collection('menu_cache').document('daily').get()
            if cache_doc.exists:
                data = cache_doc.to_dict()
                if data.get('date') == today or allow_previous:
                    return {
                        'menus': data.get('menus', []),
                        'updated_at': data.get('updated_at')
                    }
        except Exception as e:
            print(f"Cache read error: {e}")
    return None

def save_menus_to_cache(menus):
    """Spara menyer till cache."""
    today = swedish_now().strftime('%Y-%m-%d')

    if db:
        try:
            db.collection('menu_cache').document('daily').set({
                'date': today,
                'menus': menus,
                'updated_at': swedish_now().isoformat()
            })
        except Exception as e:
            print(f"Cache write error: {e}")

def format_menu_text(text):
    """Formatera menytext för bättre läsbarhet."""
    # Ta bort rader med URL:er
    lines = text.split('\n')
    lines = [line for line in lines if not re.match(r'^\s*https?://', line.strip())]
    text = '\n'.join(lines)

    # Ta bort markdown-formatering: __Tisdag__ → Tisdag, _________ → (borttaget)
    text = re.sub(r'_{2,}([A-Za-zÅÄÖåäö][^_\n]*)_{2,}', r'\1', text)
    text = re.sub(r'^_{3,}\s*$', '', text, flags=re.MULTILINE)

    # Ta bort sidtitlar i början (t.ex. "Lunch | Restaurant Name")
    text = re.sub(r'^[^\n]*\s*[\|–-]\s*[^\n]*$\n?', '', text, count=1)

    # Ta bort vanligt header-skräp
    header_trash = [
        'Skip to content', 'Main Menu', 'Toggle Navigation',
        'Hoppa till innehåll', 'Huvudmeny', 'Primary Navigation',
        'Select Language', 'if IE', 'endif'
    ]
    for trash in header_trash:
        text = re.sub(rf'^.*{re.escape(trash)}.*\n?', '', text, flags=re.IGNORECASE | re.MULTILINE)

    # Ta bort IE conditional comments och liknande skräp
    text = re.sub(r'<?\!?\[?if\s*IE\]?>?', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<?\!?\[?endif\]?>?', '', text, flags=re.IGNORECASE)
    text = re.sub(r'!\[if IE\]>', '', text)

    # Ta bort språkval-rader (flexibelt för att fånga varianter)
    languages = ['Arabic', 'Chinese.*', 'Dutch', 'English', 'French', 'German',
                 'Italian', 'Portuguese', 'Russian', 'Spanish', 'Swedish']
    for lang in languages:
        text = re.sub(rf'^\s*{lang}\s*$\n?', '', text, flags=re.MULTILINE | re.IGNORECASE)

    # Ta bort rader med telefonnummer och footer med ||
    text = re.sub(r'^.*\|\|.*\d{2,3}[\s-]?\d{2,3}[\s-]?\d{2,4}.*$\n?', '', text, flags=re.MULTILINE)
    text = re.sub(r'^.*\|\|\s*$\n?', '', text, flags=re.MULTILINE)  # Rader som slutar med ||

    # Roots/Wix: ta bort "top of page"-rader och Wix-navigationsraden
    text = re.sub(r'^.*top of page.*$\n?', '', text, flags=re.IGNORECASE | re.MULTILINE)

    # Roots: om "Luncha på Roots" hittas, klipp direkt till den rubriken
    # Det är den dagliga lunchmenyn – allt före (inkl. Affärslunch) kan ignoreras
    luncha_match = re.search(r'Luncha\s+på\s+Roots', text, re.IGNORECASE)
    if luncha_match:
        text = text[luncha_match.start():]

    # Roots: ta bort Affärslunch-sektionen (business lunch med FÖRRÄTTER/VARMRÄTTER/DESSERT)
    # Tre fall:
    #   1. Affärslunch BEFORE dagsmeny → klipp till första veckodagen efter Affärslunch
    #   2. Affärslunch AFTER dagsmeny  → trunkera texten vid Affärslunch
    #   3. Inga veckodagar alls        → töm texten (ingen daglig meny)
    affars_match = re.search(r'Affärslunch', text, re.IGNORECASE)
    if affars_match:
        weekday_before = re.search(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b',
                                   text[:affars_match.start()], re.IGNORECASE)
        weekday_after = re.search(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b',
                                  text[affars_match.end():], re.IGNORECASE)
        if weekday_after and not weekday_before:
            # Affärslunch comes before daily menu
            text = text[affars_match.end() + weekday_after.start():]
        elif weekday_before:
            # Affärslunch comes after daily menu – cut it off
            text = text[:affars_match.start()]
        else:
            # No weekdays at all – no daily menu available
            text = ''

    # Roots/Wix: ta bort ALPHA-rumsbeskrivningar
    # Klipp bara om det finns en veckodag FÖRE ALPHA (menyn är innan rumsbeskrivningarna).
    # Om ALPHA kommer innan veckodagarna är det troligen navigation – ignorera.
    alpha_match = re.search(r'\bALPHA\b', text, re.IGNORECASE)
    if alpha_match:
        weekday_before_alpha = re.search(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b',
                                         text[:alpha_match.start()], re.IGNORECASE)
        if weekday_before_alpha:
            text = text[:alpha_match.start()]

    # VIKTIG: Klipp bort allt FÖRE första veckodagen INNAN footer-filtrering
    # Detta säkerställer att navigation inte triggar footer-markörer
    first_weekday_early = re.search(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', text, re.IGNORECASE)
    if first_weekday_early:
        weekday_count = len(re.findall(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', text, re.IGNORECASE))
        if weekday_count >= 2:
            text = text[first_weekday_early.start():]

    # Klipp bort footer-innehåll efter dessa nyckelord
    # Men bara om de hittas efter minst 100 tecken (så vi inte klipper för tidigt)
    footer_markers = [
        # Beställning och leverans
        'Bordsbokning', 'Hemkörning', 'Avhämtning',
        'Foodora', 'Hungrig.se', 'Uber Eats', 'Wolt', 'Just Eat',

        # Kontakt och adress
        'Kontakta oss', 'Öppettider:', 'Vägbeskrivning',
        'Hitta till oss', 'Hitta hit', 'Besöksadress', 'Postadress',

        # Copyright och juridiskt
        'Copyright', '©', 'Alla rättigheter', 'Integritetspolicy',
        'Privacy Policy', 'Cookie', 'Användarvillkor', 'Villkor',
        'Så behandlar vi dina personuppgifter',

        # Webbplats och teknik
        'Tema av', 'Theme by', 'Colorlib', 'drivs med', 'WordPress',
        'Webbdesign', 'Web design', 'Argonova', 'Powered by',
        'Till toppen', 'Back to top',

        # E-postadresser
        'catering@', '@bistrot', '@gmail', '@hotmail', 'info@',
        'volvo@spirafood', 'volvo@',

        # Spirafood-specifikt
        'Delivery/info', 'Ordering routines', 'Step 1', 'Step 2',
        'Contact person', 'EBD data', 'Parma ID', 'placing PO',
        'purchase order', 'delivery/pick up', 'Amount of guests',
        'special diets', 'SPIRA answers', 'Spira food',
        'All prices ex vat', 'ex vat', 'exkl moms',
        'BOKA DIN AFFÄRS', 'STUDENTFEST', 'JULBORD',
        'Gropegårdsgatan',

        # Övrigt
        'Add Your Heading', 'Lorem ipsum', 'Fina Råvaror',
        'Kville Saluhall', 'Gustaf Dalénsgatan', 'Dagens Lunch V.',

        # Divan och liknande footers
        'INKL :', 'Med reservation för eventuella förändringar',
        'OBS! Med reservation',
    ]

    # "Adress" som egen rad (inte som del av annat ord)
    adress_match = re.search(r'\n\s*Adress\s*\n', text, re.IGNORECASE)
    if adress_match and adress_match.start() > 100:
        text = text[:adress_match.start()]

    for marker in footer_markers:
        # Case-insensitive sökning
        pattern = re.compile(re.escape(marker), re.IGNORECASE)
        match = pattern.search(text)
        if match and match.start() > 100:  # Bara klipp om vi har minst 100 tecken före
            text = text[:match.start()]

    # Ta bort "LUNCHMENY V12 11.00 – 15.00"-liknande rader (Divan-stil header)
    # Hanterar även varianter med mellanslag: "LUNCH MENY", "LUNCH MEN Y" osv.
    text = re.sub(r'LUNCH\s*MEN\s*[YU]?\s*V\d+[^\n]*', '', text, flags=re.IGNORECASE)

    # Ta bort parentesblock som innehåller tidsinfo, t.ex. "(FREDAG LUNCH 11.00 – 13.00 V12)"
    # [^)] matchar även radbrytningar, så flerradiga parentesblock hanteras
    text = re.sub(r'\([^)]*\d{1,2}[.:]\d{2}[^)]*\)', '', text)

    # Ta bort ensamma tidsrader som "11.00 – 15.00" (generella öppettider)
    text = re.sub(r'^\d{1,2}[.:]\d{2}\s*[–\-]\s*\d{1,2}[.:]\d{2}\s*$\n?', '', text, flags=re.MULTILINE)

    # Ta bort öppettidssegment som "Lördag | 12:00 - 22:00" eller "Måndag - Torsdag | 11:00 - 21:00"
    # Matchar varje enskilt segment så att flera på samma rad alla tas bort.
    # Inkluderar "Såndag" (stavningsvariant av Söndag som förekommer på vissa sidor).
    _days = r'(?:Måndag|Tisdag|Onsdag|Torsdag|Fredag|Lördag|Söndag|Såndag)'
    text = re.sub(
        rf'{_days}(?:\s*[-–]\s*{_days})?\s*\|\s*\d{{1,2}}[.:]\d{{2}}(?:\s*[-–]\s*\d{{1,2}}[.:]\d{{2}})?\s*',
        '', text, flags=re.IGNORECASE
    )


    # Ta bort Wix-navigationsrader (t.ex. "Use tab to navigate through the menu items.")
    text = re.sub(r'^.*Use tab to navigate through the menu items.*$\n?', '', text, flags=re.IGNORECASE | re.MULTILINE)

    # Ta bort rader som bara innehåller ensam parentes
    text = re.sub(r'^\s*[()]\s*$\n?', '', text, flags=re.MULTILINE)

    # Ta bort vanliga navigationsord (hela rader som bara innehåller dessa)
    nav_words = [
        'MENY', 'MENU', 'EVENTS', 'EVENT', 'CATERING', 'GALLERI', 'GALLERY',
        'BOKA BORD', 'BOOK', 'BOOKING', 'OM OSS', 'ABOUT', 'ABOUT US',
        'KONTAKT', 'CONTACT', 'HEM', 'HOME', 'NYHETER', 'NEWS',
        'ÖPPETTIDER', 'HITTA HIT', 'FIND US', 'PRESENTKORT', 'GIFT CARD',
        'LUNCH', 'LUNCHMENY', 'THE GRILL', 'INSTAGRAM', 'FACEBOOK', 'FÖLJ OSS',
        'ITALIAN CUISINE', 'PIZZA & PASTA', 'VÄLKOMMEN', 'DAGENS LUNCH',
        'BOKNING', 'FOODORA', '<', '>', 'SÖK', 'WEBBPLATSSÖK', 'SÖK EFTER:',
        # Volvo/Spirafood navigation
        'VOLVO LUNCH CATERING', 'VOLVO CATERING', 'VOLVO SALAD OF THE WEEK',
        'VOLVO CATERING BREAKFAST/FIKA', 'VOLVO CATERING LUNCH / MEATING',
        'VOLVO CATERING LUNCH/MEETING', 'TEAM SPIRA', 'HÅLLBARHET',
        'GRAND CENTRAL LUNCHMENY', 'CATERING GRAND CENTRAL BY SPIRA',
        'VILLKOR', 'MAKE YOUR CHOICE,',
        # Sociala medier och andra nav-länkar
        'EVENTKALENDER', 'STREETFOOD MARKET',
        'LINK TO FACEBOOK', 'LINK TO INSTAGRAM', 'LINK TO TWITTER',
        'LINK TO LINKEDIN', 'LINK TO YOUTUBE',
        # Roots/Wix navigation items
        'POKE BOWLS', 'SMÖRGÅSAR', 'WRAPS', 'MINGEL', 'TALLRIK',
        'ROOTS HOMEMADE SWEETS', 'FIKABRÖD & FRUKT', 'DRYCK', 'OFFERT',
        'HOME BY ROOTS', 'HUR MAN BETALAR', 'AFFÄRS', 'SALLADER',
    ]

    lines = text.split('\n')
    filtered_lines = []
    for line in lines:
        stripped = line.strip().upper()
        # Behåll raden om den inte är ett ensamt navigationsord
        if stripped not in nav_words:
            filtered_lines.append(line)
    text = '\n'.join(filtered_lines)

    # Om vi hittar "Meny vecka X" - klipp bort allt innan (tar bort nav-skräp)
    menu_week_match = re.search(r'(Meny vecka \d+)', text, re.IGNORECASE)
    if menu_week_match:
        text = text[menu_week_match.start():]

    # Om texten innehåller veckodagar, klipp bort allt innan första veckodagen
    # Detta tar bort navigation/header-menyer som "lunchmeny", "volvo catering" etc.
    first_weekday_match = re.search(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', text, re.IGNORECASE)
    if first_weekday_match:
        # Kolla att det finns minst 2 veckodagar (det är en veckomeny)
        weekday_count = len(re.findall(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', text, re.IGNORECASE))
        if weekday_count >= 2:
            text = text[first_weekday_match.start():]

    # Veckodagar - lägg till radbrytning före (versaler)
    weekdays = ['MÅNDAG', 'TISDAG', 'ONSDAG', 'TORSDAG', 'FREDAG', 'LÖRDAG', 'SÖNDAG']
    for day in weekdays:
        text = re.sub(rf'(?<!\n)({day})\b', r'\n\n\1', text)

    # Veckodagar i blandat format (t.ex. "TisdagStekt" → "Tisdag\n\nStekt")
    for day in ['Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag', 'Lördag', 'Söndag']:
        text = re.sub(rf'(?<!\n)({re.escape(day)})\b', r'\n\n\1', text)
        text = re.sub(rf'({re.escape(day)})([A-ZÅÄÖ])', r'\1\n\n\2', text)

    # Tvåspråkiga menyer (Spirafood-stil): engelska raden löper direkt in i nästa svenska rätt.
    # Dela vid vanliga engelska slutord för maträtter följda av ny stor bokstav.
    text = re.sub(
        r'(\b(?:sauce|cream|coriander|cucumber|berries|bread|rice|potatoes?|pancake|chives?|ragu|dressing|herbs?))\s*([A-ZÅÄÖ][a-zåäö])',
        r'\1\n\n\2', text
    )

    # Kategorier - lägg till blank rad före (case-insensitive, hanterar inline och enstaka radbrytning)
    categories = ['KÖTT', 'FISK', 'PASTA', 'SALLAD', 'BURGARE', 'VEGETARISKT', 'VEGAN', 'LUNCH', 'STREETFOOD']
    for cat in categories:
        text = re.sub(rf'[ \t]+({cat}\b)', r'\n\n\1', text, flags=re.IGNORECASE)   # inline: "FREDAG KÖTT:" → "...\n\nKÖTT:"
        text = re.sub(rf'(?<!\n)\n({cat}\b)', r'\n\n\1', text, flags=re.IGNORECASE) # enstaka radbrytning → dubbel
        text = re.sub(rf'([^\s\n])({cat})\b', r'\1\n\n\2', text)  # direkt sammansatt: "LUNCH V11KÖTT" → "LUNCH V11\n\nKÖTT"

    # Lägg till radbrytning efter bullet points (❖)
    text = re.sub(r'(❖)', r'\n  \1', text)

    # Lägg till blank rad efter ingrediensrader (rader med " – " separator, t.ex. Bistro Lindholmen)
    # Skapar \n\n efter varje ingrediensrad → nästa rättnamn börjar eget block
    text = re.sub(r'^([^\n]* – [^\n]*)$', r'\1\n', text, flags=re.MULTILINE)

    # Lägg till radbrytning efter priser (t.ex. "129kr" eller "129 kr")
    text = re.sub(r'(\d+\s*kr(?:/\d+\s*kr)?)\s*(?=[A-ZÅÄÖ❖])', r'\1\n', text)

    # Försök hitta och extrahera bara lunchmeny-sektionen
    lunch_match = re.search(r'(LUNCHMENY[^\n]*\n)(.*?)(?=\n\s*(?:Vår Meny|Á la carte|A la carte|Hitta|Adress|Öppettider|$))',
                           text, re.IGNORECASE | re.DOTALL)
    if lunch_match:
        text = lunch_match.group(1) + lunch_match.group(2)

    # Ta bort konsekutiva dubbletter (från mobil/desktop-duplicering)
    lines = text.split('\n')
    deduped_lines = []
    prev_line = None
    for line in lines:
        stripped = line.strip()
        if stripped != prev_line:
            deduped_lines.append(line)
            prev_line = stripped
    text = '\n'.join(deduped_lines)

    # Sortera veckodagar i rätt ordning (måndag först)
    # Matchar även veckodagar med valfri suffix, t.ex. "Torsdag - Grilltorsdag!" eller "Måndag 26/5", men inte "Måndag-fredag"
    weekday_order = ['MÅNDAG', 'TISDAG', 'ONSDAG', 'TORSDAG', 'FREDAG', 'LÖRDAG', 'SÖNDAG']
    weekday_pattern = re.compile(
        r'^(Måndag|Tisdag|Onsdag|Torsdag(?:sgrill)?|Fredag|Lördag|Söndag)\b(?!.*\bdessert\b)(?!\s*[-–]\s*(?:fredag|söndag|lördag|tisdag|onsdag|torsdag)\b).*$',
        re.IGNORECASE | re.MULTILINE
    )

    # Hitta alla veckodagsektioner
    matches = list(weekday_pattern.finditer(text))
    if len(matches) >= 2:
        # Extrahera header (innan första veckodagen)
        header = text[:matches[0].start()].strip()

        # Extrahera varje veckodagssektion
        day_sections = {}
        for i, match in enumerate(matches):
            day_name = match.group(1).upper()
            if day_name == 'TORSDAGSGRILL':
                day_name = 'TORSDAG'
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            section = text[start:end].strip()
            section = re.sub(r'^Torsdagsgrill!?', 'Torsdag', section, count=1, flags=re.IGNORECASE)
            # Om dagen redan finns, skriv bara över om den nya sektionen är längre och inte ser ut som öppettider
            if day_name in day_sections:
                if len(section) > len(day_sections[day_name]) and not re.search(r'\b\d{1,2}[:.]\d{2}\b', section):
                    day_sections[day_name] = section
            else:
                day_sections[day_name] = section

        # Bygg om texten i rätt ordning
        sorted_sections = []
        if header:
            sorted_sections.append(header)
        for day in weekday_order:
            if day in day_sections:
                sorted_sections.append(day_sections[day])

        if sorted_sections:
            text = '\n\n'.join(sorted_sections)

    # Rensa upp multipla radbrytningar
    text = re.sub(r'\n{3,}', '\n\n', text)

    # Ta bort ledande/efterföljande whitespace
    text = text.strip()

    return text

def extract_today_section(text):
    """Extrahera bara dagens sektion från en veckomeny.

    Om texten har tydliga dagssektioner (Måndag, Tisdag, etc.) returneras
    bara dagens sektion. Om ingen dagstruktur hittas (t.ex. en veckomeny
    utan daguppdelning som MR Tomato) returneras texten orörd.
    """
    today = swedish_now()
    weekdays_sv = ['MÅNDAG', 'TISDAG', 'ONSDAG', 'TORSDAG', 'FREDAG', 'LÖRDAG', 'SÖNDAG']
    today_name = weekdays_sv[today.weekday()]

    # Kolla om texten har veckodagssektioner (samma mönster som format_menu_text)
    # Matchar även veckodagar med valfri suffix, t.ex. "Torsdag - Grilltorsdag!" eller "Måndag 26/5"
    weekday_pattern = re.compile(
        r'^(Måndag|Tisdag|Onsdag|Torsdag(?:sgrill)?|Fredag|Lördag|Söndag)\b(?!.*\bdessert\b).*$',
        re.IGNORECASE | re.MULTILINE
    )
    matches = list(weekday_pattern.finditer(text))

    if len(matches) < 2:
        # Ingen dagstruktur hittad – returnera orörd (t.ex. MR Tomato)
        return text

    # Bygg dagssektioner
    day_sections = {}
    for i, match in enumerate(matches):
        day_name = match.group(1).upper()
        if day_name == 'TORSDAGSGRILL':
            day_name = 'TORSDAG'
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        section = text[start:end].strip()
        section = re.sub(r'^Torsdagsgrill!?', 'Torsdag', section, count=1, flags=re.IGNORECASE)
        day_sections[day_name] = section

    # Kolla om det finns en veckanssektion EFTER sista veckodagen
    # (t.ex. Tildas PDF: MÅNDAG…FREDAG…KÖTT ❖ … FISK ❖ … eller explicit "Veckans:")
    weekly_extra = ''
    last_match = matches[-1]
    text_from_last_day = text[last_match.start():]
    # Kräver antingen explicit "Veckans", "Hela veckan", eller Tildas kategori med ❖/•
    weekly_start = re.search(
        r'\n{2,}(?:LUNCH\s+V[\d\s]*\n+)?(?:(VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|ALLTID\s+HOS[^\n:]*):?|(?:KÖTT|FISK|PASTA|SALLAD|BURGARE)\s*[❖•])',
        text_from_last_day,
        re.IGNORECASE
    )
    if weekly_start:
        split_pos = last_match.start() + weekly_start.start()
        last_day_key = last_match.group(1).upper()
        day_sections[last_day_key] = text[last_match.start():split_pos].strip()
        weekly_extra = text[split_pos:].strip()

    # Returnera bara dagens sektion om den finns
    if today_name in day_sections:
        result = day_sections[today_name]
        if weekly_extra:
            result = result + '\n\nVeckans:\n\n' + weekly_extra
        return result

    # Dagens dag saknas i menyn (t.ex. helg eller inte uppdaterad) – returnera hela texten
    return text


def extract_pdf_text(pdf_content):
    """Extrahera text från PDF-innehåll."""
    try:
        pdf_file = BytesIO(pdf_content)
        reader = PdfReader(pdf_file)
        text_parts = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                text_parts.append(text)
        raw_text = '\n'.join(text_parts)
        return format_menu_text(raw_text)
    except Exception as e:
        return f"Kunde inte läsa PDF: {str(e)}"

def find_pdf_links(soup, base_url):
    """Hitta PDF-länkar på sidan."""
    pdf_links = []
    for link in soup.find_all('a', href=True):
        href = link['href']
        link_text = link.get_text(strip=True).lower()

        # Kolla om länken är en PDF
        if href.lower().endswith('.pdf') or 'pdf' in link_text:
            # Gör relativa URL:er absoluta
            if href.startswith('/'):
                from urllib.parse import urljoin
                href = urljoin(base_url, href)
            elif not href.startswith('http'):
                from urllib.parse import urljoin
                href = urljoin(base_url, href)

            # Prioritera länkar som verkar vara lunchmenyer
            lunch_keywords = ['lunch', 'meny', 'menu', 'vecka', 'dagens']
            priority = any(kw in link_text or kw in href.lower() for kw in lunch_keywords)
            pdf_links.append({'url': href, 'text': link_text, 'priority': priority})

    # Sortera så att lunchrelaterade PDF:er kommer först
    pdf_links.sort(key=lambda x: 0 if x['priority'] else 1)
    return pdf_links

def _complete_weekday_menu(text):
    days = list(re.finditer(
        r'(?im)^\s*(måndag|tisdag|onsdag|torsdag|fredag)\b[^\S\n]*:?[^\S\n]*',
        text
    ))
    if [day.group(1).lower() for day in days] != ['måndag', 'tisdag', 'onsdag', 'torsdag', 'fredag']:
        return False
    return all(
        len(text[day.end():days[index + 1].start() if index + 1 < len(days) else len(text)].strip()) >= 10
        for index, day in enumerate(days)
    )


def scrape_pdf(url, headers):
    """Hämta och extrahera text från en PDF."""
    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()
    return extract_pdf_text(response.content)


def _scrape_delissimo(url, name, session):
    try:
        home = session.get(DELISSIMO_HOME, timeout=7)
        home.raise_for_status()
        soup = BeautifulSoup(home.content, 'html.parser')
        links = {
            pdf for link in soup.find_all('a', href=True)
            if re.sub(r'[^a-z]', '', link.get_text().lower()) in ('gamlestaden', 'gamlestan')
            if (pdf := delissimo_upload_pdf_url(link['href']))
        }
        if len(links) != 1:
            raise ValueError('missing or ambiguous Gamlestaden lunch link')
        pdf_url = links.pop()
        pdf = session.get(pdf_url, timeout=15, allow_redirects=False)
        pdf.raise_for_status()
        if pdf.status_code != 200 or not pdf.content.startswith(b'%PDF-'):
            raise ValueError('Gamlestaden link did not return a PDF')
        text = extract_layout_menu(pdf.content) or extract_pdf_text(pdf.content)
        if not _complete_weekday_menu(text):
            raise ValueError('PDF has no readable weekday sections')
        result = {
            'name': name, 'url': url, 'menu_source_url': pdf_url,
            'menu': text, 'success': True, 'source': 'PDF',
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M'),
        }
        if _menu_cache_usable(result):
            return result
        raise ValueError('PDF is not for the current week')
    except (requests.RequestException, PdfReadError, ValueError) as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__

    fallback_path = os.path.join(os.path.dirname(__file__), 'fallback_menus.json')
    with open(fallback_path, 'r', encoding='utf-8') as fallback_file:
        saved = json.load(fallback_file).get('Delissimo', {})
    if saved.get('menu') and _menu_cache_usable(saved):
        return dict(saved, url=url, menu_source_url=saved['url'], fallback_used=True,
                    scrape_reasons=[reason])
    return {
        'name': name, 'url': url, 'menu': '', 'success': False, 'source': 'PDF',
        'error': f'Delissimo: {reason}', 'scrape_reasons': [reason],
        'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M'),
    }

def find_lunch_page_link(soup, base_url):
    """Hitta länk till lunch-undersida."""
    from urllib.parse import urljoin, urldefrag

    base_clean = urldefrag(base_url)[0].rstrip('/')

    for link in soup.find_all('a', href=True):
        href = link['href'].strip()
        if not href or href.startswith('#') or href.startswith('javascript:'):
            continue

        full_url = urljoin(base_url, href)
        full_clean = urldefrag(full_url)[0].rstrip('/')

        # Undvik att följa samma sida eller enbart ett ankare
        if full_clean == base_clean:
            continue

        # Undvik nyhetsbrev, shoppinglunch, event, kontakt etc.
        full_lower = full_clean.lower()
        if any(skip in full_lower for skip in ['nyhetsbrev', 'newsletter', 'kontakt', 'contact', 'shoppinglunch', 'om-oss', 'boka']):
            continue

        link_text = link.get_text(strip=True).lower()
        # Leta efter lunch-länkar
        if 'lunch' in href.lower() or link_text == 'lunch':
            return full_clean
    return None

def find_menu_iframe(soup, base_url):
    """Hitta iframe eller länk till menyinnehåll (t.ex. Mashie, Kvartersmenyn)."""
    from urllib.parse import urljoin

    # Kända meny-tjänster som använder iframes
    menu_services = ['mashie', 'matildaplatform', 'kvartersmenyn', 'sodexo', 'menyi', 'meny.dinesoft', 'mpi.mashie']

    # Sök först i iframes
    for iframe in soup.find_all('iframe'):
        # Kolla både src och data-src (lazy loading)
        src = iframe.get('src', '') or iframe.get('data-src', '')
        if not src:
            continue

        # Gör URL absolut
        if src.startswith('//'):
            src = 'https:' + src
        elif src.startswith('/'):
            src = urljoin(base_url, src)
        elif not src.startswith('http'):
            src = urljoin(base_url, src)

        # Kolla om det är en känd meny-tjänst
        src_lower = src.lower()
        for service in menu_services:
            if service in src_lower:
                return {'url': src, 'service': service}

        # Kolla även efter lunch/meny i iframe-URL:en
        if 'lunch' in src_lower or 'meny' in src_lower or 'menu' in src_lower:
            return {'url': src, 'service': 'unknown'}

    # Sök även efter direktlänkar till meny-tjänster
    for link in soup.find_all('a', href=True):
        href = link['href']
        if not href:
            continue

        # Skippa icke-HTTP-länkar (webcal, mailto, tel, etc.) och kalenderfiler
        if not href.startswith(('http://', 'https://', '/')):
            continue
        if href.lower().endswith('.ics'):
            continue

        # Gör URL absolut
        if href.startswith('//'):
            href = 'https:' + href
        elif href.startswith('/'):
            href = urljoin(base_url, href)

        href_lower = href.lower()
        for service in menu_services:
            if service in href_lower:
                return {'url': href, 'service': service}

    # Sök i sidans HTML efter Mashie-URL:er (kan vara i script-taggar)
    page_text = str(soup)
    mashie_patterns = [
        r'https?://mpi\.mashie\.[a-z]+/public/menu/[^"\'<>\s]+',
        r'https?://[^"\'<>\s]*mashie[^"\'<>\s]*menu[^"\'<>\s]*'
    ]
    import re
    for pattern in mashie_patterns:
        match = re.search(pattern, page_text, re.IGNORECASE)
        if match:
            return {'url': match.group(0), 'service': 'mashie'}

    return None

def extract_menu_text(soup):
    """Extrahera relevant text från en sida."""
    # Ta bort script och style-element
    for element in soup(['script', 'style', 'nav', 'header', 'footer']):
        element.decompose()

    # Hämta text
    text = soup.get_text(separator='\n', strip=True)

    # Rensa upp texten
    lines = [line.strip() for line in text.split('\n') if line.strip()]

    # Filtrera bort väldigt korta rader och behåll relevanta
    relevant_lines = []
    for line in lines:
        if len(line) > 3:
            relevant_lines.append(line)

    return '\n'.join(relevant_lines[:100])  # Begränsa till 100 rader

def find_lunch_content(soup, url):
    """Försök hitta lunch-relaterat innehåll."""
    today = swedish_now()
    weekdays_sv = ['måndag', 'tisdag', 'onsdag', 'torsdag', 'fredag', 'lördag', 'söndag']
    weekdays_en = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    today_name = weekdays_sv[today.weekday()]

    # Sök efter lunch-relaterade sektioner
    lunch_keywords = ['lunch', 'luncha', 'meny', 'menu', 'dagens', 'veckomeny', 'veckans', today_name]

    found_sections = []

    # SPECIAL: Mashie/Matilda-sidor (app-daymenu-name class)
    mashie_items = soup.find_all(class_='app-daymenu-name')
    if mashie_items:
        menu_parts = []
        current_day = None
        for panel in soup.find_all(class_='panel'):
            heading = panel.find(class_='panel-heading')
            if heading:
                # Extrahera veckodag och datum
                day_text = heading.get_text(separator=' ', strip=True)
                menu_parts.append('\n' + day_text)

            # Extrahera maträtter
            for item in panel.find_all(class_='list-group-item-menu'):
                category = item.find(class_='app-alternative-name')
                dish = item.find(class_='app-daymenu-name')
                if category and dish:
                    cat_text = category.get_text(strip=True)
                    dish_text = dish.get_text(strip=True)
                    menu_parts.append(f"{cat_text}: {dish_text}")

        if menu_parts:
            return [{
                'keyword': 'mashie',
                'content': '\n'.join(menu_parts)[:6000],
                'weekday_count': 5
            }]

    def is_opening_hours(text):
        """Kolla om texten ser ut som öppettider (veckodagar + tider)."""
        # Räkna tidsmönster som "10:30", "12:00 - 20:00"
        time_patterns = len(re.findall(r'\d{1,2}[:.]\d{2}', text))
        # Om det finns många tidsmönster relativt till textlängden, är det troligen öppettider
        if time_patterns >= 5 and len(text) < 500:
            return True
        return False

    def calculate_menu_score(text):
        """Beräkna hur mycket texten ser ut som en meny."""
        text_lower = text.lower()
        score = 0
        # Prismönster (t.ex. "120 kr", "99:-")
        price_count = len(re.findall(r'\d+\s*kr|\d+:-', text_lower))
        score += price_count * 10
        # "Dagens" är typiskt för lunchmenyer
        dagens_count = text_lower.count('dagens')
        score += dagens_count * 5
        # Maträttsord
        food_words = ['kött', 'fisk', 'pasta', 'sallad', 'vegetarisk', 'vegan', 'kyckl', 'biff', 'grillad', 'stekt']
        for word in food_words:
            if word in text_lower:
                score += 3
        return score

    # SPECIAL: Sök efter sektioner med engelska veckodags-ID:n (t.ex. Kooperativet)
    weekday_sections = []
    for day_en, day_sv in zip(weekdays_en[:5], weekdays_sv[:5]):  # Bara vardagar
        section = soup.find(id=day_en)
        continuation = None
        if not section and (urlsplit(url).hostname or '').lower() in ('kooperativet.se', 'www.kooperativet.se'):
            heading = soup.find(
                lambda tag: tag.name in ('h1', 'h2', 'h3', 'h4')
                and re.match(rf'^\s*Lunch\s+{day_sv}\b', tag.get_text(' ', strip=True), re.I)
            )
            if heading:
                section = heading.find_parent('div', class_='flex_column')
                if section:
                    sibling = section.find_next_sibling()
                    if sibling and 'flex_column' in sibling.get('class', []):
                        if not any(
                            re.match(r'^\s*Lunch\s+', h.get_text(' ', strip=True), re.I)
                            for h in sibling.find_all(['h1', 'h2', 'h3', 'h4'])
                        ):
                            continuation = sibling
        if section:
            content = section.get_text(separator='\n', strip=True)
            if continuation:
                content += '\n' + continuation.get_text(separator='\n', strip=True)
            if content:
                weekday_sections.append(content)

    if len(weekday_sections) >= 3:
        # Hittade sektioner med engelska ID:n - kombinera dem
        combined = '\n\n'.join(weekday_sections)
        return [{
            'keyword': 'veckomeny',
            'content': combined,
            'weekday_count': len(weekday_sections)
        }]

    # FÖRST: Sök efter sektioner som innehåller FLERA veckodagar (troligen veckomeny)
    for element in soup.find_all(['div', 'section', 'article', 'main']):
        text = element.get_text(separator=' ', strip=True).lower()
        content = element.get_text(separator='\n', strip=True)

        # Hoppa över öppettider-sektioner
        if is_opening_hours(content):
            continue

        # Räkna hur många veckodagar som finns i denna sektion
        weekday_count = sum(1 for day in weekdays_sv if day in text)
        if weekday_count >= 3:  # Om minst 3 veckodagar finns, det är troligen veckomenyn
            if len(content) > 100 and len(content) < 15000:  # Rimlig storlek för en veckomeny
                menu_score = calculate_menu_score(content)
                found_sections.append({
                    'keyword': 'veckomeny',
                    'content': content[:4000],
                    'weekday_count': weekday_count,
                    'menu_score': menu_score
                })

    # Sortera efter meny-poäng (högre = bättre), sedan antal veckodagar
    if found_sections:
        found_sections.sort(key=lambda x: (x.get('menu_score', 0), x.get('weekday_count', 0)), reverse=True)
        return found_sections

    # FALLBACK: Om inga veckodagar hittades, använd vanlig keyword-sökning
    for element in soup.find_all(['div', 'section', 'article', 'main', 'p', 'ul', 'table']):
        text = element.get_text(separator=' ', strip=True).lower()
        # Skippa Affärslunch/business-lunch-sektioner (FÖRRÄTTER+VARMRÄTTER+DESSERT-struktur
        # utan veckodagar är ett prissatt arrangemangsmeny, inte den dagliga lunchmenyn)
        element_weekday_count = sum(1 for day in weekdays_sv if day in text)
        if 'affärslunch' in text and element_weekday_count < 2:
            continue
        if 'förrätter' in text and 'varmrätter' in text and 'dessert' in text and element_weekday_count < 2:
            continue
        # Skippa rumsbeskrivningssektioner (ALPHA, BETA, GAMMA etc. – Roots/Wix)
        content_check = element.get_text(separator=' ', strip=True)
        if re.search(r'\b(ALPHA|BETA|GAMMA|DELTA|EPSILON)\b', content_check) and element_weekday_count < 2:
            continue
        for keyword in lunch_keywords:
            if keyword in text:
                content = element.get_text(separator='\n', strip=True)
                if len(content) > 20 and content not in [s['content'] for s in found_sections]:
                    found_sections.append({
                        'keyword': keyword,
                        'content': content[:2000]
                    })
                break

    # Sortera efter relevans (dagens dag först)
    found_sections.sort(key=lambda x: 0 if today_name in x['keyword'] else 1)

    return found_sections


def get_text_with_html_day_markers(soup):
    """Extrahera text från soup där veckodagar i HTML-strukturtaggar (h1-h5, strong, b)
    tydligt markeras som dagssektionsrubriker.

    Regler:
      - h1-h5 som börjar med ett veckodagsnamn → ersätt med bara veckodagsnamnet
      - strong/b som ENBART innehåller ett veckodagsnamn (ev. med datum, inga bokstäver efter) → ersätt
      - Allt annat lämnas orört

    Detta innebär att t.ex. <h2>Torsdag - Grilltorsdag!</h2> och <h2>Torsdag</h2>
    båda ger ren 'Torsdag'-rad, medan <strong>Torsdags Dessert!</strong> lämnas som är.
    """
    weekday_heading_re = re.compile(
        r'^(Måndag|Tisdag|Onsdag|Torsdag|Fredag|Lördag|Söndag)\b',
        re.IGNORECASE
    )
    weekday_standalone_re = re.compile(
        r'^(Måndag|Tisdag|Onsdag|Torsdag|Fredag|Lördag|Söndag)\b[\s\d/.\-]*$',
        re.IGNORECASE
    )

    # Samla taggar att ersätta INNAN vi börjar ändra trädet
    to_replace = []
    for tag in soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5']):
        text = tag.get_text(strip=True)
        if 'dessert' in text.lower():
            continue
        m = weekday_heading_re.match(text)
        if m:
            to_replace.append((tag, m.group(1)))
    for tag in soup.find_all(['strong', 'b']):
        text = tag.get_text(strip=True)
        if 'dessert' in text.lower():
            continue
        m = weekday_standalone_re.match(text)
        if m:
            to_replace.append((tag, m.group(1)))

    for tag, day_name in to_replace:
        tag.replace_with(f'\n\n{day_name}\n\n')

    for tag in soup(['script', 'style']):
        tag.decompose()

    return soup.get_text(separator='\n')


def scrape_bistrot(url, name, session):
    """Custom scraper för Bistrot Lindholmen (bistrot.se) med FDM-struktur."""
    try:
        response = session.get(url, timeout=10)
        response.raise_for_status()
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding
        soup = BeautifulSoup(response.text, 'lxml')

        days_order = ['Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag']
        days_data = {}
        weekly_data = []

        items = soup.find_all(class_='fdm-item')
        if not items:
            lunch_link = soup.find('a', href=lambda h: h and 'fdm-menu-section' in h)
            if lunch_link:
                sub_url = lunch_link['href']
                sub_res = session.get(sub_url, timeout=10)
                if sub_res.status_code == 200:
                    soup = BeautifulSoup(sub_res.text, 'lxml')
                    items = soup.find_all(class_='fdm-item')

        for it in items:
            title_el = it.find(class_='fdm-item-title')
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            content_el = it.find(class_='fdm-item-content')
            if not content_el:
                continue

            paras = []
            for p in content_el.find_all(['p', 'div', 'li']):
                pt = p.get_text(strip=True)
                if pt and pt not in paras:
                    paras.append(pt)

            clean_lines = []
            for p in paras:
                lines = [l.strip() for l in p.split('\n') if l.strip()]
                for l in lines:
                    if l not in clean_lines:
                        clean_lines.append(l)

            matched_day = None
            for d in days_order:
                if (d.lower() == title.lower() or title.lower().startswith(d.lower())) and 'dessert' not in title.lower():
                    matched_day = d
                    break

            if matched_day:
                days_data[matched_day] = clean_lines
            elif 'vecka' in title.lower() or 'veckans' in title.lower():
                weekly_data.extend(clean_lines)

        result_sections = []
        for d in days_order:
            if d in days_data:
                section_text = f"{d}\n" + '\n'.join(days_data[d])
                result_sections.append(section_text)

        if weekly_data:
            result_sections.append("VECKANS\n" + '\n'.join(weekly_data))

        raw_menu = '\n\n'.join(result_sections)
        if raw_menu:
            menu_text = format_menu_text(raw_menu)
            return {
                'name': name,
                'url': url,
                'menu': menu_text,
                'success': True,
                'source': 'FDM (Bistrot)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
    except Exception as e:
        print(f"Bistrot scraping error: {e}")
    return None


def filter_zata_menu(text, lang='sv'):
    """Filtrera tvåspråkig meny för Zäta så att bara valt språk visas."""
    if not text:
        return text
    lines = text.split('\n')
    out = []
    en_cats = {'vego en', 'fish', 'meat', 'streetfood en', 'vegetarian'}
    sv_cats = {'vego sv', 'fisk', 'kött', 'streetfood sv', 'vegetariskt'}

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            out.append('')
            i += 1
            continue

        # Veckodagsrubrik
        m_day = re.match(r'^(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b', line, re.I)
        if m_day:
            day_name = line
            day_map_sv_en = {'MÅNDAG': 'Monday', 'TISDAG': 'Tuesday', 'ONSDAG': 'Wednesday', 'TORSDAG': 'Thursday', 'FREDAG': 'Friday', 'LÖRDAG': 'Saturday', 'SÖNDAG': 'Sunday'}
            day_map_en_sv = {'MONDAY': 'Måndag', 'TUESDAY': 'Tisdag', 'WEDNESDAY': 'Onsdag', 'THURSDAY': 'Torsdag', 'FRIDAY': 'Fredag', 'SATURDAY': 'Lördag', 'SUNDAY': 'Söndag'}
            if lang == 'en':
                for sv_d, en_d in day_map_sv_en.items():
                    if re.match(rf'^{sv_d}\b', day_name, re.I):
                        day_name = re.sub(rf'^{sv_d}\b', en_d, day_name, flags=re.I)
                        break
            else:
                for en_d, sv_d in day_map_en_sv.items():
                    if re.match(rf'^{en_d}\b', day_name, re.I):
                        day_name = re.sub(rf'^{en_d}\b', sv_d, day_name, flags=re.I)
                        break
            out.append(day_name)
            i += 1
            continue

        # Fristående kategorirubrik (t.ex. "Vego Sv", "Fish", "Kött")
        m_cat = re.match(r'^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood\s+Sv|Streetfood\s+En|[A-Za-zÅÄÖåäö\- ]+\s+(?:Sv|En))\s*[:.]?$', line, re.I)
        if m_cat:
            cat = m_cat.group(1).strip()
            dish = ''
            if i + 1 < len(lines):
                next_l = lines[i + 1].strip()
                if not re.match(r'^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood|Måndag|Tisdag|Onsdag|Torsdag|Fredag|Monday|Tuesday|Wednesday|Thursday|Friday)\b', next_l, re.I):
                    dish = next_l
                    i += 1

            c_low = cat.lower()
            is_en = c_low in en_cats or c_low.endswith(' en')
            clean_label = re.sub(r'\s+(sv|en)$', '', cat, flags=re.I).strip()
            if clean_label.lower() == 'vego':
                clean_label = 'Vego'

            if lang == 'en' and is_en:
                out.append(f'{clean_label}: {dish}')
            elif lang == 'sv' and not is_en:
                out.append(f'{clean_label}: {dish}')
            i += 1
            continue

        # Inbäddad kategori (t.ex. "Vego Sv: ...", "Fish: ...")
        m_inline = re.match(r'^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood\s+Sv|Streetfood\s+En|[A-Za-zÅÄÖåäö\- ]+\s+(?:Sv|En))\s*:\s*(.+)$', line, re.I)
        if m_inline:
            cat = m_inline.group(1).strip()
            dish = m_inline.group(2).strip()
            c_low = cat.lower()
            is_en = c_low in en_cats or c_low.endswith(' en')
            clean_label = re.sub(r'\s+(sv|en)$', '', cat, flags=re.I).strip()
            if clean_label.lower() == 'vego':
                clean_label = 'Vego'

            if lang == 'en' and is_en:
                out.append(f'{clean_label}: {dish}')
            elif lang == 'sv' and not is_en:
                out.append(f'{clean_label}: {dish}')
            i += 1
            continue

        out.append(line)
        i += 1

    return '\n'.join([l for l in out if l.strip()])


def scrape_zata(url, name, session, lang='sv'):
    """Custom scraper för Restaurang Z:äta (Compass Group / Mashie)."""
    try:
        mashie_url = url
        if 'compass-group.se' in url.lower() or 'mashie' not in url.lower():
            mashie_url = "https://compass.mashie.matildaplatform.com/public/app/restaurang+z%C3%A4ta/c2b83349?country=se"

        response = session.get(mashie_url, timeout=12)
        response.raise_for_status()
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding
        soup = BeautifulSoup(response.text, 'lxml')

        panels = soup.find_all(class_='panel')
        # Panel 0 är dagens meny i toppen, panel 1-5 är veckans dagar
        week_panels = panels[1:6] if len(panels) >= 6 else panels
        days_sv = ['Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag']
        days_en = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
        sv_sec = []
        en_sec = []

        for idx, p in enumerate(week_panels):
            d_sv = days_sv[idx] if idx < len(days_sv) else f'Dag {idx+1}'
            d_en = days_en[idx] if idx < len(days_en) else f'Day {idx+1}'
            items_sv = []
            items_en = []
            for it in p.find_all(class_='list-group-item'):
                alt = it.find(class_='app-alternative-name')
                dish = it.find(class_='app-daymenu-name')
                if not alt or not dish:
                    continue
                cat = alt.get_text(strip=True)
                txt = dish.get_text(strip=True)
                cat_lower = cat.lower()

                if cat_lower.endswith(' sv'):
                    lbl = cat[:-3].strip()
                    items_sv.append(f'{lbl}: {txt}')
                elif cat_lower.endswith(' en'):
                    lbl = cat[:-3].strip()
                    items_en.append(f'{lbl}: {txt}')
                elif cat_lower in ['fisk', 'kött', 'vegetariskt', 'dagens']:
                    items_sv.append(f'{cat}: {txt}')
                elif cat_lower in ['fish', 'meat', 'vegetarian', 'today']:
                    items_en.append(f'{cat}: {txt}')
                else:
                    items_sv.append(f'{cat}: {txt}')

            sv_sec.append(f'{d_sv}\n' + '\n'.join(items_sv))
            en_sec.append(f'{d_en}\n' + '\n'.join(items_en))

        menu_sv = '\n\n'.join(sv_sec)
        menu_en = '\n\n'.join(en_sec)

        chosen_menu = menu_en if lang == 'en' else menu_sv

        return {
            'name': name,
            'url': url,
            'menu': chosen_menu,
            'menu_sv': menu_sv,
            'menu_en': menu_en,
            'success': True,
            'source': 'Mashie (Z:äta)',
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }
    except Exception as e:
        print(f"Zäta scraping error: {e}")
        return None


SWEDISH_DISH_WORDS = {
    'och', 'med', 'samt', 'serveras', 'kokt', 'stekt', 'ugnsbakad', 'rostad', 'rostade',
    'potatis', 'sås', 'fläsk', 'kött', 'fisk', 'morötter', 'ärtor', 'bönor', 'kål',
    'alt', 'eller', 'nyslaget', 'nattbakad', 'svamp', 'gratäng', 'gryta', 'till', 'smör',
    'lingon', 'pannkakor', 'sylt', 'grädde', 'soppa', 'färsk', 'het', 'klyftpotatis',
    'biff', 'dragon', 'råstekt', 'persiljestekt', 'gräslök', 'kolja', 'jordärtskocka',
    'sesamtopping', 'ångat', 'soja-lime', 'syrlig', 'sötsyrlig', 'sötsalt', 'vetenudlar',
    'vitlök', 'kycklinggryta', 'kokosmjölk', 'vitvinssås', 'nygräddade', 'rårörda', 'saltgurka',
    'morotssallad', 'fläskkarré', 'potatisgratäng', 'fiskburgare', 'briochebröd', 'vitlöksdressing',
    'örter', 'dagens', 'veckans', 'smaksatt', 'persilja', 'kapriscreme', 'pepparrotscréme',
    'grönpepparbiff', 'viltskavsgryta', 'kikärtsgryta', 'stekost', 'fetaostbiffar',
    'ärtbakad', 'kryddbakad', 'tempurafriterad', 'persiljeslungade', 'getostkräm'
}

ENGLISH_DISH_WORDS = {
    'with', 'and', 'served', 'is', 'sauce', 'fried', 'baked', 'roasted', 'steamed',
    'salad', 'cream', 'creme', 'soup', 'or', 'potato', 'potatoes', 'beans', 'peas',
    'pork', 'chicken', 'cod', 'salmon', 'cheese', 'stew', 'patties', 'mashed', 'slow',
    'cooked', 'bread', 'cabbage', 'herbs', 'herb', 'rice', 'peanuts', 'pickled', 'onion',
    'onions', 'garlic', 'french', 'fries', 'sweet', 'sour', 'stir-fried', 'vegetables',
    'noodles', 'blackened', 'chickpea', 'southern', 'smoked', 'game', 'salted', 'brined',
    'cucumber', 'whipped', 'lingonberries', 'savoy', 'wedge', 'peppercorn', 'haddock',
    'pan', 'cakes', 'spicy', 'jam', 'caramelized', 'green', 'white', 'wine', 'goat',
    'truffle', 'seeds', 'arugula', 'sun-dried', 'deep', 'parsley', 'haricot', 'verts',
    'horseradish', 'dijon-tarragon', 'tarragon', 'jasmin', 'panko', 'schnitzel',
    'tofu', 'curry', 'yogurt', 'dressing', 'gratin', 'burger', 'burgers',
    'greek', 'tzatziki', 'peppers', 'tartar', 'lemon'
}


def detect_gc_line_lang(line):
    """Klassificera en enskild rad i GC-menyn som svenska ('sv') eller engelska ('en')."""
    if re.search(r'[åäöÅÄÖ]', line):
        return 'sv'
    words = set(re.findall(r'[a-zA-ZåäöÅÄÖ\-]+', line.lower()))
    sv_score = len(words & SWEDISH_DISH_WORDS)
    en_score = len(words & ENGLISH_DISH_WORDS)
    if sv_score > en_score:
        return 'sv'
    if en_score > sv_score:
        return 'en'
    if any(w in words for w in ['with', 'and', 'served', 'is', 'the', 'of']):
        return 'en'
    if any(w in words for w in ['och', 'med', 'samt', 'serveras', 'av', 'på']):
        return 'sv'
    return 'sv'


def filter_gc_menu(text, lang='sv'):
    """Filtrera tvåspråkig meny för Grand Central (GC) så att endast valt språk visas."""
    if not text:
        return text
    lines = text.split('\n')
    out = []
    day_map_sv_en = {'MÅNDAG': 'Monday', 'TISDAG': 'Tuesday', 'ONSDAG': 'Wednesday', 'TORSDAG': 'Thursday', 'FREDAG': 'Friday', 'LÖRDAG': 'Saturday', 'SÖNDAG': 'Sunday'}
    day_map_en_sv = {'MONDAY': 'Måndag', 'TUESDAY': 'Tisdag', 'WEDNESDAY': 'Onsdag', 'THURSDAY': 'Torsdag', 'FRIDAY': 'Fredag', 'SATURDAY': 'Lördag', 'SUNDAY': 'Söndag'}

    for line in lines:
        s_line = line.strip()
        if not s_line:
            out.append('')
            continue

        m_day = re.match(r'^(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b', s_line, re.I)
        if m_day:
            raw_day = m_day.group(1).upper()
            if lang == 'en':
                out_day = day_map_sv_en.get(raw_day, s_line)
                day_line = re.sub(rf'^{raw_day}\b', out_day, s_line, flags=re.I)
            else:
                out_day = day_map_en_sv.get(raw_day, s_line)
                day_line = re.sub(rf'^{raw_day}\b', out_day, s_line, flags=re.I)
            out.append(day_line)
            continue

        line_lang = detect_gc_line_lang(s_line)
        if line_lang == lang:
            out.append(s_line)

    res = '\n'.join(out)
    res = re.sub(r'\n{3,}', '\n\n', res)
    return res.strip()


def scrape_gc(url, name, session, lang='sv'):
    """Custom scraper för Grand Central (GC) på Spirafood Volvo."""
    try:
        target_url = url or "https://spirafood.se/volvo-lunchmeny"
        response = session.get(target_url, timeout=12)
        response.raise_for_status()
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding
        soup = BeautifulSoup(response.text, 'lxml')

        day_map_sv_en = {
            'Måndag': 'Monday',
            'Tisdag': 'Tuesday',
            'Onsdag': 'Wednesday',
            'Torsdag': 'Thursday',
            'Fredag': 'Friday'
        }

        days_sv = []
        days_en = []

        # Spirafood renderar lunchmenyn i <h6>-taggar (en per veckodag)
        for h in soup.find_all('h6'):
            for br in h.find_all('br'):
                br.replace_with('\n')
            text = h.get_text('\n', strip=True)
            lines = [l.strip() for l in text.split('\n') if l.strip()]
            if not lines:
                continue
            day_line = lines[0]
            matched_day = None
            for sv_d in day_map_sv_en:
                if sv_d.lower() in day_line.lower():
                    matched_day = sv_d
                    break
            if not matched_day:
                continue

            sv_dishes = []
            en_dishes = []
            for l in lines[1:]:
                if detect_gc_line_lang(l) == 'en':
                    en_dishes.append(l)
                else:
                    sv_dishes.append(l)

            if sv_dishes:
                days_sv.append(f'{matched_day}\n' + '\n'.join(sv_dishes))
            if en_dishes:
                days_en.append(f'{day_map_sv_en[matched_day]}\n' + '\n'.join(en_dishes))

        menu_sv = '\n\n'.join(days_sv)
        menu_en = '\n\n'.join(days_en)

        if not menu_sv and not menu_en:
            raw_text = soup.get_text('\n', strip=True)
            menu_sv = filter_gc_menu(raw_text, 'sv')
            menu_en = filter_gc_menu(raw_text, 'en')

        chosen_menu = menu_en if lang == 'en' else menu_sv

        return {
            'name': name,
            'url': url,
            'menu': chosen_menu,
            'menu_sv': menu_sv,
            'menu_en': menu_en,
            'success': True,
            'source': 'HTML (Grand Central GC)',
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }
    except Exception as e:
        print(f"GC scraping error: {e}")
        return None



def scrape_roots(url, name, session):
    """Custom scraper för rootsfoodmarket.se (Wix-sida).

    Wix renderar innehåll med JavaScript, men bäddar ofta in text i <script>-taggar.
    Vi söker efter 'Luncha på Roots' i script-taggar och vanlig text, klipper
    bort rumsbeskrivningarna (ALPHA, BETA etc.) och returnerar veckomenyn.
    """
    try:
        response = session.get(url, timeout=10)
        response.raise_for_status()
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding
        soup = BeautifulSoup(response.text, 'lxml')

        def isolate_lunch_week(menu_text):
            first_day = re.search(r'\bMåndag\b', menu_text, re.IGNORECASE)
            if not first_day:
                return menu_text
            menu_text = menu_text[first_day.start():]
            end = re.search(r'\bVi erbjuder\b', menu_text, re.IGNORECASE)
            return menu_text[:end.start()] if end else menu_text

        def has_monday_dishes(menu_text):
            monday_section = re.search(
                r'\bMåndag\b(.*?)(?=\b(?:Tisdag|Onsdag|Torsdag|Fredag)\b|$)',
                menu_text,
                re.IGNORECASE | re.DOTALL
            )
            return bool(monday_section and re.search(
                r'\b(?:Vegetariskt|Fisk|Kött|Streetfood)\s*:',
                monday_section.group(1),
                re.IGNORECASE
            ))

        # Sök i script-taggar efter Wix-inbäddad menytext
        for script in soup.find_all('script'):
            script_text = script.string or ''
            if 'Luncha' not in script_text and 'Måndag' not in script_text:
                continue
            # Rensa vanliga JSON-escape-sekvenser
            script_text = script_text.replace('\\n', '\n').replace('\\t', ' ')
            script_text = re.sub(r'\\u00e5', 'å', script_text)
            script_text = re.sub(r'\\u00e4', 'ä', script_text)
            script_text = re.sub(r'\\u00f6', 'ö', script_text)
            script_text = re.sub(r'\\u00c5', 'Å', script_text)
            script_text = re.sub(r'\\u00c4', 'Ä', script_text)
            script_text = re.sub(r'\\u00d6', 'Ö', script_text)
            luncha_pos = re.search(r'Luncha\s+på\s+Roots', script_text, re.IGNORECASE)
            if luncha_pos:
                menu_text = script_text[luncha_pos.start():]
                alpha_pos = re.search(r'\bALPHA\b', menu_text)
                if alpha_pos and alpha_pos.start() > 100:
                    menu_text = menu_text[:alpha_pos.start()]
                menu_text = isolate_lunch_week(menu_text)
                menu_text = format_menu_text(menu_text)
                if len(menu_text) > 100 and has_monday_dishes(menu_text):
                    return {
                        'name': name,
                        'url': url,
                        'menu': menu_text,
                        'success': True,
                        'source': 'HTML (Roots/Wix script)',
                        'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                    }

        # Fallback: sök i vanlig extraherad text
        full_text = soup.get_text(separator='\n')
        luncha_pos = re.search(r'Luncha\s+på\s+Roots', full_text, re.IGNORECASE)
        if luncha_pos:
            menu_text = full_text[luncha_pos.start():]
            alpha_pos = re.search(r'\bALPHA\b', menu_text)
            if alpha_pos and alpha_pos.start() > 100:
                menu_text = menu_text[:alpha_pos.start()]
            menu_text = isolate_lunch_week(menu_text)
            menu_text = format_menu_text(menu_text)
            if len(menu_text) > 100 and has_monday_dishes(menu_text):
                return {
                    'name': name,
                    'url': url,
                    'menu': menu_text,
                    'success': True,
                    'source': 'HTML (Roots)',
                    'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                }
    except Exception:
        pass
    return None


def scrape_tsukihana(url, name, session):
    """Custom scraper för tsukihana.net – filtrerar till bara dagens + veckans måltider.

    Menyn är en kontinuerlig textblob där veckodagen sitter i måltiteln,
    t.ex. "Dagens Kött Onsdag120 kr Helstekt fläskfilé..." (pris utan mellanrum).
    Vi normaliserar texten och splitar på sektionsgränser med regex.
    """
    try:
        response = session.get(url, timeout=10)
        response.raise_for_status()
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding
        soup = BeautifulSoup(response.text, 'lxml')

        weekdays_sv = ['Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag', 'Lördag', 'Söndag']

        # Normalisera all text till en enda rad (sidan upprepar menyn 3 ggr)
        full_text = re.sub(r'\s+', ' ', soup.get_text(separator=' ')).strip()

        weekday_re_str = '|'.join(weekdays_sv)

        # Splitta texten i bitar vid varje ny sektion/rätt
        # Lookahead-splitten behåller startmarkören i varje bit
        split_pat = re.compile(
            r'(?=\bDagens\s+\w'
            r'|\bVeckans\s+vegetarisk'
            r'|\bCaesarsallad\s*\d'
            r'|\bRäksallad\s*\d'
            r'|\bSushi\s+Extra\b)',
            re.IGNORECASE
        )
        chunks = split_pat.split(full_text)

        daily_re = re.compile(
            r'^Dagens\s+(\w+)\s+(' + weekday_re_str + r')\s*(\d+\s*kr)\s*(.*)',
            re.IGNORECASE | re.DOTALL
        )
        weekly_re = re.compile(
            r'^(Veckans\s+vegetarisk|Caesarsallad|Räksallad)\s*(\d+\s*kr)\s*(.*)',
            re.IGNORECASE | re.DOTALL
        )

        # Collect all days so week-view shows the full menu; frontend filters to today
        day_parts = {day: [] for day in weekdays_sv}
        weekly_parts = []
        seen = set()

        for chunk in chunks:
            chunk = chunk.strip()
            if not chunk:
                continue

            m = daily_re.match(chunk)
            if m:
                meal_type = m.group(1).strip()
                day = m.group(2).strip().capitalize()
                price = m.group(3).strip()
                desc = m.group(4).strip()
                key = f"d-{day.lower()}-{meal_type.lower()}"
                if key not in seen and day in day_parts:
                    seen.add(key)
                    day_parts[day].append(f"Dagens {meal_type} {day} {price}\n{desc}".strip())
                continue

            m = weekly_re.match(chunk)
            if m:
                item = m.group(1).strip()
                price = m.group(2).strip()
                desc = m.group(3).strip()
                key = f"w-{item.lower()}"
                if key not in seen:
                    seen.add(key)
                    weekly_parts.append(f"{item} {price}\n{desc}")

        menu_parts = [item for day in weekdays_sv for item in day_parts[day]]
        all_parts = menu_parts + weekly_parts

        if all_parts:
            return {
                'name': name,
                'url': url,
                'menu': '\n\n'.join(all_parts),
                'success': True,
                'source': 'HTML (Tsukihana)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }

    except Exception as e:
        pass

    return None


# Begränsa samtidiga Gemini-hämtningar så att parallell scrapning inte ger 429
_GEMINI_FETCH_SLOTS = threading.Semaphore(2)

# Misslyckade Gemini-hämtningar cachas en stund så att varje sidladdning/cron inte bränner kvot på samma fel
_GEMINI_FAIL_TTL = 3 * 3600
_GEMINI_FAILURES = {}
# Efter HTTP 429 pausas alla Gemini-hämtningar en stund (kvoten återställs ändå inte direkt)
_GEMINI_COOLDOWN = {'until': 0.0}

# Gemini-hämtade menyer cachas per ISO-vecka; admin-test kringgår cachen och skriver över den
_WEEKLY_MEMORY = {}
_BYPASS_WEEKLY_CACHE = contextvars.ContextVar('bypass_weekly_cache', default=False)


def _current_week():
    iso = swedish_now().isocalendar()
    return iso[0], iso[1]


def _weekly_get(url, week_key):
    year, week = _current_week()
    if week_key not in (f'{year}-W{week:02d}', f'img-v{week}'):
        return None
    from engine.validator import menu_freshness_error

    def usable(text):
        return not menu_freshness_error(
            {'menu': text, 'scraped_at': swedish_now().isoformat()}, swedish_now()
        )

    doc_id = hashlib.sha1(url.encode('utf-8')).hexdigest()
    if db:
        try:
            doc = db.collection('menu_weekly').document(doc_id).get()
            data = doc.to_dict() if doc.exists else None
            return data['text'] if data and data.get('week_key') == week_key and usable(data['text']) else None
        except Exception as e:
            print(f'Weekly cache read error: {e}')
    entry = _WEEKLY_MEMORY.get(doc_id)
    return entry[1] if entry and entry[0] == week_key and usable(entry[1]) else None


def _weekly_put(url, week_key, text):
    year, week = _current_week()
    from engine.validator import menu_freshness_error
    if week_key not in (f'{year}-W{week:02d}', f'img-v{week}') or menu_freshness_error(
        {'menu': text, 'scraped_at': swedish_now().isoformat()}, swedish_now()
    ):
        return
    doc_id = hashlib.sha1(url.encode('utf-8')).hexdigest()
    _WEEKLY_MEMORY[doc_id] = (week_key, text)
    if db:
        try:
            db.collection('menu_weekly').document(doc_id).set({'url': url, 'week_key': week_key, 'text': text})
        except Exception as e:
            print(f'Weekly cache write error: {e}')


def fetch_menu_via_gemini(url, reasons=None):
    """Veckocachad Gemini-hämtning. Returnerar menytext eller ''; felorsaker läggs i reasons."""
    reasons = reasons if reasons is not None else []
    year, week = _current_week()
    week_key = f'{year}-W{week:02d}'
    bypass = _BYPASS_WEEKLY_CACHE.get()
    if not bypass:
        cached = _weekly_get(url, week_key)
        if cached:
            return cached
        failed = _GEMINI_FAILURES.get(url)
        if failed and time.time() - failed[0] < _GEMINI_FAIL_TTL:
            reasons.append(f'senaste Gemini-försöket misslyckades {time.strftime("%H:%M", time.localtime(failed[0]))}, väntar innan nytt försök ({failed[1]})')
            return ''
    if time.time() < _GEMINI_COOLDOWN['until'] and not bypass:
        reasons.append('Gemini-kvoten är slut (HTTP 429), pausar anrop en stund')
        return ''
    start = len(reasons)
    text, page_week = _gemini_fetch_menu(url, reasons)
    if not text:
        _GEMINI_FAILURES[url] = (time.time(), '; '.join(reasons[start:])[:200])
        return ''
    _GEMINI_FAILURES.pop(url, None)
    # Sidan kan ligga kvar på förra veckans meny; visa den inte som aktuell
    if page_week and page_week != week:
        reasons.append(f'sidan visar vecka {page_week}, inte {week}')
        return ''
    _weekly_put(url, week_key, text)
    return text


def _gemini_fetch_menu(url, reasons):
    """Låt Gemini hämta sidan från Googles servrar (url_context) när vår egen IP blockeras. Returnerar (text, veckonummer eller None)."""
    reasons = reasons if reasons is not None else []
    key = os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')
    if not key:
        reasons.append('ingen GEMINI_API_KEY i miljön')
        return '', None
    prompt = (
        f'Hämta sidan {url} och kopiera veckans lunchmeny ORDAGRANT, utan att hitta på eller sammanfatta. '
        'Skriv först en egen rad "VECKA <nummer>" med veckonumret som sidan anger, eller "VECKA ?" om det saknas. '
        'Format: en rad med veckodagens namn (Måndag, Tisdag ...) följt av en rätt per rad, tom rad mellan dagar. '
        'Ta med pris/inkluderat-rad sist om den finns. Hittar du ingen meny, svara exakt INGEN_MENY.'
    )
    payload = {'contents': [{'parts': [{'text': prompt}]}], 'tools': [{'url_context': {}}]}
    # Välj EN modell per dag (roterar mellan modellerna dag för dag)
    # På så sätt bränner vi inte dubbel kvot vid blockeringar, och provar en annan modell dagen efter
    candidate_models = ('gemini-3.8-flash', 'gemini-3.5-flash-lite')
    day_idx = swedish_now().timetuple().tm_yday % len(candidate_models)
    selected_model = os.environ.get('GEMINI_MODEL', candidate_models[day_idx]).strip()

    for model in (selected_model,):
        text = ''
        for attempt in range(2):
            try:
                with _GEMINI_FETCH_SLOTS:
                    resp = requests.post(
                        f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                        params={'key': key.strip()}, json=payload, timeout=40)
            except Exception as e:
                reasons.append(f'Gemini {model}: {type(e).__name__}')
                break
            if resp.status_code == 503 and attempt == 0:
                time.sleep(4)  # kvot/överbelastning är ofta kortvarig
                continue
            if resp.status_code != 200:
                detail = ''
                try:
                    message = resp.json().get('error', {}).get('message', '')
                    detail = re.sub(r'\s+', ' ', str(message).replace(key.strip(), '[redacted]'))[:300]
                except (ValueError, AttributeError):
                    pass
                reasons.append(f'Gemini {model}: HTTP {resp.status_code}' + (f' ({detail})' if detail else ''))
                if resp.status_code == 429:
                    _GEMINI_COOLDOWN['until'] = time.time() + 15 * 60
                break
            try:
                candidate = resp.json()['candidates'][0]
                parts = candidate['content']['parts']
                text = ''.join(p.get('text', '') for p in parts).strip()
            except (KeyError, IndexError, ValueError):
                reasons.append(f'Gemini {model}: tomt svar')
            break
        if not text:
            continue
        # Kräv minst två veckodagar så att ett förklarande/felaktigt svar inte publiceras som meny
        days = sum(1 for d in ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag') if d in text)
        if 'INGEN_MENY' not in text and days >= 2:
            # Modellen returnerar ibland bokstavliga "\n" och tomrader mellan varje rätt
            text = re.sub(r'\n{3,}', '\n\n', text.replace('\\n', '\n'))
            text = re.sub(r'(?<=\S)\n\n(?=[A-E][:.])', '\n', text)
            page_week = None
            m = re.match(r'\s*VECKA\s*(\d+|\?)[^\n]*\n', text, re.IGNORECASE)
            if m:
                page_week = int(m.group(1)) if m.group(1).isdigit() else None
                text = text[m.end():].lstrip()
            return text, page_week
        retrieval = candidate.get('urlContextMetadata', {}).get('urlMetadata', [])
        statuses = sorted({item.get('urlRetrievalStatus', '') for item in retrieval} - {''})
        detail = ', '.join(statuses)
        reasons.append(f'Gemini {model}: ingen meny i svaret' + (f' ({detail})' if detail else ''))
        if 'URL_RETRIEVAL_STATUS_ERROR' in statuses:
            # Googles hämtare blockeras av sajten; nästa modell använder samma hämtare, så spara kvoten
            break
    return '', None


_KVARTERS_SUBDOMAIN_IDS = {'ferrariskok': '16447', 'arya': '15855', 'saras': '16722'}
_KVARTERS_APIFY_URLS = {
    '16447': 'https://ferrariskok.kvartersmenyn.se/',
    '15855': 'https://arya.kvartersmenyn.se/',
}


def _kvarters_restaurant_id(url):
    m = re.search(r'/rest/(\d+)', url)
    if m:
        return m.group(1)
    m = re.match(r'https?://([^.]+)\.kvartersmenyn\.se(?:/|$)', url, re.I)
    return _KVARTERS_SUBDOMAIN_IDS.get(m.group(1).lower()) if m else None


def _kvartersmenyn_parse_html(content, reasons, require_current_date=False):
    soup = BeautifulSoup(content, 'html.parser')
    page_week = re.search(r'VECKA\s+(\d+)(?:\s*,\s*(\d{4}))?', soup.get_text(' '), re.IGNORECASE)
    year, week = _current_week()
    if require_current_date and (not page_week or not page_week.group(2)):
        reasons.append('Apify: menu week and year missing')
        return ''
    if page_week and (int(page_week.group(1)) != week or (
            require_current_date and int(page_week.group(2)) != year)):
        reasons.append(f'Kvartersmenyn: page shows week {page_week.group(1)}'
                       + (f' year {page_week.group(2)}' if page_week.group(2) else ''))
        return ''
    meny = soup.select_one('div.menu_body') or soup.select_one('div.meny')
    if not meny:
        reasons.append('Kvartersmenyn: no menu in HTML')
        return ''
    # Dolda <i>-taggar är vattenstämplar (t.ex. "caab:caec:..."), inte menytext
    for hidden in meny.find_all('i'):
        hidden.decompose()
    for br in meny.find_all('br'):
        br.replace_with('\n')
    lines = [re.sub(r'\s+', ' ', line).strip() for line in meny.get_text('\n').split('\n')]
    out = []
    for line in lines:
        if not line:
            continue
        weekday = line.rstrip(':').strip().capitalize()
        if weekday in ('Måndag', 'Tisdag', 'Onsdag', 'Torsdag', 'Fredag'):
            if out:
                out.append('')
            out.append(weekday)
            continue
        cleaned_l = re.sub(r'^[A-Ea-e]\s*[:.]\s*', '', line)
        cleaned_l = re.sub(r'^\d+\s*[:.)]\s*', '', cleaned_l)
        cleaned_l = re.sub(r'\.{2,}', ' – ', cleaned_l)
        if re.match(r'^dessert\b', cleaned_l, re.I):
            cleaned_l = re.sub(r'^dessert\s*[:.\s–-]*', 'Dessert: ', cleaned_l, flags=re.I)
        elif re.search(r'bjuds p[åa] fredagsfika', cleaned_l, re.I):
            cleaned_l = 'Dessert: Bjuds på fredagsfika'
        out.append(cleaned_l)
    text = '\n'.join(out).strip()
    days = len(set(re.findall(r'(?m)^(måndag|tisdag|onsdag|torsdag|fredag)\b', text.casefold())))
    if days < 2 or (require_current_date and not _complete_weekday_menu(text)):
        reasons.append('Kvartersmenyn: menu lacks complete weekday sections')
        return ''
    return text


def _kvartersmenyn_direct(url, session, reasons):
    """Try direct Kvartersmenyn HTML before paid providers."""
    rest_id = _kvarters_restaurant_id(url)
    if not rest_id:
        return ''
    candidate = f'https://www.kvartersmenyn.se/index.php/rest/{rest_id}'
    try:
        res = session.get(candidate, timeout=6, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'})
    except requests.RequestException as e:
        reasons.append(f'direkt: {type(e).__name__}')
        return ''
    if res.status_code != 200:
        reasons.append(f'direkt: HTTP {res.status_code}')
        return ''
    return _kvartersmenyn_parse_html(res.content, reasons)


def _kvartersmenyn_apify(url, session, reasons):
    rest_id = _kvarters_restaurant_id(url)
    expected_url = _KVARTERS_APIFY_URLS.get(rest_id)
    if not expected_url:
        return ''
    source = urlsplit(url)
    expected_host = urlsplit(expected_url).hostname
    valid_source = (
        source.scheme == 'https' and not source.username and not source.password
        and (source.netloc == expected_host and source.path in ('', '/')
             or source.netloc == 'www.kvartersmenyn.se'
             and source.path.rstrip('/') == f'/index.php/rest/{rest_id}')
    )
    if not valid_source:
        reasons.append('Apify: untrusted restaurant source')
        return ''
    content = _apify_saved_html(expected_url, session, reasons)
    return _kvartersmenyn_parse_html(content, reasons, require_current_date=True) if content else ''


def _apify_saved_html(expected_url, session, reasons, max_run_age=None, now=None):
    token = os.environ.get('APIFY_API_TOKEN', '').strip()
    task = os.environ.get('APIFY_KVARTERSMENYN_TASK_ID', '').strip()
    if not token and not task:
        return ''
    if not token or not task:
        reasons.append('Apify: token and Kvartersmenyn task ID are required')
        return ''
    if not re.fullmatch(r'[A-Za-z0-9_-]+(?:~[A-Za-z0-9_-]+)?', task):
        reasons.append('Apify: invalid Kvartersmenyn task ID')
        return ''
    headers = {'Authorization': f'Bearer {token}'}
    try:
        dataset_id = None
        if max_run_age is not None:
            run_response = session.get(
                f'https://api.apify.com/v2/actor-tasks/{task}/runs/last',
                headers=headers, params={'status': 'SUCCEEDED'},
                timeout=12, allow_redirects=False,
            )
            if run_response.status_code != 200:
                reasons.append(f'Apify run HTTP {run_response.status_code}')
                return ''
            run_data = run_response.json()
            run_data = run_data.get('data') if isinstance(run_data, dict) else None
            if not isinstance(run_data, dict):
                reasons.append('Apify: Saras run metadata missing')
                return ''
            dataset_id = run_data.get('defaultDatasetId')
            finished_at = run_data.get('finishedAt')
            if not isinstance(dataset_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', dataset_id):
                reasons.append('Apify: invalid Saras dataset ID')
                return ''
            if not isinstance(finished_at, str):
                reasons.append('Apify: Saras run timestamp missing')
                return ''
            try:
                run_time = datetime.fromisoformat(finished_at.replace('Z', '+00:00'))
            except ValueError:
                reasons.append('Apify: invalid Saras run timestamp')
                return ''
            current_time = now or swedish_now()
            if run_time.tzinfo is None or current_time.tzinfo is None:
                reasons.append('Apify: Saras run timestamp has no timezone')
                return ''
            run_age = current_time - run_time
            if run_age < timedelta(0) or run_age > max_run_age:
                reasons.append('Apify: Saras successful run is stale')
                return ''

        dataset_url = (
            f'https://api.apify.com/v2/datasets/{dataset_id}/items'
            if dataset_id else f'https://api.apify.com/v2/actor-tasks/{task}/runs/last/dataset/items'
        )
        response = session.get(
            dataset_url, headers=headers,
            params={'status': 'SUCCEEDED', 'format': 'json', 'clean': 'true', 'limit': 10},
            timeout=12, allow_redirects=False,
        )
        if response.status_code != 200:
            reasons.append(f'Apify dataset HTTP {response.status_code}')
            return ''
        items = response.json()
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            reasons.append('Apify: invalid Kvartersmenyn dataset')
            return ''
        matches = [item for item in items if item.get('url') == expected_url]
        if len(matches) != 1:
            reasons.append('Apify: restaurant missing or duplicated in dataset')
            return ''
        html_url = matches[0].get('htmlUrl')
        if not isinstance(html_url, str):
            reasons.append('Apify: saved HTML URL missing')
            return ''
        parsed = urlsplit(html_url)
        if (parsed.scheme != 'https' or parsed.netloc != 'api.apify.com'
                or not re.fullmatch(r'/v2/key-value-stores/[A-Za-z0-9_-]+/records/[A-Za-z0-9_-]+', parsed.path)):
            reasons.append('Apify: untrusted saved HTML URL')
            return ''
        html_response = session.get(
            'https://api.apify.com' + parsed.path, headers=headers,
            timeout=12, allow_redirects=False,
        )
        if html_response.status_code != 200:
            reasons.append(f'Apify HTML HTTP {html_response.status_code}')
            return ''
        return html_response.content
    except (requests.RequestException, ValueError, TypeError) as error:
        reasons.append(f'Apify Kvartersmenyn failed: {type(error).__name__}')
        return ''


def _scrape_saras(url, name, session):
    reasons = []
    now = swedish_now()
    for source_url in (saras.MENU_URL, saras.LEGACY_MENU_URL):
        source_reasons = []
        content = _apify_saved_html(
            source_url, session, source_reasons, max_run_age=timedelta(days=7), now=now,
        )
        if not content:
            reasons.extend(source_reasons)
            continue
        try:
            result = saras.parse_menu(content, now)
            result.update(
                name=name, url=url, menu_source_url=saras.MENU_URL,
                success=True, source=saras.MENU_SOURCE,
                scraped_at=now.strftime('%Y-%m-%d %H:%M'),
            )
            return result
        except ValueError as error:
            reasons.append(f'{source_url}: {error}')
    if not reasons:
        reasons.append('Apify: token and task ID are not configured')
    if reasons:
        app.logger.warning('Saras Apify: %s', '; '.join(reasons))
    return None


def fetch_menu_via_openai(url, reasons):
    from engine.openai_menu import fetch_openai_menu

    year, week = _current_week()
    week_key = f'{year}-W{week:02d}'
    cache_key = 'openai:' + url
    if not _BYPASS_WEEKLY_CACHE.get():
        cached = _weekly_get(cache_key, week_key)
        if cached:
            return cached
    text = fetch_openai_menu(url, year, week, reasons)
    if text:
        _weekly_put(cache_key, week_key, text)
    return text


def scrape_kvartersmenyn(url, name, session):
    """Fetch Kvartersmenyn through the configured LLM provider."""
    try:
        reasons = []
        year, week = _current_week()
        week_key = f'{year}-W{week:02d}'
        text = _kvartersmenyn_direct(url, session, reasons)
        if text:
            # Lägg i veckocachen så att Vercel kan återanvända menyn även när servern själv blockeras
            _weekly_put(url, week_key, text)
            return {
                'name': name,
                'url': url,
                'menu': text,
                'success': True,
                'source': 'HTML (Kvartersmenyn)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
        text = _kvartersmenyn_apify(url, session, reasons)
        if text:
            _weekly_put(url, week_key, text)
            return {
                'name': name, 'url': url, 'menu': text, 'success': True,
                'source': 'Apify HTML (Kvartersmenyn)', 'menu_year': year, 'menu_week': week,
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
        if os.environ.get('MENU_LLM_PROVIDER', 'gemini').strip().lower() == 'openai':
            text = fetch_menu_via_openai(url, reasons)
            source = 'OpenAI (web search)'
        else:
            text = fetch_menu_via_gemini(url, reasons)
            source = 'Gemini (url_context)'

        if not text:
            # Fallback från fallback_menus.json (statisk säkerhetskopia) om LLM/scraping misslyckades
            fb_file = os.path.join(os.path.dirname(__file__), 'fallback_menus.json')
            if os.path.exists(fb_file):
                try:
                    with open(fb_file, 'r', encoding='utf-8') as f:
                        fb_data = json.load(f)
                    if name in fb_data and fb_data[name].get('menu'):
                        fb_item = dict(fb_data[name])
                        if _menu_cache_usable(fb_item):
                            fb_item['source'] = f"{fb_item.get('source', 'Fallback')} (fallback)"
                            fb_item['fallback_used'] = True
                            return fb_item
                        reasons.append('Saved menu rejected: not current week')
                except Exception as fb_err:
                    reasons.append(f"fallback_err: {fb_err}")

            return {
                'name': name,
                'url': url,
                'menu': 'Kunde inte hämta menyn. ' + '; '.join(reasons),
                'success': False,
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }

        return {
            'name': name,
            'url': url,
            'menu': text,
            'success': True,
            'source': source,
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }
    except Exception:
        return None


def _nordic_menu_fallback(url, name, week):
    fallback_path = os.path.join(os.path.dirname(__file__), 'fallback_menus.json')
    try:
        with open(fallback_path, 'r', encoding='utf-8') as fallback_file:
            fallbacks = json.load(fallback_file)
            canonical_name = _restaurant_display_name(name)
            fallback = (
                fallbacks.get(f'{canonical_name} vecka {week}')
                or fallbacks.get(f'{name} vecka {week}')
                or fallbacks.get(name)
                or fallbacks.get(canonical_name)
            )
    except (OSError, ValueError, TypeError) as e:
        print(f"Nordic Taste Lab fallback read error: {e}")
        return None

    if not isinstance(fallback, dict) or not fallback.get('menu'):
        return None
    try:
        if int(fallback.get('menu_week', 0)) != week:
            return None
    except (TypeError, ValueError):
        return None
    if not _menu_cache_usable(fallback):
        return None
    return dict(fallback, name=name, url=url, fallback_used=True)


def scrape_nordic_taste_lab(url, name, session):
    """Custom scraper för Nordic Taste Lab (Compass Group).
    
    Hämtar veckans publicerade menybild (svenska-v{vecka}.png).
    Om en Vision AI-nyckel (GEMINI_API_KEY eller OPENAI_API_KEY) är konfigurerad
    tolkas bilden till ren text. Annars visas en länk till bilden.
    """
    try:
        now = swedish_now()
        current_week = now.isocalendar()[1]
        candidate_weeks = [current_week]
        menu_fallback = _nordic_menu_fallback(url, name, current_week)
        
        image_url = None
        active_week = current_week
        image_candidates = [
            f"https://www.compass-group.se/contentassets/ce576758e5e44ad59e25f885b130d4ca/svenska-v{week}{suffix}.png"
            for week in candidate_weeks
            for suffix in ('', '-1')
        ]
        if menu_fallback and menu_fallback.get('image_url'):
            image_candidates.append(menu_fallback['image_url'])
        
        # Compass can publish a revised image with a -1 suffix.
        for test_url in image_candidates:
            try:
                res = session.head(test_url, timeout=3)
                if res.status_code == 200:
                    image_url = test_url
                    break
            except Exception:
                pass
        if image_url:
            active_week = current_week
        elif menu_fallback:
            return menu_fallback
                
        if not image_url:
            return None
            
        # Kolla om Vision AI API är konfigurerat (Gemini eller OpenAI)
        gemini_key = os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')
        debug_status = "Ingen GEMINI_API_KEY hittades i miljövariabler" if not gemini_key else "Key laddad"
        
        def saved_menu_fallback():
            return dict(
                menu_fallback,
                source='Compass Group menybild (vecka ' + str(current_week) + ', sparad meny)',
                fallback_used=True
            ) if menu_fallback else None

        if gemini_key:
            cache_key = f'img-v{active_week}'
            cached_text = None if _BYPASS_WEEKLY_CACHE.get() else _weekly_get(image_url, cache_key)
            if cached_text and _complete_weekday_menu(cached_text):
                return {
                    'name': name,
                    'url': url,
                    'menu': cached_text,
                    'success': True,
                    'source': f'AI Bild OCR (cache, v{active_week})',
                    'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                }
            if cached_text:
                debug_status = f'cached OCR for v{active_week} has incomplete weekday sections'
            try:
                img_res = session.get(image_url, timeout=15)
                img_b64 = base64.b64encode(img_res.content).decode('utf-8')
                
                payload = {
                    "contents": [{
                        "parts": [
                            {"text": "Extrahera veckans lunchmeny (Måndag till Fredag) från denna bild. Formatera tydligt med rubriker MÅNDAG, TISDAG, ONSDAG, TORSDAG, FREDAG och rätterna under varje dag med eventuella priser och kategorier. Returnera endast menyn på svenska."},
                            {
                                "inlineData": {
                                    "mimeType": "image/png",
                                    "data": img_b64
                                }
                            }
                        ]
                    }]
                }
                
                candidate_models = ['gemini-3.8-flash', 'gemini-3.5-flash-lite']
                for model in candidate_models:
                    try:
                        gemini_endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key.strip()}"
                        for attempt in range(2):
                            with _GEMINI_FETCH_SLOTS:
                                resp = session.post(gemini_endpoint, json=payload, headers={'Content-Type': 'application/json'}, timeout=40)
                            if resp.status_code == 503 and attempt == 0:
                                time.sleep(4)
                                continue
                            break
                        if resp.status_code == 200:
                            data = resp.json()
                            candidates = data.get('candidates', [])
                            if candidates and 'content' in candidates[0]:
                                parts = candidates[0]['content'].get('parts', [])
                                if parts and 'text' in parts[0]:
                                    extracted_text = parts[0]['text']
                                    formatted_menu = format_menu_text(extracted_text)
                                    if formatted_menu and len(formatted_menu) > 30 and _complete_weekday_menu(formatted_menu):
                                        _weekly_put(image_url, cache_key, formatted_menu)
                                        return {
                                            'name': name,
                                            'url': url,
                                            'menu': formatted_menu,
                                            'success': True,
                                            'source': f'AI Bild OCR ({model}, v{active_week})',
                                            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                                        }
                                    debug_status = f'{model} returned incomplete weekday sections'
                                else:
                                    debug_status = f'{model} returned no OCR text'
                            else:
                                debug_status = f'{model} returned no OCR candidate'
                        else:
                            debug_status = f"{model} HTTP {resp.status_code}: {resp.text[:100]}"
                    except Exception as me:
                        debug_status = f"{model} error: {str(me)}"
            except Exception as e:
                debug_status = f"Img/API fel: {str(e)}"

        saved_fallback = saved_menu_fallback()
        if saved_fallback:
            return saved_fallback

        # Fallback om OCR inte är konfigurerat eller misslyckades: visa information och bildlänk
        menu_desc = f"🖼️ Veckomeny (Vecka {active_week})\n\nMenyn publiceras som bild för vecka {active_week}.\n\nBildlänk:\n{image_url}"
        return {
            'name': name,
            'url': url,
            'menu': menu_desc,
            'success': True,
            'source': f'Bild (v{active_week}) [{debug_status}]',
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }
    except Exception as e:
        print(f"Nordic Taste Lab scraper error: {e}")
        return None


def scrape_kock_rock(url, name, session):
    """Custom scraper för Kock & Rock.
    
    Hämtar dagens lunch (Mån-Fre) samt stående rätter (Mosluckan & Pastaluckan),
    strukturerar upp dem tydligt med sektioner och filtrerar bort nyhetsbrevsformuläret.
    """
    try:
        resp = session.get(url, timeout=12)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.content, 'html.parser')
        modules = soup.find_all(class_='et_pb_text')

        daily_text = ''
        extra_text = ''
        for m in modules:
            txt = m.get_text('\n', strip=True)
            if 'MÅNDAG' in txt and 'FREDAG' in txt and not daily_text:
                daily_text = txt
            elif 'Wallenbergare' in txt and not extra_text:
                extra_text = txt

        if not daily_text:
            return None

        # Rensa bort eventuella nyhetsbrevsfraser och headerrader från daily_text
        daily_lines = []
        for line in daily_text.split('\n'):
            line_s = line.strip()
            if not line_s:
                continue
            if re.search(r'^(lunchmeny|vecka\s*\d+)$', line_s, re.I):
                continue
            if 'Vill du få vår lunchmeny på mail' in line_s:
                break
            daily_lines.append(line_s)

        # Formatera stående favoriter (Mosluckan & Pastaluckan)
        standing_sections = []
        if extra_text:
            # Exempel extra_text:
            # Alltid hos Kock & Rock (mosluckan)
            # Wallenbergare med mos, rårörda lingon & gräddsås
            # Havets Wallenbergare med mos & vitvinssås
            # Schnitzel med dagens tillbehör
            # Pasta luckan
            # Dagens pasta (kolla med köket)
            # Bolognese med Grana padano
            # Tomatsås med pruscuttio och mozarella samt pesto
            mos_dishes = []
            pasta_dishes = []
            curr_target = None
            for line in extra_text.split('\n'):
                l = line.strip()
                if not l:
                    continue
                if 'Vill du få vår lunchmeny på mail' in l:
                    break
                if re.search(r'Alltid hos Kock & Rock|mosluckan', l, re.I):
                    curr_target = mos_dishes
                    continue
                elif re.search(r'Pasta\s*luckan', l, re.I):
                    curr_target = pasta_dishes
                    continue

                if curr_target is not None:
                    curr_target.append(l)

            if mos_dishes or pasta_dishes:
                standing_sections.append("Alltid hos Kock & Rock:")
                for d in mos_dishes:
                    if not re.match(r'^(?:pasta:\s*)?pasta\s*luckan:?$', d.strip(), re.I):
                        standing_sections.append(d)
                for d in pasta_dishes:
                    d_clean = d.strip()
                    if not re.match(r'^(?:pasta:\s*)?pasta\s*luckan:?$', d_clean, re.I):
                        if not re.match(r'^(?:pasta|kött|fisk|vegetariskt|vego|soppa)\s*:\s*', d_clean, re.I):
                            d_clean = f"Pasta: {d_clean}"
                        standing_sections.append(d_clean)

        full_parts = []
        if daily_lines:
            full_parts.append('\n'.join(daily_lines))
        if standing_sections:
            full_parts.append('\n'.join(standing_sections).strip())

        full_menu = '\n\n'.join(full_parts).strip()
        if full_menu:
            return {
                'name': name,
                'url': url,
                'menu': full_menu,
                'success': True,
                'source': 'HTML (Kock & Rock)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
    except Exception as e:
        print(f"Kock & Rock scraper error: {e}")
    return None


def scrape_tegel(url, name, session):
    """Custom scraper för Restaurang Tegel (Krokslätts Fabriker, Mölndal)."""
    try:
        target_url = url if '/lunch' in url.lower() else url.rstrip('/') + '/lunch/'
        resp = session.get(target_url, timeout=12)
        if resp.status_code != 200:
            return None
        if resp.encoding == 'ISO-8859-1':
            resp.encoding = resp.apparent_encoding
        soup = BeautifulSoup(resp.content, 'html.parser')
        sec = soup.find(class_='et_pb_section_1')
        modules = sec.find_all(class_='et_pb_text') if sec else soup.find_all(class_='et_pb_text')

        daily_text = ''
        standing_text = ''
        salad_text = ''
        for m in modules:
            txt = m.get_text('\n', strip=True)
            day_matches = len(re.findall(r'^(?:måndag|tisdag|onsdag|torsdag|fredag)\b', txt, re.I | re.M))
            if day_matches >= 4 and not daily_text:
                daily_text = txt
            elif 'Alltid på Restaurang Tegel' in txt or 'Alltid på Tegel' in txt:
                standing_text = txt
            elif 'Restaurang Tegels sallader' in txt or 'Tegels sallader' in txt:
                salad_text = txt

        if not daily_text:
            return None

        lines_out = []
        for line in daily_text.split('\n'):
            l = line.strip()
            if not l or 'Vill du få' in l or 'Bli vår brevvän' in l:
                continue
            is_day = bool(re.match(r'^(?:måndag|tisdag|onsdag|torsdag|fredag)\b', l, re.I))
            if is_day and lines_out:
                lines_out.append('')
            lines_out.append(l)

        standing_dishes = []
        if standing_text:
            for line in standing_text.split('\n'):
                l = line.strip()
                if not l or 'Alltid på' in l or 'Vill du få' in l:
                    continue
                standing_dishes.append(l)

        salad_dishes = []
        if salad_text:
            for line in salad_text.split('\n'):
                l = line.strip()
                if not l or 'sallader' in l.lower() or 'Vill du få' in l:
                    continue
                salad_dishes.append(l)

        if standing_dishes:
            lines_out.append('')
            lines_out.append('Alltid på Restaurang Tegel:')
            for d in standing_dishes:
                lines_out.append(d)

        if salad_dishes:
            lines_out.append('')
            lines_out.append('Restaurang Tegels sallader:')
            for d in salad_dishes:
                lines_out.append(d)

        full_menu = '\n'.join(lines_out).strip()
        if full_menu:
            return {
                'name': name,
                'url': url,
                'menu': full_menu,
                'success': True,
                'source': 'HTML (Restaurang Tegel)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
    except Exception as e:
        print(f"Restaurang Tegel scraper error: {e}")
    return None


def scrape_nya_etage(url, name, session):
    """Custom scraper för Nya Etage (nyaetage.se)."""
    try:
        target_url = url if '/menu' in url.lower() else url.rstrip('/') + '/menu'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'sv-SE,sv;q=0.9'
        }
        resp = session.get(target_url, headers=headers, timeout=12)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.content, 'html.parser')

        days_wanted = ['MÅNDAG', 'TISDAG', 'ONSDAG', 'TORSDAG', 'FREDAG']
        lines_out = []
        for h3 in soup.find_all('h3'):
            day_name = h3.get_text(strip=True).upper()
            if day_name in days_wanted:
                lines_out.append(day_name)
                sib = h3.find_next_sibling('div')
                if sib:
                    for item in sib.find_all('div', recursive=False):
                        h4 = item.find('h4')
                        p = item.find('p')
                        if h4 and p:
                            desc = p.get_text(strip=True)
                            if not desc.lower().startswith('med '):
                                desc = 'med ' + desc
                            lines_out.append(f"{h4.get_text(strip=True)} {desc}")
                        elif h4:
                            lines_out.append(h4.get_text(strip=True))
                lines_out.append('')

        salads = []
        for el in soup.find_all('h3'):
            if 'caesarsallad' in el.get_text().lower():
                parent_sec = el.find_parent('div', class_='bg-stone/50') or el.find_parent('div', class_='grid')
                if parent_sec:
                    for h3_s in parent_sec.find_all('h3'):
                        p_s = h3_s.find_next_sibling('p')
                        s_name = h3_s.get_text(strip=True)
                        s_desc = p_s.get_text(strip=True) if p_s else ''
                        if s_desc:
                            salads.append(f"{s_name}: {s_desc}")
                        else:
                            salads.append(s_name)

        if salads:
            lines_out.append('Veckans sallader:')
            for s in salads:
                lines_out.append(s)

        full_menu = '\n'.join(lines_out).strip()
        if full_menu:
            return {
                'name': name,
                'url': url,
                'menu': full_menu,
                'success': True,
                'source': 'HTML (Nya Etage)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
    except Exception as e:
        print(f"Nya Etage scraper error: {e}")
    return None


def scrape_conqrete(url, name, session):
    """Custom scraper för Restaurang Conqrete (Mölndal)."""
    try:
        target_url = url if '/the-lunch' in url.lower() else url.rstrip('/') + '/the-lunch'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        resp = session.get(target_url, headers=headers, timeout=12)
        if resp.status_code != 200:
            return None
        resp.encoding = 'utf-8'
        soup = BeautifulSoup(resp.text, 'lxml')

        lines_out = []
        standing_dishes = set()

        for d_div in soup.find_all(class_='lunch-day'):
            raw = d_div.get_text(separator='\n', strip=True)
            day_match = re.search(r'^(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', raw, re.I | re.M)
            if not day_match:
                continue
            day_name = day_match.group(1).upper()
            lines_out.append(day_name)

            parts = re.split(r'\n\s*\*{3,}\s*\n|\n\s*Veckans\s+sallader:\s*\n', raw, flags=re.I)
            for part in parts:
                cleaned_part = re.sub(r'^(?:Måndag|Tisdag|Onsdag|Torsdag|Fredag)\s*\n?', '', part, flags=re.I).strip()
                cleaned_part = re.sub(r'\s+', ' ', cleaned_part).strip()
                if not cleaned_part or len(cleaned_part) < 5 or 'reservation för ändring' in cleaned_part.lower():
                    continue
                is_standing = any(st in cleaned_part.lower() for st in [
                    'köttbullar med gräddsås', 'vegetariskt alternativ', 'högrevsburgare',
                    'gratinerad brie', 'kebabsallad', 'caesarsallad'
                ])
                if is_standing:
                    standing_dishes.add(cleaned_part)
                else:
                    lines_out.append(cleaned_part)
            lines_out.append('')

        standing_dishes.add("Gratinerad brie med honung 155:- (Sallad, oliver, rödlök, tomat, gurka, balsamicoglace)")
        standing_dishes.add("Kebabsallad (nöt) 145:- (Sallad, tomat, gurka, lök, fefferoni, kebabdressing)")
        standing_dishes.add("Caesarsallad 155:- (Parmesan, krutonger, caesardressing & rödlök – Kyckling & bacon eller Räkor)")

        clean_standing = []
        for s in sorted(standing_dishes):
            if s.startswith(('Gratinerad brie med honung 155,', 'Kebabsallad (nöt) 145,', 'Caesarsallad 155,')):
                continue
            clean_standing.append(s)

        if clean_standing:
            lines_out.append('Alltid på Conqrete:')
            for d in clean_standing:
                lines_out.append(d)

        full_menu = '\n'.join(lines_out).strip()
        if full_menu:
            return {
                'name': name,
                'url': url,
                'menu': full_menu,
                'success': True,
                'source': 'HTML (Restaurang Conqrete)',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
    except Exception as e:
        print(f"Conqrete scraper error: {e}")
def scrape_backside(url, name, session=None):
    from engine.instagram_menu import fetch_apify_menu, fetch_instagram_menu, current_week_menu

    now = swedish_now()
    reasons = []
    result = fetch_apify_menu(url, name, now, session, reasons)
    if result:
        return result
    result = fetch_instagram_menu(url, name, now, session, reasons)
    if result:
        result['scrape_reasons'] = reasons
        return result
    try:
        fb_file = os.path.join(os.path.dirname(__file__), 'fallback_menus.json')
        if os.path.exists(fb_file):
            with open(fb_file, 'r', encoding='utf-8') as f:
                fb_data = json.load(f)
            for key, backup in fb_data.items():
                if 'backside' not in key.lower():
                    continue
                if not current_week_menu(backup, now):
                    reasons.append('Backside backup rejected: previous week')
                    break
                if backup.get('success') and backup.get('menu'):
                    return dict(backup, name=name, url=url, fallback_used=True,
                                source='Saved menu (fallback)', scrape_reasons=reasons)
    except (OSError, ValueError, TypeError):
        reasons.append('Backside backup unavailable')
    return {
        'name': name, 'url': url, 'menu': '', 'success': False,
        'source': 'Instagram', 'scrape_reasons': reasons,
        'error': '; '.join(reasons),
        'scraped_at': now.strftime('%Y-%m-%d %H:%M')
    }


def categorize_menu_text(text, restaurant_name=None):
    """
    Scannar menytexten och säkerställer att rätter får en kategori (Kött:, Fisk:, etc.)
    om den saknar det, med hjälp av DishClassifier (SQLite-cache + Gemini LLM fallback).
    """
    if not text:
        return text

    # Ta bort eventuella redundanta "Pastaluckan:" / "Pasta: Pastaluckan:" rader
    text = re.sub(r'(?im)^(?:\s*pasta\s*:\s*)?pasta\s*luckan\s*:?\s*$\n?', '', text).strip()

    if not CLASSIFIER_AVAILABLE or not classifier:
        return text

    if restaurant_name and any(x in restaurant_name.lower() for x in ['tsukihana', 'albatross', 'nordic', 'the grill', 'zäta', 'zata', 'grand central', 'spirafood', 'roots']):
        return text

    lines = text.split('\n')
    dishes_to_classify = []
    line_indices_to_update = []

    cat_prefix_re = re.compile(
        r'^(?:[A-Z]\s*:\s*)?(vegetariskt|vegetarisk|vego|veg|vegan|vegansk|fisk|kött|streetfood|pasta|sallad|burgare|soppa|kyckling|meat|fish|vegetarian|salad|burger|soup)\s*:\s*',
        re.I
    )
    category_header_re = re.compile(
        r'^(?:kött|fisk|vegetariskt|vegetarisk|vego|veg|vegan|vegansk|streetfood|pasta|sallad|burgare|soppa|kyckling|meat|fish|salad|burger|soup|dagens|lunch|veckans|hela veckan|lunch\s*v\d+):?$',
        re.I
    )
    weekday_re = re.compile(
        r'^(måndag|tisdag|onsdag|torsdag|fredag|lördag|söndag|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
        re.I
    )
    footer_re = re.compile(
        r'^\s*(inkl\.?|serveras|öppet|lunchbuffé|välkommen|dagens lunch serveras|med reservation|allerg|pris|\d{2,4}\s*(?:kr|:-))\b',
        re.I
    )

    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or len(line) < 4:
            continue
        if weekday_re.match(line):
            continue
        if cat_prefix_re.match(line) or category_header_re.match(line):
            continue
        if line.endswith(':') or re.search(r'^(alltid hos|pastaluckan|mosluckan)', line, re.I):
            continue
        if footer_re.search(line):
            continue
        if re.match(r'^[–\-=_*]{3,}$', line):
            continue

        clean_dish = re.sub(r'^(?:[A-Z]\s*:\s*|\d+[\.)]\s*|[•\-*❖]\s*)', '', line).strip()
        if len(clean_dish) >= 4:
            dishes_to_classify.append(clean_dish)
            line_indices_to_update.append((idx, line, clean_dish))

    if dishes_to_classify:
        try:
            classifications = classifier.classify_batch(dishes_to_classify)
            for idx, orig_line, clean_dish in line_indices_to_update:
                cat = classifications.get(clean_dish)
                if cat and cat != "Övrigt":
                    prefix_match = re.match(r'^([A-Z]\s*:\s*|\d+[\.)]\s*)', orig_line)
                    if prefix_match:
                        prefix = prefix_match.group(1).strip()
                        lines[idx] = f"{prefix} {cat}: {clean_dish}"
                    else:
                        lines[idx] = f"{cat}: {clean_dish}"
        except Exception as e:
            print(f"categorize_menu_text error: {e}")

    return '\n'.join(lines)


def mr_tomato_url(url):
    return urlsplit(url or '').hostname in {'mistertomato.se', 'www.mistertomato.se'}


def extract_mr_tomato_dishes(soup):
    """Only the lunch shortcode contains lunch dishes; the page also has an à la carte menu."""
    dishes = []
    for box in soup.select('.elementor-shortcode .elementor-image-box-content'):
        heading = box.select_one('.elementor-image-box-title')
        description = box.select_one('.wi-menu-ingredients')
        if heading and (title := heading.get_text(' ', strip=True)):
            dishes.append({'title': title, 'description': description.get_text(' ', strip=True) if description else ''})
    return dishes


def enrich_menu_languages(result, lang='sv'):
    """Fördela ut och berika skrapad meny med språkinformation (sv/en) samt kategorier."""
    if not result or not isinstance(result, dict):
        return result
    menu_text = result.get('menu', '')
    if result.get('success') and menu_text:
        r_name = result.get('name', '')
        if result.get('lunch_dishes'):
            if result.get('detected_lang') == 'en':
                result.update(menu_sv=menu_text, menu_en=menu_text, lang=lang)
                return result
            result.update(menu_sv=menu_text, menu_en=translate_culinary_text(menu_text), detected_lang='sv', lang=lang)
            result['menu'] = result['menu_en'] if lang == 'en' else menu_text
            return result
        # Om scrapern redan tillhandahållit separerad menu_sv och menu_en (t.ex. Zäta)
        if result.get('menu_sv') and result.get('menu_en'):
            result['menu_sv'] = categorize_menu_text(result['menu_sv'], r_name)
            result['lang'] = lang
            result['menu'] = result['menu_en'] if lang == 'en' else result['menu_sv']
            return result
        # Om texten innehåller tvåspråkiga rader (Vego Sv / Vego En etc.)
        if re.search(r'vego\s+(?:sv|en)', menu_text, re.I):
            result['menu_sv'] = categorize_menu_text(filter_zata_menu(menu_text, 'sv'), r_name)
            result['menu_en'] = filter_zata_menu(menu_text, 'en')
            result['lang'] = lang
            result['menu'] = result['menu_en'] if lang == 'en' else result['menu_sv']
            return result
        # Om det är Grand Central (GC) / Spirafood
        r_url = result.get('url', '')
        if 'spirafood' in r_url.lower() or 'grand-central' in r_url.lower() or re.search(r'\b(gc|grand\s*central)\b', r_name, re.I) or re.search(r'\b(gc|grand\s*central)\b', r_url, re.I):
            result['menu_sv'] = categorize_menu_text(filter_gc_menu(menu_text, 'sv'), r_name)
            result['menu_en'] = filter_gc_menu(menu_text, 'en')
            result['lang'] = lang
            result['menu'] = result['menu_en'] if lang == 'en' else result['menu_sv']
            return result
        det = detect_language(menu_text)
        result['detected_lang'] = det
        categorized_sv = categorize_menu_text(menu_text, r_name)
        if det == 'sv':
            result['menu_sv'] = categorized_sv
            result['menu_en'] = translate_culinary_text(categorized_sv)
        else:
            result['menu_sv'] = categorized_sv
            result['menu_en'] = menu_text
        result['lang'] = lang
        if lang == 'en':
            result['menu'] = result['menu_en']
        else:
            result['menu'] = result['menu_sv']
    return result


def scrape_url(url, name, lang='sv'):
    """Scrapa en URL och returnera menyinformation fördelat efter språk."""
    url = canonical_lunch_url(url)
    res = _scrape_url_raw(url, name, lang=lang)
    if res and res.get('success'):
        res['menu_type'] = _configured_menu_type(url, name)
        if not _menu_cache_usable(res):
            return _unavailable_menu(res, 'Fresh source or backup is not for the current week')
    return enrich_menu_languages(res, lang=lang)


def _scrape_url_raw(url, name, lang='sv'):
    """Scrapa en URL och returnera rå menyinformation."""
    try:
        # 1. Kolla om restaurangen har en specifik konfiguration i config/restaurants.json
        if ENGINE_AVAILABLE and os.path.exists(RESTAURANTS_CONFIG_FILE):
            try:
                with open(RESTAURANTS_CONFIG_FILE, 'r', encoding='utf-8') as f:
                    configs = json.load(f)
                    for cfg in configs:
                        if cfg.get('url') == url or (cfg.get('name') and cfg.get('name').lower() == name.lower()):
                            # Om restaurangen har en specifik CSS-selektor eller konfiguration
                            if cfg.get('extractor', {}).get('type') == 'css':
                                res = scrape_restaurant(cfg)
                                if res and res.success and res.formatted_menu:
                                    return res.to_dict()
            except Exception as e:
                print(f"Engine config lookup warning: {e}")

        # Använd session för att hantera cookies automatiskt
        session = requests.Session()
        accept_lang = 'en-US,en;q=0.9,sv;q=0.5' if lang == 'en' else 'sv-SE,sv;q=0.9,en-US;q=0.8,en;q=0.7'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': accept_lang,
            'Referer': 'https://www.google.com/',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        }
        session.headers.update(headers)

        if barrique.is_barrique_lunch(url):
            now = swedish_now()
            result = {
                'name': name, 'url': url, 'menu_source_url': barrique.MENU_URL,
                'source': barrique.MENU_SOURCE, 'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
            }
            try:
                response = session.get(barrique.MENU_URL, timeout=12)
                response.raise_for_status()
                return dict(result, **barrique.parse_menu(response.content, now), success=True)
            except (requests.RequestException, ValueError) as error:
                print(f'Barrique lunch scrape failed: {error}')
                return dict(result, menu='', success=False, error=str(error))

        if gamlestaden_pdf_url(url) or (
                url.rstrip('/') == DELISSIMO_HOME.rstrip('/')
                and name.strip().casefold() in ('delissimo', 'delissimo gamlestan', 'delissimo gamlestaden')):
            return _scrape_delissimo(url, name, session)

        # SPECIAL: Nordic Taste Lab – Compass Group bildmeny med veckonummer-probing & OCR
        if 'nordic-taste-lab' in url.lower() or 'ce576758e5e44ad59e25f885b130d4ca' in url.lower():
            result = scrape_nordic_taste_lab(url, name, session)
            if result:
                return result
            return {
                'name': name,
                'url': url,
                'menu': '',
                'success': False,
                'source': 'Compass Group',
                'error': 'Kunde inte hitta den aktuella veckans menybild hos Compass Group.',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }

        if saras.is_saras(url):
            result = _scrape_saras(url, name, session)
            if result:
                return result

        # SPECIAL: Kvartersmenyn.se-restauranger
        if 'kvartersmenyn.se' in url.lower():
            result = scrape_kvartersmenyn(url, name, session)
            if result:
                return result

        # SPECIAL: Roots Food Market – Wix-sida med custom scraper
        if 'rootsfoodmarket' in url.lower():
            result = scrape_roots(url, name, session)
            if result:
                return result

        # SPECIAL: Tsukihana har veckodagen inbäddad i måltitlarna – använd custom scraper
        if 'tsukihana' in url.lower():
            lunch_url = url if '/lunch' in url.lower() else url.rstrip('/') + '/lunch'
            result = scrape_tsukihana(lunch_url, name, session)
            if result:
                return result

        # SPECIAL: Bistrot Lindholmen – FDM-meny
        if 'bistrot.se' in url.lower() or 'bistro' in name.lower():
            result = scrape_bistrot(url, name, session)
            if result:
                return result

        # SPECIAL: Restaurang Z:äta – Mashie / Matilda webbapp
        if 'mashie' in url.lower() or 'matildaplatform' in url.lower() or 'zata' in url.lower() or 'zäta' in url.lower() or 'zata' in name.lower() or 'zäta' in name.lower():
            result = scrape_zata(url, name, session, lang=lang)
            if result:
                return result

        # SPECIAL: Grand Central (GC) – Spirafood Volvo tvåspråkig meny
        if 'spirafood' in url.lower() or 'grand-central' in url.lower() or re.search(r'\b(gc|grand\s*central)\b', name, re.I) or re.search(r'\b(gc|grand\s*central)\b', url, re.I):
            result = scrape_gc(url, name, session, lang=lang)
            if result:
                return result

        # SPECIAL: Saras Husmanskost / Saras Kolgruvegatan
        if 'sarashusmanskost' in url.lower() or 'kolgruvegatan' in url.lower() or ('saras' in name.lower() and 'husmanskost' in name.lower()):
            kvarters_url = 'https://www.kvartersmenyn.se/index.php/mobile_site/rest/16722'
            result = scrape_kvartersmenyn(kvarters_url, name, session)
            if result and result.get('success'):
                result['url'] = url
                return result

        # SPECIAL: Kock & Rock (Mölndal)
        if 'kockochrock' in url.lower() or 'kock & rock' in name.lower() or 'kock och rock' in name.lower():
            result = scrape_kock_rock(url, name, session)
            if result:
                return result

        # SPECIAL: Restaurang Tegel (restaurangtegel.com)
        if 'restaurangtegel' in url.lower() or 'tegel' in name.lower():
            result = scrape_tegel(url, name, session)
            if result:
                return result

        # SPECIAL: Nya Etage (nyaetage.se)
        if 'nyaetage' in url.lower() or 'nya etage' in name.lower():
            result = scrape_nya_etage(url, name, session)
            if result:
                return result

        # SPECIAL: Restaurang Conqrete (conqrete.se)
        if 'conqrete' in url.lower() or 'conqrete' in name.lower():
            result = scrape_conqrete(url, name, session)
            if result:
                return result

        from engine import lunchexperten
        if lunchexperten.is_source(url):
            return lunchexperten.fetch_menu(url, name, swedish_now(), session)

        # SPECIAL: Restaurang Backside (Instagram / bildmeny)
        if 'backside' in url.lower() or 'backside' in name.lower():
            result = scrape_backside(url, name, session)
            if result:
                return result

        # SPECIAL: Allmän hantering av Instagram / Facebook / Bildmenyer
        if any(social in url.lower() for social in ['instagram.com', 'facebook.com', 'fb.com']):
            fb_file = os.path.join(os.path.dirname(__file__), 'fallback_menus.json')
            if os.path.exists(fb_file):
                try:
                    with open(fb_file, 'r', encoding='utf-8') as f:
                        fb_data = json.load(f)
                        for key, fb_val in fb_data.items():
                            if key.lower() in name.lower() or fb_val.get('url', '').rstrip('/') == url.rstrip('/'):
                                if _menu_cache_usable(fb_val):
                                    return dict(fb_val, fallback_used=True, source='Saved menu (fallback)')
                except Exception as e:
                    print(f"Fallback menus lookup error: {e}")

            desc = "Dagens lunch & buffé.\n\nVeckans lunchmeny publiceras som bild på Instagram.\nKlicka på länken ovan för att se aktuell bildmeny."
            return {
                'name': name,
                'url': url,
                'menu': desc,
                'menu_sv': desc,
                'menu_en': "Today's lunch & buffet.\n\nWeekly menu published as image on Instagram.\nClick the link above to view.",
                'success': False,
                'source': 'Instagram Bildmeny',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }

        # Kolla om URL:en är en direkt PDF-länk
        if url.lower().endswith('.pdf'):
            menu_text = format_menu_text(scrape_pdf(url, headers))
            return {
                'name': name,
                'url': url,
                'menu': menu_text,
                'success': True,
                'source': 'PDF',
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }

        response = session.get(url, timeout=7)
        response.raise_for_status()

        # Försök detektera encoding
        if response.encoding == 'ISO-8859-1':
            response.encoding = response.apparent_encoding

        soup = BeautifulSoup(response.text, 'lxml')

        direct_site = direct_lunch_site(url)
        now = swedish_now()
        if direct_site == 'made-in-china':
            result = dict(name=name, url=url, source='HTML (Made In China)', scraped_at=now.strftime('%Y-%m-%d %H:%M'))
            try:
                menu, dishes = extract_made_in_china(soup)
            except ValueError as error:
                return dict(result, success=False, menu='', error=str(error))
            return dict(result, success=True, menu=menu, lunch_dishes=dishes, detected_lang='en')
        if direct_site == 'albatross':
            result = dict(name=name, url=url, source='Albatross Golfkrog', menu_source_url=ALBATROSS_LUNCH,
                          scraped_at=now.strftime('%Y-%m-%d %H:%M'))
            try:
                menu = extract_albatross_menu(response.text, now)
            except ValueError as error:
                return dict(result, success=False, menu='', error=str(error))
            return dict(result, success=True, menu=menu, menu_year=now.isocalendar().year,
                        menu_week=now.isocalendar().week)
        if mr_tomato_url(url):
            dishes = extract_mr_tomato_dishes(soup)
            result = dict(name=name, url=url, source='HTML', scraped_at=now.strftime('%Y-%m-%d %H:%M'))
            if not dishes:
                return dict(result, success=False, menu='', error='Mr Tomatos lunchmeny saknar rätter')
            menu = '\n\n'.join('\n'.join(filter(None, (d['title'], d['description']))) for d in dishes)
            return dict(result, success=True, menu=menu, lunch_dishes=dishes)
        if direct_site == 'malins':
            try:
                menu_text = extract_malins_menu(response.text, now)
                if len(menu_text) < 50:
                    raise ValueError('Malins Skafferis aktuella veckomeny saknar tillräckligt innehåll')
            except ValueError as error:
                return {
                    'name': name, 'url': url, 'menu': '', 'success': False,
                    'source': 'Malins Skafferi', 'error': str(error),
                    'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
                }
            return {
                'name': name, 'url': url, 'menu': menu_text, 'success': True,
                'source': 'Malins Skafferi', 'menu_week': now.isocalendar().week,
                'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
            }
        if direct_site == 'stora-holm':
            try:
                menu_text = extract_stora_holm_menu(response.text, now)
            except ValueError as error:
                return {
                    'name': name, 'url': url, 'menu': '', 'success': False,
                    'source': 'Stora Holm Säteri', 'error': str(error),
                    'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
                }
            return {
                'name': name, 'url': url, 'menu': menu_text, 'success': True,
                'source': 'Stora Holm Säteri', 'menu_week': now.isocalendar().week,
                'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
            }
        if direct_site == 'star-bowling':
            try:
                menu_text = format_menu_text(
                    extract_star_bowling_menu(response.text, now)
                )
            except ValueError as error:
                return {
                    'name': name, 'url': url, 'menu': '', 'success': False,
                    'source': 'Star Bowling', 'error': str(error),
                    'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
                }
            return {
                'name': name, 'url': url, 'menu': menu_text, 'success': True,
                'source': 'Star Bowling', 'menu_week': now.isocalendar().week,
                'menu_date': now.date().isoformat(),
                'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
            }
        if direct_site == 'sultan-grill':
            menu_url = urljoin(url, 'lunch-menu.txt')
            try:
                menu_response = session.get(menu_url, timeout=7)
                menu_response.raise_for_status()
                menu_text = format_menu_text(
                    parse_sultan_menu(menu_response.content.decode('utf-8-sig'), now)
                )
            except (requests.RequestException, UnicodeDecodeError, ValueError) as error:
                return {
                    'name': name, 'url': url, 'menu': '', 'success': False,
                    'source': f'Sultan Grill: {menu_url}', 'error': str(error),
                    'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
                }
            return {
                'name': name, 'url': url, 'menu': menu_text, 'success': True,
                'source': f'Sultan Grill: {menu_url}',
                'menu_week': now.isocalendar().week,
                'scraped_at': now.strftime('%Y-%m-%d %H:%M'),
            }

        # Först: leta efter PDF-länkar på sidan
        pdf_links = find_pdf_links(soup, url)
        if pdf_links:
            # Försök hämta första (mest relevanta) PDF:en
            try:
                pdf_text = scrape_pdf(pdf_links[0]['url'], headers)
                pdf_text = format_menu_text(pdf_text)
                if pdf_text and len(pdf_text) > 50:
                    return {
                        'name': name,
                        'url': url,
                        'menu': pdf_text,
                        'success': True,
                        'source': f"PDF: {pdf_links[0]['url']}",
                        'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                    }
            except Exception:
                pass  # Fallback till HTML-scraping

        # Leta efter iframe med menyinnehåll (t.ex. Mashie, Kvartersmenyn)
        # Men INTE om vi redan är på en meny-tjänst-sida (annars följer vi fel länkar)
        menu_services_in_url = ['mashie', 'matildaplatform', 'kvartersmenyn', 'sodexo']
        already_on_menu_service = any(service in url.lower() for service in menu_services_in_url)

        if not already_on_menu_service:
            menu_iframe = find_menu_iframe(soup, url)
            if menu_iframe:
                try:
                    iframe_response = session.get(menu_iframe['url'], timeout=6)
                    iframe_response.raise_for_status()
                    if iframe_response.encoding == 'ISO-8859-1':
                        iframe_response.encoding = iframe_response.apparent_encoding
                    iframe_soup = BeautifulSoup(iframe_response.text, 'lxml')

                    # Extrahera text från iframe
                    iframe_text = iframe_soup.get_text(separator='\n', strip=True)
                    iframe_text = format_menu_text(iframe_text)
                    if iframe_text and len(iframe_text) > 50:
                        return {
                            'name': name,
                            'url': url,
                            'menu': iframe_text,
                            'success': True,
                            'source': f"iframe ({menu_iframe['service']}): {menu_iframe['url']}",
                            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                        }
                except Exception:
                    pass  # Fallback till vanlig HTML-scraping

        # Leta efter länk till lunch-undersida och följ den
        lunch_page_url = None if direct_site else find_lunch_page_link(soup, url)
        if lunch_page_url:
            try:
                lunch_response = session.get(lunch_page_url, timeout=6)
                lunch_response.raise_for_status()
                if lunch_response.encoding == 'ISO-8859-1':
                    lunch_response.encoding = lunch_response.apparent_encoding
                lunch_soup = BeautifulSoup(lunch_response.text, 'lxml')

                # Kolla om lunch-sidan har PDF
                lunch_pdf_links = find_pdf_links(lunch_soup, lunch_page_url)
                if lunch_pdf_links:
                    try:
                        pdf_text = format_menu_text(scrape_pdf(lunch_pdf_links[0]['url'], headers))
                        if pdf_text and len(pdf_text) > 50:
                            return {
                                'name': name,
                                'url': url,
                                'menu': pdf_text,
                                'success': True,
                                'source': f"PDF från {lunch_page_url}",
                                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                            }
                    except Exception:
                        pass

                # Använd find_lunch_content för att hitta menyn (filtrerar bort öppettider etc.)
                lunch_sections = find_lunch_content(lunch_soup, lunch_page_url)
                if lunch_sections:
                    lunch_text = '\n\n'.join([s['content'] for s in lunch_sections[:3]])
                else:
                    lunch_text = lunch_soup.get_text(separator='\n', strip=True)
                lunch_text = format_menu_text(lunch_text)
                if lunch_text and len(lunch_text) > 50:
                    return {
                        'name': name,
                        'url': url,
                        'menu': lunch_text,
                        'success': True,
                        'source': f"Lunch-sida: {lunch_page_url}",
                        'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                    }
            except Exception:
                pass  # Fallback till huvudsidan

        # Hitta lunch-innehåll från HTML
        # Försök HTML-strukturbaserad extraktion (h-taggar + fetstil för veckodagar)
        soup_days = BeautifulSoup(response.text, 'lxml')
        html_text = get_text_with_html_day_markers(soup_days)
        html_text = format_menu_text(html_text)
        html_weekdays = len(re.findall(r'\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag)\b', html_text, re.IGNORECASE))

        if html_weekdays >= 2:
            menu_text = html_text
            source = 'HTML (dag-struktur)'
        else:
            # Fallback: sök efter sektioner med veckodagar
            sections = find_lunch_content(soup, url)
            if sections:
                menu_text = '\n\n'.join([s['content'] for s in sections[:3]])
            else:
                menu_text = extract_menu_text(soup)
            menu_text = format_menu_text(menu_text)
            source = 'HTML'

        return {
            'name': name,
            'url': url,
            'menu': menu_text,
            'success': True,
            'source': source,
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }
    except requests.RequestException as e:
        status = getattr(getattr(e, 'response', None), 'status_code', None)
        if status == 403:
            # Bot-skydd (t.ex. Cloudflare) blockerar oss, men Googles servrar kan ofta hämta sidan
            reasons = ['direkthämtning: HTTP 403']
            text = fetch_menu_via_gemini(url, reasons)
            if text:
                return {
                    'name': name,
                    'url': url,
                    'menu': text,
                    'success': True,
                    'source': 'Gemini (url_context)',
                    'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                }
            return {
                'name': name,
                'url': url,
                'menu': 'Kunde inte hämta menyn. ' + '; '.join(reasons),
                'success': False,
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }
        return {
            'name': name,
            'url': url,
            'menu': f'Kunde inte hämta sidan: {str(e)}',
            'success': False,
            'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
        }

@app.route('/display')
def display_bookmark():
    query = request.query_string.decode('latin-1')
    return redirect(url_for('display') + ('?' + query if query else ''), code=301)


@app.route('/')
def display():
    """Huvudsida - visa lunchmenyer."""
    restaurants = public_restaurants()
    links = {r['name']: url_for('restaurant_page', slug=slug) for slug, r in restaurants.items()}
    now = swedish_now()
    cached = (get_cached_menus() or {}).get('menus', [])
    initial_cards = []
    render_entries = []
    for slug, restaurant in restaurants.items():
        menu = public_cached_menu(restaurant, cached, now)
        day, week = menu_sections_for_date(menu, now)
        show_week = bool(week and (now.weekday() >= 5 or not day))
        initial_cards.append(dict(restaurant=restaurant, slug=slug, weekly=show_week,
                                  text=week if show_week else day))
        render_entries.append(dict(
            menu=dict(name=restaurant['name'], url=restaurant['url'], success=bool(day or week),
                      menu=strip_menu_footers(menu.get('menu_sv') or menu.get('menu', '')), lunch_dishes=menu.get('lunch_dishes')),
            path=links[restaurant['name']], area=restaurant.get('area'),
            initial=dict(domain=(urlsplit(restaurant['url']).hostname or '').removeprefix('www.'),
                         date=now.date().isoformat(), weekly=show_week)))
    from engine.homepage_cards import render_cards
    import quickjs
    try:
        card_html = render_cards(json.dumps(render_entries, ensure_ascii=False), now.isoweekday() % 7)
    except quickjs.JSException:
        app.logger.exception('Homepage card formatting failed; serving readable menu text')
        card_html = ''
    return render_template('display.html', version=VERSION, build_id=BUILD_ID, profile_links=links,
                           initial_card_html=card_html,
                           initial_cards=initial_cards, menu_date=now.date().isoformat(),
                           municipalities=area_directory(restaurants)[0]), 200, {'Cache-Control': 'no-cache'}


def public_restaurants():
    known_ids = {p['id']: slug for slug, p in RESTAURANT_PROFILES.items()}
    known_names = {p['name']: slug for slug, p in RESTAURANT_PROFILES.items()}
    directory = {}
    for r in load_urls():
        if not r.get('enabled', True):
            continue
        # Pin the path to the registration rather than changing it on rename.
        rid = r.get('id')
        slug = known_ids.get(rid, 'id-' + str(rid)) if rid else known_names.get(r['name'], slugify_name(r['name']).replace('_', '-'))
        directory[slug] = {**RESTAURANT_PROFILES.get(slug, {}), **r}
    return directory


@app.get('/restaurang/<slug>')
def restaurant_page(slug):
    restaurant = public_restaurants().get(slug)
    if not restaurant:
        abort(404)
    now = swedish_now()
    menus = (get_cached_menus() or {}).get('menus', [])
    day, week = public_menu_sections(restaurant, menus, now)
    return render_template('restaurant_page.html', version=VERSION, restaurant=restaurant,
                           slug=slug, date=now.date().isoformat(), week=now.isocalendar()[1],
                           today_menu=day, week_menu=week, area_slug=public_area_slug(restaurant))


def public_menu_sections(restaurant, menus, now):
    return menu_sections_for_date(public_cached_menu(restaurant, menus, now), now)


def public_cached_menu(restaurant, menus, now):
    menu = next((m for m in menus if m.get('success') and
                 (m.get('name') == restaurant['name'] or m.get('url') == restaurant['url']) and _menu_cache_usable(m)), {})
    if menu.get('menu_date') and menu['menu_date'] != now.date().isoformat():
        return {}
    return menu


def menu_sections_for_date(menu, now):
    text = (menu.get('menu_sv') or menu.get('menu') or '').strip()
    day = ''
    dated_today = menu.get('menu_date') == now.date().isoformat()
    if text:
        section = extract_today_section(text)
        if dated_today or section.strip() != text:
            day = section
    return day, '' if dated_today else text


PUBLIC_ORIGIN = 'https://www.lunchdejt.se'


@app.get('/robots.txt')
def robots_txt():
    return Response(f'User-agent: *\nAllow: /\n\nSitemap: {PUBLIC_ORIGIN}/sitemap.xml\n',
                    mimetype='text/plain')


@app.get('/sitemap.xml')
def sitemap_xml():
    paths = [url_for('display')]
    restaurants = public_restaurants()
    paths.extend(url_for('area_page', slug=s) for s in sorted(area_directory(restaurants)[1]))
    paths.extend(url_for('restaurant_page', slug=s) for s in sorted(restaurants))
    root = ET.Element('urlset', xmlns='http://www.sitemaps.org/schemas/sitemap/0.9')
    for path in paths:
        ET.SubElement(ET.SubElement(root, 'url'), 'loc').text = PUBLIC_ORIGIN + path
    return Response(ET.tostring(root, encoding='utf-8', xml_declaration=True), mimetype='application/xml')


@app.after_request
def exclude_internal_pages_from_search(response):
    if request.endpoint == 'demo' or request.path == '/admin' or request.path.startswith('/admin/'):
        response.headers['X-Robots-Tag'] = 'noindex'
    return response


def guide_slug(label):
    return slugify_name(label).replace('_', '-')


def public_area_slug(restaurant):
    city = restaurant.get('municipality')
    if not city:
        return None
    area = restaurant.get('area', '').split(',')[0].strip()
    if not area or area == city:
        return guide_slug(city)
    if city == 'Göteborg':
        return guide_slug(area)  # Keep the published Göteborg neighbourhood URLs.
    return guide_slug(city) + '-' + guide_slug(area)


def area_directory(restaurants):
    cities, guides = {}, {}
    for profile_slug, r in restaurants.items():
        city = r.get('municipality')
        if not city:
            continue
        city_slug = guide_slug(city)
        group = cities.setdefault(city, dict(slug=city_slug, areas={}))
        guides.setdefault(city_slug, dict(name=city, members=[]))['members'].append(profile_slug)
        area_slug = public_area_slug(r)
        if area_slug != city_slug:
            name = r['area'].split(',')[0].strip()
            guides.setdefault(area_slug, dict(name=name, members=[]))['members'].append(profile_slug)
            group['areas'][name] = area_slug
        group['count'] = len(guides[city_slug]['members'])
    return cities, guides


@app.get('/lunch/<slug>')
def area_page(slug):
    restaurants = public_restaurants()
    guide = area_directory(restaurants)[1].get(slug)
    if not guide:
        abort(404)
    now = swedish_now()
    menus = (get_cached_menus() or {}).get('menus', [])
    entries = []
    for profile_slug in guide['members']:
        r = restaurants[profile_slug]
        day, week = public_menu_sections(r, menus, now)
        entries.append(dict(restaurant=r, slug=profile_slug, day=day, week=week))
    return render_template('area_page.html', version=VERSION, slug=slug, area=guide['name'],
                           date=now.date().isoformat(), entries=entries)

@app.route('/demo')
def demo():
    """Scrape Lab utan adminlösenord."""
    return render_template('demo.html', version=VERSION)


@app.get('/profil')
def watch_profile():
    lang = 'en' if request.args.get('lang') == 'en' else 'sv'
    return render_template('watch_profile.html', version=VERSION, lang=lang)


@app.route('/tipsa', methods=['GET', 'POST'])
def suggest_restaurant():
    lang = 'en' if request.args.get('lang') == 'en' else 'sv'
    if request.method == 'GET':
        return render_template('suggest_restaurant.html', version=VERSION, lang=lang,
                               name='', url='', sent=session.pop('restaurant_tip_sent', False))

    name = request.form.get('name', '').strip()
    url = request.form.get('url', '').strip()
    context = dict(version=VERSION, lang=lang, name=name[:120], url=url[:2048])
    if not name or len(name) > 120 or len(url) > 2048:
        return render_template('suggest_restaurant.html', **context, error='invalid'), 400

    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or '').encode('idna').decode('ascii')
        valid_url = (
            parsed.scheme in ('http', 'https')
            and not any(char.isspace() or ord(char) < 32 or char == '\\' for char in url)
            and parsed.username is None and parsed.password is None and parsed.port is None
            and re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}', hostname, re.I)
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        return render_template('suggest_restaurant.html', **context, error='invalid'), 400

    entry = {
        'name': name, 'url': parsed._replace(fragment='').geturl(), 'source_index': None,
        'note': 'Restaurangtips från Lunchdejt', 'public_suggestion': True,
        'created_at_str': swedish_now().isoformat(), 'read': False,
    }
    key = hashlib.sha256(entry['url'].encode()).hexdigest()
    if db is not None:
        try:
            db.collection('restaurants_staging').document(f'tip-{key}').create(entry)
        except AlreadyExists:
            pass
        except GoogleAPICallError:
            app.logger.exception('Could not save restaurant suggestion')
            return render_template('suggest_restaurant.html', **context, error='storage'), 503
    else:
        app.logger.warning('Restaurant suggestion storage is not configured')
        return render_template('suggest_restaurant.html', **context, error='storage'), 503
    session['restaurant_tip_sent'] = True
    return redirect(url_for('suggest_restaurant', lang=lang), code=303)


@app.route('/api/urls', methods=['GET'])
def get_urls():
    """Hämta alla sparade URL:er."""
    return jsonify(load_urls())

@app.route('/api/restaurant-info', methods=['GET'])
def api_restaurant_info():
    """Hämta kontakt- och öppettidsuppgifter för en registrerad restaurang."""
    name = request.args.get('name', '').strip()
    restaurant = next((item for item in load_urls() if item.get('name') == name), None)
    if not restaurant:
        return jsonify({'error': 'Restaurangen hittades inte'}), 404
    try:
        info = get_restaurant_info(restaurant['url'])
        return jsonify({'url': restaurant['url'], **info})
    except requests.RequestException:
        return jsonify({'url': restaurant['url'], 'opening_hours': [], 'phone': '', 'email': '', 'address': ''})

def slugify_name(text: str) -> str:
    """Generate a clean identifier slug from restaurant name."""
    clean = text.lower()
    clean = clean.replace('å', 'a').replace('ä', 'a').replace('ö', 'o')
    clean = re.sub(r'[^a-z0-9\s_-]', '', clean)
    clean = re.sub(r'[\s-]+', '_', clean).strip('_')
    return clean or "restaurant"


def save_golden_facit(rest_id: str, name: str, url: str, days: list):
    """Save golden facit file so regression tests are locked in."""
    try:
        golden_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "golden_data")
        os.makedirs(golden_dir, exist_ok=True)
        golden_path = os.path.join(golden_dir, f"{rest_id}.json")

        items = []
        expected_days = []
        if days:
            for d in days:
                day_name = getattr(d, 'day', None) or (d.get('day') if isinstance(d, dict) else None)
                if day_name and day_name not in expected_days:
                    expected_days.append(day_name)
                day_dishes = getattr(d, 'dishes', None) or (d.get('dishes', []) if isinstance(d, dict) else [])
                for dish_item in day_dishes:
                    d_name = getattr(dish_item, 'dish', None) or (dish_item.get('dish') or dish_item.get('name') if isinstance(dish_item, dict) else str(dish_item))
                    d_price = getattr(dish_item, 'price', None) or (dish_item.get('price') if isinstance(dish_item, dict) else None)
                    if d_name and len(str(d_name).strip()) > 2:
                        items.append({
                            "name": str(d_name).strip()[:100],
                            "price": d_price or 125
                        })
        if not items:
            items = [{"name": f"Dagens lunch på {name}", "price": 125}]
        if not expected_days:
            expected_days = ["Måndag"]

        data = {
            "restaurant_id": rest_id,
            "restaurant_name": name,
            "url": url,
            "expected_days": expected_days,
            "min_dishes_per_day": 1,
            "golden_sample": {
                "restaurant": name,
                "items": items[:5]
            }
        }
        with open(golden_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Notice: Could not write golden facit file (read-only environment): {e}")


def save_restaurant_config(rest_id: str, name: str, url: str):
    """Ensure restaurant is tracked in config/restaurants.json."""
    try:
        if not os.path.exists(RESTAURANTS_CONFIG_FILE):
            return
        with open(RESTAURANTS_CONFIG_FILE, "r", encoding="utf-8") as f:
            configs = json.load(f)

        for cfg in configs:
            if cfg.get("id") == rest_id or cfg.get("url") == url:
                return  # Redan registrerad

        configs.append({
            "id": rest_id,
            "name": name,
            "url": url,
            "enabled": True,
            "fetcher": {"type": "http"},
            "extractor": {"type": "auto"}
        })
        with open(RESTAURANTS_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(configs, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Notice: Could not update config file (read-only environment): {e}")


@app.route('/api/urls', methods=['POST'])
def add_url():
    """Lägg till en ny URL med automatisk verifiering, facit-låsning och cache-uppdatering."""
    try:
        data = request.json or {}
        url = data.get('url', '').strip()
        name = data.get('name', '').strip()
        start_disabled = bool(data.get('start_disabled', False))
        skip_validation = bool(data.get('skip_validation', False))

        if not url:
            return jsonify({'error': 'URL krävs'}), 400

        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url

        if not name:
            name = url.split('/')[2]  # Använd domännamn som namn

        is_social_or_image = any(s in url.lower() for s in ['instagram.com', 'facebook.com', 'fb.com'])
        if is_social_or_image:
            skip_validation = True

        urls = load_urls()

        # Kolla om URL redan finns
        if any(u['url'].rstrip('/').lower() == url.rstrip('/').lower() for u in urls):
            return jsonify({'error': 'Restaurangen finns redan inlagd'}), 400

        rest_id = slugify_name(name)

        # 1. KÖR AUTOMATISK VERIFIERING OM INTE SKIP_VALIDATION
        scraped_res = None
        days = []
        total_dishes = 0
        if not skip_validation:
            try:
                # Använd snabb rå skrapning för att undvika långsamma LLM-anrop/timeouts på Vercel
                scraped_res = _scrape_url_raw(url, name, lang='sv')
            except Exception as e:
                return jsonify({'error': f'Kunde inte nå webbplatsen: {e}'}), 400

            menu_text = (scraped_res.get('menu') or '').strip() if scraped_res else ''
            if not scraped_res or not scraped_res.get('success') or not menu_text or menu_text.startswith('Kunde inte'):
                err_msg = menu_text or 'Ingen menytext kunde hämtas från sidan.'
                return jsonify({'error': f'Kunde inte hitta lunchmeny på sidan: {err_msg}'}), 400

            scraped_res['menu_sv'] = menu_text
            scraped_res['menu_en'] = menu_text
            scraped_res['lang'] = 'sv'

            # Normalisera och validera
            if ENGINE_AVAILABLE:
                days = normalize_text_to_days(menu_text, use_ai=False)
                weekly_res = WeeklyMenuResult(
                    restaurant_id=rest_id,
                    name=name,
                    url=url,
                    success=scraped_res.get('success', False),
                    source=scraped_res.get('source', 'HTML'),
                    raw_text=menu_text,
                    formatted_menu=menu_text,
                    days=days
                )
                is_valid, issues = validate_menu_result(weekly_res)
                if not is_valid:
                    return jsonify({
                        'error': f'Menyn uppfyllde inte kvalitetskraven: {"; ".join(issues)}. Kontrollera att direktlänken leder till dagens lunch.'
                    }), 400

            total_dishes = sum(len(getattr(d, 'dishes', [])) for d in days) if days else 0
        else:
            # För sociala medier eller manuellt skip_validation:
            # Försök först hämta med specialscraper (som t.ex. Backside) eller fallback
            try:
                scraped_res = _scrape_url_raw(url, name, lang='sv')
            except Exception:
                scraped_res = None

            from engine import lunchexperten
            if lunchexperten.is_source(url) and (not scraped_res or not scraped_res.get('success')):
                return jsonify(error=(scraped_res or {}).get('error') or 'Ingen verifierad Facebook-meny'), 422
            if not scraped_res or not scraped_res.get('success'):
                desc = "Dagens lunch & buffé.\n\nVeckans lunchmeny publiceras som bild på Instagram/Facebook.\nKlicka på länken ovan för att se aktuell bildmeny."
                scraped_res = {
                    'name': name,
                    'url': url,
                    'menu': desc,
                    'menu_sv': desc,
                    'menu_en': "Today's lunch & buffet.\n\nWeekly menu published as image on Instagram/Facebook.\nClick the link above to view.",
                    'success': True,
                    'source': 'Sociala medier / Bildmeny',
                    'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
                }

            menu_text = (scraped_res.get('menu') or '').strip()
            if ENGINE_AVAILABLE and menu_text:
                days = normalize_text_to_days(menu_text, use_ai=False)
                total_dishes = sum(len(getattr(d, 'dishes', [])) for d in days) if days else 0

        # 2. SPARA TILL DATABAS
        if db:
            add_url_to_db(url, name, enabled=not start_disabled)
        else:
            urls.append({'url': url, 'name': name, 'enabled': not start_disabled})
            save_urls(urls)

        # 3. SPARA TILL RESTAURANTS_CONFIG & GOLDEN FACIT (safe om serverless disk är skrivskyddad)
        save_restaurant_config(rest_id, name, url)
        save_golden_facit(rest_id, name, url, days)

        # 4. UPPDATERA DAGENS CACHE SÅ KORTET SYNS DIREKT PÅ HEMSIDAN
        if scraped_res and not start_disabled:
            try:
                cached_doc = get_cached_menus()
                existing_menus = cached_doc.get('menus', []) if cached_doc else []
                merged = [m for m in existing_menus if m.get('name') != name and m.get('url') != url]
                merged.append(scraped_res)
                save_menus_to_cache(merged)
            except Exception as e:
                print(f"Cache update error for newly added restaurant: {e}")

        day_info = f"{len(days)} dagar och {total_dishes} rätter" if days else "menytext"
        return jsonify({
            'success': True,
            'url': url,
            'name': name,
            'enabled': not start_disabled,
            'days_count': len(days),
            'dishes_count': total_dishes,
            'message': f'Restaurang "{name}" verifierad ({day_info} hittade) och tillagd i menyerna!'
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Serverfel vid tillägg av restaurang: {str(e)}'}), 500

@app.route('/api/urls/<int:index>', methods=['DELETE'])
def delete_url(index):
    """Ta bort en URL."""
    urls = load_urls()

    if 0 <= index < len(urls):
        removed = urls[index]

        # Use Firebase if available
        if db:
            delete_url_from_db(index)
        else:
            urls.pop(index)
            save_urls(urls)

        return jsonify({'success': True, 'removed': removed})

    return jsonify({'error': 'Ogiltig index'}), 400

@app.route('/api/urls/<int:index>/toggle', methods=['POST'])
def toggle_url(index):
    """Växla enabled-status för en URL."""
    new_state = toggle_url_enabled(index)
    if new_state is not None:
        return jsonify({'success': True, 'enabled': new_state})
    return jsonify({'error': 'Ogiltig index'}), 400

@app.route('/api/storage', methods=['GET'])
def get_storage():
    """Returnera information om lagring."""
    return jsonify(get_storage_info())

@app.route('/api/version', methods=['GET'])
def get_version():
    """Returnera aktuell version."""
    return jsonify({'version': VERSION, 'build': BUILD_ID}), 200, {'Cache-Control': 'no-store'}

@app.route('/api/cleanup', methods=['POST'])
def cleanup_duplicates():
    """Ta bort dubbletter från Firestore."""
    if not db:
        return jsonify({'error': 'Firebase not enabled'}), 400

    try:
        docs = db.collection(COLLECTION_NAME).stream()
        seen_urls = {}
        duplicates_removed = 0

        for doc in docs:
            data = doc.to_dict()
            url = data.get('url', '')

            if url in seen_urls:
                # This is a duplicate - delete it
                db.collection(COLLECTION_NAME).document(doc.id).delete()
                duplicates_removed += 1
            else:
                seen_urls[url] = doc.id

        return jsonify({
            'success': True,
            'duplicates_removed': duplicates_removed,
            'unique_urls': len(seen_urls)
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def strip_menu_footers(text):
    """Ta bort kända footer-fragment vid svarstid (hanterar även gammal cache)."""
    # Klipper texten vid kända footer-markörer oavsett var de hittades
    footer_patterns = [
        r'\nINKL\s*:',
        r'\nOBS!\s*Med reservation',
        r'\nMed reservation för eventuella',
        r'Vill du få vår lunchmeny på mail\?.*',
    ]
    for pattern in footer_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if match and match.start() > 50:
            text = text[:match.start()]
    return text.strip()


def detect_device(ua):
    """Klassificera enhet baserat på User-Agent."""
    u = ua.lower()
    if 'mobile' in u or 'iphone' in u or ('android' in u and 'mobile' in u):
        return 'Mobil'
    if 'tablet' in u or 'ipad' in u or ('android' in u and 'mobile' not in u):
        return 'Surfplatta'
    return 'Dator'


@app.after_request
def set_visitor_cookie(response):
    """Sätt anonym sessionsidentifierare (cookie) om den saknas."""
    if (request.method == 'GET' and request.endpoint in ('display', 'admin', 'demo')
            and response.status_code == 200 and not skip_visit_request()):
        response.cache_control.private = True
        visitor_id = request.cookies.get('lunch_uid')
        if not visitor_id or len(visitor_id) > 36:
            response.set_cookie('lunch_uid', uuid.uuid4().hex[:16], max_age=180 * 24 * 3600,
                                httponly=True, samesite='Lax')
    return response


def skip_visit_request():
    purpose = ' '.join(request.headers.get(h, '') for h in ('Sec-Purpose', 'Purpose', 'X-Purpose')).lower()
    ua = request.headers.get('User-Agent', '').lower()
    bots = ('bot', 'crawler', 'spider', 'scraper', 'curl', 'python-requests', 'python-urllib', 'wget',
            'bytespider', 'ahrefs', 'semrush')
    return 'prefetch' in purpose or 'preview' in purpose or any(kw in ua for kw in bots)


def track_visit(page):
    """Spara ett sidbesök i Firestore för analytics med deduplicering och prefetch-filter."""
    visitor_id = request.cookies.get('lunch_uid')
    if not db or not visitor_id or len(visitor_id) > 36 or skip_visit_request():
        return
    try:
        ua = request.headers.get('User-Agent', '').lower()

        today = swedish_now().strftime('%Y-%m-%d')
        now_dt = swedish_now()
        now_time_str = now_dt.strftime('%H:%M')
        now_ts = int(now_dt.timestamp())

        doc_ref = db.collection('analytics').document(today)

        visit_entry = {
            'time': now_time_str,
            'page': page,
            'device': detect_device(ua),
            'ip': visitor_id,
            'ts': now_ts
        }

        doc_ref.set({
            'date': today,
            'visits': firestore.Increment(1),
            'unique_visitors': firestore.ArrayUnion([visitor_id]),
            'visit_log': firestore.ArrayUnion([visit_entry]),
        }, merge=True)
    except Exception:
        app.logger.exception('Could not record page visit')


@app.route('/api/track', methods=['POST'])
def api_track():
    """Ta emot ett sidbesök från klienten."""
    data = request.get_json(silent=True) or {}
    page = data.get('page') if isinstance(data, dict) else None
    if page not in ('/', '/demo', '/admin'):
        return jsonify(error='Ogiltig sida'), 400
    if page == '/admin' and not session.get('admin'):
        abort(401)
    track_visit(page)
    return jsonify({'ok': True})


@app.route('/api/analytics', methods=['GET'])
def api_analytics():
    """Returnera besöksstatistik för de senaste N dagarna."""
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    days = min(int(request.args.get('days', 7)), 90)
    today = swedish_now().date()
    result = []

    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        date_str = d.strftime('%Y-%m-%d')
        visits = 0
        unique = 0

        if db:
            try:
                doc = db.collection('analytics').document(date_str).get()
                if doc.exists:
                    data = doc.to_dict()
                    visits = data.get('visits', 0)
                    unique = len(data.get('unique_visitors', []))
            except Exception:
                pass

        result.append({'date': date_str, 'visits': visits, 'unique': unique})

    return jsonify(result)


@app.route('/api/analytics/today-detail', methods=['GET'])
def api_analytics_today_detail():
    """Returnera unika besökare för idag, grupperade per visitor_id med deduplicerad besökshistorik."""
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    today = swedish_now().strftime('%Y-%m-%d')
    if not db:
        return jsonify([])
    try:
        doc = db.collection('analytics').document(today).get()
        if not doc.exists:
            return jsonify([])
        log = doc.to_dict().get('visit_log', [])
        # Sortera alla händelser efter timestamp eller klockslag
        log.sort(key=lambda x: x.get('ts') or x.get('time', ''))
        
        visitors = {}
        for e in log:
            vid = e.get('ip', 'unknown')
            if vid not in visitors:
                visitors[vid] = {
                    'device': e.get('device', '?'),
                    'first_visit': e.get('time', ''),
                    'pages': []
                }
            
            page = e.get('page', '/')
            time_str = e.get('time', '')
            ts = e.get('ts', 0)
            
            # Deduplicera konsekutiva identiska sidladdningar inom samma minut / < 60s
            existing_pages = visitors[vid]['pages']
            if existing_pages:
                last_page = existing_pages[-1]
                is_same_page = (last_page.get('page') == page)
                is_same_time = (last_page.get('time') == time_str)
                is_rapid = bool(ts and last_page.get('ts') and (abs(ts - last_page.get('ts')) < 60))
                if is_same_page and (is_same_time or is_rapid):
                    continue

            visitors[vid]['pages'].append({
                'time': time_str,
                'page': page,
                'ts': ts
            })

        # Bygg respons med sekventiella besöksnummer
        result = [
            {
                'visitor': i + 1,
                'device': v['device'],
                'first_visit': v['first_visit'],
                'pages': v['pages']
            }
            for i, v in enumerate(visitors.values())
        ]
        return jsonify(result)
    except Exception as e:
        print(f"Analytics today detail error: {e}")
        return jsonify([])


@app.route('/analytics')
def legacy_analytics():
    return redirect(url_for('admin_analytics'))


@app.route('/admin/analytics')
def admin_analytics():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('analytics.html', version=VERSION)


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Login-sida för admin."""
    error = None
    if request.method == 'POST':
        pw = request.form.get('password', '')
        if pw == ADMIN_PASSWORD:
            session['admin'] = True
            return redirect(url_for('admin'))
        error = 'Fel lösenord'
    return render_template('admin_login.html', error=error, version=VERSION)


@app.route('/admin/logout', methods=['POST'])
def admin_logout():
    """Logga ut från admin."""
    session.pop('admin', None)
    return redirect(url_for('admin_login'))


@app.route('/admin')
def admin():
    """Admin-panel (kräver inloggning)."""
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('admin.html', version=VERSION, section='overview', **restaurant_tips_context()), 200, {
        'Cache-Control': 'private, no-store',
    }


@app.route('/admin/<any(restauranger,"scrape-lab"):section>')
def admin_workspace(section):
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('admin.html', version=VERSION, section=section), 200, {
        'Cache-Control': 'private, no-store',
    }


def restaurant_tips_context():
    if db is None:
        return {'tips': [], 'tips_unavailable': True}
    try:
        query = db.collection('restaurants_staging').where(
            filter=FieldFilter('public_suggestion', '==', True)
        )
        tips = [dict(doc.to_dict(), id=doc.id) for doc in query.stream(retry=None, timeout=5)]
    except GoogleAPICallError:
        app.logger.exception('Could not load restaurant suggestions')
        return {'tips': [], 'tips_unavailable': True}
    tips.sort(key=lambda entry: (entry.get('created_at_str', ''), entry['id']), reverse=True)
    return {'tips': tips, 'tips_unavailable': False}


@app.route('/admin/restaurangtips/summary')
def admin_restaurant_tips_summary():
    if not session.get('admin'):
        return '', 401
    context = restaurant_tips_context()
    return (
        render_template('admin_restaurant_tips_summary.html', **context),
        503 if context['tips_unavailable'] else 200,
        {'Cache-Control': 'private, no-store'},
    )


@app.route('/admin/restaurangtips')
def admin_restaurant_tips():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('admin_restaurant_tips.html', version=VERSION, **restaurant_tips_context()), 200, {
        'Cache-Control': 'private, no-store',
    }


@app.route('/api/admin/restaurangtips/<tip_id>/read', methods=['POST'])
def mark_restaurant_tip_read(tip_id):
    if not session.get('admin'):
        return jsonify(error='Inloggning krävs'), 401
    if db is None:
        return jsonify(error='Restaurangtips är inte tillgängliga'), 503
    try:
        ref = db.collection('restaurants_staging').document(tip_id)
        document = ref.get()
        if not document.exists or not document.to_dict().get('public_suggestion'):
            return jsonify(error='Tipset hittades inte'), 404
        ref.update({'read': True})
    except GoogleAPICallError:
        app.logger.exception('Could not mark restaurant suggestion as read')
        return jsonify(error='Tipset kunde inte markeras som läst'), 503
    return jsonify(success=True)


@app.route('/api/admin/clear-cache', methods=['POST'])
def admin_clear_cache():
    """Rensa dagens menycache från Firestore."""
    if db:
        try:
            db.collection('menu_cache').document('daily').delete()
            return jsonify({'success': True, 'message': '✓ Cache rensad från Firestore.'})
        except Exception as e:
            return jsonify({'success': False, 'message': str(e)}), 500
    return jsonify({'success': True, 'message': '✓ Ingen Firestore-cache att rensa (kör lokalt).'})


CACHE_MENU_KEYS = ('name', 'url', 'menu', 'menu_sv', 'menu_en', 'success', 'source', 'scraped_at', 'lang', 'detected_lang')


@app.route('/api/admin/lab/publish', methods=['POST'])
def lab_publish():
    """Publicera testade menyer. Slås ihop med befintlig cache så att en ofullständig lista inte raderar restauranger."""
    data = request.get_json(silent=True) or {}
    incoming = data.get('menus', [])
    if not isinstance(incoming, list) or not incoming:
        return jsonify({'error': 'Inga menyer att publicera — kör "Testa alla" först.'}), 400

    configured = load_urls()
    known = {u['name']: u['url'] for u in configured}
    existing = (get_cached_menus() or {}).get('menus', [])
    merged = {m.get('name'): m for m in existing if m.get('name') in known}

    accepted = 0
    for m in incoming:
        if not isinstance(m, dict) or m.get('name') not in known:
            continue
        clean = {k: m[k] for k in CACHE_MENU_KEYS if k in m}
        clean['url'] = known[m['name']]  # URL kommer alltid från konfigurationen, aldrig från klienten
        for k in ('menu', 'menu_sv', 'menu_en'):
            if k in clean:
                clean[k] = str(clean[k])[:20000]
        merged[m['name']] = clean
        accepted += 1

    if not accepted:
        return jsonify({'error': 'Inga giltiga restauranger i publiceringen.'}), 400

    save_menus_to_cache([merged[u['name']] for u in configured if u['name'] in merged])
    return jsonify({
        'success': True,
        'message': f'{accepted} menyer publicerade — användarna ser nu testresultaten.',
        'published_at': swedish_now().isoformat()
    })

@app.route('/api/admin/test-scrape', methods=['POST'])
def admin_test_scrape():
    """Skrapa en enskild URL och returnera resultatet (för admin-testsidan)."""
    data = request.get_json(silent=True) or {}
    url = data.get('url', '').strip()
    if not url:
        return jsonify({'error': 'URL krävs', 'success': False}), 400
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    name = data.get('name') or url.split('/')[2]
    lang = data.get('lang', 'sv')
    token = _BYPASS_WEEKLY_CACHE.set(True)  # admin-test ska alltid h\u00e4mta p\u00e5 nytt
    try:
        result = scrape_url(url, name, lang=lang)
    finally:
        _BYPASS_WEEKLY_CACHE.reset(token)
    if result.get('menu'):
        result['menu'] = strip_menu_footers(result['menu'])
    return jsonify(result)


# ── Scrape Lab: staging & version history ────────────────────────────────────

def load_staging():
    """Ladda staging-restauranger."""
    if db:
        try:
            docs = db.collection('restaurants_staging').stream()
            result = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                result.append(data)
            result.sort(key=lambda x: x.get('created_at_str', ''))
            return result
        except Exception as e:
            print(f'Staging load error: {e}')
    if os.path.exists(STAGING_FILE):
        with open(STAGING_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def save_staging_local(entries):
    with open(STAGING_FILE, 'w', encoding='utf-8') as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)


def load_versions():
    """Ladda versionshistorik."""
    if db:
        try:
            docs = db.collection('scraper_versions').stream()
            result = []
            for doc in docs:
                data = doc.to_dict()
                data['id'] = doc.id
                result.append(data)
            result.sort(key=lambda x: x.get('timestamp_str', ''), reverse=True)
            return result[:50]
        except Exception as e:
            print(f'Versions load error: {e}')
    if os.path.exists(VERSIONS_FILE):
        with open(VERSIONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def save_version_entry(entry):
    """Spara en versionssnap."""
    entry['timestamp_str'] = swedish_now().isoformat()
    if db:
        try:
            db.collection('scraper_versions').add(entry)
            return True
        except Exception as e:
            print(f'Version save error: {e}')
    versions = load_versions()
    entry['id'] = uuid.uuid4().hex[:12]
    versions.insert(0, entry)
    versions = versions[:50]
    with open(VERSIONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(versions, f, ensure_ascii=False, indent=2)
    return True


@app.route('/api/admin/staging', methods=['GET'])
def get_staging():
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    return jsonify(load_staging())


@app.route('/api/admin/staging', methods=['POST'])
def add_staging():
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    data = request.get_json(silent=True) or {}
    url = data.get('url', '').strip()
    name = data.get('name', '').strip()
    source_index = data.get('source_index')  # index i live-listan om kopierad
    note = data.get('note', '').strip()

    if not url:
        return jsonify({'error': 'URL krävs'}), 400
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    if not name:
        name = url.split('/')[2]

    entry = {
        'url': url,
        'name': name,
        'source_index': source_index,
        'note': note,
        'created_at_str': swedish_now().isoformat(),
    }
    if db:
        try:
            doc_ref = db.collection('restaurants_staging').add(entry)
            entry['id'] = doc_ref[1].id
            return jsonify({'success': True, **entry})
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    entries = load_staging()
    entry['id'] = uuid.uuid4().hex[:10]
    entries.append(entry)
    save_staging_local(entries)
    return jsonify({'success': True, **entry})


@app.route('/api/admin/staging/<staging_id>', methods=['DELETE'])
def delete_staging(staging_id):
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    if db:
        try:
            db.collection('restaurants_staging').document(staging_id).delete()
            return jsonify({'success': True})
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    entries = [e for e in load_staging() if e.get('id') != staging_id]
    save_staging_local(entries)
    return jsonify({'success': True})


@app.route('/api/admin/staging/<staging_id>/test', methods=['POST'])
def test_staging(staging_id):
    """Skrapa staging-URL och jämför med live-versionen."""
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    entries = load_staging()
    entry = next((e for e in entries if e.get('id') == staging_id), None)
    if not entry:
        return jsonify({'error': 'Hittades inte'}), 404
    if entry.get('public_suggestion'):
        return jsonify({'error': 'Granska tipset och lägg till det manuellt.'}), 400

    staging_result = scrape_url(entry['url'], entry['name'])
    if staging_result.get('menu'):
        staging_result['menu'] = strip_menu_footers(staging_result['menu'])

    live_result = None
    source_index = entry.get('source_index')
    if source_index is not None:
        urls = load_urls()
        idx = int(source_index)
        if 0 <= idx < len(urls):
            live_result = scrape_url(urls[idx]['url'], urls[idx]['name'])
            if live_result.get('menu'):
                live_result['menu'] = strip_menu_footers(live_result['menu'])

    return jsonify({'staging': staging_result, 'live': live_result})


@app.route('/api/admin/staging/<staging_id>/promote', methods=['POST'])
def promote_staging(staging_id):
    """Lansera staging → ersätter live-restaurangen."""
    if not session.get('admin'):
        return jsonify({'error': 'Inloggning krävs'}), 401
    entries = load_staging()
    entry = next((e for e in entries if e.get('id') == staging_id), None)
    if not entry:
        return jsonify({'error': 'Hittades inte'}), 404

    source_index = entry.get('source_index')
    if source_index is None:
        return jsonify({'error': 'Ingen live-restaurang kopplad'}), 400

    urls = load_urls()
    idx = int(source_index)
    if not (0 <= idx < len(urls)):
        return jsonify({'error': 'Live-restaurangen hittades inte'}), 404

    live = urls[idx]

    # Spara versionssnap innan lansering
    save_version_entry({
        'restaurant_name': live['name'],
        'old_url': live['url'],
        'new_url': entry['url'],
        'old_name': live['name'],
        'new_name': entry['name'],
        'source_index': idx,
        'live_id': live.get('id', ''),
        'active': True,
        'note': entry.get('note', ''),
    })

    # Uppdatera live-restaurangen
    if db and live.get('id'):
        try:
            db.collection(COLLECTION_NAME).document(live['id']).update({
                'url': entry['url'],
                'name': entry['name'],
            })
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    else:
        urls[idx]['url'] = entry['url']
        urls[idx]['name'] = entry['name']
        save_urls(urls)

    # Ta bort från staging
    if db:
        try:
            db.collection('restaurants_staging').document(staging_id).delete()
        except Exception:
            pass
    else:
        remaining = [e for e in load_staging() if e.get('id') != staging_id]
        save_staging_local(remaining)

    return jsonify({'success': True, 'message': f'"{entry["name"]}" är nu live!'})


@app.route('/api/admin/versions', methods=['GET'])
def get_versions():
    return jsonify(load_versions())


@app.route('/api/admin/versions/<version_id>/rollback', methods=['POST'])
def rollback_version(version_id):
    """Återställ en restaurang till dess tidigare URL."""
    versions = load_versions()
    ver = next((v for v in versions if v.get('id') == version_id), None)
    if not ver:
        return jsonify({'error': 'Version hittades inte'}), 404
    if not ver.get('active', True):
        return jsonify({'error': 'Redan återställd'}), 400

    idx = ver.get('source_index')
    old_url  = ver.get('old_url')
    old_name = ver.get('old_name')
    live_id  = ver.get('live_id', '')

    if idx is None or not old_url:
        return jsonify({'error': 'Otillräcklig versionsinformation'}), 400

    urls = load_urls()
    idx = int(idx)
    if not (0 <= idx < len(urls)):
        return jsonify({'error': 'Restaurangen hittades inte i listan'}), 404

    if db and live_id:
        try:
            db.collection(COLLECTION_NAME).document(live_id).update({
                'url': old_url, 'name': old_name
            })
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    else:
        urls[idx]['url'] = old_url
        urls[idx]['name'] = old_name
        save_urls(urls)

    # Markera versionen som återställd
    if db:
        try:
            db.collection('scraper_versions').document(version_id).update({'active': False})
        except Exception:
            pass
    else:
        for v in versions:
            if v.get('id') == version_id:
                v['active'] = False
        with open(VERSIONS_FILE, 'w', encoding='utf-8') as f:
            json.dump(versions, f, ensure_ascii=False, indent=2)

    return jsonify({'success': True, 'message': f'Återställd till "{old_name}"'})


@app.route('/api/debug/divan', methods=['GET'])
def debug_divan():
    """Debug: visa råtext från Divan utan caching."""
    result = scrape_url('https://www.restaurangdivan.se/', 'Divan')
    raw = result.get('menu', '')
    extracted = extract_today_section(raw)

    # Test regex directly against known Divan header
    test_text = 'LUNCHMENY V12 11.00 – 15.00 (FREDAG LUNCH 11.00 – 13.00 V12)'
    regex_match = bool(re.search(r'LUNCH\s*MEN\s*[YU]?\s*V\d+[^\n]*', test_text, re.IGNORECASE))
    regex_match_in_raw = bool(re.search(r'LUNCH\s*MEN\s*[YU]?\s*V\d+', raw, re.IGNORECASE))

    return jsonify({
        'version': '2026-03-19-v3',
        'raw': raw,
        'raw_visible': raw.replace('\n', '↵\n'),
        'raw_length': len(raw),
        'extracted': extracted,
        'source': result.get('source', ''),
        'regex_test_on_known_text': regex_match,
        'regex_found_in_raw': regex_match_in_raw,
        'lunchmeny_in_raw': 'LUNCHMENY' in raw.upper(),
    })


@app.route('/api/debug/tildas', methods=['GET'])
def debug_tildas():
    """Debug: visa råtext från Tildas PDF utan extract_today_section."""
    result = scrape_url('https://www.tildasrestaurang.com/', 'Tildas Restaurang')
    raw = result.get('menu', '')
    extracted = extract_today_section(raw)
    return jsonify({
        'raw_length': len(raw),
        'raw_tail': raw[-600:],
        'extracted': extracted,
    })


def _configured_menu_type(url, name):
    try:
        with open(RESTAURANTS_CONFIG_FILE, 'r', encoding='utf-8') as config_file:
            configs = json.load(config_file)
        if isinstance(configs, list):
            for config in configs:
                if config.get('url') == url or config.get('name', '').lower() == name.lower():
                    return 'standing' if config.get('menu_type') == 'standing' else 'weekly'
    except (OSError, ValueError, TypeError):
        pass
    return 'weekly'


def _menu_cache_usable(menu):
    from engine.validator import menu_freshness_error
    if direct_lunch_site(menu.get('url') or '') == 'made-in-china' and (
        menu.get('source') != 'HTML (Made In China)' or '¥' in (menu.get('menu') or '')
    ):
        return False
    if direct_lunch_site(menu.get('url') or '') == 'albatross' and (
        menu.get('menu_source_url') != ALBATROSS_LUNCH or not menu.get('menu_week')
    ):
        return False
    if mr_tomato_url(menu.get('url')) and not menu.get('lunch_dishes'):
        return False
    if direct_lunch_site(menu.get('url') or '') == 'star-bowling' and (
        menu.get('menu_date') != swedish_now().date().isoformat()
    ):
        return False
    if barrique.is_barrique_lunch(menu.get('url') or '') and (
        menu.get('menu_source_url') != barrique.MENU_URL or menu.get('menu_week') is None
    ):
        return False
    typed_menu = dict(menu, menu_type=_configured_menu_type(menu.get('url', ''), menu.get('name', '')))
    if menu_freshness_error(typed_menu, swedish_now()):
        return False
    if re.match(r'^https://(?:www\.)?delissimo\.se/', menu.get('url', ''), re.I):
        return _complete_weekday_menu(menu.get('menu_sv') or menu.get('menu') or '')

    if re.match(r'^https?://(?:www\.)?kooperativet\.se(?:[/:?#]|$)', menu.get('url', ''), re.I):
        day = swedish_now().weekday()
        if day < 5:
            weekday = ['måndag', 'tisdag', 'onsdag', 'torsdag', 'fredag'][day]
            text = str(menu.get('menu_sv') or menu.get('menu') or '')
            if not re.search(rf'(?im)^\s*{weekday}\b', text):
                return False

    is_nordic = (
        'ce576758e5e44ad59e25f885b130d4ca' in menu.get('url', '').lower()
        or 'nordic-taste-lab' in menu.get('url', '').lower()
        or re.search(r'nordic (?:taste|test) lab', menu.get('name', ''), re.I)
    )
    if is_nordic:
        text = str(menu.get('menu_sv') or menu.get('menu') or '')
        return _complete_weekday_menu(text)

    return True


def _unavailable_menu(menu, reason):
    return dict(
        menu, menu='', menu_sv='', menu_en='', raw_text='', days=[], success=False,
        source='Unavailable', error='Current menu unavailable: ' + reason,
        retry_after=(swedish_now() + timedelta(minutes=30)).isoformat()
    )


def _menu_retry_due(menu):
    try:
        retry_at = datetime.fromisoformat(menu.get('retry_after', ''))
        now = swedish_now()
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=now.tzinfo)
        return now >= retry_at
    except (ValueError, TypeError):
        return True


@app.route('/api/menus', methods=['GET'])
def get_menus():
    """Scrapa alla aktiverade URL:er och returnera menyerna anpassade efter språk."""
    monday_slot = request.args.get('monday_slot')
    if monday_slot is not None:
        # Vercel cron uses UTC; only the slot matching Stockholm's offset may refresh.
        offset = {'summer': '+0200', 'winter': '+0100'}.get(monday_slot)
        if offset is None:
            return jsonify(error='Invalid Monday cron slot'), 400
        now = swedish_now()
        if now.weekday() != 0 or now.strftime('%z') != offset:
            return '', 204

    # Check if refresh is requested
    force_refresh = request.args.get('refresh', 'false').lower() == 'true'
    # Om today_only=true, filtrera texten till bara dagens sektion
    today_only = request.args.get('today_only', 'false').lower() == 'true'
    lang = request.args.get('lang', 'sv').lower()

    def postprocess(menu_list):
        """Applicera snabb språkanpassning och formatering utan att göra om klassificeringen."""
        for menu in menu_list:
            menu['name'] = _restaurant_display_name(menu.get('name', ''))
            if gamlestaden_pdf_url(menu.get('url') or ''):
                menu['website_url'] = DELISSIMO_HOME
            if menu.get('success') and menu.get('menu'):
                if lang == 'en' and menu.get('menu_en'):
                    menu['menu'] = menu['menu_en']
                elif menu.get('menu_sv'):
                    menu['menu'] = menu['menu_sv']
                menu['lang'] = lang
                menu['menu'] = strip_menu_footers(menu['menu'])
                if today_only:
                    menu['menu'] = extract_today_section(menu['menu'])

    # Try to get cached menus if not forcing refresh
    retry_cached_only = False
    if not force_refresh:
        cached = get_cached_menus()
        if cached:
            needs_retry = any(
                (not menu.get('success') or not _menu_cache_usable(menu)) and _menu_retry_due(menu)
                for menu in cached.get('menus', [])
            )
            if not needs_retry:
                cached['menus'] = [
                    menu if not menu.get('success') or _menu_cache_usable(menu) else _unavailable_menu(menu, 'saved menu expired')
                    for menu in cached.get('menus', [])
                ]
                postprocess(cached.get('menus', []))
                return jsonify(cached)
            retry_cached_only = True

    # Scrape fresh data
    urls = load_urls()
    enabled = [u for u in urls if u.get('enabled', True)]

    # Hämta tidigare cache som fallback om enskilda sajter tillfälligt blockeras
    cached_doc = get_cached_menus(allow_previous=True)
    cached_map = {}
    if cached_doc and isinstance(cached_doc.get('menus'), list):
        for m in cached_doc['menus']:
            if m.get('success') and m.get('menu') and not m.get('menu', '').startswith('Kunde inte') and _menu_cache_usable(m):
                if m.get('name'):
                    cached_map[m['name']] = m
                if m.get('url'):
                    cached_map[m['url']] = m

    def scrape_safe(url_data):
        previous = cached_map.get(url_data['name']) or cached_map.get(url_data['url'])
        if retry_cached_only and previous:
            return previous
        pending = next((menu for menu in (cached_doc or {}).get('menus', [])
                        if menu.get('url') == url_data['url']), None)
        if retry_cached_only and pending and not _menu_retry_due(pending):
            return pending if not pending.get('success') or _menu_cache_usable(pending) else _unavailable_menu(pending, 'saved menu expired')
        try:
            res = scrape_url(url_data['url'], url_data['name'], lang=lang)
            if res.get('success') and not _menu_cache_usable(res):
                res = _unavailable_menu(res, 'menu week is not current')
            if not res.get('success') or not res.get('menu') or res.get('menu', '').startswith('Kunde inte'):
                fallback = cached_map.get(url_data['name']) or cached_map.get(url_data['url'])
                if fallback:
                    return dict(fallback, fallback_used=True, source='Saved menu (fallback)')
                return _unavailable_menu(res, res.get('error') or 'fresh scraping failed')
            return res
        except Exception as e:
            fallback = cached_map.get(url_data['name']) or cached_map.get(url_data['url'])
            if fallback:
                return dict(fallback, fallback_used=True, source='Saved menu (fallback)')
            return _unavailable_menu({
                'name': url_data['name'],
                'url': url_data['url'],
                'menu': f'Kunde inte hämta sidan: {e}',
                'success': False,
                'scraped_at': swedish_now().strftime('%Y-%m-%d %H:%M')
            }, 'fresh scraping failed')

    # map behåller ordningen så att korten ligger kvar i samma sekvens som urls
    workers = min(32, max(len(enabled), 16))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        menus = list(pool.map(scrape_safe, enabled))

    # Save to cache - merge with previous successful menus so temporary failures don't wipe out good data
    if cached_doc and isinstance(cached_doc.get('menus'), list):
        merged = []
        fallback_lookup = {m.get('name'): m for m in cached_doc['menus'] if m.get('success') and not m.get('menu', '').startswith('Kunde inte') and _menu_cache_usable(m)}
        for m in menus:
            if (not m.get('success') or m.get('menu', '').startswith('Kunde inte')) and m.get('name') in fallback_lookup:
                merged.append(fallback_lookup[m.get('name')])
            else:
                merged.append(m)
        save_menus_to_cache(merged)
    else:
        save_menus_to_cache(menus)

    postprocess(menus)

    # Return with timestamp
    return jsonify({
        'menus': menus,
        'lang': lang,
        'updated_at': swedish_now().isoformat()
    })

if __name__ == '__main__':
    app.run(debug=True, port=5000)
