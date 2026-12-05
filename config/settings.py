import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in (
        "1", "true", "yes", "on"
    )


def _env_list(name, default):
    value = os.getenv(name)
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY не е поставен.")

DEBUG = _env_bool("DEBUG", False)

ALLOWED_HOSTS = _env_list(
    "ALLOWED_HOSTS",
    ["localhost", "127.0.0.1"]
)

if "urbanflow-e9u1.onrender.com" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("urbanflow-e9u1.onrender.com")

CSRF_TRUSTED_ORIGINS = _env_list(
    "CSRF_TRUSTED_ORIGINS",
    ["https://urbanflow-e9u1.onrender.com"]
)

# HTTPS settings: HTTP locally, HTTPS on Render
HTTPS_ONLY = False if DEBUG else _env_bool("HTTPS_ONLY", True)

SESSION_COOKIE_SECURE = HTTPS_ONLY
CSRF_COOKIE_SECURE = HTTPS_ONLY
SECURE_SSL_REDIRECT = HTTPS_ONLY

SECURE_HSTS_SECONDS = (
    int(os.getenv("HSTS_SECONDS", "3600"))
    if HTTPS_ONLY else 0
)

SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

TRUST_PROXY_HEADERS = _env_bool("TRUST_PROXY_HEADERS", False)

if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https"
    )

LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 15 * 60
SIGNUPS_PER_HOUR_PER_IP = 10
REPORTS_PER_HOUR = 5
ROUTE_REQUESTS_PER_MINUTE = 40

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.google_maps",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DB_ENGINE = os.getenv("DB_ENGINE", "postgresql").strip().lower()

if DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

elif DB_ENGINE == "postgresql":
    db_required = [
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
        "DB_HOST",
        "DB_PORT",
    ]

    missing_db = [
        key for key in db_required if not os.getenv(key)
    ]

    if missing_db:
        raise ImproperlyConfigured(
            "Недостасуваат PostgreSQL променливи: "
            + ", ".join(missing_db)
        )

    # DB_HOST мора да биде само име на хост (на пр. dpg-xxxx-a), не цел URL.
    # Пораката намерно не ја печати вредноста, за да не истече лозинка во логот.
    if "://" in os.getenv("DB_HOST", "") or "@" in os.getenv("DB_HOST", ""):
        raise ImproperlyConfigured(
            "DB_HOST содржи цел URL. Постави само Hostname од Render (Info), "
            "а корисникот, лозинката и името на базата во DB_USER, "
            "DB_PASSWORD и DB_NAME."
        )

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME"),
            "USER": os.getenv("DB_USER"),
            "PASSWORD": os.getenv("DB_PASSWORD"),
            "HOST": os.getenv("DB_HOST"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "OPTIONS": {
                "connect_timeout": 5,
            },
        }
    }

else:
    raise ImproperlyConfigured(
        f"Неподдржан DB_ENGINE: {DB_ENGINE}"
    )

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "mk"

LANGUAGES = [
    ("mk", _("Македонски")),
    ("en", _("English")),
]

TIME_ZONE = "Europe/Skopje"
USE_I18N = True
USE_TZ = True

LOCALE_PATHS = [
    BASE_DIR / "locale",
]

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

GOOGLE_MAPS_BROWSER_KEY = os.getenv(
    "GOOGLE_MAPS_BROWSER_KEY", ""
)
GOOGLE_MAPS_SERVER_KEY = os.getenv(
    "GOOGLE_MAPS_SERVER_KEY", ""
)

ROUTE_REPORT_RADIUS_M = 200
ROUTE_MAX_ALTERNATIVES = 2
ROUTE_CAMERA_RADIUS_M = 300

CAMERA_IMAGE_CACHE_SECONDS = 45
CAMERA_IMAGE_MAX_BYTES = 2 * 1024 * 1024
CAMERA_REQUESTS_PER_MINUTE = 120

WEATHER_CACHE_SECONDS = 15 * 60
WEATHER_HOURS_AHEAD = 8
WEATHER_REQUESTS_PER_MINUTE = 60

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

REPORT_PHOTO_MAX_BYTES = 5 * 1024 * 1024
REPORT_PHOTO_MAX_SIDE = 1600
REPORT_PHOTO_MAX_PIXELS = 50_000_000

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}
