"""
Django settings for smart_educka project.
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent

EXTERNAL_APP_PATHS = [
    BASE_DIR / "shop",
    PROJECT_ROOT / "E-commerce" / "backend",
]
for app_path in EXTERNAL_APP_PATHS:
    if app_path.exists():
        sys.path.insert(0, str(app_path))


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    raw_value = os.getenv(name, default)
    return [item.strip() for item in raw_value.split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-dev-secret-key")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "smart_educka.admin_config.SamolAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "students",
    "classes",
    "ecoles.apps.EcolesConfig",
    "paiements",
    "enseignements",
    "reports",
    "offline_sync",
    "shop.apps.ShopConfig",
    "django.contrib.humanize",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "ecoles.middleware.EcoleMiddleware",
]

ROOT_URLCONF = "smart_educka.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "ecoles.context_processors.ecole_context",
            ],
        },
    },
]

WSGI_APPLICATION = "smart_educka.wsgi.application"

if os.getenv("DJANGO_DB_ENGINE", "sqlite") == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DJANGO_DB_NAME", "samol_school"),
            "USER": os.getenv("DJANGO_DB_USER", "samol"),
            "PASSWORD": os.getenv("DJANGO_DB_PASSWORD", ""),
            "HOST": os.getenv("DJANGO_DB_HOST", "localhost"),
            "PORT": os.getenv("DJANGO_DB_PORT", "5432"),
            "OPTIONS": {"client_encoding": "UTF8"},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

ECOMMERCE_DB_ENGINE = os.getenv("ECOMMERCE_DB_ENGINE", "sqlite")
if ECOMMERCE_DB_ENGINE == "postgres":
    DATABASES["ecommerce"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("ECOMMERCE_DB_NAME", "samol_api"),
        "USER": os.getenv("ECOMMERCE_DB_USER", "samol"),
        "PASSWORD": os.getenv("ECOMMERCE_DB_PASSWORD", ""),
        "HOST": os.getenv("ECOMMERCE_DB_HOST", "localhost"),
        "PORT": os.getenv("ECOMMERCE_DB_PORT", "5432"),
        "OPTIONS": {"client_encoding": "UTF8"},
    }
else:
    DATABASES["ecommerce"] = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(os.getenv("ECOMMERCE_DB_NAME", PROJECT_ROOT / "E-commerce" / "backend" / "db.sqlite3")),
    }

DATABASE_ROUTERS = ["smart_educka.db_routers.EcommerceAdminRouter"]
SHOP_ADMIN_DB_ALIAS = os.getenv("SHOP_ADMIN_DB_ALIAS", "ecommerce")
SHOP_USER_DB_ALIAS = os.getenv("SHOP_USER_DB_ALIAS", SHOP_ADMIN_DB_ALIAS)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = os.getenv("DJANGO_TIME_ZONE", "Africa/Abidjan")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_AGE = 3600
SESSION_SAVE_EVERY_REQUEST = True

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/ecoles/selectionner/"
LOGOUT_REDIRECT_URL = "/accounts/login/"
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000",
)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", not DEBUG)
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_DOMAIN = os.getenv("DJANGO_CSRF_COOKIE_DOMAIN") or None
CSRF_COOKIE_PATH = "/"
SECURE_CONTENT_TYPE_NOSNIFF = True

DEFAULT_CHARSET = "utf-8"

EMAIL_BACKEND = os.getenv(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("DJANGO_EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("DJANGO_EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("DJANGO_EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = int(os.getenv("DJANGO_EMAIL_TIMEOUT", "20"))
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "no-reply@school.samol-tech.com")
SITE_CONTACT_NOTIFICATION_EMAILS = env_list(
    "DJANGO_SITE_CONTACT_NOTIFICATION_EMAILS",
    DEFAULT_FROM_EMAIL,
)
SITE_CONTACT_ALLOWED_ORIGINS = env_list(
    "DJANGO_SITE_CONTACT_ALLOWED_ORIGINS",
    "https://samol-tech.com,https://www.samol-tech.com,http://localhost:3000",
)
