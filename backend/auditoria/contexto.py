"""Quién actúa y desde dónde: el contexto que acompaña a cada evento.

Se arma una vez por petición con `Contexto.de(request)` y se le pasa a
`registrar()`. Los trabajos en segundo plano no tienen request (cuando corren,
la petición ya terminó), así que la vista arma el contexto y se lo pasa al job
como argumento: nunca se intenta recuperarlo desde dentro del hilo.
"""
from __future__ import annotations

import dataclasses

from django.contrib.auth import get_user_model

from common.red import ip_cliente

LARGO_NAVEGADOR = 300


def etiqueta_api_key(api_key) -> str:
    """Cómo se nombra a un integrador en la bitácora."""
    return f'API-key {api_key.nombre} ({api_key.prefijo}…)'


@dataclasses.dataclass(frozen=True)
class Contexto:
    usuario: object = None
    api_key: object = None
    actor: str = ''
    ip: str | None = None
    navegador: str = ''
    empresa: object = None

    @classmethod
    def de(cls, request) -> 'Contexto':
        """Contexto de una petición: usuario del panel, API-key o anónimo.

        La API-key se reconoce por `request.auth`, que es donde DRF deja la
        credencial que devolvió la autenticación (empresas/authentication.py).
        El usuario sintético de la API-key no es una fila de la base: el actor
        es la clave, no él.
        """
        from empresas.models import ApiKey

        origen = {
            'ip': ip_cliente(request),
            'navegador': request.headers.get('User-Agent', '')[:LARGO_NAVEGADOR],
        }

        api_key = getattr(request, 'auth', None)
        if isinstance(api_key, ApiKey):
            return cls(
                api_key=api_key,
                actor=etiqueta_api_key(api_key),
                empresa=api_key.empresa,
                **origen,
            )

        user = getattr(request, 'user', None)
        if isinstance(user, get_user_model()) and user.pk:
            return cls(usuario=user, actor=user.email, empresa=user.empresa, **origen)

        return cls(**origen)

    def con(self, **cambios) -> 'Contexto':
        """Copia con algunos campos cambiados (p. ej. el actor de un login
        fallido, que no es ningún usuario autenticado)."""
        return dataclasses.replace(self, **cambios)
