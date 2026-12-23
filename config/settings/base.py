from pathlib import Path
from decouple import config
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = config("SECRET_KEY", default="change-me-in-production")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "django_extensions",
    # Local apps
    "apps.core",
    "apps.users",
    "apps.access",
    "apps.modules",
    "apps.workflow",
    "apps.invoices",
    "apps.campaigns",
    "apps.vendors",
    "apps.budgets",
    "apps.notifications",
    "apps.audit",
    "apps.finance",
    "apps.dashboard",
    "apps.manual_expenses",
    "apps.document_ingestion",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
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
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Email
EMAIL_BACKEND = config("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = config("EMAIL_HOST", default="localhost")
EMAIL_PORT = config("EMAIL_PORT", default=25, cast=int)
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=False, cast=bool)
EMAIL_USE_SSL = config("EMAIL_USE_SSL", default=False, cast=bool)
EMAIL_TIMEOUT = config("EMAIL_TIMEOUT", default=30, cast=int)
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="Horizon Industrial Parks <no-reply@horizon.local>")

# Vendor settings
FUND_FLOW_BASE_URL = config("FUND_FLOW_BASE_URL", default="http://localhost:5173")
EMAIL_BRAND_LOGO_URL = config(
    "EMAIL_BRAND_LOGO_URL",
    default=f"{FUND_FLOW_BASE_URL.rstrip('/')}/hp.jpg",
)
# The product mark, shown beside the Horizon logo in email headers.
EMAIL_APP_LOGO_URL = config(
    "EMAIL_APP_LOGO_URL",
    default=f"{FUND_FLOW_BASE_URL.rstrip('/')}/agiletrack-logo.png",
)
VENDOR_FINANCE_RECIPIENTS = config(
    "VENDOR_FINANCE_RECIPIENTS", default="finance@example.com"
).split(",")
VENDOR_FINANCE_BASE_URL = config("VENDOR_FINANCE_BASE_URL", default="http://localhost:8000")
VENDOR_PORTAL_BASE_URL = config("VENDOR_PORTAL_BASE_URL", default="http://localhost:5173")
FINANCE_REVIEW_BASE_URL = config("FINANCE_REVIEW_BASE_URL", default=VENDOR_PORTAL_BASE_URL)
VENDOR_FINANCE_TOKEN_EXPIRY_HOURS = config("VENDOR_FINANCE_TOKEN_EXPIRY_HOURS", default=72, cast=int)
VENDOR_MSME_TESSERACT_CMD = config("VENDOR_MSME_TESSERACT_CMD", default="")

# External document ingestion safety limits. Provider credentials are supplied
# by connector-specific environment variables and are never stored in the DB.
DOCUMENT_INGESTION_MAX_FILE_SIZE_MB = config("DOCUMENT_INGESTION_MAX_FILE_SIZE_MB", default=25, cast=int)
DOCUMENT_INGESTION_MAX_PDF_PAGES = config("DOCUMENT_INGESTION_MAX_PDF_PAGES", default=50, cast=int)

# Azure Document Intelligence
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT = config("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", default="")
AZURE_DOCUMENT_INTELLIGENCE_KEY = config("AZURE_DOCUMENT_INTELLIGENCE_KEY", default="")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR

# Uploaded files are served through apps.core.media, which checks a signature
# first. Overriding the storage means every FileField.url is signed, including
# the ones added after this was written.
STORAGES = {
    "default": {"BACKEND": "apps.core.media.SignedMediaStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}

# How long a file link keeps working. Long enough that a document link inside a
# downloaded Excel export is still good days later; short enough that a link
# which leaks does not last forever.
MEDIA_LINK_MAX_AGE = config("MEDIA_LINK_MAX_AGE", default=7 * 24 * 60 * 60, cast=int)

# nginx streams the file after Django approves it. Turn off where nginx is not
# in front (tests, local runs) so Django serves it instead.
MEDIA_USE_X_ACCEL_REDIRECT = config(
    "MEDIA_USE_X_ACCEL_REDIRECT", default=True, cast=bool
)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "users.User"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=1),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
}


# ---------------------------------------------------------------------------
# GST place of supply (VIMS point 8)
# ---------------------------------------------------------------------------
# State Horizon receives the supply in, as a GSTIN state code ("27" is
# Maharashtra) or a state name. Vendors registered in this state must charge
# CGST + SGST; everyone else must charge IGST.
# OFF by default: the place of supply has not been confirmed yet, so the check
# must not reject anything in production. Set GST_TAX_TYPE_VALIDATION=True once
# GST_HOME_STATE_CODE below is confirmed correct.
GST_TAX_TYPE_VALIDATION = config("GST_TAX_TYPE_VALIDATION", default=False, cast=bool)

# The structural half of the same check: IGST together with CGST/SGST, half a
# pair, or a pair that is not equal. These need only the numbers on the
# invoice -- no place of supply, no registration list -- so they are on. Like
# the above they only ever warn; nothing is rejected.
GST_STRUCTURAL_VALIDATION = config("GST_STRUCTURAL_VALIDATION", default=True, cast=bool)

GST_HOME_STATE_CODE = config("GST_HOME_STATE_CODE", default="27")

# Optional per-entity override when Horizon entities are registered in more
# than one state. JSON object of {scope node code: GST state code}, e.g.
#   GST_SCOPE_NODE_STATE_CODES={"HIP-BLR": "29", "HIP-CHN": "33"}
def _load_gst_scope_state_codes():
    import json
    raw = config("GST_SCOPE_NODE_STATE_CODES", default="")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


GST_SCOPE_NODE_STATE_CODES = _load_gst_scope_state_codes()
