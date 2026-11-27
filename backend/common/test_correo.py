"""Cliente de correo por Microsoft Graph (common/correo.py), sin salir a internet."""
import io
import json
import urllib.error
from unittest import mock

from django.test import SimpleTestCase, override_settings

from common import correo

GRAPH_DE_PRUEBA = {
    'TENANT_ID': 'mi-tenant', 'CLIENT_ID': 'mi-cliente', 'CLIENT_SECRET': 'super-secreto',
    'BUZON': 'info.lockingsystem@supli.tech', 'TIMEOUT': 5,
}


class _Respuesta:
    def __init__(self, cuerpo: dict | None = None):
        self._cuerpo = json.dumps(cuerpo or {}).encode()

    def read(self):
        return self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(url, codigo, cuerpo):
    return urllib.error.HTTPError(url, codigo, 'error', {}, io.BytesIO(json.dumps(cuerpo).encode()))


class MicrosoftFalso:
    """Responde como Entra (token) y Graph (sendMail) y anota lo que se pidió."""

    def __init__(self, envio=None, token=None):
        self.pedidos = []
        self.envio = list(envio or [])  # respuestas de sendMail, en orden
        self.token = token

    def __call__(self, req, timeout=None):
        self.pedidos.append(req)
        url = req.full_url
        if 'oauth2/v2.0/token' in url:
            if self.token:
                raise _http_error(url, *self.token)
            return _Respuesta({'access_token': 'tok-123', 'expires_in': 3600})
        respuesta = self.envio.pop(0) if self.envio else None
        if respuesta:
            raise _http_error(url, *respuesta)
        return _Respuesta()  # 202 sin cuerpo

    def envios(self):
        return [r for r in self.pedidos if r.full_url.endswith('/sendMail')]

    def tokens(self):
        return [r for r in self.pedidos if 'oauth2' in r.full_url]


@override_settings(MS_GRAPH=GRAPH_DE_PRUEBA)
class CorreoGraphTests(SimpleTestCase):
    def setUp(self):
        correo.olvidar_token()
        self.addCleanup(correo.olvidar_token)

    def _con(self, falso):
        return mock.patch('common.correo.urllib.request.urlopen', falso)

    def test_envia_desde_el_buzon_configurado(self):
        falso = MicrosoftFalso()
        with self._con(falso):
            correo.enviar('ana@correo.com', 'Asunto', '<p>Hola</p>')

        token = falso.tokens()[0]
        self.assertIn('/mi-tenant/oauth2/v2.0/token', token.full_url)
        self.assertIn(b'grant_type=client_credentials', token.data)

        envio = falso.envios()[0]
        self.assertEqual(
            envio.full_url,
            'https://graph.microsoft.com/v1.0/users/info.lockingsystem%40supli.tech/sendMail',
        )
        self.assertEqual(envio.get_header('Authorization'), 'Bearer tok-123')
        cuerpo = json.loads(envio.data)
        self.assertEqual(
            cuerpo['message']['toRecipients'][0]['emailAddress']['address'], 'ana@correo.com'
        )
        self.assertEqual(cuerpo['message']['body']['contentType'], 'HTML')
        self.assertFalse(cuerpo['saveToSentItems'])

    def test_reutiliza_el_token_entre_envios(self):
        falso = MicrosoftFalso()
        with self._con(falso):
            correo.enviar('a@correo.com', 'x', 'x')
            correo.enviar('b@correo.com', 'x', 'x')
        self.assertEqual(len(falso.tokens()), 1)
        self.assertEqual(len(falso.envios()), 2)

    def test_credenciales_rechazadas_sin_filtrar_el_secreto(self):
        falso = MicrosoftFalso(token=(401, {
            'error': 'invalid_client',
            'error_description': 'AADSTS7000222: The provided client secret keys are expired.',
        }))
        with self._con(falso), self.assertRaises(correo.CorreoError) as error:
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertIn('AADSTS7000222', str(error.exception))
        self.assertNotIn('super-secreto', str(error.exception))

    def test_sin_permiso_sobre_el_buzon_lo_dice(self):
        falso = MicrosoftFalso(envio=[(403, {'error': {'code': 'ErrorAccessDenied',
                                                       'message': 'Access is denied.'}})])
        with self._con(falso), self.assertRaises(correo.CorreoError) as error:
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertEqual(error.exception.status, 403)
        self.assertIn('info.lockingsystem@supli.tech', str(error.exception))
        self.assertIn('Mail.Send', str(error.exception))

    def test_buzon_inexistente(self):
        falso = MicrosoftFalso(envio=[(404, {'error': {'code': 'ErrorInvalidUser'}})])
        with self._con(falso), self.assertRaises(correo.CorreoError) as error:
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertIn('no existe', str(error.exception))

    @mock.patch('common.correo.time.sleep')
    def test_reintenta_una_vez_si_microsoft_limita(self, _dormir):
        falso = MicrosoftFalso(envio=[(429, {'error': {'code': 'TooManyRequests'}})])
        with self._con(falso):
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertEqual(len(falso.envios()), 2)

    def test_token_revocado_pide_uno_nuevo(self):
        falso = MicrosoftFalso(envio=[(401, {'error': {'code': 'InvalidAuthenticationToken'}})])
        with self._con(falso):
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertEqual(len(falso.tokens()), 2)
        self.assertEqual(len(falso.envios()), 2)

    def test_sin_configurar_no_intenta_nada(self):
        falso = MicrosoftFalso()
        with override_settings(MS_GRAPH={**GRAPH_DE_PRUEBA, 'CLIENT_SECRET': ''}), \
                self._con(falso), self.assertRaises(correo.CorreoError):
            correo.enviar('a@correo.com', 'x', 'x')
        self.assertEqual(falso.pedidos, [])
