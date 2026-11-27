"""Segundo factor: código de un solo uso enviado al correo.

Flujo (las vistas están en users/api/views.py):

1. `POST /api/auth/token/` con correo y contraseña. Si la cuenta requiere el
   código (`requiere_otp`), NO salen tokens: se crea un `DesafioOTP`, se manda
   el código por correo y se responde `{otp_requerido: true, desafio: <id>}`.
2. `POST /api/auth/otp/` con el desafío y el código. Si cuadra, salen los
   tokens y se abre la sesión (sesión única incluida).
3. `POST /api/auth/otp/reenviar/` manda un código nuevo, con espera entre envíos.

Decisiones:
- El código no se guarda, solo su HMAC con SECRET_KEY y el id del desafío. Con
  6 dígitos y un tope de intentos no hace falta un hash lento: lo que protege es
  el tope, no el costo de calcularlo.
- El código solo vale desde el navegador que escribió la contraseña.
- Los intentos se reservan con un UPDATE condicional ANTES de comparar, y el
  desafío se consume con un DELETE: dos peticiones simultáneas no pueden
  saltarse el tope ni canjear el mismo código dos veces.
- Si el correo no sale, falla cerrado (503): nadie entra sin el segundo factor.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import F
from django.utils import timezone
from django.utils.html import escape

from common import correo

from .models import DesafioOTP

LOGIN = DesafioOTP.Proposito.LOGIN

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errores: cada uno sabe su status HTTP y su código para el frontend
# ---------------------------------------------------------------------------
class OTPError(Exception):
    status = 400
    codigo = 'otp_error'
    mensaje = 'No se pudo validar el código.'
    # True = el desafío ya no sirve y hay que volver a escribir la contraseña.
    reiniciar = True

    def __init__(self, mensaje: str | None = None, **extra):
        super().__init__(mensaje or self.mensaje)
        self.mensaje = mensaje or self.mensaje
        self.extra = extra

    def cuerpo(self) -> dict:
        return {
            'detail': self.mensaje,
            'codigo': self.codigo,
            'reiniciar': self.reiniciar,
            **self.extra,
        }


class OTPVencido(OTPError):
    codigo = 'otp_vencido'
    mensaje = 'El código venció o ya no es válido. Inicia sesión de nuevo.'


class OTPAgotado(OTPError):
    codigo = 'otp_agotado'
    mensaje = (
        'Superaste los intentos permitidos. Inicia sesión de nuevo para '
        'recibir otro código.'
    )


class OTPInvalido(OTPError):
    codigo = 'otp_invalido'
    reiniciar = False


class OTPEspera(OTPError):
    status = 429
    codigo = 'otp_espera'
    reiniciar = False


class OTPSinReenvios(OTPError):
    codigo = 'otp_sin_reenvios'
    mensaje = (
        'Ya no se pueden enviar más códigos para este inicio de sesión. '
        'Inicia sesión de nuevo.'
    )


class OTPNoEnviado(OTPError):
    status = 503
    codigo = 'otp_no_enviado'
    mensaje = (
        'No pudimos enviar el código de verificación a tu correo. '
        'Intenta de nuevo en unos minutos.'
    )


# ---------------------------------------------------------------------------
# Reglas
# ---------------------------------------------------------------------------
def requiere_otp(user) -> bool:
    """¿A esta cuenta se le pide el código? Lo decide OTP_ACTIVO + OTP_ROLES."""
    if not settings.OTP_ACTIVO:
        return False
    roles = settings.OTP_ROLES
    if 'todos' in roles:
        return True
    if user.is_superuser and 'superadmin' in roles:
        return True
    return (user.role or '').lower() in roles


def hash_codigo(desafio_id, codigo: str) -> str:
    mensaje = f'{desafio_id}:{codigo}'.encode()
    return hmac.new(settings.SECRET_KEY.encode(), mensaje, hashlib.sha256).hexdigest()


def nuevo_codigo() -> str:
    return f'{secrets.randbelow(10 ** settings.OTP_DIGITOS):0{settings.OTP_DIGITOS}d}'


def enmascarar(email: str) -> str:
    """'julian.herreno@supli.tech' -> 'ju***@supli.tech' (para decir a dónde fue)."""
    usuario, _, dominio = email.partition('@')
    visible = usuario[:2] if len(usuario) > 2 else usuario[:1]
    return f'{visible}***@{dominio}'


def _segundos(hasta) -> int:
    return max(0, int((hasta - timezone.now()).total_seconds()))


def respuesta(desafio: DesafioOTP) -> dict:
    """Lo que ve el frontend: nunca el código, solo el desafío y los plazos."""
    reenvio = desafio.enviado + timedelta(seconds=settings.OTP_REENVIO_SEGUNDOS)
    return {
        'otp_requerido': True,
        'desafio': str(desafio.id),
        'destino': enmascarar(desafio.user.email),
        'digitos': settings.OTP_DIGITOS,
        'expira_en': _segundos(desafio.expira),
        'reenvio_en': _segundos(reenvio),
        'reenvios_restantes': max(0, settings.OTP_REENVIOS - desafio.reenvios),
    }


# ---------------------------------------------------------------------------
# Correo
# ---------------------------------------------------------------------------
ASUNTO = 'Tu código de verificación de Locking System'


def _html(user, codigo: str, etiqueta: str) -> str:
    nombre = escape(user.first_name or user.email)
    origen = escape(etiqueta or 'un navegador')
    return f"""\
<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:0 auto;color:#111">
  <h2 style="margin:0 0 16px;font-size:20px">Locking System</h2>
  <p style="margin:0 0 12px">Hola, {nombre}:</p>
  <p style="margin:0 0 16px">Usa este código para terminar de iniciar sesión:</p>
  <p style="margin:0 0 16px;font-size:32px;font-weight:700;letter-spacing:8px;
            background:#f4f4f5;border-radius:8px;padding:16px;text-align:center">{codigo}</p>
  <p style="margin:0 0 8px;color:#555;font-size:14px">
    Vence en {settings.OTP_MINUTOS} minutos y solo sirve en {origen}, donde se escribió la contraseña.
  </p>
  <p style="margin:16px 0 0;color:#555;font-size:13px">
    Si no fuiste tú, alguien conoce tu contraseña: cámbiala y avisa al
    administrador. No compartas este código con nadie.
  </p>
</div>"""


def _enviar(desafio: DesafioOTP, codigo: str, etiqueta: str) -> None:
    try:
        correo.enviar(desafio.user.email, ASUNTO, _html(desafio.user, codigo, etiqueta))
    except correo.CorreoError as e:
        # El detalle técnico (permiso, buzón, credenciales) va al log del
        # servidor; al usuario, un mensaje que pueda entender.
        logger.error('No se pudo enviar el código a %s: %s', desafio.user.email, e)
        raise OTPNoEnviado() from e


def auditar(accion: str, contexto, user, *, ok: bool, **detalle) -> None:
    from auditoria.models import Evento
    from auditoria.services import registrar

    registrar(
        accion,
        contexto.con(usuario=user, actor=user.email, empresa=user.empresa),
        resultado=Evento.EXITO if ok else Evento.FALLO,
        objeto=user,
        detalle=detalle or None,
    )


# ---------------------------------------------------------------------------
# Las tres operaciones
# ---------------------------------------------------------------------------
def iniciar(user, dispositivo: str, etiqueta: str, contexto) -> DesafioOTP:
    """Contraseña ya validada: crea el desafío y manda el código."""
    # Uno vivo por cuenta: el inicio de sesión nuevo reemplaza al anterior.
    DesafioOTP.objects.filter(user=user, proposito=LOGIN).delete()

    ahora = timezone.now()
    desafio = DesafioOTP(
        user=user,
        dispositivo=dispositivo,
        proposito=LOGIN,
        expira=ahora + timedelta(minutes=settings.OTP_MINUTOS),
        enviado=ahora,
    )
    codigo = nuevo_codigo()
    desafio.codigo_hash = hash_codigo(desafio.id, codigo)
    desafio.save()

    try:
        _enviar(desafio, codigo, etiqueta)
    except OTPNoEnviado:
        desafio.delete()
        auditar('otp_enviado', contexto, user, ok=False, motivo='correo_no_enviado')
        raise
    auditar('otp_enviado', contexto, user, ok=True, destino=enmascarar(user.email))
    return desafio


def _vigente(desafio_id, dispositivo: str) -> DesafioOTP:
    """El desafío, si existe, no venció y lo presenta el mismo navegador."""
    try:
        # Solo desafíos de login: un código de recuperación no abre sesión.
        desafio = DesafioOTP.objects.select_related('user', 'user__empresa').get(
            pk=desafio_id, proposito=LOGIN
        )
    except (DesafioOTP.DoesNotExist, ValidationError, ValueError, TypeError):
        raise OTPVencido() from None

    if desafio.expira <= timezone.now() or not desafio.user.is_active:
        desafio.delete()
        raise OTPVencido()
    # Desde otro navegador: mismo mensaje que si no existiera, y sin borrarlo
    # (no le damos a un tercero la forma de tumbar el login de otro).
    if not hmac.compare_digest(desafio.dispositivo, dispositivo or ''):
        raise OTPVencido()
    return desafio


def reenviar(desafio_id, dispositivo: str, etiqueta: str, contexto) -> DesafioOTP:
    """Manda un código nuevo (el anterior deja de valer) respetando la espera."""
    desafio = _vigente(desafio_id, dispositivo)

    espera = _segundos(desafio.enviado + timedelta(seconds=settings.OTP_REENVIO_SEGUNDOS))
    if espera > 0:
        raise OTPEspera(
            f'Espera {espera} segundos para pedir otro código.', espera_segundos=espera
        )
    if desafio.reenvios >= settings.OTP_REENVIOS:
        desafio.delete()
        raise OTPSinReenvios()

    ahora = timezone.now()
    codigo = nuevo_codigo()
    desafio.codigo_hash = hash_codigo(desafio.id, codigo)
    desafio.enviado = ahora
    desafio.expira = ahora + timedelta(minutes=settings.OTP_MINUTOS)
    desafio.intentos = 0  # código nuevo, intentos nuevos (el total sigue acotado)
    desafio.reenvios += 1
    desafio.save(update_fields=['codigo_hash', 'enviado', 'expira', 'intentos', 'reenvios'])

    try:
        _enviar(desafio, codigo, etiqueta)
    except OTPNoEnviado:
        auditar('otp_enviado', contexto, desafio.user, ok=False,
                 motivo='correo_no_enviado', reenvio=desafio.reenvios)
        raise
    auditar('otp_enviado', contexto, desafio.user, ok=True,
             destino=enmascarar(desafio.user.email), reenvio=desafio.reenvios)
    return desafio


def verificar(desafio_id, codigo: str, dispositivo: str, contexto):
    """Valida el código y consume el desafío. Devuelve el usuario si cuadra."""
    desafio = _vigente(desafio_id, dispositivo)
    user = desafio.user

    # Reservar el intento ANTES de comparar: el UPDATE condicional es atómico,
    # así que ni en paralelo se pasa del tope.
    reservado = DesafioOTP.objects.filter(
        pk=desafio.pk, intentos__lt=settings.OTP_INTENTOS
    ).update(intentos=F('intentos') + 1)
    if not reservado:
        desafio.delete()
        auditar('otp_verificacion', contexto, user, ok=False, motivo='intentos_agotados')
        raise OTPAgotado()

    codigo = (codigo or '').strip()
    correcto = (
        len(codigo) == settings.OTP_DIGITOS
        and codigo.isdigit()
        and hmac.compare_digest(desafio.codigo_hash, hash_codigo(desafio.pk, codigo))
    )
    if not correcto:
        desafio.refresh_from_db(fields=['intentos'])
        restantes = settings.OTP_INTENTOS - desafio.intentos
        auditar('otp_verificacion', contexto, user, ok=False,
                 motivo='codigo_incorrecto', intentos_restantes=max(restantes, 0))
        if restantes <= 0:
            desafio.delete()
            raise OTPAgotado()
        plural = 'intento' if restantes == 1 else 'intentos'
        raise OTPInvalido(
            f'El código no es correcto. Te quedan {restantes} {plural}.',
            intentos_restantes=restantes,
        )

    # Canjear: solo una petición logra borrarlo, aunque lleguen dos a la vez.
    borrados, _ = DesafioOTP.objects.filter(pk=desafio.pk).delete()
    if not borrados:
        raise OTPVencido()
    auditar('otp_verificacion', contexto, user, ok=True)
    return user
