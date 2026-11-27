"""Recuperar la contraseña desde el login, con un código enviado al correo.

Flujo (vistas en users/api/views.py):

1. `POST /api/auth/recuperar/` con el correo. Responde SIEMPRE lo mismo, exista
   o no la cuenta, y si existe manda un código de 6 dígitos.
2. `POST /api/auth/recuperar/confirmar/` con correo, código y contraseña nueva.
   Si cuadra, cambia la contraseña y cierra todas las sesiones de la cuenta.

Reutiliza el `DesafioOTP` del segundo factor con `proposito='clave'`: un código
de recuperación no sirve para entrar, ni uno de login para cambiar la clave.

Decisiones de seguridad:
- **No revelar qué correos existen.** El primer paso responde igual para todos
  y el correo sale en un hilo aparte, para que tampoco se note por el tiempo de
  respuesta. El segundo da el mismo error para "no existe", "venció" y "código
  incorrecto"; por eso no dice cuántos intentos quedan.
- **No convertirlo en un cañón de correos.** Espera entre envíos, tope de
  reenvíos por código y tope de correos por cuenta y hora; pasado el tope se
  responde igual pero no se envía nada.
- **Cambiar la clave cierra todo.** Revoca los tokens y libera la sesión única:
  si alguien tenía la sesión abierta con la clave vieja, queda fuera. Y se
  avisa al dueño por correo de que su contraseña cambió.
- Para entrar después hace falta igual el código del segundo factor.
"""
from __future__ import annotations

import hmac
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.cache import caches
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, connections, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.html import escape

from common import correo
from users.authentication import empresa_inactiva

from .models import DesafioOTP
from .otp import OTPError, auditar, enmascarar, hash_codigo, nuevo_codigo
from .services import user_set_password

logger = logging.getLogger(__name__)

CLAVE = DesafioOTP.Proposito.CLAVE


class RecuperacionNoDisponible(OTPError):
    status = 503
    codigo = 'recuperacion_no_disponible'
    reiniciar = False
    mensaje = (
        'La recuperación de contraseña no está disponible en este momento. '
        'Pide a un administrador que te la restablezca.'
    )


class RecuperacionInvalida(OTPError):
    """Un solo error para todo lo que falla con el código: no da pistas."""

    codigo = 'recuperacion_invalida'
    reiniciar = False
    mensaje = (
        'El código no es correcto o ya venció. Revisa el correo o pide uno nuevo.'
    )


class ClaveNoValida(Exception):
    """Código correcto, pero la contraseña nueva no cumple la política."""

    def __init__(self, mensajes: list[str]):
        super().__init__('; '.join(mensajes))
        self.mensajes = mensajes


def respuesta() -> dict:
    """Lo que responde el primer paso, sea cual sea el correo."""
    return {
        'detail': (
            'Si el correo está registrado, te enviamos un código para '
            'restablecer la contraseña.'
        ),
        'digitos': settings.OTP_DIGITOS,
        'expira_en': settings.OTP_MINUTOS * 60,
        'reenvio_en': settings.OTP_REENVIO_SEGUNDOS,
    }


# ---------------------------------------------------------------------------
# Envío en segundo plano
# ---------------------------------------------------------------------------
def _en_hilo(funcion) -> None:
    try:
        funcion()
    except Exception:  # un hilo no tiene a quién avisarle: queda en el log
        logger.exception('Falló un envío de correo de recuperación.')
    finally:
        connections.close_all()  # la conexión de este hilo no la cierra nadie más


def _despachar(funcion) -> None:
    """Corre `funcion` en un hilo. Los tests lo reemplazan por una llamada directa."""
    threading.Thread(target=_en_hilo, args=(funcion,), daemon=True).start()


def _contexto_de(contexto, user):
    return contexto.con(usuario=user, actor=user.email, empresa=user.empresa)


def _dentro_del_cupo(user) -> bool:
    """Tope de correos de recuperación por cuenta y hora (contra el spam).

    Vive en la caché compartida de los límites de peticiones. Si esa tabla
    fallara, se deja pasar: el resto de topes sigue en pie.
    """
    hora = int(timezone.now().timestamp() // 3600)
    clave = f'recuperar:u:{user.pk}:{hora}'
    cache = caches['limites']
    try:
        if cache.add(clave, 1, 3700):
            total = 1
        else:
            total = cache.incr(clave)
    except ValueError:
        total = 1
    except DatabaseError:
        logger.exception('No se pudo contar el cupo de recuperación; se deja pasar.')
        return True
    return total <= settings.RECUPERACION_MAX_POR_HORA


# ---------------------------------------------------------------------------
# Correos
# ---------------------------------------------------------------------------
def _html_codigo(user, codigo: str, etiqueta: str) -> str:
    nombre = escape(user.first_name or user.email)
    origen = escape(etiqueta or 'un navegador')
    return f"""\
<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:0 auto;color:#111">
  <h2 style="margin:0 0 16px;font-size:20px">Locking System</h2>
  <p style="margin:0 0 12px">Hola, {nombre}:</p>
  <p style="margin:0 0 16px">Pediste restablecer tu contraseña. Usa este código:</p>
  <p style="margin:0 0 16px;font-size:32px;font-weight:700;letter-spacing:8px;
            background:#f4f4f5;border-radius:8px;padding:16px;text-align:center">{codigo}</p>
  <p style="margin:0 0 8px;color:#555;font-size:14px">
    Vence en {settings.OTP_MINUTOS} minutos y solo sirve en {origen}, donde se pidió.
  </p>
  <p style="margin:16px 0 0;color:#555;font-size:13px">
    Si no lo pediste tú, ignora este correo: tu contraseña no cambia. No
    compartas este código con nadie.
  </p>
</div>"""


def _html_aviso(user, etiqueta: str) -> str:
    nombre = escape(user.first_name or user.email)
    origen = escape(etiqueta or 'un navegador')
    cuando = timezone.localtime().strftime('%d/%m/%Y a las %H:%M')
    return f"""\
<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:0 auto;color:#111">
  <h2 style="margin:0 0 16px;font-size:20px">Locking System</h2>
  <p style="margin:0 0 12px">Hola, {nombre}:</p>
  <p style="margin:0 0 16px">
    Tu contraseña se cambió el {cuando}, desde {origen}. Por seguridad se
    cerraron todas tus sesiones abiertas.
  </p>
  <p style="margin:0;color:#555;font-size:13px">
    Si no fuiste tú, avisa de inmediato al administrador de tu empresa.
  </p>
</div>"""


# ---------------------------------------------------------------------------
# Las dos operaciones
# ---------------------------------------------------------------------------
def solicitar(email: str, dispositivo: str, etiqueta: str, contexto) -> dict:
    """Primer paso. Devuelve siempre la misma respuesta; manda el código si toca."""
    if not correo.configurado():
        raise RecuperacionNoDisponible()

    email = (email or '').strip().lower()
    user = (
        get_user_model().objects.select_related('empresa').filter(email=email).first()
        if email else None
    )

    if user is None or not user.is_active or empresa_inactiva(user):
        # Queda registrado (sirve para ver si alguien anda tanteando correos),
        # pero la respuesta es la misma que si existiera.
        from auditoria.models import Evento
        from auditoria.services import registrar

        registrar(
            'recuperacion_solicitada',
            contexto.con(actor=email[:254]) if user is None else _contexto_de(contexto, user),
            resultado=Evento.FALLO,
            objeto=user,
            detalle={'motivo': 'correo_no_registrado' if user is None else 'cuenta_inactiva'},
        )
        return respuesta()

    ahora = timezone.now()
    desafio = DesafioOTP.objects.filter(user=user, proposito=CLAVE).first()
    vivo = desafio is not None and desafio.expira > ahora

    if vivo:
        # Pedir otra vez = reenviar el mismo desafío, con sus topes. Si toca
        # esperar o ya no quedan reenvíos, no se manda nada (y no se dice).
        espera = desafio.enviado + timedelta(seconds=settings.OTP_REENVIO_SEGUNDOS)
        if ahora < espera or desafio.reenvios >= settings.OTP_REENVIOS:
            return respuesta()
    elif desafio is not None:
        desafio.delete()
        desafio = None

    if not _dentro_del_cupo(user):
        auditar('recuperacion_solicitada', contexto, user, ok=False,
                motivo='tope_por_hora')
        return respuesta()

    codigo = nuevo_codigo()
    if desafio is None:
        desafio = DesafioOTP(user=user, proposito=CLAVE, reenvios=0)
    else:
        desafio.reenvios += 1
    desafio.dispositivo = dispositivo
    desafio.enviado = ahora
    desafio.expira = ahora + timedelta(minutes=settings.OTP_MINUTOS)
    desafio.intentos = 0
    desafio.codigo_hash = hash_codigo(desafio.id, codigo)
    desafio.save()

    def enviar():
        try:
            correo.enviar(user.email, 'Restablece tu contraseña de Locking System',
                          _html_codigo(user, codigo, etiqueta))
        except correo.CorreoError as e:
            logger.error('No se pudo enviar el código de recuperación a %s: %s',
                         user.email, e)
            auditar('recuperacion_solicitada', contexto, user, ok=False,
                    motivo='correo_no_enviado')
            return
        auditar('recuperacion_solicitada', contexto, user, ok=True,
                destino=enmascarar(user.email), reenvio=desafio.reenvios)

    _despachar(enviar)
    return respuesta()


def confirmar(email: str, codigo: str, password: str, dispositivo: str,
              etiqueta: str, contexto):
    """Segundo paso: valida el código y fija la contraseña nueva."""
    email = (email or '').strip().lower()
    desafio = (
        DesafioOTP.objects.select_related('user', 'user__empresa')
        .filter(user__email=email, proposito=CLAVE)
        .first()
        if email else None
    )
    if desafio is None:
        raise RecuperacionInvalida()

    user = desafio.user
    if desafio.expira <= timezone.now() or not user.is_active or empresa_inactiva(user):
        desafio.delete()
        raise RecuperacionInvalida()
    if desafio.dispositivo != (dispositivo or ''):
        raise RecuperacionInvalida()

    # Reservar el intento antes de comparar (atómico, como en el login).
    reservado = DesafioOTP.objects.filter(
        pk=desafio.pk, intentos__lt=settings.OTP_INTENTOS
    ).update(intentos=F('intentos') + 1)
    if not reservado:
        desafio.delete()
        auditar('password_restablecida', contexto, user, ok=False,
                motivo='intentos_agotados')
        raise RecuperacionInvalida()

    codigo = (codigo or '').strip()
    correcto = (
        len(codigo) == settings.OTP_DIGITOS
        and codigo.isdigit()
        and hmac.compare_digest(desafio.codigo_hash, hash_codigo(desafio.pk, codigo))
    )
    if not correcto:
        auditar('password_restablecida', contexto, user, ok=False,
                motivo='codigo_incorrecto')
        if desafio.intentos + 1 >= settings.OTP_INTENTOS:
            desafio.delete()
        raise RecuperacionInvalida()

    # El código ya probó que es el dueño: ahora sí se valida la clave con sus
    # datos (no parecerse al correo ni al nombre). Si no cumple, el código
    # sigue vivo para corregirla sin pedir otro.
    try:
        validate_password(password or '', user=user)
    except DjangoValidationError as e:
        raise ClaveNoValida(list(e.messages)) from None

    with transaction.atomic():
        borrados, _ = DesafioOTP.objects.filter(pk=desafio.pk).delete()
        if not borrados:  # otra petición lo canjeó a la vez
            raise RecuperacionInvalida()
        user_set_password(user=user, raw_password=password)
        # Fuera todo lo anterior: tokens, sesión abierta y códigos pendientes.
        user.cerrar_sesion()
        DesafioOTP.objects.filter(user=user).delete()
        auditar('password_restablecida', contexto, user, ok=True)

    def avisar():
        try:
            correo.enviar(user.email, 'Tu contraseña de Locking System cambió',
                          _html_aviso(user, etiqueta))
        except correo.CorreoError as e:
            logger.error('No se pudo avisar del cambio de contraseña a %s: %s',
                         user.email, e)

    _despachar(avisar)
    return user
