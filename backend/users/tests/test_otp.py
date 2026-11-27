"""Segundo factor por correo (users/otp.py), con Microsoft Graph simulado.

El código se lee del correo que "se envió", igual que lo haría la persona: así
se prueba que lo que llega al buzón es lo que el backend acepta.
"""
import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from auditoria.models import Evento
from common.correo import CorreoError
from empresas.models import Empresa
from users.models import DesafioOTP

User = get_user_model()

CLAVE = 'ClaveSegura123'
NAVEGADOR = 'navegador-uno-1234'
OTRO_NAVEGADOR = 'navegador-dos-5678'

GRAPH_DE_PRUEBA = {
    'TENANT_ID': 'tenant', 'CLIENT_ID': 'cliente', 'CLIENT_SECRET': 'secreto',
    'BUZON': 'info.lockingsystem@supli.tech', 'TIMEOUT': 5,
}


@override_settings(
    OTP_ACTIVO=True,
    OTP_ROLES=frozenset({'superadmin', 'admin'}),
    OTP_INTENTOS=5,
    OTP_REENVIOS=3,
    OTP_REENVIO_SEGUNDOS=60,
    MS_GRAPH=GRAPH_DE_PRUEBA,
)
class OtpLoginTests(APITestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre='Empresa Uno')
        self.admin = User.objects.create_user(
            email='admin@correo.com', password=CLAVE, role='admin',
            empresa=self.empresa, first_name='Ana',
        )
        self.operador = User.objects.create_user(
            email='operador@correo.com', password=CLAVE, role='operador',
            empresa=self.empresa,
        )
        parche = mock.patch('common.correo.enviar')
        self.enviar = parche.start()
        self.addCleanup(parche.stop)

    # --- ayudas ------------------------------------------------------------
    def login(self, email='admin@correo.com', clave=CLAVE, navegador=NAVEGADOR):
        return self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': email, 'password': clave},
            format='json', HTTP_X_DEVICE_ID=navegador,
        )

    def verificar(self, desafio, codigo, navegador=NAVEGADOR):
        return self.client.post(
            reverse('users:otp_verificar'),
            {'desafio': desafio, 'codigo': codigo},
            format='json', HTTP_X_DEVICE_ID=navegador,
        )

    def reenviar(self, desafio, navegador=NAVEGADOR):
        return self.client.post(
            reverse('users:otp_reenviar'), {'desafio': desafio},
            format='json', HTTP_X_DEVICE_ID=navegador,
        )

    def ultimo_codigo(self) -> str:
        """El código tal como llegó en el último correo."""
        _, asunto, html = self.enviar.call_args.args
        return re.search(r'>(\d{6})</p>', html).group(1)

    # --- quién lo necesita -------------------------------------------------
    def test_apagado_entrega_tokens_como_siempre(self):
        with override_settings(OTP_ACTIVO=False):
            resp = self.login()
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', resp.data)
        self.enviar.assert_not_called()

    def test_operador_no_lo_necesita_si_los_roles_son_solo_de_administracion(self):
        resp = self.login('operador@correo.com')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', resp.data)
        self.enviar.assert_not_called()

    def test_todos_incluye_a_cualquier_rol(self):
        with override_settings(OTP_ROLES=frozenset({'todos'})):
            resp = self.login('operador@correo.com')
        self.assertTrue(resp.data['otp_requerido'])

    def test_superadmin_lo_necesita(self):
        User.objects.create_superuser(email='super@correo.com', password=CLAVE)
        resp = self.login('super@correo.com')
        self.assertTrue(resp.data['otp_requerido'])

    # --- primer paso -------------------------------------------------------
    def test_admin_recibe_desafio_y_no_tokens(self):
        resp = self.login()
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['otp_requerido'])
        self.assertNotIn('access', resp.data)
        self.assertNotIn('refresh', resp.data)
        self.assertEqual(resp.data['destino'], 'ad***@correo.com')

        destinatario, _, _ = self.enviar.call_args.args
        self.assertEqual(destinatario, 'admin@correo.com')
        codigo = self.ultimo_codigo()
        self.assertNotIn(codigo, str(resp.data))

        desafio = DesafioOTP.objects.get(pk=resp.data['desafio'])
        self.assertNotEqual(desafio.codigo_hash, codigo)  # solo el HMAC

        # Con la contraseña sola, la sesión no se abre ni cuenta como ingreso.
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.device_id, '')
        self.assertIsNone(self.admin.last_login)

    def test_contrasena_incorrecta_no_manda_codigo(self):
        resp = self.login(clave='equivocada')
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.enviar.assert_not_called()
        self.assertFalse(DesafioOTP.objects.exists())

    def test_sesion_abierta_en_otro_lado_se_avisa_antes_de_mandar_codigo(self):
        User.objects.filter(pk=self.admin.pk).update(
            device_id=OTRO_NAVEGADOR, last_activity=timezone.now()
        )
        resp = self.login()
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        self.enviar.assert_not_called()

    def test_correo_caido_falla_cerrado(self):
        self.enviar.side_effect = CorreoError('Graph no respondió')
        resp = self.login()
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['codigo'], 'otp_no_enviado')
        self.assertNotIn('access', resp.data)
        self.assertFalse(DesafioOTP.objects.exists())
        evento = Evento.objects.get(accion='otp_enviado')
        self.assertEqual(evento.resultado, Evento.FALLO)

    def test_nuevo_login_reemplaza_el_desafio_anterior(self):
        primero = self.login().data['desafio']
        codigo_viejo = self.ultimo_codigo()
        self.login()
        self.assertEqual(DesafioOTP.objects.filter(user=self.admin).count(), 1)
        self.assertEqual(self.verificar(primero, codigo_viejo).data['codigo'], 'otp_vencido')

    # --- segundo paso ------------------------------------------------------
    def test_codigo_correcto_entrega_tokens_y_abre_sesion(self):
        desafio = self.login().data['desafio']
        resp = self.verificar(desafio, self.ultimo_codigo())

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', resp.data)
        self.assertIn('refresh', resp.data)
        self.assertEqual(resp.data['device_id'], NAVEGADOR)
        self.assertFalse(DesafioOTP.objects.exists())

        self.admin.refresh_from_db()
        self.assertEqual(self.admin.device_id, NAVEGADOR)
        self.assertIsNotNone(self.admin.last_login)

        # El token sirve de verdad.
        me = self.client.get(
            reverse('users:me'),
            HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}",
            HTTP_X_DEVICE_ID=NAVEGADOR,
        )
        self.assertEqual(me.status_code, status.HTTP_200_OK)

        acciones = set(Evento.objects.values_list('accion', 'resultado'))
        self.assertIn(('otp_enviado', Evento.EXITO), acciones)
        self.assertIn(('otp_verificacion', Evento.EXITO), acciones)

    def test_el_codigo_no_queda_en_la_auditoria(self):
        desafio = self.login().data['desafio']
        codigo = self.ultimo_codigo()
        self.verificar(desafio, codigo)
        for detalle in Evento.objects.values_list('detalle', flat=True):
            self.assertNotIn(codigo, str(detalle))

    def test_el_codigo_no_se_puede_usar_dos_veces(self):
        desafio = self.login().data['desafio']
        codigo = self.ultimo_codigo()
        self.assertEqual(self.verificar(desafio, codigo).status_code, 200)
        resp = self.verificar(desafio, codigo)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data['codigo'], 'otp_vencido')

    def test_codigo_incorrecto_descuenta_intentos_hasta_agotarse(self):
        desafio = self.login().data['desafio']
        codigo = self.ultimo_codigo()
        malo = '000000' if codigo != '000000' else '111111'

        for restantes in (4, 3, 2, 1):
            resp = self.verificar(desafio, malo)
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(resp.data['codigo'], 'otp_invalido')
            self.assertEqual(resp.data['intentos_restantes'], restantes)
            self.assertFalse(resp.data['reiniciar'])

        resp = self.verificar(desafio, malo)
        self.assertEqual(resp.data['codigo'], 'otp_agotado')
        self.assertTrue(resp.data['reiniciar'])
        # Agotado, ni el código bueno sirve ya.
        self.assertEqual(self.verificar(desafio, codigo).data['codigo'], 'otp_vencido')

    def test_desde_otro_navegador_no_sirve(self):
        desafio = self.login().data['desafio']
        codigo = self.ultimo_codigo()
        resp = self.verificar(desafio, codigo, navegador=OTRO_NAVEGADOR)
        self.assertEqual(resp.data['codigo'], 'otp_vencido')
        # Y no le tumba el login al dueño.
        self.assertEqual(self.verificar(desafio, codigo).status_code, 200)

    def test_codigo_vencido(self):
        desafio = self.login().data['desafio']
        DesafioOTP.objects.update(expira=timezone.now() - timedelta(seconds=1))
        resp = self.verificar(desafio, self.ultimo_codigo())
        self.assertEqual(resp.data['codigo'], 'otp_vencido')
        self.assertFalse(DesafioOTP.objects.exists())

    def test_desafio_inventado(self):
        for desafio in ('no-es-un-uuid', '00000000-0000-0000-0000-000000000000', None):
            resp = self.verificar(desafio, '123456')
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(resp.data['codigo'], 'otp_vencido')

    def test_cuenta_desactivada_entre_los_dos_pasos(self):
        desafio = self.login().data['desafio']
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        resp = self.verificar(desafio, self.ultimo_codigo())
        self.assertEqual(resp.data['codigo'], 'otp_vencido')

    def test_empresa_desactivada_entre_los_dos_pasos(self):
        desafio = self.login().data['desafio']
        Empresa.objects.filter(pk=self.empresa.pk).update(activa=False)
        resp = self.verificar(desafio, self.ultimo_codigo())
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn('access', resp.data)

    def test_un_bearer_viejo_no_estorba(self):
        desafio = self.login().data['desafio']
        resp = self.client.post(
            reverse('users:otp_verificar'),
            {'desafio': desafio, 'codigo': self.ultimo_codigo()},
            format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
            HTTP_AUTHORIZATION='Bearer token.viejo.invalido',
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    # --- reenvío -----------------------------------------------------------
    def test_reenvio_respeta_la_espera(self):
        desafio = self.login().data['desafio']
        resp = self.reenviar(desafio)
        self.assertEqual(resp.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(resp.data['codigo'], 'otp_espera')
        self.assertGreater(resp.data['espera_segundos'], 0)
        self.assertEqual(self.enviar.call_count, 1)

    def test_reenvio_manda_codigo_nuevo_y_el_viejo_deja_de_valer(self):
        desafio = self.login().data['desafio']
        viejo = self.ultimo_codigo()
        DesafioOTP.objects.update(enviado=timezone.now() - timedelta(minutes=2))

        resp = self.reenviar(desafio)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['reenvios_restantes'], 2)
        self.assertEqual(self.enviar.call_count, 2)
        nuevo = self.ultimo_codigo()

        if viejo != nuevo:  # 1 en un millón de que coincidan
            self.assertEqual(self.verificar(desafio, viejo).data['codigo'], 'otp_invalido')
        self.assertEqual(self.verificar(desafio, nuevo).status_code, 200)

    def test_reenvios_agotados(self):
        desafio = self.login().data['desafio']
        DesafioOTP.objects.update(
            reenvios=3, enviado=timezone.now() - timedelta(minutes=2)
        )
        resp = self.reenviar(desafio)
        self.assertEqual(resp.data['codigo'], 'otp_sin_reenvios')
        self.assertFalse(DesafioOTP.objects.exists())

    def test_reenvio_desde_otro_navegador_no_sirve(self):
        desafio = self.login().data['desafio']
        DesafioOTP.objects.update(enviado=timezone.now() - timedelta(minutes=2))
        resp = self.reenviar(desafio, navegador=OTRO_NAVEGADOR)
        self.assertEqual(resp.data['codigo'], 'otp_vencido')
        self.assertEqual(self.enviar.call_count, 1)
