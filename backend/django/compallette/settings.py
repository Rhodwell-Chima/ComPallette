import os
from pathlib import Path

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv('SECRET_KEY', '')
DEBUG = os.getenv('DEBUG', '0') == '1'
COMPALLETTE_BUILD_REVISION = os.getenv('COMPALLETTE_BUILD_REVISION', 'development')

if not SECRET_KEY:
    raise RuntimeError('SECRET_KEY must be set')
if len(SECRET_KEY) < 32 or 'replace-with' in SECRET_KEY:
    raise RuntimeError('SECRET_KEY must be a unique random value of at least 32 characters')

ALLOWED_HOSTS = [host.strip() for host in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if host.strip()]
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.getenv(
    'CSRF_TRUSTED_ORIGINS', 'http://localhost:3000,http://localhost:5173' if DEBUG else ''
).split(',') if origin.strip()]
if not DEBUG:
    if not os.getenv('ALLOWED_HOSTS', '').strip():
        raise RuntimeError('Production ALLOWED_HOSTS must be explicitly configured')
    if not CSRF_TRUSTED_ORIGINS or any(not origin.startswith('https://') for origin in CSRF_TRUSTED_ORIGINS):
        raise RuntimeError('Production CSRF_TRUSTED_ORIGINS must contain explicit HTTPS origins')

# Application definition
INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third party
    'corsheaders',
    'rest_framework',
    'channels',

    # Compallette Mining Core
    'mining_api.apps.MiningApiConfig',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'compallette.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'compallette.wsgi.application'
ASGI_APPLICATION = 'compallette.asgi.application'

# Database Configuration
# PostgreSQL is mandatory in production. SQLite requires explicit local opt-in.
if os.getenv('DB_HOST'):
    if not os.getenv('DB_PASSWORD', '').strip():
        raise RuntimeError('DB_PASSWORD must be explicitly configured for PostgreSQL')
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'compallette_db'),
            'USER': os.getenv('DB_USER', 'compallette_user'),
            'PASSWORD': os.environ['DB_PASSWORD'],
            'HOST': os.getenv('DB_HOST', 'db'),
            'PORT': os.getenv('DB_PORT', '5432'),
        }
    }
elif DEBUG and os.getenv('COMPALLETTE_ALLOW_SQLITE', '0') == '1':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'compallette_dev.sqlite3',
        }
    }

else:
    raise RuntimeError('Set DB_HOST for PostgreSQL, or DEBUG=1 and COMPALLETTE_ALLOW_SQLITE=1 for local development/tests')

# Password validation
AUTHENTICATION_BACKENDS = ['mining_api.login_security.CooldownBackend']

# Same database, dedicated watchdog session. Tests use separate real connections.
DATABASES['watchdog'] = {**DATABASES['default'], 'CONN_MAX_AGE': None,
                         'TEST': {'MIRROR': 'default'}}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Lusaka'  # Local mining time zone (Zambia)
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Django REST Framework Configuration
REST_FRAMEWORK = {
    'EXCEPTION_HANDLER': 'mining_api.api_contract.api_exception_handler',
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'mining_api.api_contract.OperatorSessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ] + (['rest_framework.renderers.BrowsableAPIRenderer'] if DEBUG else []),
    'DEFAULT_PARSER_CLASSES': [
        'rest_framework.parsers.JSONParser',
    ],
}

# CORS Configuration
CORS_ALLOW_ALL_ORIGINS = os.getenv('CORS_ALLOW_ALL', '0') == '1'
CORS_ALLOWED_ORIGINS = [origin.strip() for origin in os.getenv('CORS_ALLOWED_ORIGINS', '').split(',') if origin.strip()]
if not DEBUG and ('*' in ALLOWED_HOSTS or CORS_ALLOW_ALL_ORIGINS):
    raise RuntimeError('Wildcard hosts and allow-all CORS are forbidden when DEBUG=0')
CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
    'x-api-key',
    'x-gateway-id',
    'x-packet-priority',
]

# Compallette Mining Safety Thresholds & API Security
# Deprecated legacy setting; no supported ingestion route authenticates with it.
COMPALLETTE_API_KEY = os.getenv('COMPALLETTE_API_KEY', '')
COMPALLETTE_ALLOW_LEGACY_EVENTS = os.getenv('COMPALLETTE_ALLOW_LEGACY_EVENTS', '0') == '1'

CO_WARN_PPM = float(os.getenv('CO_WARN_PPM', 25.0))
CO_CRIT_PPM = float(os.getenv('CO_CRIT_PPM', 50.0))
STALE_THRESHOLD_SEC = int(os.getenv('COMPALLETTE_STALE_SEC', 60))
OFFLINE_THRESHOLD_SEC = int(os.getenv('COMPALLETTE_OFFLINE_SEC', 120))

# Real-time WebSocket Channel Layers (In-Memory for zero external dependencies)
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer"
    }
}

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
USE_HTTPS = os.getenv('USE_HTTPS', '0' if DEBUG else '1') == '1'
if not DEBUG and not USE_HTTPS:
    raise RuntimeError('Production requires HTTPS')
SESSION_COOKIE_SECURE = USE_HTTPS
CSRF_COOKIE_SECURE = USE_HTTPS
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_SSL_REDIRECT = USE_HTTPS
SECURE_REDIRECT_EXEMPT = [r'^health/?$']
# Enable only behind the controlled proxy: no public backend mapping, restricted
# Docker networks, and Nginx overwrites rather than appends this header.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if os.getenv('COMPALLETTE_TRUST_PROXY', '0') == '1' else None
USE_X_FORWARDED_HOST = False
# HSTS rollout follows HTTPS and certificate distribution acceptance.
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '0'))
if SECURE_HSTS_SECONDS < 0 or (SECURE_HSTS_SECONDS and not USE_HTTPS):
    raise RuntimeError('HSTS requires HTTPS and a nonnegative duration')
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Set once per fresh installation; an unset identity blocks device ingestion.
COMPALLETTE_INSTALLATION_ID = os.getenv('COMPALLETTE_INSTALLATION_ID', '')
COMPALLETTE_DEVICE_KEY_DIR = os.getenv('COMPALLETTE_DEVICE_KEY_DIR', '')

# Bounded pilot evidence, not a raw-packet archive or replay queue.
COMPALLETTE_REJECTION_RETENTION_DAYS = 7
COMPALLETTE_REJECTION_LOG_CAPACITY = 10000
LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'formatters': {'processing_json': {'format': '%(message)s'}},
    'handlers': {'processing_console': {'class': 'logging.StreamHandler', 'formatter': 'processing_json'}},
    'loggers': {'mining_api.processing': {'handlers': ['processing_console'], 'level': 'INFO', 'propagate': False}},
}
