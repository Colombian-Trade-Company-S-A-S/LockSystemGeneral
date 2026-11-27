"""Protección contra abuso (common/limites.py), en las dos APIs: el panel con
JWT y la integración de los ERP con API key.

Cada test fija límites pequeños con `override_settings` para no tener que
disparar miles de peticiones, y el reloj con `ahora` cuando importa la ventana.
"""
from __future__ import annotations

import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status

from auditoria.models import Evento
from django.conf import settings
from empresas.models import ApiKey
from empresas.tests import CLAVE, BaseTenancyTests, User
from televisores.models import SyncJob, Televisor


def limites(**cambios):
    """LIMITES_PETICIONES de settings con algunos valores cambiados."""
    return override_settings(LIMITES_PETICIONES={**settings.LIMITES_PETICIONES, **cambios})


RELOJ = 'common.limites.ahora'
INICIO = 1_800_000_000.0  # el inicio exacto de una ventana de minuto


class LimitesPanelTests(BaseTenancyTests):
    """Usuario del panel: ráfaga por minuto, espera y vuelta a entrar."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user_google)
        self.url = reverse('televisor-list')

    @limites(usuario_minuto='3/min')
    def test_pasado_el_limite_responde_429_en_espanol_con_la_espera(self):
        with mock.patch(RELOJ, return_value=INICIO + 20):
            for _ in range(3):
                self.assertEqual(self.client.get(self.url).status_code, 200)
            resp = self.client.get(self.url)

        self.assertEqual(resp.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn('Espera 40 segundos', resp.data['detail'])
        self.assertEqual(resp.data['espera_segundos'], 40)
        self.assertEqual(resp['Retry-After'], '40')

    @limites(usuario_minuto='3/min')
    def test_al_terminar_la_ventana_vuelve_a_entrar(self):
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(4):
                self.client.get(self.url)
        with mock.patch(RELOJ, return_value=INICIO + 61):
            self.assertEqual(self.client.get(self.url).status_code, 200)

    @limites(usuario_minuto='3/min')
    def test_cada_usuario_tiene_su_propio_cupo(self):
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(4):
                self.client.get(self.url)
            self.client.force_authenticate(self.user_acme)
            self.assertEqual(self.client.get(self.url).status_code, 200)

    @limites(usuario_minuto='3/min', usuario_hora='3/hour')
    def test_consultar_el_avance_no_gasta_el_cupo_del_usuario(self):
        # Las pantallas consultan el avance cada 2 s mientras esperan un lote.
        job = SyncJob.objects.create(
            empresa=self.google, televisor=self.tv_google, inhabilitar=True,
        )
        url_avance = f'/api/televisores/{self.tv_google.pk}/sync/{job.pk}/'
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(10):
                self.assertEqual(self.client.get(url_avance).status_code, 200)
            self.assertEqual(self.client.get(self.url).status_code, 200)

    @limites(avance='5/min')
    def test_el_avance_tiene_su_propio_limite(self):
        job = SyncJob.objects.create(
            empresa=self.google, televisor=self.tv_google, inhabilitar=True,
        )
        url_avance = f'/api/televisores/{self.tv_google.pk}/sync/{job.pk}/'
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(5):
                self.client.get(url_avance)
            resp = self.client.get(url_avance)
        self.assertEqual(resp.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


@override_settings(ABUSO_RECHAZOS_PARA_BLOQUEAR=3)
class BloqueoPorAbusoTests(BaseTenancyTests):
    """Un script que sigue disparando después del 429 queda fuera."""

    def _login(self, email):
        resp = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': email, 'password': CLAVE},
            format='json',
        )
        return resp

    def _con_token(self, resp):
        self.client.credentials(
            HTTP_AUTHORIZATION=f'Bearer {resp.data["access"]}',
            HTTP_X_DEVICE_ID=resp.data['device_id'],
        )

    @limites(usuario_minuto='2/min')
    def test_el_usuario_que_insiste_queda_inactivo_y_sin_acceso(self):
        sesion = self._login('ana@google.com')
        self.assertEqual(sesion.status_code, 200)
        self._con_token(sesion)
        url = reverse('televisor-list')

        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(2):
                self.assertEqual(self.client.get(url).status_code, 200)
            for _ in range(3):  # tres 429 seguidos = bloqueo
                self.assertEqual(self.client.get(url).status_code, 429)

        self.user_google.refresh_from_db()
        self.assertFalse(self.user_google.is_active)

        # Pasada la ventana, el token de antes ya no sirve...
        with mock.patch(RELOJ, return_value=INICIO + 3600):
            self.assertEqual(self.client.get(url).status_code, 401)
            # ...ni el refresh...
            self.client.credentials()
            refresh = self.client.post(
                reverse('users:token_refresh'),
                {'refresh': sesion.data['refresh']},
                format='json',
                HTTP_X_DEVICE_ID=sesion.data['device_id'],
            )
            self.assertEqual(refresh.status_code, 401)
            # ...ni volver a iniciar sesión con la contraseña correcta.
            self.assertEqual(self._login('ana@google.com').status_code, 401)

        evento = Evento.objects.get(accion='bloqueo_por_abuso')
        self.assertEqual(evento.objeto_id, str(self.user_google.pk))
        self.assertTrue(evento.detalle['bloqueado'])

    @limites(usuario_minuto='2/min')
    def test_un_429_aislado_no_bloquea(self):
        # Una persona ve el aviso y espera: no se le bloquea por un rechazo.
        self.client.force_authenticate(self.user_google)
        url = reverse('televisor-list')
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(4):  # 2 bien + 2 rechazos, por debajo del umbral
                self.client.get(url)
        with mock.patch(RELOJ, return_value=INICIO + 61):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.user_google.refresh_from_db()
        self.assertTrue(self.user_google.is_active)

    @limites(usuario_minuto='2/min')
    def test_el_superadmin_no_se_bloquea_pero_queda_el_evento(self):
        self.client.force_authenticate(self.superadmin)
        url = reverse('televisor-list')
        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(5):
                self.client.get(url)
        self.superadmin.refresh_from_db()
        self.assertTrue(self.superadmin.is_active)
        evento = Evento.objects.get(accion='bloqueo_por_abuso')
        self.assertFalse(evento.detalle['bloqueado'])

    @limites(integracion_minuto='2/min')
    def test_la_api_key_que_insiste_queda_revocada(self):
        api_key, clave = ApiKey.generar(empresa=self.google, nombre='ERP')
        self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key {clave}')
        url = '/api/integracion/televisores/'

        with mock.patch(RELOJ, return_value=INICIO):
            for _ in range(2):
                self.assertEqual(self.client.get(url).status_code, 200)
            for _ in range(3):
                self.assertEqual(self.client.get(url).status_code, 429)

        api_key.refresh_from_db()
        self.assertFalse(api_key.activa)
        with mock.patch(RELOJ, return_value=INICIO + 3600):
            self.assertEqual(self.client.get(url).status_code, 401)
        evento = Evento.objects.get(accion='bloqueo_por_abuso')
        self.assertEqual(evento.empresa_id, self.google.pk)


class DesactivarUsuarioTests(BaseTenancyTests):
    """Desactivar a un usuario le corta el acceso en el acto."""

    def test_desactivado_por_el_admin_pierde_el_acceso_al_instante(self):
        operador = User.objects.create_user(
            email='oscar@google.com', password=CLAVE, role='operador', empresa=self.google,
        )
        sesion = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': 'oscar@google.com', 'password': CLAVE},
            format='json',
        )
        version_antes = User.objects.get(pk=operador.pk).token_version

        self.client.force_authenticate(self.user_google)  # admin de Google
        resp = self.client.patch(
            reverse('users:usuario-detalle', args=[operador.pk]),
            {'is_active': False}, format='json',
        )
        self.assertEqual(resp.status_code, 200)
        self.client.force_authenticate(None)

        operador.refresh_from_db()
        self.assertFalse(operador.is_active)
        self.assertGreater(operador.token_version, version_antes)  # tokens revocados
        self.assertEqual(operador.device_id, '')  # sesión liberada

        self.client.credentials(
            HTTP_AUTHORIZATION=f'Bearer {sesion.data["access"]}',
            HTTP_X_DEVICE_ID=sesion.data['device_id'],
        )
        self.assertEqual(self.client.get(reverse('users:me')).status_code, 401)
        self.client.credentials()
        login = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': 'oscar@google.com', 'password': CLAVE},
            format='json',
        )
        self.assertEqual(login.status_code, 401)


@override_settings(API_KEY_FALLOS_POR_IP=3)
class ApiKeyInvalidaTests(BaseTenancyTests):
    """Probar API keys a ciegas desde una IP la deja fuera un rato."""

    def test_pasados_los_fallos_la_ip_recibe_429_aun_con_una_clave_buena(self):
        _, clave_buena = ApiKey.generar(empresa=self.google, nombre='ERP')
        url = '/api/integracion/televisores/'
        with mock.patch(RELOJ, return_value=INICIO):
            for i in range(3):
                self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key abc{i}.malisima')
                self.assertEqual(self.client.get(url).status_code, 401)

            self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key {clave_buena}')
            resp = self.client.get(url)
        self.assertEqual(resp.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn('Espera', resp.data['detail'])

        # Terminada la ventana, la clave buena vuelve a entrar.
        with mock.patch(RELOJ, return_value=INICIO + 15 * 60 + 1):
            self.assertEqual(self.client.get(url).status_code, 200)


@override_settings(CARGA_MAX_FILAS=3)
class TopesDeCargaMasivaTests(BaseTenancyTests):
    """Una carga gigante se rechaza antes de leerla o de tocar la base."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user_google)

    def _csv(self, filas: int):
        contenido = 'mac_address,serial_number\n' + ''.join(
            f'DD:DD:DD:DD:{i // 256:02X}:{i % 256:02X},SN-NUEVO-{i}\n' for i in range(filas)
        )
        return SimpleUploadedFile('tv.csv', contenido.encode(), content_type='text/csv')

    def test_archivo_con_demasiadas_filas_no_crea_nada(self):
        antes = Televisor.objects.count()
        resp = self.client.post(
            '/api/televisores/importar/', {'archivo': self._csv(4)}, format='multipart',
        )
        self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn('más de 3 registros', resp.data['detail'])
        self.assertEqual(Televisor.objects.count(), antes)

    def test_archivo_dentro_del_tope_funciona(self):
        resp = self.client.post(
            '/api/televisores/importar/', {'archivo': self._csv(3)}, format='multipart',
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_xlsx_con_demasiadas_filas_se_corta_al_leer(self):
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.append(['mac_address', 'serial_number'])
        for i in range(10):
            ws.append([f'DD:DD:DD:DD:DD:{i:02X}', f'SN-X-{i}'])
        buf = io.BytesIO()
        wb.save(buf)
        archivo = SimpleUploadedFile('tv.xlsx', buf.getvalue())
        resp = self.client.post('/api/televisores/importar/', {'archivo': archivo}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    @override_settings(CARGA_MAX_MB=0)
    def test_archivo_demasiado_pesado(self):
        resp = self.client.post(
            '/api/televisores/importar/', {'archivo': self._csv(1)}, format='multipart',
        )
        self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn('MB', resp.data['detail'])

    def test_lista_de_registros_demasiado_larga_en_la_integracion(self):
        _, clave = ApiKey.generar(empresa=self.google, nombre='ERP')
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key {clave}')
        registros = [{'serial_number': f'SN-{i}', 'estado': 'habilitado'} for i in range(4)]
        for url in (
            '/api/integracion/televisores/enrolar-estado/',
            '/api/integracion/televisores/validar-masivo/',
        ):
            resp = self.client.post(url, {'registros': registros}, format='json')
            self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, url)

    @limites(carga_masiva='1/hour')
    def test_las_cargas_masivas_tienen_su_propio_limite_por_hora(self):
        with mock.patch(RELOJ, return_value=INICIO):
            primera = self.client.post(
                '/api/televisores/importar/', {'archivo': self._csv(1)}, format='multipart',
            )
            segunda = self.client.post(
                '/api/televisores/importar/', {'archivo': self._csv(1)}, format='multipart',
            )
        self.assertEqual(primera.status_code, status.HTTP_200_OK)
        self.assertEqual(segunda.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class TamanoDePeticionTests(BaseTenancyTests):
    @override_settings(PETICION_MAX_MB=1)
    def test_peticion_de_mas_de_lo_permitido_responde_413_sin_leerla(self):
        self.client.force_authenticate(self.user_google)
        cuerpo = '{"registros": "' + 'x' * (1024 * 1024 + 10) + '"}'
        resp = self.client.generic(
            'POST', '/api/televisores/enrolar-estado/', cuerpo, content_type='application/json',
        )
        self.assertEqual(resp.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn('1 MB', resp.json()['detail'])
