"""Bitácora central y origen de las peticiones.

Cubren lo que hace que un evento valga como evidencia: que la IP no la elija
el cliente, que lo registrado no se pueda reescribir, que el actor y el objeto
sigan identificados aunque se borren, y que ningún secreto acabe en el detalle.
"""
from __future__ import annotations

from unittest import mock

from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework import status

from common.red import ip_cliente
from empresas.models import ApiKey
from empresas.tests import BaseTenancyTests
from televisores.models import PinCodeUsado
from televisores.portal.scraper import PortalPasscodeInvalido

from .contexto import Contexto
from .models import BitacoraInmutable, Evento
from .services import registrar


class IpClienteTests(SimpleTestCase):
    """H-01: la IP de la auditoría no la decide quien manda la petición."""

    def _peticion(self, xff=None, remota='10.0.0.1'):
        extra = {'REMOTE_ADDR': remota}
        if xff is not None:
            extra['HTTP_X_FORWARDED_FOR'] = xff
        return RequestFactory().get('/', **extra)

    def test_toma_la_entrada_del_proxy_no_la_del_cliente(self):
        # La primera la escribió el cliente; la última, el balanceador.
        peticion = self._peticion('6.6.6.6, 190.1.1.1')
        self.assertEqual(ip_cliente(peticion), '190.1.1.1')

    def test_sin_cabecera_usa_la_conexion(self):
        self.assertEqual(ip_cliente(self._peticion()), '10.0.0.1')

    def test_un_valor_que_no_es_ip_cae_a_la_conexion(self):
        # Sin esto, la basura llegaría a una columna inet y reventaría el guardado.
        self.assertEqual(ip_cliente(self._peticion('no-soy-una-ip')), '10.0.0.1')

    @override_settings(PROXIES_DE_CONFIANZA=0)
    def test_sin_proxies_la_cabecera_se_ignora(self):
        self.assertEqual(ip_cliente(self._peticion('6.6.6.6')), '10.0.0.1')

    @override_settings(PROXIES_DE_CONFIANZA=2)
    def test_con_dos_proxies_cuenta_desde_el_final(self):
        peticion = self._peticion('6.6.6.6, 190.1.1.1, 172.16.0.9')
        self.assertEqual(ip_cliente(peticion), '190.1.1.1')


class RegistrarTests(BaseTenancyTests):
    def _contexto(self, user):
        return Contexto(usuario=user, actor=user.email, empresa=user.empresa, ip='1.2.3.4')

    def test_accion_fuera_del_catalogo_se_rechaza(self):
        with self.assertRaises(ValueError):
            registrar('algo_inventado', self._contexto(self.user_google))

    def test_un_evento_no_se_modifica_ni_se_borra(self):
        evento = registrar('pin_entregado', self._contexto(self.user_google), objeto=self.tv_google)

        evento.resultado = Evento.FALLO
        with self.assertRaises(BitacoraInmutable):
            evento.save()
        with self.assertRaises(BitacoraInmutable):
            evento.delete()

    def test_actor_y_objeto_sobreviven_al_borrado(self):
        evento = registrar('pin_entregado', self._contexto(self.user_google), objeto=self.tv_google)
        tv_id = self.tv_google.pk

        self.tv_google.delete()
        self.user_google.delete()

        evento = Evento.objects.get(pk=evento.pk)
        self.assertIsNone(evento.usuario)
        self.assertEqual(evento.actor, 'ana@google.com')
        self.assertEqual(evento.objeto_tipo, 'televisor')
        self.assertEqual(evento.objeto_id, str(tv_id))
        self.assertEqual(evento.objeto_etiqueta, 'AA:AA:AA:AA:AA:AA · SN-GOOGLE')
        self.assertEqual(evento.empresa_nombre, 'Google')

    def test_el_detalle_no_guarda_secretos(self):
        evento = registrar(
            'usuario_editado',
            self._contexto(self.user_google),
            objeto=self.user_acme,
            detalle={
                'password': 'NoDebeQuedar1',
                'antes': {'role': 'consulta', 'pin_code': '123456'},
                'despues': {'role': 'admin'},
            },
        )
        self.assertEqual(
            evento.detalle,
            {'antes': {'role': 'consulta'}, 'despues': {'role': 'admin'}},
        )

    def test_la_empresa_es_la_del_objeto_aunque_actue_el_superadmin(self):
        # El superadmin no tiene empresa; el evento es de la empresa afectada,
        # para que su administrador también lo vea.
        evento = registrar('usuario_editado', self._contexto(self.superadmin), objeto=self.user_acme)
        self.assertEqual(evento.empresa, self.acme)


@mock.patch('televisores.api.views.proveedor')
class PinEntregadoTests(BaseTenancyTests):
    """El evento de punta a punta del bloque 1: la entrega de un Código Pin."""

    def setUp(self):
        super().setUp()
        # Entregar el pin lanza la sincronización en un hilo; aquí no se prueba
        # el portal, solo que el job quede creado.
        hilo = mock.patch('televisores.sync_runner.threading.Thread')
        hilo.start()
        self.addCleanup(hilo.stop)

    def _usar(self, proveedor, url, **extra):
        proveedor.return_value.usar_pincode.return_value = '987654'
        return self.client.post(url, {'passcode': '1111'}, format='json', **extra)

    def test_pin_entregado_queda_en_la_bitacora_con_la_ip_real(self, proveedor):
        self.client.force_authenticate(self.user_google)
        resp = self._usar(
            proveedor,
            reverse('televisor-pincode-usar', args=[self.tv_google.pk]),
            HTTP_X_FORWARDED_FOR='6.6.6.6, 190.1.1.1',
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        evento = Evento.objects.get(accion='pin_entregado')
        registro = PinCodeUsado.objects.get()
        self.assertEqual(evento.resultado, Evento.EXITO)
        self.assertEqual(evento.usuario, self.user_google)
        self.assertEqual(evento.empresa, self.google)
        self.assertEqual(evento.objeto_id, str(self.tv_google.pk))
        self.assertEqual(evento.ip, '190.1.1.1')
        # La bitácora propia de pines también deja de guardar la IP falsificada.
        self.assertEqual(registro.ip, '190.1.1.1')
        # El evento apunta al registro, pero el pin no se copia.
        self.assertEqual(evento.detalle['registro_pin'], registro.pk)
        self.assertNotIn('987654', str(evento.detalle))

    def test_el_pin_por_api_key_queda_atribuido_a_la_clave(self, proveedor):
        api_key, clave = ApiKey.generar(empresa=self.google, nombre='ERP Google')
        self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key {clave}')
        resp = self._usar(proveedor, '/api/integracion/televisores/SN-GOOGLE/pincodes/usar/')

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        evento = Evento.objects.get(accion='pin_entregado')
        self.assertIsNone(evento.usuario)
        self.assertEqual(evento.api_key, api_key)
        self.assertIn('ERP Google', evento.actor)
        self.assertEqual(evento.empresa, self.google)

    def test_el_intento_fallido_tambien_queda(self, proveedor):
        proveedor.return_value.usar_pincode.side_effect = PortalPasscodeInvalido('no')
        self.client.force_authenticate(self.user_google)
        resp = self.client.post(
            reverse('televisor-pincode-usar', args=[self.tv_google.pk]),
            {'passcode': '0000'},
            format='json',
        )

        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(PinCodeUsado.objects.exists())
        evento = Evento.objects.get(accion='pin_entregado')
        self.assertEqual(evento.resultado, Evento.FALLO)
        self.assertEqual(evento.detalle['passcode'], '0000')

    def test_el_pin_deja_el_televisor_habilitado_y_lo_sincroniza(self, proveedor):
        # QA EXUS: el equipo quedaba desbloqueado y la consola seguía diciendo
        # Inhabilitado.
        self.tv_google.inhabilitado = True
        self.tv_google.save(update_fields=['inhabilitado'])
        self.client.force_authenticate(self.user_google)
        resp = self._usar(
            proveedor, reverse('televisor-pincode-usar', args=[self.tv_google.pk])
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(resp.data['inhabilitado'])
        self.tv_google.refresh_from_db()
        self.assertFalse(self.tv_google.inhabilitado)
        job = self.tv_google.sync_jobs.get()
        self.assertEqual(resp.data['job'], job.pk)
        self.assertFalse(job.inhabilitar)
        self.assertEqual(job.usuario, self.user_google)
        evento = Evento.objects.get(accion='pin_entregado')
        self.assertEqual(evento.detalle['antes'], {'inhabilitado': True})

    def test_un_codigo_invalido_no_toca_el_estado(self, proveedor):
        proveedor.return_value.usar_pincode.side_effect = PortalPasscodeInvalido('no')
        self.tv_google.inhabilitado = True
        self.tv_google.save(update_fields=['inhabilitado'])
        self.client.force_authenticate(self.user_google)
        self.client.post(
            reverse('televisor-pincode-usar', args=[self.tv_google.pk]),
            {'passcode': '0000'},
            format='json',
        )

        self.tv_google.refresh_from_db()
        self.assertTrue(self.tv_google.inhabilitado)
        self.assertFalse(self.tv_google.sync_jobs.exists())


class IpEnSincronizacionesTests(BaseTenancyTests):
    """Regresión H-01 sobre las tablas que ya existían."""

    @mock.patch('televisores.sync_runner.threading.Thread')
    def test_el_cambio_de_estado_guarda_la_ip_real(self, _hilo):
        self.client.force_authenticate(self.user_google)
        self.client.post(
            reverse('televisor-estado', args=[self.tv_google.pk]),
            {'inhabilitar': True},
            format='json',
            HTTP_X_FORWARDED_FOR='6.6.6.6, 190.1.1.1',
        )
        self.assertEqual(self.tv_google.sync_jobs.get().ip, '190.1.1.1')
