"""Reglas de formato de los campos del televisor.

Viven aparte para que la misma regla valga en todas las puertas de entrada: el
formulario del panel y la API de integración (serializer), la carga masiva de
televisores (imports) y el enrolar-estado, que también da de alta equipos
(estado_import). Antes cada una hacía lo suyo y ni la MAC ni el número de
serie se validaban en ninguna: se podía guardar un correo como MAC o un
`<script>` como serial (hallazgo QA EXUS de Claro).
"""
from __future__ import annotations

import re

# --- Número de serie -------------------------------------------------------
# Letras, dígitos y guiones sueltos entre ellos: `ABC123`, `SN-2024-0001`. Sin
# espacios, dos puntos, guiones bajos, acentos ni signos. A diferencia de Claro
# (un solo cliente, solo letras y números, máx. 17), esta app atiende a varias
# empresas y marcas, y hay seriales de fábrica con guion.
SERIAL_RE = re.compile(r'^[A-Z0-9]+(-[A-Z0-9]+)*$')

SERIAL_MIN = 4
SERIAL_MAX = 50  # el largo de la columna

MENSAJE_SERIAL = (
    'El número de serie solo puede tener letras, números y guiones (sin '
    'espacios ni otros caracteres, y sin guion al principio, al final o dos '
    'seguidos).'
)
MENSAJE_SERIAL_CORTO = f'El número de serie debe tener al menos {SERIAL_MIN} caracteres.'
MENSAJE_SERIAL_LARGO = f'El número de serie no puede superar {SERIAL_MAX} caracteres.'


class SerialInvalido(ValueError):
    """El número de serie no cumple el formato. El mensaje es para el usuario."""


def normalizar_serial(valor) -> str:
    """Limpia y valida un número de serie. Devuelve el valor normalizado.

    Vacío es válido: el número de serie es opcional (`blank=True` en el modelo)
    y hay televisores que se dan de alta solo con la MAC.

    Se pasa a mayúsculas igual que la MAC, para que `ABC123` y `abc123` no
    entren como dos equipos distintos.
    """
    texto = str(valor or '').strip().upper()
    if not texto:
        return ''
    if len(texto) < SERIAL_MIN:
        raise SerialInvalido(MENSAJE_SERIAL_CORTO)
    if len(texto) > SERIAL_MAX:
        raise SerialInvalido(MENSAJE_SERIAL_LARGO)
    if not SERIAL_RE.match(texto):
        raise SerialInvalido(MENSAJE_SERIAL)
    return texto


def validar_serial(valor):
    """Validador de Django para el campo del modelo (admin y full_clean).

    Al colgarlo del campo, la carga masiva lo hereda: ya llama a `full_clean()`
    por fila y reporta el error con su número de fila.
    """
    from django.core.exceptions import ValidationError

    try:
        normalizar_serial(valor)
    except SerialInvalido as e:
        raise ValidationError(str(e)) from e


# --- Dirección MAC ---------------------------------------------------------
# Seis pares hexadecimales. De la MAC sale el EUI-64 con el que se habla con el
# portal: una MAC mal escrita es un televisor que nunca se va a poder bloquear.
MAC_RE = re.compile(r'^[0-9A-F]{2}(:[0-9A-F]{2}){5}$')
_MAC_SEPARADORES_RE = re.compile(r'[:\-]')

MENSAJE_MAC = (
    'La dirección MAC debe tener el formato XX:XX:XX:XX:XX:XX, con números del '
    '0 al 9 y letras de la A a la F (por ejemplo B4:04:29:7E:3A:AA).'
)


class MacInvalida(ValueError):
    """La dirección MAC no cumple el formato. El mensaje es para el usuario."""


def normalizar_mac(valor) -> str:
    """Limpia y valida una MAC. Devuelve el formato canónico `XX:XX:XX:XX:XX:XX`.

    Vacío se devuelve tal cual: que la MAC es obligatoria lo dice quien llama
    (el serializer con su propio mensaje, el modelo con `blank=False`).

    Se aceptan también guiones (`B4-04-29-…`) o los 12 dígitos seguidos, y se
    guardan siempre con dos puntos: un ERP de otra empresa puede mandarla así,
    y lo que importa es que en la base quede una sola forma (la MAC es única
    en todo el sistema y se busca por igualdad).
    """
    texto = str(valor or '').strip().upper()
    if not texto:
        return ''
    if MAC_RE.match(texto):
        return texto
    hexa = _MAC_SEPARADORES_RE.sub('', texto)
    separadores_ok = (
        texto == hexa
        or re.fullmatch(r'[0-9A-F]{2}(-[0-9A-F]{2}){5}', texto) is not None
    )
    if separadores_ok and re.fullmatch(r'[0-9A-F]{12}', hexa):
        return ':'.join(hexa[i:i + 2] for i in range(0, 12, 2))
    raise MacInvalida(MENSAJE_MAC)


def validar_mac(valor):
    """Validador de Django para el campo del modelo (admin y full_clean)."""
    from django.core.exceptions import ValidationError

    try:
        normalizar_mac(valor)
    except MacInvalida as e:
        raise ValidationError(str(e)) from e
