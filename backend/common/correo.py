"""Correo saliente por Microsoft Graph, desde un buzón compartido.

Por qué Graph y no SMTP: Exchange Online está apagando la autenticación básica
de SMTP, y un buzón compartido no tiene contraseña propia. Con Graph la app se
autentica con sus credenciales de Entra (client_credentials) y envía con
`POST /users/{buzon}/sendMail`.

La app tiene permiso de aplicación `Mail.Send` y Exchange la limita a UN buzón
(`MS_GRAPH_BUZON`). Esa restricción es la que impide que, con este secreto,
alguien mande correos en nombre de cualquier persona del tenant: si TI no la
aplica, este código igual funciona, y por eso hay que verificarla del lado de
Microsoft (Test-ServicePrincipalAuthorization).

Mismo patrón que el cliente de Graph de appsupli (apps/planner/graph.py): solo
urllib, token en memoria hasta poco antes de vencer, y el secreto nunca entra en
un mensaje de error ni en el log.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

GRAPH = 'https://graph.microsoft.com/v1.0'
LOGIN = 'https://login.microsoftonline.com'


class CorreoError(Exception):
    """No se pudo enviar: Microsoft no autenticó, rechazó el envío o no respondió."""

    def __init__(self, mensaje: str, status: int | None = None):
        super().__init__(mensaje)
        self.status = status


# El token sirve para todos los envíos durante ~1 hora. Se comparte entre los
# hilos del worker (gunicorn gthread), de ahí el candado.
_token: dict = {'valor': None, 'vence': 0.0}
_candado = threading.Lock()


def configurado() -> bool:
    cfg = settings.MS_GRAPH
    return all(cfg[c] for c in ('TENANT_ID', 'CLIENT_ID', 'CLIENT_SECRET', 'BUZON'))


def olvidar_token() -> None:
    """Descarta el token en memoria (tests, o tras un 401 de Graph)."""
    with _candado:
        _token['valor'] = None
        _token['vence'] = 0.0


def _leer_json(contenido: bytes) -> dict:
    try:
        return json.loads(contenido or b'{}')
    except ValueError:
        return {}


def _pedir_token() -> str:
    cfg = settings.MS_GRAPH
    datos = urllib.parse.urlencode({
        'client_id': cfg['CLIENT_ID'],
        'client_secret': cfg['CLIENT_SECRET'],
        'scope': 'https://graph.microsoft.com/.default',
        'grant_type': 'client_credentials',
    }).encode()
    url = f"{LOGIN}/{urllib.parse.quote(cfg['TENANT_ID'])}/oauth2/v2.0/token"
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, data=datos), timeout=cfg['TIMEOUT']
        ) as r:
            cuerpo = _leer_json(r.read())
    except urllib.error.HTTPError as e:
        cuerpo = _leer_json(e.read())
        # La descripción de Entra trae el código (AADSTS...) y el motivo, nunca
        # el secreto. Con eso se sabe si venció, si está mal copiado, etc.
        raise CorreoError(
            'Microsoft rechazó las credenciales de la app de correo: '
            f"{cuerpo.get('error', e.code)} "
            f"{str(cuerpo.get('error_description', ''))[:200]}",
            e.code,
        ) from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise CorreoError(f'No se pudo conectar con Microsoft: {e}') from None

    valor = cuerpo.get('access_token')
    if not valor:
        raise CorreoError('Microsoft no devolvió un token para la app de correo.')
    _token['valor'] = valor
    _token['vence'] = time.time() + int(cuerpo.get('expires_in', 3600))
    return valor


def _token_vigente() -> str:
    with _candado:
        if _token['valor'] and time.time() < _token['vence'] - 60:
            return _token['valor']
        return _pedir_token()


def _mensaje(destinatario: str, asunto: str, html: str) -> dict:
    return {
        'message': {
            'subject': asunto,
            'body': {'contentType': 'HTML', 'content': html},
            'toRecipients': [{'emailAddress': {'address': destinatario}}],
        },
        # Un buzón que solo manda códigos no necesita guardar copia de cada uno
        # (y así los códigos no se quedan en "Elementos enviados").
        'saveToSentItems': False,
    }


def enviar(destinatario: str, asunto: str, html: str) -> None:
    """Envía un correo desde el buzón configurado. Lanza `CorreoError` si falla.

    Va en el camino de una petición web (el login), así que no reintenta con
    esperas largas: un intento más si Microsoft limita (429) o está ocupado
    (503/504), y si no, error claro para que el usuario lo intente de nuevo.
    """
    if not configurado():
        raise CorreoError(
            'El correo de Microsoft no está configurado (variables MS_GRAPH_*).'
        )

    cfg = settings.MS_GRAPH
    url = f"{GRAPH}/users/{urllib.parse.quote(cfg['BUZON'])}/sendMail"
    cuerpo = json.dumps(_mensaje(destinatario, asunto, html)).encode()

    for intento in range(2):
        req = urllib.request.Request(url, data=cuerpo, method='POST', headers={
            'Authorization': f'Bearer {_token_vigente()}',
            'Content-Type': 'application/json',
        })
        try:
            with urllib.request.urlopen(req, timeout=cfg['TIMEOUT']):
                return  # 202 Accepted: Exchange lo tomó y lo entrega
        except urllib.error.HTTPError as e:
            error = _leer_json(e.read()).get('error') or {}
            detalle = f"{error.get('code', e.code)}: {str(error.get('message', ''))[:200]}"
            if e.code == 401 and intento == 0:
                olvidar_token()  # token revocado o vencido antes de tiempo
                continue
            if e.code in (429, 503, 504) and intento == 0:
                time.sleep(1)
                continue
            if e.code == 403:
                raise CorreoError(
                    f"Microsoft no deja a la app enviar desde {cfg['BUZON']}. "
                    'Revisar con TI el permiso Mail.Send y la restricción al '
                    f'buzón. ({detalle})',
                    e.code,
                ) from None
            if e.code == 404:
                raise CorreoError(
                    f"El buzón {cfg['BUZON']} no existe en Microsoft 365. ({detalle})",
                    e.code,
                ) from None
            raise CorreoError(f'Microsoft rechazó el envío. ({detalle})', e.code) from None
        except (urllib.error.URLError, TimeoutError) as e:
            if intento == 0:
                continue
            raise CorreoError(f'No se pudo conectar con Microsoft Graph: {e}') from None

    raise CorreoError('Microsoft Graph no aceptó el correo después de reintentar.')
