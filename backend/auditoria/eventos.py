"""Catálogo de eventos de la bitácora central.

Toda acción que se audita tiene que figurar aquí: `registrar()` rechaza la que
no esté. Así nadie inventa un nombre paralelo para lo mismo ('login',
'inicio_sesion', 'auth_ok'…) y una búsqueda no se parte en tres.

Éxito y fallo NO son acciones distintas: un ingreso fallido es `login` con
resultado `fallo`. La pregunta "¿qué intentos hubo de entrar?" se responde con
una sola acción y un filtro, no adivinando cuántos nombres le pusimos.
"""
from __future__ import annotations

from django.db import models


class Categoria(models.TextChoices):
    AUTENTICACION = 'autenticacion', 'Autenticación'
    USUARIOS = 'usuarios', 'Usuarios'
    EMPRESAS = 'empresas', 'Empresas'
    INTEGRACION = 'integracion', 'Integración'
    TELEVISORES = 'televisores', 'Televisores'
    SINCRONIZACION = 'sincronizacion', 'Sincronización'
    PINES = 'pines', 'Códigos Pin'
    EXPORTACION = 'exportacion', 'Exportaciones'


# acción -> (categoría, descripción legible para la pantalla de Auditoría)
ACCIONES: dict[str, tuple[str, str]] = {
    # --- Acceso al sistema ---------------------------------------------------
    'login': (Categoria.AUTENTICACION, 'Inicio de sesión'),
    'logout': (Categoria.AUTENTICACION, 'Cierre de sesión'),
    'sesion_expirada': (Categoria.AUTENTICACION, 'Sesión cerrada por inactividad'),
    'sesion_cerrada_por_admin': (
        Categoria.AUTENTICACION, 'Sesión cerrada por un administrador',
    ),
    'password_cambiada': (Categoria.AUTENTICACION, 'Cambio de contraseña'),
    # Segundo factor (users/otp.py). Un envío fallido o un código incorrecto
    # son la misma acción con resultado `fallo`, como el resto del catálogo.
    'otp_enviado': (Categoria.AUTENTICACION, 'Código de verificación enviado'),
    'otp_verificacion': (Categoria.AUTENTICACION, 'Validación del código de verificación'),
    # Recuperar contraseña desde el login (users/recuperacion.py).
    'recuperacion_solicitada': (
        Categoria.AUTENTICACION, 'Recuperación de contraseña: código enviado',
    ),
    'password_restablecida': (
        Categoria.AUTENTICACION, 'Contraseña restablecida con código de recuperación',
    ),
    'bloqueo_por_abuso': (
        Categoria.AUTENTICACION, 'Bloqueo automático por exceso de peticiones',
    ),

    # --- Gobierno de permisos: quién puede hacer qué -------------------------
    'usuario_creado': (Categoria.USUARIOS, 'Usuario creado'),
    'usuario_editado': (Categoria.USUARIOS, 'Usuario editado'),
    'usuario_rol_cambiado': (Categoria.USUARIOS, 'Cambio de rol'),
    'usuario_estado_cambiado': (Categoria.USUARIOS, 'Usuario activado o desactivado'),
    'usuario_empresa_cambiada': (Categoria.USUARIOS, 'Usuario movido de empresa'),
    'empresa_creada': (Categoria.EMPRESAS, 'Empresa creada'),
    'empresa_editada': (Categoria.EMPRESAS, 'Empresa editada'),
    'empresa_estado_cambiado': (Categoria.EMPRESAS, 'Empresa activada o desactivada'),
    'empresa_eliminada': (Categoria.EMPRESAS, 'Empresa eliminada'),
    'api_key_creada': (Categoria.INTEGRACION, 'API-key creada'),
    'api_key_revocada': (Categoria.INTEGRACION, 'API-key revocada'),
    'api_key_editada': (Categoria.INTEGRACION, 'API-key editada'),

    # --- Operación sobre los televisores --------------------------------------
    'televisor_creado': (Categoria.TELEVISORES, 'Televisor creado'),
    'televisor_editado': (Categoria.TELEVISORES, 'Televisor editado'),
    'televisor_eliminado': (Categoria.TELEVISORES, 'Televisor eliminado'),
    'televisores_importados': (Categoria.TELEVISORES, 'Carga masiva de televisores'),
    'estado_cambiado': (Categoria.SINCRONIZACION, 'Habilitar / inhabilitar'),
    'estado_masivo': (Categoria.SINCRONIZACION, 'Cambio de estado masivo'),
    'validacion_masiva': (Categoria.SINCRONIZACION, 'Validación masiva'),
    'lote_cancelado': (Categoria.SINCRONIZACION, 'Lote cancelado'),
    'pin_entregado': (Categoria.PINES, 'Código Pin entregado'),

    # --- Salida de información ------------------------------------------------
    'exportacion': (Categoria.EXPORTACION, 'Exportación a Excel'),
}


def categoria_de(accion: str) -> str:
    return ACCIONES[accion][0]


def descripcion_de(accion: str) -> str:
    """Texto legible de la acción; la propia clave si no está en el catálogo
    (eventos de una versión anterior del catálogo siguen viéndose)."""
    return ACCIONES.get(accion, (None, accion))[1]
