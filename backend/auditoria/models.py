"""Bitácora central de eventos: el único lugar donde buscar "¿qué pasó con esto?".

Convive con las tablas especializadas (SyncJob, BulkSyncJob, PinCodeUsado), que
siguen sirviendo a sus pantallas; no se migran ni se reemplazan. Esta tabla
recoge todo en un formato uniforme: quién, qué, cuándo, desde dónde, sobre qué
y con qué resultado.

Dos reglas de diseño que no son obvias:

- **Todo lo que identifica va congelado en texto** (`actor`, `empresa_nombre`,
  `objeto_etiqueta`). Las llaves foráneas son SET_NULL y sirven para filtrar,
  pero si se borra el usuario, la empresa o el televisor, el evento tiene que
  seguir diciendo de quién y de qué hablaba.
- **Solo se añade, nunca se edita ni se borra**. `save()` sobre un evento ya
  guardado y `delete()` fallan. No es una protección contra quien tenga acceso
  directo a la base (eso es el sello de integridad, H-13), pero impide que un
  error de código o una pantalla del admin reescriban la historia.
"""
from __future__ import annotations

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone

from .eventos import Categoria


class BitacoraInmutable(Exception):
    """Se intentó modificar o borrar un evento ya registrado."""


class Evento(models.Model):
    EXITO = 'exito'
    FALLO = 'fallo'
    DENEGADO = 'denegado'
    RESULTADOS = [(EXITO, 'Éxito'), (FALLO, 'Fallo'), (DENEGADO, 'Denegado')]

    # Lo pone el servidor, nunca el cliente.
    momento = models.DateTimeField('momento', default=timezone.now, editable=False)
    categoria = models.CharField('categoría', max_length=20, choices=Categoria.choices)
    accion = models.CharField('acción', max_length=40)
    resultado = models.CharField(
        'resultado', max_length=10, choices=RESULTADOS, default=EXITO
    )

    # Empresa a la que pertenece el evento: decide quién lo ve (ver acotar()).
    # Vacía en lo que no es de ninguna empresa (el superadmin entrando, un
    # login fallido con un correo que no existe): eso solo lo ve el superadmin.
    empresa = models.ForeignKey(
        'empresas.Empresa',
        verbose_name='empresa',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='eventos',
        db_index=False,  # lo cubre el índice (empresa, momento)
    )
    empresa_nombre = models.CharField('nombre de la empresa', max_length=150, blank=True, default='')

    # --- Actor: una cuenta de usuario o una credencial de integración ---
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='usuario',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='eventos',
        db_index=False,
    )
    api_key = models.ForeignKey(
        'empresas.ApiKey',
        verbose_name='API-key',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='eventos',
        db_index=False,
    )
    # Correo del usuario, nombre de la API-key, o lo que se tecleó en un login
    # fallido (aunque esa cuenta no exista: es lo que delata un ataque).
    actor = models.CharField('actor', max_length=254, blank=True, default='')

    # --- Origen ---
    ip = models.GenericIPAddressField('IP', null=True, blank=True)
    navegador = models.CharField('navegador', max_length=300, blank=True, default='')

    # --- Objeto afectado ---
    objeto_tipo = models.CharField('tipo de objeto', max_length=30, blank=True, default='')
    objeto_id = models.CharField('id del objeto', max_length=64, blank=True, default='')
    objeto_etiqueta = models.CharField('objeto', max_length=200, blank=True, default='')

    # Antes/después, motivo de un fallo, filtros de una exportación…
    detalle = models.JSONField('detalle', default=dict, blank=True, encoder=DjangoJSONEncoder)

    # Correlación entre una acción y sus efectos (H-16). Se crea vacío desde ya
    # para no tener que migrar la tabla otra vez cuando se implemente.
    request_id = models.CharField('id de petición', max_length=64, blank=True, default='')

    class Meta:
        verbose_name = 'evento'
        verbose_name_plural = 'eventos'
        ordering = ['-momento', '-id']
        indexes = [
            models.Index(fields=['-momento'], name='evento_momento'),
            models.Index(fields=['empresa', '-momento'], name='evento_empresa_momento'),
            models.Index(fields=['categoria', '-momento'], name='evento_categoria_momento'),
            models.Index(fields=['usuario', '-momento'], name='evento_usuario_momento'),
            models.Index(fields=['api_key', '-momento'], name='evento_apikey_momento'),
            # "Todo lo que pasó con este televisor": la consulta del día a día.
            models.Index(fields=['objeto_tipo', 'objeto_id'], name='evento_objeto'),
        ]

    def __str__(self) -> str:
        return f'{self.momento:%Y-%m-%d %H:%M} {self.accion} ({self.resultado}) {self.actor}'

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise BitacoraInmutable('Un evento de auditoría no se modifica.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BitacoraInmutable('Un evento de auditoría no se borra.')
