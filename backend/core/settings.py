"""
Django settings for core project.

Proyecto: core (proyecto principal / raíz de la configuración).
Generado con Django 6.0.6 + Django REST Framework.
"""

from datetime import timedelta
from pathlib import Path

import dj_database_url
from corsheaders.defaults import default_headers
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv
import os
import sys

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Carga variables de entorno desde el archivo .env (si existe).
load_dotenv(BASE_DIR / '.env')


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv(
    'SECRET_KEY',
    'django-insecure-!quxor482@-*v$n_e@37!zk^)b(=*b9+c38et@zs-j%=ga-t2v',
)

# SECURITY WARNING: don't run with debug turned on in production!
# Apagado salvo que el entorno lo encienda: olvidar la variable en un servidor
# tiene que dejarlo cerrado, no con trazas y el navegador de la API expuestos.
DEBUG = os.getenv('DEBUG', 'False') == 'True'

ALLOWED_HOSTS = [
    h.strip() for h in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()
]

# Render expone el dominio público del servicio en esta variable. Se añade solo
# para no tener que repetirlo a mano en ALLOWED_HOSTS en cada redespliegue.
RENDER_EXTERNAL_HOSTNAME = os.getenv('RENDER_EXTERNAL_HOSTNAME')
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

# Impide arrancar en producción con la clave de desarrollo insegura.
if not DEBUG and SECRET_KEY.startswith('django-insecure-'):
    raise ImproperlyConfigured(
        'Debes definir un SECRET_KEY seguro (variable de entorno SECRET_KEY) '
        'antes de ejecutar con DEBUG=False.'
    )


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Terceros
    'rest_framework',
    'corsheaders',

    # Apps locales
    'common',
    'empresas',  # multi-tenant: va antes que `users`, que depende de Empresa
    'users',
    'api',
    'televisores',
    'auditoria',  # bitácora central de eventos (quién, qué, cuándo, desde dónde)
]

# Modelo de usuario personalizado (login por email, PK UUID).
AUTH_USER_MODEL = 'users.User'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise sirve los estáticos del admin/DRF sin depender de Nginx.
    # Debe ir inmediatamente después de SecurityMiddleware.
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    # Rechaza con 413 una petición más grande que PETICION_MAX_MB sin leerla.
    # Va después de CORS para que el navegador pueda leer el mensaje.
    'common.limites.LimiteTamanoPeticion',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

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
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# Database
# https://docs.djangoproject.com/en/6.0/ref/settings/#databases

# SQLite en local; PostgreSQL en producción vía DATABASE_URL.
#
# OJO: el disco de un servicio web en Render es efímero — un SQLite allí se
# borraría en cada despliegue. En la nube DATABASE_URL es obligatoria.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
        # Espera si la BD está bloqueada (hilos de sincronización en 2º plano).
        'OPTIONS': {'timeout': 20},
    }
}

DATABASE_URL = os.getenv('DATABASE_URL')
if DATABASE_URL:
    DATABASES['default'] = dj_database_url.parse(
        DATABASE_URL,
        # Reutiliza conexiones entre peticiones (Render cobra por conexión).
        conn_max_age=600,
        conn_health_checks=True,
        # El Postgres gestionado de Render exige TLS desde fuera de su red.
        ssl_require=os.getenv('DATABASE_SSL_REQUIRE', 'True') == 'True',
    )

    # La instancia de Postgres es compartida con la app antigua (whaletv), que
    # vive en `public`, y con el despliegue de Claro (`LockClaro`). Todo lo de
    # esta app va a su propio esquema para que convivan sin pisarse: DB_SCHEMA
    # fija el search_path de la conexión y Django crea y consulta sus tablas
    # ahí sin tocar `public`.
    #
    # El esquema debe existir antes de migrar:
    #   CREATE SCHEMA IF NOT EXISTS "LockEstandar";
    DB_SCHEMA = os.getenv('DB_SCHEMA', '').strip()
    if DB_SCHEMA:
        # Comillas dobles: el nombre lleva mayúsculas y Postgres las plegaría
        # a minúsculas si fuera sin citar.
        DATABASES['default'].setdefault('OPTIONS', {})
        DATABASES['default']['OPTIONS']['options'] = f'-c search_path="{DB_SCHEMA}"'
elif not DEBUG:
    raise ImproperlyConfigured(
        'Falta DATABASE_URL. Con DEBUG=False no se puede usar SQLite: el disco '
        'del servicio es efímero y perderías los datos en cada despliegue.'
    )


# Password validation
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 10},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Hashing de contraseñas: Argon2 primero (recomendación OWASP), con PBKDF2 y
# bcrypt de respaldo para poder verificar hashes heredados y re-hashear.
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
]


# Internationalization
# https://docs.djangoproject.com/en/6.0/topics/i18n/

LANGUAGE_CODE = 'es-co'

TIME_ZONE = 'America/Bogota'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/

STATIC_URL = 'static/'

# Destino de `collectstatic`. Solo contiene los estáticos del admin de Django y
# del navegador de DRF; el frontend React se despliega aparte.
STATIC_ROOT = BASE_DIR / 'staticfiles'

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        # Comprime y versiona los estáticos (cache-busting por hash).
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# Default primary key field type
# https://docs.djangoproject.com/en/6.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        # JWT con revocación server-side (logout real): ver users/authentication.py
        'users.authentication.RevocationAwareJWTAuthentication',
    ),
    # Secure-by-default: todo requiere autenticación salvo que la vista lo
    # abra explícitamente (registro, obtención de token) con AllowAny.
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
    'DEFAULT_FILTER_BACKENDS': (
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    # Límites de peticiones (ver common/limites.py y LIMITES_PETICIONES abajo).
    # Por usuario cuentan una ráfaga por minuto y un total por hora; las API
    # keys de integración tienen los suyos (ver IntegracionTelevisorViewSet).
    'DEFAULT_THROTTLE_CLASSES': (
        'common.limites.AnonimoPorHora',
        'common.limites.UsuarioPorMinuto',
        'common.limites.UsuarioPorHora',
        'common.limites.PorAlcance',
    ),
    # 429 con el mensaje en español y los segundos de espera.
    'EXCEPTION_HANDLER': 'common.limites.manejar_excepcion',
    # En producción se sirve solo JSON; el navegador de la API queda para dev.
    'DEFAULT_RENDERER_CLASSES': (
        ('rest_framework.renderers.JSONRenderer',)
        if not DEBUG
        else (
            'rest_framework.renderers.JSONRenderer',
            'rest_framework.renderers.BrowsableAPIRenderer',
        )
    ),
}

# ---------------------------------------------------------------------------
# Simple JWT
# ---------------------------------------------------------------------------
SIMPLE_JWT = {
    # Access token de vida corta: reduce la ventana si un token se filtra.
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),

    # Rotación de refresh: cada refresh entrega uno nuevo.
    'ROTATE_REFRESH_TOKENS': True,
    # Revocación total del refresh anterior. Requiere la app
    # 'rest_framework_simplejwt.token_blacklist' (ver nota de rutas largas en
    # Windows / SECURITY.md). Se deja en False hasta poder habilitarla.
    'BLACKLIST_AFTER_ROTATION': False,

    # Firma: HS256 con una clave dedicada (por defecto usa SECRET_KEY).
    'ALGORITHM': 'HS256',
    # `or SECRET_KEY` cubre el caso de una variable definida pero vacía.
    'SIGNING_KEY': os.getenv('JWT_SIGNING_KEY') or SECRET_KEY,

    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',

    # Registra el último acceso al obtener token (auditoría básica).
    'UPDATE_LAST_LOGIN': True,
}

# ---------------------------------------------------------------------------
# Cierre de sesión por inactividad
# ---------------------------------------------------------------------------
# Minutos que puede estar quieto un usuario antes de que su sesión muera.
# Se define en `.env` (SESSION_IDLE_TIMEOUT_MINUTES); 0 o vacío la desactiva.
#
# El corte lo impone el SERVIDOR: cada petición autenticada actualiza la marca
# de actividad del usuario y, si el hueco supera este plazo, el token deja de
# valer (users/session.py). Que el frontend además saque al usuario al login es
# comodidad de interfaz, no la barrera: aunque alguien guarde un token y vuelva
# horas después con curl, el backend lo rechaza igual.
#
# El valor también viaja en /api/me/ para que el frontend use este mismo plazo
# sin tener que recompilarse: se cambia aquí y basta con reiniciar el backend.
def _minutos_de_inactividad() -> int:
    """Lee el plazo del entorno. Un valor inválido se trata como desactivado."""
    try:
        minutos = int(os.getenv('SESSION_IDLE_TIMEOUT_MINUTES', '0'))
    except ValueError:
        return 0
    return max(minutos, 0)


SESSION_IDLE_TIMEOUT_MINUTES = _minutos_de_inactividad()

# ---------------------------------------------------------------------------
# Microsoft Graph — correo saliente (common/correo.py)
# ---------------------------------------------------------------------------
# App de Entra con permiso de aplicación Mail.Send, restringida por Exchange a
# UN solo buzón (MS_GRAPH_BUZON): sin esa restricción, la app podría enviar en
# nombre de cualquier persona del tenant. Sin SMTP ni contraseñas de buzón:
# client_credentials contra Entra y POST /users/{buzon}/sendMail.
MS_GRAPH = {
    'TENANT_ID': os.getenv('MS_GRAPH_TENANT_ID', '').strip(),
    'CLIENT_ID': os.getenv('MS_GRAPH_CLIENT_ID', '').strip(),
    'CLIENT_SECRET': os.getenv('MS_GRAPH_CLIENT_SECRET', '').strip(),
    'BUZON': os.getenv('MS_GRAPH_BUZON', '').strip(),
    'TIMEOUT': int(os.getenv('MS_GRAPH_TIMEOUT', '15')),
}

# ---------------------------------------------------------------------------
# Segundo factor: código de un solo uso por correo (users/otp.py)
# ---------------------------------------------------------------------------
# Con la contraseña correcta NO se entregan tokens a quien lo requiera: se le
# manda un código al correo y los tokens salen al validarlo. Lo impone el
# backend; el frontend solo muestra el paso.
OTP_ACTIVO = os.getenv('OTP_ACTIVO', 'False') == 'True'
# A quién se le pide: superadmin, admin, operador, consulta, o "todos".
# Decisión de negocio: a todos, en cada inicio de sesión. Es también el valor
# por defecto, para que olvidar la variable no deje a nadie sin segundo factor.
OTP_ROLES = frozenset(
    r.strip().lower()
    for r in os.getenv('OTP_ROLES', 'todos').split(',')
    if r.strip()
)
OTP_DIGITOS = 6
OTP_MINUTOS = int(os.getenv('OTP_MINUTOS', '5'))           # vigencia del código
OTP_INTENTOS = int(os.getenv('OTP_INTENTOS', '5'))         # por código enviado
OTP_REENVIOS = int(os.getenv('OTP_REENVIOS', '3'))         # por inicio de sesión
OTP_REENVIO_SEGUNDOS = int(os.getenv('OTP_REENVIO_SEGUNDOS', '60'))
# Recuperar contraseña (users/recuperacion.py): usa el mismo código, vigencia,
# intentos y espera que el OTP. Además, un tope de correos por cuenta y hora
# para que el formulario no sirva para llenarle el buzón a alguien.
RECUPERACION_MAX_POR_HORA = int(os.getenv('RECUPERACION_MAX_POR_HORA', '5'))

# Los tests NUNCA toman el segundo factor ni las credenciales de correo del
# .env: con las reales, cada test que inicia sesión mandaría un correo de
# verdad a direcciones inventadas (pasó el 2026-11-27). Los tests del OTP lo
# encienden con override_settings y simulan Graph.
EJECUTANDO_TESTS = len(sys.argv) > 1 and sys.argv[1] == 'test'
if EJECUTANDO_TESTS:
    OTP_ACTIVO = False
    MS_GRAPH = {**MS_GRAPH, 'TENANT_ID': '', 'CLIENT_ID': '', 'CLIENT_SECRET': ''}

# Encendido sin credenciales, nadie que lo requiera podría entrar: mejor que
# el arranque falle con el motivo que descubrirlo en el primer login.
if OTP_ACTIVO:
    _faltan_graph = [
        f'MS_GRAPH_{clave}'
        for clave in ('TENANT_ID', 'CLIENT_ID', 'CLIENT_SECRET', 'BUZON')
        if not MS_GRAPH[clave]
    ]
    if _faltan_graph:
        raise ImproperlyConfigured(
            'OTP_ACTIVO=True necesita el correo de Microsoft Graph. Faltan: '
            + ', '.join(_faltan_graph)
        )

# ---------------------------------------------------------------------------
# WhaleTV Device Lock API (Zeasn SaaS) — firma HMAC-SHA1
# ---------------------------------------------------------------------------
# Credenciales por entorno: DEV/ACC/PROD. Se leen SIEMPRE de variables de
# entorno (nunca hardcodeadas en el código) para poder rotarlas y para no
# versionar secretos. Definir en `.env` (claves documentadas en `README.md`).
WHALETV_LOCK_API = {
    'HOST': os.getenv('WHALETV_LOCK_API_HOST', 'saas.zeasn.tv'),
    'ACCESS_KEY': os.getenv('WHALETV_LOCK_API_ACCESS_KEY', ''),
    'SECRET_KEY': os.getenv('WHALETV_LOCK_API_SECRET_KEY', ''),
    'API_BASE': os.getenv('WHALETV_LOCK_API_BASE', '/device-lock/api/v1'),
    'TIMEOUT': int(os.getenv('WHALETV_LOCK_API_TIMEOUT', '15')),
}

# ---------------------------------------------------------------------------
# WhaleTV Portal (automatización web con Selenium) — permite BLOQUEAR/desbloquear
# ---------------------------------------------------------------------------
# La Device Lock API no puede bloquear; el bloqueo real se hace controlando el
# portal web (Lock Status + Next Installment Date). Credenciales por entorno.
WHALETV_PORTAL = {
    'LOGIN_URL': os.getenv(
        'WHALETV_PORTAL_LOGIN_URL', 'https://lockservice.whaletv.com/login'
    ),
    'DEVICE_LIST_URL': os.getenv(
        'WHALETV_PORTAL_DEVICE_LIST_URL',
        'https://lockservice.whaletv.com/deviceManage/deviceList',
    ),
    'EMAIL': os.getenv('WHALETV_PORTAL_EMAIL', ''),
    'PASSWORD': os.getenv('WHALETV_PORTAL_PASSWORD', ''),
    'HEADLESS': os.getenv('WHALETV_PORTAL_HEADLESS', 'true').lower() == 'true',
    'TIMEOUT': int(os.getenv('WHALETV_PORTAL_TIMEOUT', '30')),
    # Suma/resta de días a hoy para la Next Installment Date (igual que whaletv).
    'DIAS_DESFASE': int(os.getenv('WHALETV_PORTAL_DIAS_DESFASE', '30')),
}

# ---------------------------------------------------------------------------
# WhaleTV Device Lock PORTAL API — el camino normal para bloquear/desbloquear
# ---------------------------------------------------------------------------
# No confundir con WHALETV_LOCK_API (device-side, saas.zeasn.tv, solo lectura).
# Esta es la API del MISMO portal que se raspa con Selenium, así que SÍ bloquea:
# `batch-lock` mueve hasta 1000 MAC en una llamada, sin navegador ni ~400 MB de
# Chromium. Selenium queda de respaldo automático (ver portal/open_sync.py).
#
# Ponerlo en `false` fuerza Selenium para todo, sin desplegar código. Además
# solo se activa si están las TRES credenciales (ver open_sync.usa_open()): con
# la config a medias es preferible seguir por Selenium que fallar en cada
# operación.
#
# BRAND_ID es hoy GLOBAL: todas las empresas comparten el brand "RCA" del grupo
# Kayve. Si algún día cada empresa tiene su propia cuenta en WhaleTV, esto pasa
# a ser un campo de `empresas.Empresa` y el cliente lo recibe por parámetro
# (PortalOpenClient ya acepta `brand_id` en todos sus métodos para eso).
WHALETV_LOCK_PORTAL_API = {
    'ENABLED': os.getenv('WHALETV_LOCK_PORTAL_API_ENABLED', 'true').lower() == 'true',
    'HOST': os.getenv(
        'WHALETV_LOCK_PORTAL_API_HOST', 'acc-lockservice.whaletv.com'
    ),
    'ACCESS_KEY': os.getenv('WHALETV_LOCK_PORTAL_API_ACCESS_KEY', ''),
    'SECRET_KEY': os.getenv('WHALETV_LOCK_PORTAL_API_SECRET_KEY', ''),
    'BRAND_ID': os.getenv('WHALETV_LOCK_PORTAL_API_BRAND_ID', ''),
    'API_BASE': os.getenv('WHALETV_LOCK_PORTAL_API_BASE', '/lock-portal/open/v1'),
    'TIMEOUT': int(os.getenv('WHALETV_LOCK_PORTAL_API_TIMEOUT', '20')),
}

# Correos con acceso al diagnóstico de la API (pantalla de Configuración).
# Es una herramienta de soporte, no una función del producto: enseña host,
# brandId y los mensajes crudos de WhaleTV. Lista separada por comas.
DIAGNOSTICO_API_EMAILS = {
    c.strip().lower()
    for c in os.getenv(
        'DIAGNOSTICO_API_EMAILS', 'palaciosjulian286@gmail.com'
    ).split(',')
    if c.strip()
}

# Tope GLOBAL de navegadores Selenium simultáneos (protege la RAM del servidor;
# ver televisores/sync_limits.py). En el peor caso coexisten la suma de ambos.
# Súbelos solo si el plan de RAM aguanta ~500 MB por navegador extra.
SYNC_MAX_MANUAL = int(os.getenv('SYNC_MAX_MANUAL', '1'))
SYNC_MAX_MASIVO = int(os.getenv('SYNC_MAX_MASIVO', '2'))

# ---------------------------------------------------------------------------
# Protección contra abuso (las dos APIs: panel e integración de los ERP)
# ---------------------------------------------------------------------------
# Límites de peticiones: "<cantidad>/<periodo>" con periodo sec, min, hour o day.
# Se cuentan en ventanas fijas: al pasar el periodo, el contador vuelve a cero
# y el 429 dice cuántos segundos faltan (cabecera Retry-After).
LIMITES_PETICIONES = {
    # Sin sesión, por IP (el login y el refresh tienen los suyos).
    'anon': os.getenv('LIMITE_ANONIMO', '60/hour'),
    # Login y cambio de contraseña, por IP: frena la fuerza bruta. Una oficina
    # entera sale por la misma IP, por eso no es más bajo.
    'login': os.getenv('LIMITE_LOGIN', '10/min'),
    'refresh': os.getenv('LIMITE_REFRESH', '30/min'),
    # Validar y reenviar el código de verificación, por IP. Cada código tiene
    # además su propio tope de intentos (OTP_INTENTOS).
    'otp': os.getenv('LIMITE_OTP', '10/min'),
    # Recuperar contraseña (pedir el código y confirmarlo), por IP.
    'recuperar': os.getenv('LIMITE_RECUPERAR', '10/min'),
    'register': os.getenv('LIMITE_REGISTRO', '10/hour'),
    # Usuario del panel: ráfaga por minuto y total por hora.
    'usuario_minuto': os.getenv('LIMITE_USUARIO_MINUTO', '120/min'),
    'usuario_hora': os.getenv('LIMITE_USUARIO_HORA', '3000/hour'),
    # API key de integración (ERP), por clave.
    'integracion_minuto': os.getenv('LIMITE_INTEGRACION_MINUTO', '120/min'),
    'integracion': os.getenv('LIMITE_INTEGRACION_HORA', '2000/hour'),
    # Consultar el avance de un lote o una sincronización. Va APARTE de los
    # anteriores: las pantallas lo consultan cada 2 s y no deben gastar el cupo
    # del usuario mientras esperan.
    'avance': os.getenv('LIMITE_AVANCE', '120/min'),
    # Cargas masivas (enrolar televisores, enrolar estado, validación masiva).
    'carga_masiva': os.getenv('LIMITE_CARGA_MASIVA', '30/hour'),
}

# Bloqueo automático: un usuario o una API key que siguen insistiendo después
# de recibir el 429 (lo que hace un script, no una persona) quedan bloqueados.
# El usuario queda inactivo y con sus tokens revocados; la API key, revocada.
# Solo un administrador los vuelve a activar. El superadmin no se bloquea solo
# (quedaría el sistema sin administrador general); se registra el evento.
ABUSO_RECHAZOS_PARA_BLOQUEAR = int(os.getenv('ABUSO_RECHAZOS_PARA_BLOQUEAR', '30'))
ABUSO_VENTANA_MINUTOS = int(os.getenv('ABUSO_VENTANA_MINUTOS', '10'))

# Intentos con una API key inválida desde una misma IP: pasado el tope, esa IP
# recibe 429 hasta que termine la ventana (frena el probar claves a ciegas).
API_KEY_FALLOS_POR_IP = int(os.getenv('API_KEY_FALLOS_POR_IP', '20'))
API_KEY_FALLOS_VENTANA_MINUTOS = int(os.getenv('API_KEY_FALLOS_VENTANA_MINUTOS', '15'))

# Tamaño de lo que se recibe. Un archivo o una lista más grandes se rechazan
# ANTES de leerlos, para que nadie tumbe el servidor llenándole la memoria.
CARGA_MAX_FILAS = int(os.getenv('CARGA_MAX_FILAS', '5000'))
CARGA_MAX_MB = int(os.getenv('CARGA_MAX_MB', '5'))
PETICION_MAX_MB = int(os.getenv('PETICION_MAX_MB', '10'))
DATA_UPLOAD_MAX_MEMORY_SIZE = PETICION_MAX_MB * 1024 * 1024

# Caché: `limites` guarda los contadores de peticiones en la base de datos para
# que los compartan todos los workers de gunicorn y sobrevivan a un reinicio
# (en memoria, cada worker contaba por su lado). La tabla la crea
# `createcachetable` en entrypoint.sh.
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
    'limites': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'limites_peticiones',
        'TIMEOUT': 2 * 3600,
        'OPTIONS': {'MAX_ENTRIES': 100_000},
    },
}

# En producción, exige que los secretos de integración estén definidos: evita
# desplegar con credenciales vacías (fallo silencioso) o dejarlas en el código.
if not DEBUG:
    _faltantes = [
        nombre
        for nombre, valor in (
            ('WHALETV_LOCK_API_ACCESS_KEY', WHALETV_LOCK_API['ACCESS_KEY']),
            ('WHALETV_LOCK_API_SECRET_KEY', WHALETV_LOCK_API['SECRET_KEY']),
            ('WHALETV_PORTAL_EMAIL', WHALETV_PORTAL['EMAIL']),
            ('WHALETV_PORTAL_PASSWORD', WHALETV_PORTAL['PASSWORD']),
        )
        if not valor
    ]
    if _faltantes:
        raise ImproperlyConfigured(
            'Faltan secretos de integración WhaleTV en el entorno: '
            + ', '.join(_faltantes)
        )


# ---------------------------------------------------------------------------
# CORS  (allowlist explícita — nunca comodín en producción)
# ---------------------------------------------------------------------------
CORS_ALLOW_ALL_ORIGINS = os.getenv('CORS_ALLOW_ALL_ORIGINS', 'False') == 'True'
CORS_ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv(
        'CORS_ALLOWED_ORIGINS',
        'http://localhost:5173,http://127.0.0.1:5173',
    ).split(',') if o.strip()
]
# La autenticación viaja en el header Authorization (Bearer), no en cookies.
CORS_ALLOW_CREDENTIALS = False

# Cabecera propia con la que el navegador se identifica para la sesión única
# (users/session.py). Hay que declararla o el navegador la bloquea en el
# preflight y todas las peticiones desde otro origen fallarían.
CORS_ALLOW_HEADERS = (*default_headers, 'x-device-id')


# ---------------------------------------------------------------------------
# Seguridad HTTP
# ---------------------------------------------------------------------------
# Cabeceras/cookies que aplican en cualquier entorno.
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'
# Confía en el proxy inverso para detectar HTTPS (típico en despliegues).
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Nº de proxies de confianza delante de la app. Decide qué entrada de
# X-Forwarded-For es la IP real del cliente (ver common/red.py), y con ella la
# lista blanca de las API-keys y la IP de toda la auditoría.
#   1 -> Render: su balanceador añade la IP del cliente al final de la cabecera.
#   0 -> sin proxy (desarrollo local): se usa la IP de la conexión y la
#        cabecera se ignora, porque cualquier valor en ella lo puso el cliente.
# Un valor mayor que los proxies reales vuelve a hacer falsificable la IP.
def _proxies_de_confianza() -> int:
    try:
        return max(int(os.getenv('PROXIES_DE_CONFIANZA', '1')), 0)
    except ValueError:
        return 1


PROXIES_DE_CONFIANZA = _proxies_de_confianza()

# Refuerzos que solo tienen sentido con HTTPS (producción).
if not DEBUG:
    SECURE_SSL_REDIRECT = True
    # El health check interno de Render llega por HTTP y sin cabecera
    # X-Forwarded-Proto: sin esta exención recibiría un 301 y daría el servicio
    # por caído. El resto de rutas sí se fuerzan a HTTPS.
    SECURE_REDIRECT_EXEMPT = [r'^api/health/?$']
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365  # 1 año
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    # Orígenes de confianza para CSRF (formularios del admin sobre HTTPS).
    CSRF_TRUSTED_ORIGINS = [
        o.strip() for o in os.getenv('CSRF_TRUSTED_ORIGINS', '').split(',') if o.strip()
    ]
    if RENDER_EXTERNAL_HOSTNAME:
        _render_origin = f'https://{RENDER_EXTERNAL_HOSTNAME}'
        if _render_origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_render_origin)


# ---------------------------------------------------------------------------
# Logging  (no registra cuerpos ni credenciales; útil para auditar seguridad)
# ---------------------------------------------------------------------------
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {'format': '[{levelname}] {asctime} {name}: {message}', 'style': '{'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'simple'},
    },
    'root': {'handlers': ['console'], 'level': 'INFO'},
    'loggers': {
        'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
    },
}
