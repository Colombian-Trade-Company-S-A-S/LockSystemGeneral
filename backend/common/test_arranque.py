"""El servidor de producción arranca.

Gunicorn construye la aplicación WSGI en un proceso nuevo y carga los
middleware ANTES que las URLs y las vistas; `runserver` y los tests lo hacen en
otro orden. Por eso un import circular (common.limites <-> rest_framework.views)
tumbó el deploy del 2026-11-27 mientras toda la suite pasaba en verde.

Este test repite el arranque de gunicorn en un proceso aparte (en el proceso de
los tests esos módulos ya están cargados y el problema no se vería).
"""
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

BACKEND = Path(__file__).resolve().parent.parent

ARRANQUE = (
    'from django.core.wsgi import get_wsgi_application\n'
    'get_wsgi_application()\n'
    'print("WSGI_OK")\n'
)


class ArranqueWsgiTests(SimpleTestCase):
    def test_la_aplicacion_wsgi_arranca_como_en_gunicorn(self):
        entorno = {
            **os.environ,
            'DJANGO_SETTINGS_MODULE': 'core.settings',
            # SQLite y sin tocar ninguna base real: construir la app WSGI no
            # hace consultas, pero así ni siquiera hay con qué.
            'DATABASE_URL': '',
            'DB_SCHEMA': '',
            'DEBUG': 'True',
        }
        resultado = subprocess.run(
            [sys.executable, '-c', ARRANQUE],
            cwd=BACKEND, env=entorno, capture_output=True, text=True, timeout=120,
        )
        self.assertIn(
            'WSGI_OK', resultado.stdout,
            f'La aplicación WSGI no arrancó:\n{resultado.stderr[-3000:]}',
        )
