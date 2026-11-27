"""Manda un correo de prueba por Microsoft Graph, desde MS_GRAPH_BUZON.

    manage.py probar_correo tu.correo@empresa.com

Sirve para comprobar lo que configuró TI (app de Entra, Mail.Send y la
restricción al buzón) sin pasar por el login. No toca la base de datos.
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from common import correo


class Command(BaseCommand):
    help = 'Envía un correo de prueba por Microsoft Graph desde MS_GRAPH_BUZON.'

    def add_arguments(self, parser):
        parser.add_argument('destinatario', help='A quién mandarle el correo de prueba.')

    def handle(self, *args, destinatario, **opts):
        cfg = settings.MS_GRAPH
        self.stdout.write(f"Buzón:   {cfg['BUZON'] or '(vacío)'}")
        self.stdout.write(f"Tenant:  {cfg['TENANT_ID'] or '(vacío)'}")
        self.stdout.write(f"App:     {cfg['CLIENT_ID'] or '(vacío)'}")
        self.stdout.write(f"Secreto: {'definido' if cfg['CLIENT_SECRET'] else '(vacío)'}")
        try:
            correo.enviar(
                destinatario,
                'Prueba de correo de Locking System',
                '<p>Si ves esto, Locking System ya puede enviar los códigos de '
                f"verificación desde <b>{cfg['BUZON']}</b>.</p>",
            )
        except correo.CorreoError as e:
            raise CommandError(str(e)) from None
        self.stdout.write(self.style.SUCCESS(
            f'Microsoft aceptó el correo para {destinatario}. Revisa la bandeja '
            '(y el correo no deseado).'
        ))
