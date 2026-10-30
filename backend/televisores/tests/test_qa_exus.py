"""Hallazgos de QA EXUS (InTec_EXUS_36) reportados en Locking System Claro y
traídos a esta app multi-empresa.

Cada test describe un hallazgo concreto: si vuelve a fallar, el hallazgo se
reabrió.
"""
from __future__ import annotations

import datetime
import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework import status

from empresas.models import ApiKey
from empresas.tests import BaseTenancyTests
from televisores.models import Televisor
from televisores.validadores import (
    MacInvalida,
    SerialInvalido,
    normalizar_mac,
    normalizar_serial,
)


class FormatoSerialTests(SimpleTestCase):
    def test_letras_numeros_y_guiones_en_mayusculas(self):
        self.assertEqual(normalizar_serial(' sn-2024-0001 '), 'SN-2024-0001')
        self.assertEqual(normalizar_serial('abc123'), 'ABC123')

    def test_vacio_es_valido_porque_el_serial_es_opcional(self):
        self.assertEqual(normalizar_serial(''), '')
        self.assertEqual(normalizar_serial(None), '')

    def test_rechaza_lo_que_no_es_un_serial(self):
        for malo in (
            '<script>', 'AB C1', 'AB_C1', 'AB:CD:EF', "AB'1", 'ÑAND',
            '-ABC1', 'ABC1-', 'AB--C1', 'AB1', 'A' * 51,
        ):
            with self.subTest(malo=malo), self.assertRaises(SerialInvalido):
                normalizar_serial(malo)


class FormatoMacTests(SimpleTestCase):
    def test_formato_canonico_con_dos_puntos(self):
        self.assertEqual(normalizar_mac('b4:04:29:7e:3a:aa'), 'B4:04:29:7E:3A:AA')

    def test_guiones_o_sin_separadores_se_guardan_con_dos_puntos(self):
        # Un ERP de otra empresa puede mandarla así; en la base queda una forma.
        self.assertEqual(normalizar_mac('B4-04-29-7E-3A-AA'), 'B4:04:29:7E:3A:AA')
        self.assertEqual(normalizar_mac('b404297e3aaa'), 'B4:04:29:7E:3A:AA')

    def test_rechaza_lo_que_no_es_una_mac(self):
        for malo in (
            'correo@empresa.com', 'B4:04:29:7E:3A', 'B4:04:29:7E:3A:AA:BB',
            'G4:04:29:7E:3A:AA', 'B4:04-29:7E:3A:AA', 'B4 04 29 7E 3A AA',
        ):
            with self.subTest(malo=malo), self.assertRaises(MacInvalida):
                normalizar_mac(malo)


class FormularioTelevisorTests(BaseTenancyTests):
    """Hallazgo: el serial (y la MAC) aceptaban cualquier carácter, al crear y
    al editar."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user_google)

    def _crear(self, **datos):
        return self.client.post(reverse('televisor-list'), datos, format='json')

    def test_serial_con_caracteres_especiales_se_rechaza_al_crear(self):
        resp = self._crear(mac_address='CC:CC:CC:CC:CC:CC', serial_number='<script>')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('serial_number', resp.data)

    def test_serial_invalido_se_rechaza_al_editar(self):
        resp = self.client.patch(
            reverse('televisor-detail', args=[self.tv_google.pk]),
            {'serial_number': 'SN GOOGLE!'},
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.tv_google.refresh_from_db()
        self.assertEqual(self.tv_google.serial_number, 'SN-GOOGLE')

    def test_mac_que_no_es_mac_se_rechaza(self):
        resp = self._crear(mac_address='correo@empresa.com')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('mac_address', resp.data)

    def test_se_guardan_normalizados(self):
        resp = self._crear(mac_address='cc-cc-cc-cc-cc-01', serial_number='sn-nuevo-1')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        tv = Televisor.objects.get(pk=resp.data['id'])
        self.assertEqual(tv.mac_address, 'CC:CC:CC:CC:CC:01')
        self.assertEqual(tv.serial_number, 'SN-NUEVO-1')

    def test_la_misma_mac_con_otro_formato_choca_con_la_existente(self):
        resp = self._crear(mac_address='aaaaaaaaaaaa')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)


class CargaMasivaTests(BaseTenancyTests):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user_google)

    def _importar(self, contenido: str):
        archivo = SimpleUploadedFile('tv.csv', contenido.encode('utf-8'), 'text/csv')
        return self.client.post(
            reverse('televisor-importar'), {'archivo': archivo}, format='multipart'
        )

    def test_filas_invalidas_se_reportan_y_las_buenas_entran(self):
        resp = self._importar(
            'mac_address,serial_number\n'
            'no-es-mac,SN-0001\n'
            'CC:CC:CC:CC:CC:02,<b>malo</b>\n'
            'cc-cc-cc-cc-cc-03,sn-0003\n'
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['creados'], 1)
        self.assertEqual(len(resp.data['errores']), 2)
        tv = Televisor.objects.get(mac_address='CC:CC:CC:CC:CC:03')
        self.assertEqual(tv.serial_number, 'SN-0003')

    def test_serial_tomado_en_minusculas_es_error_de_fila_no_un_500(self):
        # Al pasar el serial a mayúsculas, 'sn-acme' es el 'SN-ACME' de Acme: si
        # la búsqueda no lo encontrara, el bulk_create reventaría entero.
        resp = self._importar('mac_address,serial_number\nCC:CC:CC:CC:CC:04,sn-acme\n')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['creados'], 0)
        self.assertEqual(len(resp.data['errores']), 1)


@mock.patch('televisores.bulk_sync.threading.Thread')
class EnrolarEstadoTests(BaseTenancyTests):
    """El enrolar-estado por MAC también da de alta televisores: la regla de
    formato tiene que valer ahí igual que en el formulario."""

    def test_mac_invalida_se_reporta_y_no_crea_nada(self, _hilo):
        self.client.force_authenticate(self.user_google)
        resp = self.client.post(
            reverse('televisor-enrolar-estado'),
            {'registros': [
                {'mac_address': 'hola', 'estado': 'inhabilitado'},
                {'mac_address': 'CC:CC:CC:CC:CC:05', 'estado': 'inhabilitado',
                 'serial_number': 'con espacio'},
                {'mac_address': 'cc-cc-cc-cc-cc-06', 'estado': 'inhabilitado'},
            ]},
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(resp.data['creados'], 1)
        self.assertEqual(len(resp.data['errores']), 2)
        self.assertTrue(Televisor.objects.filter(mac_address='CC:CC:CC:CC:CC:06').exists())


class DashboardTests(BaseTenancyTests):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user_google)

    def test_el_rango_de_fechas_filtra_los_kpis_de_televisores(self):
        # QA EXUS: cambiar el rango no movía los KPIs de televisores.
        hace_un_mes = timezone.now() - datetime.timedelta(days=30)
        Televisor.objects.filter(pk=self.tv_google.pk).update(created_at=hace_un_mes)
        Televisor.objects.create(empresa=self.google, mac_address='CC:CC:CC:CC:CC:07')

        hoy = timezone.localdate().isoformat()
        resp = self.client.get(reverse('dashboard-resumen'), {'desde': hoy, 'hasta': hoy})

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['kpis']['televisores'], 1)

    def _libro(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp, load_workbook(io.BytesIO(resp.content))

    def test_cada_grafica_de_estatus_baja_su_propio_excel(self):
        # QA EXUS: las dos gráficas descargaban el mismo archivo.
        estatus, libro_estatus = self._libro('/api/dashboard/export/estatus/')
        financiado, libro_fin = self._libro('/api/dashboard/export/estatus-financiado/')

        self.assertIn('estatus_inhabilitacion.xlsx', estatus['Content-Disposition'])
        self.assertIn('estatus_por_financiado.xlsx', financiado['Content-Disposition'])
        self.assertEqual(
            [c.value for c in libro_fin['Resumen'][1]],
            ['Estado', 'Producto financiado', 'No financiado', 'Total'],
        )
        self.assertEqual(
            [c.value for c in libro_estatus['Resumen'][1]],
            ['Estado', 'Televisores', '% del total'],
        )

    def test_periodo_fuera_de_la_lista_responde_400(self):
        # Fibex, vulnerabilidad 9: un valor inválido caía callado en 'mes'.
        for url in (reverse('dashboard-resumen'), '/api/dashboard/export/tendencia/'):
            for malo in ("1' OR '1'='1", 'año', 'MES'):
                resp = self.client.get(url, {'periodo': malo})
                self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST, (url, malo))
                self.assertIn('periodo', resp.data)

    def test_periodo_valido_y_por_defecto(self):
        for periodo in ('dia', 'semana', 'mes', 'anio'):
            resp = self.client.get(reverse('dashboard-resumen'), {'periodo': periodo})
            self.assertEqual(resp.status_code, status.HTTP_200_OK, periodo)
            self.assertEqual(resp.data['serie_tiempo']['periodo'], periodo)
        resp = self.client.get(reverse('dashboard-resumen'))
        self.assertEqual(resp.data['serie_tiempo']['periodo'], 'mes')

    def test_el_excel_financiado_solo_trae_la_empresa_del_usuario(self):
        _, libro = self._libro('/api/dashboard/export/estatus-financiado/')
        macs = [fila[0].value for fila in libro['Detalle'].iter_rows(min_row=2)]
        self.assertEqual(macs, ['AA:AA:AA:AA:AA:AA'])


class ApiKeyFormularioTests(BaseTenancyTests):
    """Hallazgos del formulario de API keys (Empresas → API keys)."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.superadmin)
        self.url = f'/api/empresas/{self.google.pk}/api-keys/'

    def _crear(self, **datos):
        return self.client.post(self.url, {'nombre': 'ERP', **datos}, format='json')

    def test_nombre_largo_responde_con_mensaje_no_con_500(self):
        resp = self._crear(nombre='x' * 101)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('100', str(resp.data['nombre']))
        self.assertFalse(ApiKey.objects.exists())

    def test_ips_que_no_son_ips_se_rechazan(self):
        resp = self._crear(ips_permitidas='190.0.0.1\nesto no es una ip')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('ips_permitidas', resp.data)

    def test_ips_y_rangos_validos_se_guardan_uno_por_linea(self):
        resp = self._crear(ips_permitidas='190.0.0.1, 10.0.0.0/24\n2001:db8::/32')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            ApiKey.objects.get().ips_permitidas, '190.0.0.1\n10.0.0.0/24\n2001:db8::/32'
        )

    def test_demasiadas_ips_se_rechazan(self):
        ips = '\n'.join(f'10.0.0.{i}' for i in range(21))
        resp = self._crear(ips_permitidas=ips)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_caducidad_pasada_o_invalida_se_rechaza(self):
        ayer = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        for valor in (ayer, 'mañana'):
            resp = self._crear(expira=valor)
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST, valor)
            self.assertIn('expira', resp.data)

    def test_caduca_a_medianoche_local_del_dia_elegido(self):
        dia = timezone.localdate() + datetime.timedelta(days=10)
        resp = self._crear(expira=dia.isoformat())
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        expira = timezone.localtime(ApiKey.objects.get().expira)
        self.assertEqual((expira.date(), expira.hour, expira.minute), (dia, 0, 0))
