"""Modelo de usuario del proyecto.

Decisiones clave (best practices para aplicaciones de larga vida):
- Identificador de login = **email** (no `username`).
- **UUID** como clave primaria (no enumerable, apto para sistemas distribuidos).
- `AbstractBaseUser + PermissionsMixin`: control total del esquema conservando
  el sistema de permisos/grupos de Django.
"""
from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .managers import UserManager


class Role(models.TextChoices):
    """Roles del sistema (perfiles de acceso).

    - ADMIN: todas las funcionalidades + gestión de usuarios y parametrizaciones.
    - OPERADOR: gestiones (habilitar/inhabilitar/enrolar/desenrolar), pines y reportes.
    - CONSULTA: solo lectura — validar estado del dispositivo y consultar pines.
    """

    ADMIN = 'admin', _('Administrador')
    OPERADOR = 'operador', _('Operador')
    CONSULTA = 'consulta', _('Consulta')


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    email = models.EmailField(_('correo electrónico'), unique=True)
    first_name = models.CharField(_('nombres'), max_length=150, blank=True)
    last_name = models.CharField(_('apellidos'), max_length=150, blank=True)

    # Empresa (tenant) a la que pertenece el usuario: define QUÉ datos ve. Un rol
    # dice qué puede hacer; la empresa dice sobre qué. Vacía solo en el
    # superusuario, que es el administrador general y ve todas las empresas.
    empresa = models.ForeignKey(
        'empresas.Empresa',
        verbose_name=_('empresa'),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='usuarios',
        help_text=_('Vacío = acceso global (solo administradores generales).'),
    )

    role = models.CharField(
        _('rol'),
        max_length=20,
        choices=Role.choices,
        default=Role.CONSULTA,
        help_text=_('Perfil de acceso: define qué módulos y acciones puede usar.'),
    )

    is_active = models.BooleanField(
        _('activo'),
        default=True,
        help_text=_('Desmarcar en lugar de borrar la cuenta.'),
    )
    is_staff = models.BooleanField(
        _('acceso al admin'),
        default=False,
        help_text=_('Permite el acceso al sitio de administración.'),
    )

    date_joined = models.DateTimeField(_('fecha de registro'), default=timezone.now)
    updated_at = models.DateTimeField(_('última actualización'), auto_now=True)

    # Preferencia de interfaz: color de acento elegido por el usuario. Se guarda
    # aquí (no solo en el navegador) para que la app arranque siempre con su
    # último color en cualquier dispositivo. El catálogo de acentos vive en el
    # front; aquí solo persistimos la clave elegida (p. ej. 'neutro', 'rosa').
    accent = models.CharField(
        _('color de acento'),
        max_length=20,
        default='neutro',
        blank=True,
        help_text=_('Preferencia de color de acento de la interfaz.'),
    )

    # Revocación server-side de tokens (logout real): los JWT llevan la versión
    # con la que se emitieron (claim `tv`). Al cerrar sesión se incrementa este
    # contador y todos los tokens anteriores dejan de validar. Es exacto (sin la
    # ambigüedad de segundos que tendría comparar por fecha de emisión).
    token_version = models.PositiveIntegerField(_('versión de token'), default=0)

    # --- Sesión única: una cuenta, un navegador ---
    # Identificador opaco del navegador que tiene la sesión abierta. Vacío = no
    # hay sesión ocupando la cuenta. Mientras esté puesto, ni esta cuenta puede
    # entrar desde otro navegador ni otra cuenta puede entrar desde este.
    device_id = models.CharField(
        _('dispositivo de la sesión'),
        max_length=64,
        blank=True,
        default='',
        db_index=True,
        help_text=_('Navegador que tiene la sesión abierta. Vacío = sin sesión.'),
    )
    # Descripción legible del navegador (p. ej. "Chrome en Windows"), solo para
    # que los mensajes y la pantalla de usuarios digan algo útil.
    device_label = models.CharField(
        _('descripción del dispositivo'), max_length=200, blank=True, default=''
    )
    session_started_at = models.DateTimeField(
        _('sesión iniciada el'), null=True, blank=True
    )

    # Última petición autenticada del usuario. Es la base del cierre de sesión
    # por inactividad (SESSION_IDLE_TIMEOUT_MINUTES): si el hueco entre esta
    # marca y la petición actual supera el plazo, el token deja de validar.
    # Vive en la base de datos y no en caché porque en producción hay varios
    # procesos de gunicorn: cada uno tendría su propia caché en memoria y la
    # sesión duraría distinto según qué worker atendiera la petición.
    last_activity = models.DateTimeField(
        _('última actividad'),
        null=True,
        blank=True,
        help_text=_('Momento de la última petición autenticada.'),
    )

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS: list[str] = []  # email y password ya son obligatorios

    class Meta:
        verbose_name = _('usuario')
        verbose_name_plural = _('usuarios')
        ordering = ['-date_joined']

    def __str__(self) -> str:
        return self.email

    def save(self, *args, **kwargs):
        # Mantiene el email siempre normalizado, incluso fuera del manager.
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    # ------------------------------------------------------------------
    # Roles / permisos de negocio
    # ------------------------------------------------------------------
    @property
    def is_admin_role(self) -> bool:
        """Administrador: superusuarios y usuarios con rol admin.

        Ojo: administrador NO significa "ve todo". Un admin de empresa administra
        **dentro de su empresa**; quien ve todas las empresas es `is_superadmin`.
        """
        return self.is_superuser or self.role == Role.ADMIN

    @property
    def is_superadmin(self) -> bool:
        """Administrador general: ve y gestiona todas las empresas."""
        return self.is_superuser

    @property
    def can_operate(self) -> bool:
        """Puede realizar gestiones de escritura sobre los datos (televisores,
        estados, sincronizaciones).

        El administrador general queda FUERA a propósito: es un auditor de solo
        lectura sobre los datos de las empresas (los ve y exporta todos, pero no
        los altera). La escritura vive en cada empresa, en su admin u operador.
        Su poder está en otro plano —usuarios y empresas—, que va por
        `is_admin_role` / `is_superadmin`, no por aquí.
        """
        if self.is_superadmin:
            return False
        return self.is_admin_role or self.role == Role.OPERADOR

    def revoke_tokens(self) -> None:
        """Invalida todos los tokens (access + refresh) emitidos hasta ahora.

        Se usa en el logout (cierre de sesión real): incrementa la versión, así
        que los tokens previos (que llevan la versión anterior) dejan de validar.
        """
        self.token_version = models.F('token_version') + 1
        self.save(update_fields=['token_version', 'updated_at'])
        self.refresh_from_db(fields=['token_version'])

    def cerrar_sesion(self) -> None:
        """Cierra la sesión abierta: libera el navegador y mata los tokens.

        Es lo que corre en el logout y en el cierre forzado por un
        administrador. Libera además la cuenta para que pueda volver a entrar
        desde donde sea.
        """
        self.device_id = ''
        self.device_label = ''
        self.session_started_at = None
        self.last_activity = None
        self.save(
            update_fields=[
                'device_id',
                'device_label',
                'session_started_at',
                'last_activity',
                'updated_at',
            ]
        )
        self.revoke_tokens()

    @property
    def full_name(self) -> str:
        return f'{self.first_name} {self.last_name}'.strip()

    def get_full_name(self) -> str:
        return self.full_name or self.email

    def get_short_name(self) -> str:
        return self.first_name or self.email


class DesafioOTP(models.Model):
    """Código de un solo uso enviado al correo, pendiente de validar.

    Sirve para dos cosas, que nunca se mezclan (`proposito`):
    - `login`: inicio de sesión a medias, contraseña correcta y falta el código
      (users/otp.py).
    - `clave`: recuperación de contraseña desde el login (users/recuperacion.py).

    Existe desde que se manda el código hasta que se valida, vence o se agotan
    los intentos; entonces se borra. Una cuenta tiene como mucho uno vivo por
    propósito: pedir otro reemplaza el anterior.

    El código NO se guarda: solo su HMAC. El `id` es lo que el navegador
    presenta junto al código en el login; es un UUID aleatorio, así que no se
    puede adivinar el desafío de otra persona.
    """

    class Proposito(models.TextChoices):
        LOGIN = 'login', _('Inicio de sesión')
        CLAVE = 'clave', _('Recuperación de contraseña')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        verbose_name=_('usuario'),
        on_delete=models.CASCADE,
        related_name='desafios_otp',
    )
    # `db_default` además de `default`: la columna llega con una migración y la
    # base es compartida, así que un servidor con el código anterior (que no
    # conoce este campo) puede seguir insertando desafíos de login sin romperse.
    proposito = models.CharField(
        _('propósito'),
        max_length=10,
        choices=Proposito.choices,
        default=Proposito.LOGIN,
        db_default=Proposito.LOGIN,
    )
    codigo_hash = models.CharField(_('hash del código'), max_length=64)
    # Navegador que escribió la contraseña: el código solo vale desde ahí (un
    # código interceptado no sirve en otro equipo).
    dispositivo = models.CharField(_('dispositivo'), max_length=64)
    creado = models.DateTimeField(_('creado'), auto_now_add=True)
    expira = models.DateTimeField(_('vence'))
    enviado = models.DateTimeField(_('último envío'))
    intentos = models.PositiveSmallIntegerField(_('intentos fallidos'), default=0)
    reenvios = models.PositiveSmallIntegerField(_('reenvíos'), default=0)

    class Meta:
        verbose_name = _('código de verificación pendiente')
        verbose_name_plural = _('códigos de verificación pendientes')

    def __str__(self) -> str:
        return f'Código pendiente de {self.user}'
