"""Settings for the IRCUB backend, with safe local defaults and env overrides."""
from decimal import Decimal
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load local backend/.env values without overriding variables set by the shell or host.
load_dotenv(BASE_DIR / ".env", override=False, interpolate=False)

DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() == "true"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-before-deployment")
if not DEBUG and SECRET_KEY == "dev-only-change-before-deployment":
    raise RuntimeError("DJANGO_SECRET_KEY must be configured when DEBUG is disabled.")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "DJANGO_ALLOWED_HOSTS",
        "localhost,127.0.0.1,ircub-backend.onrender.com,ircub.vercel.app",
    ).split(",")
    if host.strip()
]
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts.apps.AccountsConfig",
    "payers.apps.PayersConfig",
    "revenue.apps.RevenueConfig",
    "payments.apps.PaymentsConfig",
    "reconciliation.apps.ReconciliationConfig",
    "dashboard.apps.DashboardConfig",
    "audit.apps.AuditConfig",
    "billing.apps.BillingConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "backendcore.middleware.SimpleCorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "backendcore.middleware.ApiRateLimitMiddleware",
]

ROOT_URLCONF = "backendcore.urls"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "/api/auth/login/"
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
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "accounts.password_validators.PasswordCompositionValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
SESSION_COOKIE_HTTPONLY = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = int(os.environ.get("SESSION_COOKIE_AGE", "1800"))
_IS_RENDER = bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_HOSTNAME"))
if not DEBUG or _IS_RENDER:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Direct Vercel-to-Render browser requests are cross-site and require
    # Secure + None cookies. Same-origin proxies also work with Secure cookies.
    SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "None")
    CSRF_COOKIE_SAMESITE = os.environ.get("CSRF_COOKIE_SAMESITE", "None")
else:
    SESSION_COOKIE_SAMESITE = "Lax"
    CSRF_COOKIE_SAMESITE = "Lax"

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

DB_ENGINE = os.environ.get("DB_ENGINE", "django.db.backends.postgresql")
if DB_ENGINE in {"postgres", "postgresql"}:
    DB_ENGINE = "django.db.backends.postgresql"

if DB_ENGINE == "django.db.backends.sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": DB_ENGINE,
            "NAME": os.environ.get("DB_NAME", str(BASE_DIR / "db.sqlite3")),
        }
    }
elif os.environ.get("DATABASE_URL", "").strip():
    DATABASES = {
        "default": dj_database_url.parse(
            os.environ["DATABASE_URL"].strip(),
            conn_max_age=int(os.environ.get("DB_CONN_MAX_AGE", "300")),
            conn_health_checks=True,
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": DB_ENGINE,
            "NAME": os.environ.get("DB_NAME", "ircub"),
            "USER": os.environ.get("DB_USER", "ircub"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
            "OPTIONS": (
                {"sslmode": os.environ["DB_SSLMODE"]}
                if os.environ.get("DB_SSLMODE")
                else {}
            ),
        }
    }
    if not DEBUG and not DATABASES["default"]["PASSWORD"]:
        raise RuntimeError("DB_PASSWORD must be configured when DEBUG is disabled.")

# Caching configuration (Q5: System Performance).
# Automatically uses Redis when REDIS_URL or DJANGO_CACHE_LOCATION (redis:// / rediss://)
# is provided; falls back to LocMemCache for bare local runs.
_REDIS_URL = os.environ.get("REDIS_URL", "").strip()
_CACHE_LOCATION = _REDIS_URL or os.environ.get("DJANGO_CACHE_LOCATION", "ircub-revenue-cache").strip()
_DEFAULT_CACHE_BACKEND = (
    "django.core.cache.backends.redis.RedisCache"
    if _CACHE_LOCATION.startswith(("redis://", "rediss://"))
    else "django.core.cache.backends.locmem.LocMemCache"
)
_CACHE_BACKEND = os.environ.get("DJANGO_CACHE_BACKEND", _DEFAULT_CACHE_BACKEND)

CACHES = {
    "default": {
        "BACKEND": _CACHE_BACKEND,
        "LOCATION": _CACHE_LOCATION,
        "TIMEOUT": 300,
        **(
            {
                "OPTIONS": {
                    "socket_connect_timeout": 2,
                    "socket_timeout": 2,
                }
            }
            if _CACHE_BACKEND.endswith("RedisCache")
            else {}
        ),
    }
}

# Store sessions in cache (Redis) backed by DB to eliminate a remote Postgres
# round-trip on every authenticated API request.
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"

# Configurable tariff rates; business logic does not embed tariff values.
WATER_TARIFF_CONFIG = {
    "DOMESTIC": {
        "fixed_service_charge": Decimal("200.00"),
        "meter_max_value": 100000,  # 5-digit meter (00000 - 99999) rolls over at 100,000
        "tiers": [
            (10, Decimal("50.00")),
            (30, Decimal("75.00")),
            (None, Decimal("110.00")),
        ],
    },
    "COMMERCIAL": {
        "fixed_service_charge": Decimal("500.00"),
        "meter_max_value": 100000,
        "tiers": [
            (20, Decimal("80.00")),
            (100, Decimal("120.00")),
            (None, Decimal("160.00")),
        ],
    },
    "INSTITUTIONAL": {
        "fixed_service_charge": Decimal("350.00"),
        "meter_max_value": 100000,
        "tiers": [
            (30, Decimal("60.00")),
            (100, Decimal("90.00")),
            (None, Decimal("130.00")),
        ],
    },
}
WATER_ANOMALY_MULTIPLIER = Decimal("2.00")

# Demonstration-only rates; production integrations must source these externally.
MOCK_EXCHANGE_RATES_TO_KES = {
    "KES": Decimal("1.000000"),
    "USD": Decimal("130.000000"),
    "SOS": Decimal("0.022000"),
}

PAYMENT_WEBHOOK_SECRET = os.environ.get(
    "PAYMENT_WEBHOOK_SECRET", "dev-only-payment-webhook-secret"
)
if not DEBUG and PAYMENT_WEBHOOK_SECRET == "dev-only-payment-webhook-secret":
    raise RuntimeError("PAYMENT_WEBHOOK_SECRET must be configured when DEBUG is disabled.")
SUPPORTED_CURRENCIES = ("KES", "USD", "SOS")
_CORS_DEFAULT_ORIGINS = (
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "https://ircub.vercel.app",
)
_CORS_ENV_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
CORS_ALLOWED_ORIGINS = tuple(dict.fromkeys((*_CORS_DEFAULT_ORIGINS, *_CORS_ENV_ORIGINS)))
# The browser-facing frontend origin is normally the Vercel host. API proxy
# deployments can keep cookies same-origin and still need explicit trusted
# origins when Django receives CORS/CSRF requests directly.
CSRF_TRUSTED_ORIGINS = list(
    dict.fromkeys(
        (
            *CORS_ALLOWED_ORIGINS,
            "https://*.vercel.app",
            "https://ircub-backend.onrender.com",
        )
    )
)
API_RATE_LIMITS = {
    "default": (300, 60),
    "/api/auth/login/": (10, 60),
    "/api/payments/callback/": (120, 60),
    "/api/payments/bulk/": (30, 60),
}

# FMIS integration settings for the local mock service.
FMIS_CONFIG = {
    "COLLECTION_BANK_GL": "GL-1010-BANK",
    "ENDPOINT_URL": "https://mock-fmis.example.test/api/journals",
    "MAX_RETRIES": 3,
    "BASE_BACKOFF_SECONDS": 0.5,
}
