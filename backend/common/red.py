"""Origen de una petición: la IP del cliente, a prueba de X-Forwarded-For falso.

Es la ÚNICA función del proyecto que decide desde qué IP llega alguien. La usan
la lista blanca de las API-keys y toda la auditoría (sincronizaciones, pines,
bitácora central): si cada sitio tuviera su propio criterio, bastaría con que
uno fuera el ingenuo para que esa IP dejara de valer como evidencia.

Por qué se lee desde la DERECHA: `X-Forwarded-For` lo empieza el cliente y cada
proxy le añade al final la IP que ve. Las primeras entradas las escribe quien
manda la petición —puede poner la IP que quiera—; solo las últimas, las que
añaden nuestros proxies, son de fiar. Con `PROXIES_DE_CONFIANZA` saltos delante
de la app, la IP real del cliente es la que está en esa posición contando desde
el final.
"""
from __future__ import annotations

import ipaddress

from django.conf import settings


def _ip_valida(valor: str | None) -> str | None:
    """El valor si es una IP bien formada, o None.

    La cabecera la controla el cliente: sin esta comprobación, un valor absurdo
    llegaría hasta una columna `inet` de Postgres y reventaría el guardado.
    """
    if not valor:
        return None
    try:
        return str(ipaddress.ip_address(valor.strip()))
    except ValueError:
        return None


def ip_cliente(request) -> str | None:
    """IP real del cliente, asumiendo `PROXIES_DE_CONFIANZA` saltos de confianza.

    Con 0 saltos (desarrollo local, sin proxy) se ignora la cabecera y vale la
    IP de la conexión: ahí el cliente se conecta directo y cualquier
    X-Forwarded-For que mande es inventado.
    """
    remota = _ip_valida(request.META.get('REMOTE_ADDR'))
    saltos = settings.PROXIES_DE_CONFIANZA
    if saltos <= 0:
        return remota

    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    partes = [p.strip() for p in xff.split(',') if p.strip()]
    if not partes:
        return remota

    # Menos entradas que saltos: la petición no pasó por todos los proxies
    # declarados, así que la más antigua es lo más cercano al cliente que hay.
    idx = len(partes) - saltos
    return _ip_valida(partes[idx] if idx >= 0 else partes[0]) or remota
