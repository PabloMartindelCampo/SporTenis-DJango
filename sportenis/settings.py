import os
from pathlib import Path

# Project root folder (where manage.py lives)
BASE_DIR = Path(__file__).resolve().parent.parent


# Security: in production these are read from environment variables; the defaults are only
# meant for development
SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-w9&s*us7hn8)1i)a#@$flge!&ucsam&=qsp_s!ekw*8+!)-cen",
)

DEBUG = os.environ.get("DJANGO_DEBUG", "True").lower() in ("1", "true", "yes")

# Comma-separated domains, e.g. "mydomain.com,www.mydomain.com"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
                 if h.strip()]


# Apps: Django's own, DRF with tokens, django-filter and the catalog app
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "django_filters",
    "quickstart",
]

# Default Django middleware (sessions, CSRF, authentication, etc.)
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Main URL configuration
ROOT_URLCONF = "sportenis.urls"

# Templates: used by the admin site and DRF's browsable API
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
            ],
        },
    },
]

WSGI_APPLICATION = "sportenis.wsgi.application"


# SQLite database (db.sqlite3 file in the project root)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}


# Password validation (used on registration): at least 8 characters, not similar to the
# username, not a common password and not only numbers
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Language and time zone: English messages, dates in Mexico City time
LANGUAGE_CODE = "en-us"

TIME_ZONE = "America/Mexico_City"

USE_I18N = True

USE_TZ = True


# Static files (CSS/JS for the admin and the browsable API)
STATIC_URL = "static/"

# Files uploaded by users (sneaker images and brand logos)
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Maximum image size in MB (used by validate_image in serializers.py)
MAX_IMAGE_MB = 2

# Default primary key type for models
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Global Django REST Framework configuration
REST_FRAMEWORK = {
    # Token (Postman, apps) and session (browsable API in the browser) are accepted
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Everything requires login by default; each view opens what is public (e.g. the catalog)
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # Filters (?brand=), search (?search=) and ordering (?ordering=) available on every view
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    # Pagination: 10 results per page (?page=2)
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 10,
    # Request limits for login and registration (ScopedRateThrottle in views.py)
    "DEFAULT_THROTTLE_RATES": {
        "login": "10/min",
        "register": "5/min",
    },
}
