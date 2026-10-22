"""Escritura en la bitácora central. `registrar()` es la ÚNICA puerta de entrada.

Mismo patrón que ya funciona en el resto del proyecto (un punto único por el
que pasan todas las vías): si cada vista armara su propio `Evento`, la primera
que se olvidara de congelar el actor o de poner la empresa rompería la
auditoría sin que nadie lo notara.

Un fallo al escribir el evento NO se silencia: una auditoría que puede fallar
callada no prueba nada. Cuando el evento acompaña a un cambio de datos, se
escribe dentro de la misma transacción (`transaction.atomic()` en quien llama),
para que no quede un cambio sin evento ni un evento de un cambio que se revirtió.
"""
from __future__ import annotations

from .contexto import Contexto
from .eventos import ACCIONES, categoria_de
from .models import Evento

# Claves que jamás entran al detalle, vengan de donde vengan: la bitácora la
# consultan personas que no deben ver contraseñas, llaves ni códigos de
# desbloqueo, y una copia más de un secreto es un sitio más por donde se fuga.
CLAVES_PROHIBIDAS = frozenset({
    'password', 'new_password', 'current_password', 'password1', 'password2',
    'clave', 'hash_clave', 'secret', 'secret_key', 'token', 'access', 'refresh',
    'pin_code',
})

# Nombre con el que se guarda cada modelo en `objeto_tipo` (el de Django para
# el resto). En español y estable: es lo que filtra la pantalla de Auditoría.
TIPOS_DE_OBJETO = {
    'user': 'usuario',
    'apikey': 'api_key',
    'bulksyncjob': 'lote',
    'syncjob': 'sincronizacion',
    'pincodeusado': 'pin',
}


def describir(objeto) -> tuple[str, str, str]:
    """(tipo, id, etiqueta congelada) de un objeto afectado."""
    if objeto is None:
        return '', '', ''
    nombre = objeto._meta.model_name
    tipo = TIPOS_DE_OBJETO.get(nombre, nombre)
    if nombre == 'televisor':
        # La MAC sola no basta: soporte e integradores buscan por serial.
        etiqueta = ' · '.join(filter(None, [objeto.mac_address, objeto.serial_number]))
    else:
        etiqueta = str(objeto)
    return tipo, str(objeto.pk), etiqueta[:200]


def _empresa_del_evento(empresa, objeto, contexto: Contexto):
    """Empresa dueña del evento: la indicada, la del objeto o la del actor.

    Va primero la del objeto y no la del actor porque el superadmin no tiene
    empresa: si crea un usuario en Acme, el evento es de Acme, y así el
    administrador de Acme también lo ve.
    """
    from empresas.models import Empresa

    if empresa is not None:
        return empresa
    if isinstance(objeto, Empresa):
        return objeto
    if objeto is not None and getattr(objeto, 'empresa', None) is not None:
        return objeto.empresa
    return contexto.empresa


def _limpiar(valor):
    """Quita del detalle, a cualquier profundidad, las claves prohibidas."""
    if isinstance(valor, dict):
        return {
            k: _limpiar(v) for k, v in valor.items() if str(k).lower() not in CLAVES_PROHIBIDAS
        }
    if isinstance(valor, (list, tuple)):
        return [_limpiar(v) for v in valor]
    return valor


def registrar(
    accion: str,
    contexto: Contexto | None = None,
    *,
    resultado: str = Evento.EXITO,
    objeto=None,
    empresa=None,
    detalle: dict | None = None,
) -> Evento:
    """Registra un evento en la bitácora central y lo devuelve.

    - `accion`: clave del catálogo (auditoria/eventos.py); fuera de él, error.
    - `contexto`: quién y desde dónde (`Contexto.de(request)`). Sin él, el
      evento queda como del sistema.
    - `objeto`: instancia afectada; se congela su tipo, id y etiqueta.
    - `empresa`: solo si no se deduce del objeto ni del actor.
    - `detalle`: antes/después, motivo, filtros… Nunca contraseñas ni llaves.
    """
    if accion not in ACCIONES:
        raise ValueError(
            f'Acción de auditoría desconocida: {accion!r}. Añádela al catálogo '
            '(auditoria/eventos.py) en vez de inventar una aquí.'
        )
    contexto = contexto or Contexto()
    objeto_tipo, objeto_id, objeto_etiqueta = describir(objeto)
    empresa = _empresa_del_evento(empresa, objeto, contexto)

    return Evento.objects.create(
        categoria=categoria_de(accion),
        accion=accion,
        resultado=resultado,
        empresa=empresa,
        empresa_nombre=empresa.nombre if empresa is not None else '',
        usuario=contexto.usuario,
        api_key=contexto.api_key,
        actor=contexto.actor[:254],
        ip=contexto.ip,
        navegador=contexto.navegador,
        objeto_tipo=objeto_tipo,
        objeto_id=objeto_id,
        objeto_etiqueta=objeto_etiqueta,
        detalle=_limpiar(detalle or {}),
    )
