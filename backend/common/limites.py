"""Protección contra abuso, para las dos APIs: el panel (usuarios con JWT) y la
integración de los ERP (API keys).

Qué hay aquí:

- **Límites de peticiones** por usuario, por API key y por IP, en ventanas fijas
  (`LIMITES_PETICIONES` en settings). Pasado el límite se responde 429 con los
  segundos que faltan; al terminar la ventana se puede seguir.
- **Bloqueo automático**: quien sigue insistiendo después del 429 no es una
  persona sino un script. Al llegar a `ABUSO_RECHAZOS_PARA_BLOQUEAR` rechazos en
  `ABUSO_VENTANA_MINUTOS`, el usuario queda inactivo (con sus tokens revocados)
  o la API key revocada, y queda el evento en la bitácora. Solo un
  administrador los vuelve a activar.
- **API keys inválidas por IP**: probar claves a ciegas no pasa por los límites
  normales (la autenticación falla antes), así que se cuentan aparte.
- **Tamaño de la petición**: `LimiteTamanoPeticion` corta con 413 lo que pase de
  `PETICION_MAX_MB` sin leerlo.

Los contadores viven en `CACHES['limites']` (tabla en la base de datos), así los
comparten todos los workers de gunicorn. Si esa tabla fallara, se deja pasar la
petición y se registra el error: un fallo del contador no debe tumbar la app.
"""
from __future__ import annotations

import logging
import math
import time

from django.conf import settings
from django.core.cache import caches
from django.db import DatabaseError
from django.http import JsonResponse
from rest_framework.exceptions import Throttled
from rest_framework.throttling import BaseThrottle

# OJO: aquí NO se importa `rest_framework.views`. Este módulo también trae el
# middleware LimiteTamanoPeticion, y gunicorn carga los middleware ANTES que
# cualquier vista: si este archivo importara rest_framework.views, esa clase
# pediría DEFAULT_THROTTLE_CLASSES (que viven aquí) con este módulo a medio
# cargar -> import circular y el worker no arranca. Pasó en el deploy del
# 2026-11-27; lo cubre common/test_arranque.py.
from common.red import ip_cliente

logger = logging.getLogger(__name__)

PERIODOS = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}


def ahora() -> float:
    """Reloj de los contadores (aparte, para poder fijarlo en los tests)."""
    return time.time()


def _cache():
    return caches['limites']


def _sumar(clave: str, duracion: int) -> int:
    """Suma 1 al contador `clave` (lo crea si no existe) y devuelve el total."""
    cache = _cache()
    if cache.add(clave, 1, duracion):
        return 1
    try:
        return cache.incr(clave)
    except ValueError:  # caducó entre el add y el incr
        cache.set(clave, 1, duracion)
        return 1


def leer_limite(texto: str) -> tuple[int, int]:
    """'120/min' -> (120, 60)."""
    cantidad, periodo = texto.split('/')
    return int(cantidad), PERIODOS[periodo.strip()[0].lower()]


def _api_key(request):
    from empresas.models import ApiKey

    auth = getattr(request, 'auth', None)
    return auth if isinstance(auth, ApiKey) else None


def _usuario_real(request):
    """Usuario del panel (fila real), o None si es anónimo o una API key."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated or _api_key(request) is not None:
        return None
    return user if user.pk else None


# ---------------------------------------------------------------------------
# Límites de peticiones
# ---------------------------------------------------------------------------
class LimiteVentana(BaseThrottle):
    """Límite en ventana fija: N peticiones por periodo y quien pide.

    Ventana fija y no deslizante (la de DRF guarda la hora de cada petición):
    así cada comprobación es un contador, barato aunque viva en la base.
    """

    scope = ''

    def alcance(self, request, view) -> str:
        return self.scope

    def identidad(self, request) -> str | None:
        """A quién se le cuenta la petición; None = este límite no aplica."""
        raise NotImplementedError

    def allow_request(self, request, view) -> bool:
        alcance = self.alcance(request, view)
        ident = self.identidad(request) if alcance else None
        if ident is None:
            return True
        cantidad, periodo = leer_limite(settings.LIMITES_PETICIONES[alcance])

        momento = ahora()
        ventana = int(momento // periodo)
        self.espera = (ventana + 1) * periodo - momento
        try:
            total = _sumar(f'lim:{alcance}:{ident}:{ventana}', periodo + 5)
        except DatabaseError:
            logger.exception('No se pudo contar la petición (%s); se deja pasar.', alcance)
            return True
        if total <= cantidad:
            return True
        anotar_rechazo(request)
        return False

    def wait(self):
        return getattr(self, 'espera', None)


class AnonimoPorHora(LimiteVentana):
    scope = 'anon'

    def identidad(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            return None
        return f'ip:{ip_cliente(request)}'


class _PorUsuario(LimiteVentana):
    def identidad(self, request):
        user = _usuario_real(request)
        return f'u:{user.pk}' if user else None


class UsuarioPorMinuto(_PorUsuario):
    scope = 'usuario_minuto'


class UsuarioPorHora(_PorUsuario):
    scope = 'usuario_hora'


class _PorApiKey(LimiteVentana):
    def identidad(self, request):
        api_key = _api_key(request)
        return f'k:{api_key.pk}' if api_key else None


class ApiKeyPorMinuto(_PorApiKey):
    scope = 'integracion_minuto'


class ApiKeyPorHora(_PorApiKey):
    scope = 'integracion'


class _PorQuienSea(LimiteVentana):
    """Usuario, API key o, si no hay ninguno, la IP."""

    def identidad(self, request):
        api_key = _api_key(request)
        if api_key:
            return f'k:{api_key.pk}'
        user = _usuario_real(request)
        if user:
            return f'u:{user.pk}'
        return f'ip:{ip_cliente(request)}'


class AvancePorMinuto(_PorQuienSea):
    """Consultar el avance de un lote o una sincronización (polling)."""

    scope = 'avance'


class CargaMasivaPorHora(_PorQuienSea):
    scope = 'carga_masiva'


class PorAlcance(_PorQuienSea):
    """Como el ScopedRateThrottle de DRF: aplica solo a las vistas que declaran
    `throttle_scope` (login, refresh, cambio de contraseña)."""

    def alcance(self, request, view):
        return getattr(view, 'throttle_scope', '') or ''


# ---------------------------------------------------------------------------
# Bloqueo automático por abuso
# ---------------------------------------------------------------------------
def anotar_rechazo(request) -> None:
    """Cuenta un 429 contra el usuario o la API key, y los bloquea si insisten.

    Una persona ve el aviso y espera; un script sigue disparando. Por eso no se
    bloquea al primer 429 sino al llegar al umbral dentro de la ventana.
    """
    if getattr(request, '_rechazo_anotado', False):
        return  # una misma petición puede pasarse de varios límites a la vez
    request._rechazo_anotado = True

    api_key = _api_key(request)
    user = _usuario_real(request)
    if api_key is None and user is None:
        return  # anónimo: no hay cuenta que bloquear, el límite por IP basta

    clave = f'abuso:k:{api_key.pk}' if api_key else f'abuso:u:{user.pk}'
    try:
        rechazos = _sumar(clave, settings.ABUSO_VENTANA_MINUTOS * 60)
        if rechazos < settings.ABUSO_RECHAZOS_PARA_BLOQUEAR:
            return
        _cache().delete(clave)
    except DatabaseError:
        logger.exception('No se pudo anotar el rechazo por abuso.')
        return

    if api_key is not None:
        _bloquear_api_key(request, api_key, rechazos)
    else:
        _bloquear_usuario(request, user, rechazos)


def _detalle(request, rechazos: int) -> dict:
    return {
        'motivo': 'Siguió enviando peticiones después de superar el límite.',
        'rechazos': rechazos,
        'ventana_minutos': settings.ABUSO_VENTANA_MINUTOS,
        'ruta': request.path,
    }


def _bloquear_usuario(request, user, rechazos: int) -> None:
    from auditoria.contexto import Contexto
    from auditoria.services import registrar

    detalle = _detalle(request, rechazos)
    if user.is_superuser:
        # No se bloquea al administrador general: el sistema quedaría sin quien
        # pueda reactivar cuentas. Queda el evento para revisarlo.
        detalle['bloqueado'] = False
        logger.warning('Abuso del superadmin %s: no se bloquea.', user.email)
    else:
        user.is_active = False
        user.save(update_fields=['is_active', 'updated_at'])
        user.cerrar_sesion()  # revoca los tokens ya emitidos
        detalle['bloqueado'] = True
        logger.warning('Usuario %s bloqueado por abuso.', user.email)
    registrar('bloqueo_por_abuso', Contexto.de(request), objeto=user, detalle=detalle)


def _bloquear_api_key(request, api_key, rechazos: int) -> None:
    from auditoria.contexto import Contexto
    from auditoria.services import registrar

    api_key.activa = False
    api_key.save(update_fields=['activa'])
    logger.warning('API key %s bloqueada por abuso.', api_key.prefijo)
    detalle = _detalle(request, rechazos) | {'bloqueado': True}
    registrar(
        'bloqueo_por_abuso', Contexto.de(request), objeto=api_key,
        empresa=api_key.empresa, detalle=detalle,
    )


# ---------------------------------------------------------------------------
# API keys inválidas por IP
# ---------------------------------------------------------------------------
def _clave_fallos(ip: str) -> str:
    ventana = int(ahora() // (settings.API_KEY_FALLOS_VENTANA_MINUTOS * 60))
    return f'apikey-fallos:{ip}:{ventana}'


def _espera_fallos() -> float:
    periodo = settings.API_KEY_FALLOS_VENTANA_MINUTOS * 60
    return periodo - ahora() % periodo


def revisar_ip_bloqueada(request) -> None:
    """429 si esta IP ya gastó sus intentos con API keys inválidas."""
    try:
        fallos = _cache().get(_clave_fallos(ip_cliente(request)), 0)
    except DatabaseError:
        logger.exception('No se pudo leer los fallos de API key.')
        return
    if fallos >= settings.API_KEY_FALLOS_POR_IP:
        raise Throttled(wait=_espera_fallos())


def anotar_api_key_invalida(request) -> None:
    try:
        _sumar(
            _clave_fallos(ip_cliente(request)),
            settings.API_KEY_FALLOS_VENTANA_MINUTOS * 60 + 5,
        )
    except DatabaseError:
        logger.exception('No se pudo anotar el fallo de API key.')


# ---------------------------------------------------------------------------
# Respuesta del 429 y tamaño de la petición
# ---------------------------------------------------------------------------
def _texto_espera(segundos: int) -> str:
    if segundos < 60:
        return f'{segundos} segundo{"s" if segundos != 1 else ""}'
    minutos = math.ceil(segundos / 60)
    return f'{minutos} minuto{"s" if minutos != 1 else ""}'


def manejar_excepcion(exc, context):
    """El manejador de DRF, con el 429 explicado en español."""
    from rest_framework.views import exception_handler  # ver nota de los imports

    respuesta = exception_handler(exc, context)
    if isinstance(exc, Throttled) and respuesta is not None:
        espera = max(1, math.ceil(exc.wait or 1))
        respuesta.data = {
            'detail': (
                'Hiciste demasiadas peticiones seguidas. '
                f'Espera {_texto_espera(espera)} e intenta de nuevo.'
            ),
            'espera_segundos': espera,
        }
    return respuesta


class LimiteTamanoPeticion:
    """413 para una petición que declara más de `PETICION_MAX_MB`, sin leerla."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            largo = int(request.META.get('CONTENT_LENGTH') or 0)
        except ValueError:
            largo = 0
        if largo > settings.PETICION_MAX_MB * 1024 * 1024:
            return JsonResponse(
                {'detail': f'La petición es demasiado grande (máximo {settings.PETICION_MAX_MB} MB).'},
                status=413,
            )
        return self.get_response(request)
