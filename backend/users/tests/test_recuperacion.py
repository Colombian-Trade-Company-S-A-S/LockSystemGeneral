"""Recuperar la contraseña desde el login (users/recuperacion.py).

Microsoft Graph va simulado y el envío, que en producción corre en un hilo,
aquí corre en el acto para poder leer el código del correo "enviado".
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
from empresas.models import Empresa
from users.models import DesafioOTP

User = get_user_model()

CLAVE_VIEJA = 'ClaveVieja12345'
CLAVE_NUEVA = 'OtraClaveSegura987'
NAVEGADOR = 'navegador-uno-1234'
OTRO_NAVEGADOR = 'navegador-dos-5678'
GRAPH_DE_PRUEBA = {
    'TENANT_ID': 'tenant', 'CLIENT_ID': 'cliente', 'CLIENT_SECRET': 'secreto',
    'BUZON': 'info.lockingsystem@supli.tech', 'TIMEOUT': 5,
}


@override_settings(
    OTP_ACTIVO=False,
    OTP_INTENTOS=5,
    OTP_REENVIOS=3,
    OTP_REENVIO_SEGUNDOS=60,
    RECUPERACION_MAX_POR_HORA=5,
    MS_GRAPH=GRAPH_DE_PRUEBA,
)
class RecuperarClaveTests(APITestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre='Empresa Uno')
        self.user = User.objects.create_user(
            email='ana@correo.com', password=CLAVE_VIEJA, role='operador',
            empresa=self.empresa, first_name='Ana',
        )
        envio = mock.patch('common.correo.enviar')
        self.enviar = envio.start()
        self.addCleanup(envio.stop)
        en_el_acto = mock.patch('users.recuperacion._despachar', lambda f: f())
        en_el_acto.start()
        self.addCleanup(en_el_acto.stop)

    # --- ayudas ------------------------------------------------------------
    def solicitar(self, email='ana@correo.com', navegador=NAVEGADOR):
        return self.client.post(
            reverse('users:recuperar_solicitar'), {'email': email},
            format='json', HTTP_X_DEVICE_ID=navegador,
        )

    def confirmar(self, codigo, password=CLAVE_NUEVA, email='ana@correo.com',
                  navegador=NAVEGADOR):
        return self.client.post(
            reverse('users:recuperar_confirmar'),
            {'email': email, 'codigo': codigo, 'password': password},
            format='json', HTTP_X_DEVICE_ID=navegador,
        )

    def codigo_del_correo(self) -> str:
        for llamada in reversed(self.enviar.call_args_list):
            _, asunto, html = llamada.args
            if asunto.startswith('Restablece'):
                return re.search(r'>(\d{6})</p>', html).group(1)
        raise AssertionError('No se envió ningún código de recuperación')

    def asuntos(self):
        return [c.args[1] for c in self.enviar.call_args_list]

    def clave_vigente(self, clave) -> bool:
        self.user.refresh_from_db()
        return self.user.check_password(clave)

    # --- paso 1: pedir el código ------------------------------------------
    def test_correo_registrado_recibe_codigo(self):
        resp = self.solicitar()
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        destinatario, asunto, _ = self.enviar.call_args.args
        self.assertEqual(destinatario, 'ana@correo.com')
        self.assertIn('Restablece', asunto)
        self.assertNotIn(self.codigo_del_correo(), str(resp.data))
        desafio = DesafioOTP.objects.get(user=self.user)
        self.assertEqual(desafio.proposito, DesafioOTP.Proposito.CLAVE)

    def test_correo_no_registrado_responde_igual_y_no_envia(self):
        existe = self.solicitar().data
        self.enviar.reset_mock()
        no_existe = self.solicitar('nadie@correo.com')
        self.assertEqual(no_existe.status_code, status.HTTP_200_OK)
        self.assertEqual(no_existe.data, existe)
        self.enviar.assert_not_called()
        evento = Evento.objects.filter(accion='recuperacion_solicitada',
                                       resultado=Evento.FALLO).get()
        self.assertEqual(evento.detalle['motivo'], 'correo_no_registrado')

    def test_cuenta_inactiva_responde_igual_y_no_envia(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        resp = self.solicitar()
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.enviar.assert_not_called()

    def test_empresa_inactiva_no_envia(self):
        Empresa.objects.filter(pk=self.empresa.pk).update(activa=False)
        self.solicitar()
        self.enviar.assert_not_called()

    def test_mayusculas_y_espacios_en_el_correo(self):
        self.solicitar('  Ana@Correo.COM ')
        self.assertEqual(self.enviar.call_args.args[0], 'ana@correo.com')

    def test_sin_correo_configurado_lo_dice(self):
        with override_settings(MS_GRAPH={**GRAPH_DE_PRUEBA, 'CLIENT_SECRET': ''}):
            resp = self.solicitar()
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['codigo'], 'recuperacion_no_disponible')

    def test_pedir_otra_vez_respeta_la_espera(self):
        self.solicitar()
        self.solicitar()
        self.assertEqual(self.enviar.call_count, 1)

    def test_pedir_otra_vez_tras_la_espera_manda_codigo_nuevo(self):
        self.solicitar()
        viejo = self.codigo_del_correo()
        DesafioOTP.objects.update(enviado=timezone.now() - timedelta(minutes=2))
        self.solicitar()
        self.assertEqual(self.enviar.call_count, 2)
        nuevo = self.codigo_del_correo()
        if viejo != nuevo:  # 1 en un millón de que coincidan
            self.assertEqual(self.confirmar(viejo).status_code, 400)
        self.assertEqual(self.confirmar(nuevo).status_code, 200)

    def test_tope_de_reenvios(self):
        self.solicitar()
        DesafioOTP.objects.update(reenvios=3, enviado=timezone.now() - timedelta(minutes=2))
        self.solicitar()
        self.assertEqual(self.enviar.call_count, 1)

    def test_tope_de_correos_por_hora(self):
        with override_settings(RECUPERACION_MAX_POR_HORA=1):
            self.solicitar()
            DesafioOTP.objects.all().delete()  # como si hubiera vencido
            self.solicitar()
        self.assertEqual(self.enviar.call_count, 1)
        self.assertTrue(Evento.objects.filter(
            accion='recuperacion_solicitada', detalle__motivo='tope_por_hora'
        ).exists())

    def test_correo_caido_queda_registrado_y_responde_igual(self):
        from common.correo import CorreoError

        self.enviar.side_effect = CorreoError('Graph no respondió')
        resp = self.solicitar()
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(Evento.objects.filter(
            accion='recuperacion_solicitada', detalle__motivo='correo_no_enviado'
        ).exists())

    # --- paso 2: código + contraseña nueva ---------------------------------
    def test_codigo_correcto_cambia_la_clave_y_cierra_sesiones(self):
        # Ana tiene una sesión abierta (con la clave vieja) en otro equipo.
        login = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': 'ana@correo.com', 'password': CLAVE_VIEJA},
            format='json', HTTP_X_DEVICE_ID=OTRO_NAVEGADOR,
        )
        access_viejo = login.data['access']

        self.solicitar()
        resp = self.confirmar(self.codigo_del_correo())

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(self.clave_vigente(CLAVE_NUEVA))
        self.assertEqual(self.user.device_id, '')
        self.assertFalse(DesafioOTP.objects.exists())

        # La sesión vieja quedó fuera.
        me = self.client.get(
            reverse('users:me'), HTTP_AUTHORIZATION=f'Bearer {access_viejo}',
            HTTP_X_DEVICE_ID=OTRO_NAVEGADOR,
        )
        self.assertEqual(me.status_code, status.HTTP_401_UNAUTHORIZED)

        # Al dueño se le avisa que su contraseña cambió.
        self.assertIn('Tu contraseña de Locking System cambió', self.asuntos())
        self.assertTrue(Evento.objects.filter(
            accion='password_restablecida', resultado=Evento.EXITO
        ).exists())

    def test_con_la_clave_nueva_entra_y_con_la_vieja_no(self):
        self.solicitar()
        self.confirmar(self.codigo_del_correo())
        nueva = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': 'ana@correo.com', 'password': CLAVE_NUEVA},
            format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
        )
        self.assertEqual(nueva.status_code, status.HTTP_200_OK)
        vieja = self.client.post(
            reverse('users:token_obtain_pair'),
            {'email': 'ana@correo.com', 'password': CLAVE_VIEJA},
            format='json', HTTP_X_DEVICE_ID=OTRO_NAVEGADOR,
        )
        self.assertEqual(vieja.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_despues_de_recuperar_el_login_igual_pide_el_otp(self):
        self.solicitar()
        self.confirmar(self.codigo_del_correo())
        with override_settings(OTP_ACTIVO=True, OTP_ROLES=frozenset({'todos'})):
            resp = self.client.post(
                reverse('users:token_obtain_pair'),
                {'email': 'ana@correo.com', 'password': CLAVE_NUEVA},
                format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
            )
        self.assertTrue(resp.data['otp_requerido'])
        self.assertNotIn('access', resp.data)

    def test_codigo_incorrecto_error_generico(self):
        self.solicitar()
        codigo = self.codigo_del_correo()
        malo = '000000' if codigo != '000000' else '111111'
        resp = self.confirmar(malo)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resp.data['codigo'], 'recuperacion_invalida')
        self.assertNotIn('intentos_restantes', resp.data)  # no da pistas
        self.assertTrue(self.clave_vigente(CLAVE_VIEJA))

    def test_correo_inexistente_da_el_mismo_error(self):
        self.solicitar()
        codigo = self.codigo_del_correo()
        malo = '000000' if codigo != '000000' else '111111'
        con_cuenta = self.confirmar(malo).data
        sin_cuenta = self.confirmar('123456', email='nadie@correo.com').data
        self.assertEqual(con_cuenta, sin_cuenta)

    def test_se_agotan_los_intentos(self):
        self.solicitar()
        codigo = self.codigo_del_correo()
        malo = '000000' if codigo != '000000' else '111111'
        for _ in range(5):
            self.confirmar(malo)
        self.assertEqual(self.confirmar(codigo).status_code, 400)
        self.assertTrue(self.clave_vigente(CLAVE_VIEJA))

    def test_clave_debil_no_gasta_el_codigo(self):
        self.solicitar()
        codigo = self.codigo_del_correo()
        debil = self.confirmar(codigo, password='123')
        self.assertEqual(debil.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', debil.data)
        self.assertTrue(self.clave_vigente(CLAVE_VIEJA))
        # Con el mismo código y una clave buena, sí.
        self.assertEqual(self.confirmar(codigo).status_code, 200)

    def test_clave_parecida_al_correo_se_rechaza(self):
        self.solicitar()
        resp = self.confirmar(self.codigo_del_correo(), password='ana@correo.com')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', resp.data)

    def test_desde_otro_navegador_no_sirve(self):
        self.solicitar()
        resp = self.confirmar(self.codigo_del_correo(), navegador=OTRO_NAVEGADOR)
        self.assertEqual(resp.data['codigo'], 'recuperacion_invalida')
        self.assertTrue(self.clave_vigente(CLAVE_VIEJA))

    def test_codigo_vencido(self):
        self.solicitar()
        DesafioOTP.objects.update(expira=timezone.now() - timedelta(seconds=1))
        resp = self.confirmar(self.codigo_del_correo())
        self.assertEqual(resp.data['codigo'], 'recuperacion_invalida')
        self.assertFalse(DesafioOTP.objects.exists())

    def test_el_codigo_no_se_puede_usar_dos_veces(self):
        self.solicitar()
        codigo = self.codigo_del_correo()
        self.assertEqual(self.confirmar(codigo).status_code, 200)
        self.assertEqual(self.confirmar(codigo, password='TerceraClave555xx').status_code, 400)

    # --- los dos usos del código no se mezclan -----------------------------
    def test_codigo_de_recuperacion_no_abre_sesion(self):
        self.solicitar()
        desafio = DesafioOTP.objects.get(user=self.user)
        resp = self.client.post(
            reverse('users:otp_verificar'),
            {'desafio': str(desafio.pk), 'codigo': self.codigo_del_correo()},
            format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
        )
        self.assertEqual(resp.data['codigo'], 'otp_vencido')
        self.assertNotIn('access', resp.data)

    def test_codigo_de_login_no_cambia_la_clave(self):
        with override_settings(OTP_ACTIVO=True, OTP_ROLES=frozenset({'todos'})):
            self.client.post(
                reverse('users:token_obtain_pair'),
                {'email': 'ana@correo.com', 'password': CLAVE_VIEJA},
                format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
            )
        _, _, html = self.enviar.call_args.args
        codigo_login = re.search(r'>(\d{6})</p>', html).group(1)
        resp = self.confirmar(codigo_login)
        self.assertEqual(resp.data['codigo'], 'recuperacion_invalida')
        self.assertTrue(self.clave_vigente(CLAVE_VIEJA))

    def test_pedir_recuperacion_no_borra_un_login_pendiente(self):
        with override_settings(OTP_ACTIVO=True, OTP_ROLES=frozenset({'todos'})):
            self.client.post(
                reverse('users:token_obtain_pair'),
                {'email': 'ana@correo.com', 'password': CLAVE_VIEJA},
                format='json', HTTP_X_DEVICE_ID=NAVEGADOR,
            )
        self.solicitar()
        propositos = set(DesafioOTP.objects.values_list('proposito', flat=True))
        self.assertEqual(propositos, {'login', 'clave'})
