"""
Поставки за UrbanFlow.

Тајните и средински-зависните вредности се читаат од `.env` (види `.env.example`).
Подразбраните вредности се безбедни: без `.env` апликацијата работи во „продукциски“ режим
(DEBUG=False), а не обратно.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from dotenv import load_dotenv

load_dotenv()


def _env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _env_list(name, default):
    items = [x.strip() for x in os.getenv(name, "").split(",") if x.strip()]
    return items or list(default)


# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent


# ---------- SECURITY ----------
SECRET_KEY = os.getenv('SECRET_KEY')
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY не е поставен. Копирај .env.example во .env и пополни го.")

# Подразбирана вредност е False: ако .env недостасува на сервер, debug не се вклучува.
DEBUG = _env_bool('DEBUG', False)

ALLOWED_HOSTS = _env_list('ALLOWED_HOSTS', ['localhost', '127.0.0.1'])
CSRF_TRUSTED_ORIGINS = _env_list('CSRF_TRUSTED_ORIGINS', [])

# HTTPS-режим: колачињата само преку HTTPS, пренасочување http -> https и HSTS.
# Вклучен е автоматски кога DEBUG=False; за тест на http без debug: HTTPS_ONLY=False во .env.
HTTPS_ONLY = _env_bool('HTTPS_ONLY', not DEBUG)
SESSION_COOKIE_SECURE = HTTPS_ONLY
CSRF_COOKIE_SECURE = HTTPS_ONLY
SECURE_SSL_REDIRECT = HTTPS_ONLY
SECURE_HSTS_SECONDS = int(os.getenv('HSTS_SECONDS', '3600')) if HTTPS_ONLY else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

# Зад reverse proxy (nginx...): вклучи само ако proxy-то секогаш го поставува X-Forwarded-For/Proto
# и серверот не е достапен директно. Се користи за HTTPS-детекција и за вистинската IP на клиентот.
TRUST_PROXY_HEADERS = _env_bool('TRUST_PROXY_HEADERS', False)
if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Лимити против злоупотреба (кеш по процес; за повеќе процеси користи заеднички кеш, пр. Redis)
LOGIN_MAX_ATTEMPTS = 5            # неуспешни најави пред привремено заклучување
LOGIN_LOCKOUT_SECONDS = 15 * 60   # траење на заклучувањето
SIGNUPS_PER_HOUR_PER_IP = 10      # регистрации на час од иста IP адреса
REPORTS_PER_HOUR = 5              # пријави на час по обичен корисник
ROUTE_REQUESTS_PER_MINUTE = 40    # барања до /api/route/ по IP


# ---------- Апликација ----------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    'core',
]


MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


ROOT_URLCONF = 'config.urls'


TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.google_maps',
            ],
        },
    },
]


WSGI_APPLICATION = 'config.wsgi.application'


# ---------- База ----------
# PostgreSQL по подразбирање. DB_ENGINE=sqlite е само за брз локален развој и тестови.
if os.getenv('DB_ENGINE', 'postgresql').strip().lower() == 'sqlite':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME'),
            'USER': os.getenv('DB_USER'),
            'PASSWORD': os.getenv('DB_PASSWORD'),
            'HOST': os.getenv('DB_HOST'),
            'PORT': os.getenv('DB_PORT'),
            'OPTIONS': {
                'connect_timeout': 5,
            },
        }
    }


AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# ---------- Јазици (MK / EN) ----------
LANGUAGE_CODE = 'mk'

LANGUAGES = [
    ('mk', _('Македонски')),
    ('en', _('English')),
]

TIME_ZONE = 'Europe/Skopje'

USE_I18N = True

USE_TZ = True

LOCALE_PATHS = [
    BASE_DIR / 'locale',
]


# Static files
STATIC_URL = 'static/'


DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# Authentication
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"


# ---------- Google Maps Platform (клучевите се во .env, не во кодот) ----------
GOOGLE_MAPS_BROWSER_KEY = os.getenv('GOOGLE_MAPS_BROWSER_KEY', '')  # за прелистувач, ограничен по адреса
GOOGLE_MAPS_SERVER_KEY = os.getenv('GOOGLE_MAPS_SERVER_KEY', '')    # само за Routes API, од серверот


# ---------- Рута и предупредувања ----------
ROUTE_REPORT_RADIUS_M = 200   # пријава се смета „на рутата“ ако е на најмногу толку метри од линијата
ROUTE_MAX_ALTERNATIVES = 2    # колку алтернативни рути покрај главната
ROUTE_CAMERA_RADIUS_M = 300   # камера се смета „на рутата“ ако е на најмногу толку метри од линијата

# Видео камери (слика преку серверот): кеш за да не се оптоварува изворот
CAMERA_IMAGE_CACHE_SECONDS = 45
CAMERA_IMAGE_MAX_BYTES = 2 * 1024 * 1024
CAMERA_REQUESTS_PER_MINUTE = 120   # барања до /api/cameras/<id>/image/ по IP

# Временска прогноза (Open-Meteo, без клуч): кеш по ~1 км мрежа
WEATHER_CACHE_SECONDS = 15 * 60
WEATHER_HOURS_AHEAD = 8            # колку часа напред се враќаат
WEATHER_REQUESTS_PER_MINUTE = 60   # барања до /api/weather/ по IP


# ---------- Прикачени фајлови ----------
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

REPORT_PHOTO_MAX_BYTES = 5 * 1024 * 1024   # најмногу 5 MB по фотографија
REPORT_PHOTO_MAX_SIDE = 1600               # подолгата страна се смалува на најмногу 1600 px
REPORT_PHOTO_MAX_PIXELS = 50_000_000       # заштита од „decompression bomb“
