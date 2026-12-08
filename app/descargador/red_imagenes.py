"""Tanda 72: baja UNA imagen de una publicación con las mismas guardias que las miniaturas de Android (tanda 2.4.1).

La URL la elige el sitio, así que se trata como hostil:
- solo https y certificado válido;
- la IP se resuelve y se revisa aquí, y se conecta a esa misma IP, para que el DNS no cambie de idea a mitad
  (DNS rebinding); nada de red local, loopback, link-local, CGNAT ni multicast;
- como mucho 3 redirecciones y siempre al mismo servidor;
- sin compresión (una respuesta gzip de 50 KB puede ser de 50 MB);
- tope de bytes contado al leer, sin fiarse de Content-Length;
- los primeros bytes deciden si es imagen (imagenes.revisar_imagen), nunca el MIME del servidor.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from .imagenes import ImagenRechazada, revisar_imagen

MAX_IMAGEN = 40 * 2**20
MAX_REDIRECCIONES = 3
TIEMPO_LECTURA = 15  # segundos sin recibir nada
PLAZO_TOTAL = 60  # segundos para una imagen entera
BLOQUE = 65536
_REDIRECCIONES = {301, 302, 303, 307, 308}


def es_publica(ip: str) -> bool:
    try:
        direccion = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(direccion, ipaddress.IPv6Address) and direccion.ipv4_mapped:
        direccion = direccion.ipv4_mapped
    return direccion.is_global and not direccion.is_multicast


def _resolver(host: str, puerto: int) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)]


class _ConexionFija(http.client.HTTPSConnection):
    """HTTPS hacia una IP ya revisada, pero con el nombre del servidor para el certificado y la cabecera Host."""

    def __init__(self, ip: str, host: str, puerto: int, contexto: ssl.SSLContext) -> None:
        super().__init__(host, puerto, timeout=TIEMPO_LECTURA, context=contexto)
        self._ip = ip

    def connect(self) -> None:
        crudo = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(crudo, server_hostname=self.host)


def _ip_permitida(host: str, puerto: int, resolver, permitida) -> str:
    try:
        candidatas = [host] if _es_ip(host) else resolver(host, puerto)
    except OSError as e:
        raise ImagenRechazada(f"No se encontró el servidor de la imagen: {e}") from None
    for ip in candidatas:
        if permitida(ip):
            return ip
    raise ImagenRechazada("La imagen apunta a una dirección local")


def _es_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _peticion(url: str, host_inicial: str | None, cabeceras: dict, contexto, resolver, permitida):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        raise ImagenRechazada("La imagen no va por https")
    host = p.hostname.lower()
    if host_inicial is not None and host != host_inicial:
        raise ImagenRechazada("La imagen redirige a otro servidor")
    puerto = p.port or 443
    conexion = _ConexionFija(_ip_permitida(host, puerto, resolver, permitida), host, puerto, contexto)
    ruta = (p.path or "/") + (f"?{p.query}" if p.query else "")
    conexion.request("GET", ruta, headers={**cabeceras, "Accept-Encoding": "identity"})
    return conexion, conexion.getresponse(), host


def _guardar(respuesta, destino: Path, maximo: int, parar: Callable[[], bool], limite: float) -> str:
    codificacion = respuesta.getheader("Content-Encoding")
    if codificacion and codificacion.strip().lower() != "identity":
        raise ImagenRechazada("La imagen llegó comprimida")
    largo = respuesta.getheader("Content-Length")
    if largo and largo.strip().isdigit() and int(largo) > maximo:
        raise ImagenRechazada("La imagen pesa demasiado")
    principio, ext, leidos = b"", None, 0
    with open(destino, "wb") as salida:
        while True:
            if parar():
                raise ImagenRechazada("Cancelada")
            if time.monotonic() > limite:
                raise ImagenRechazada("La imagen tardó demasiado")
            trozo = respuesta.read(BLOQUE)
            if not trozo:
                break
            leidos += len(trozo)
            if leidos > maximo:
                raise ImagenRechazada("La imagen pesa demasiado")
            if ext is None:
                principio += trozo
                try:
                    ext = revisar_imagen(principio)[0]
                except ImagenRechazada:
                    if len(principio) >= BLOQUE:
                        raise
            salida.write(trozo)
    if ext is None:
        ext = revisar_imagen(principio)[0]  # archivo más corto que un bloque: se revisa entero
    return ext


def bajar(url: str, cabeceras: dict, destino: Path, *, maximo: int = MAX_IMAGEN,
          parar: Callable[[], bool] = lambda: False, permitida: Callable[[str], bool] = es_publica,
          contexto: ssl.SSLContext | None = None,
          resolver: Callable[[str, int], list[str]] = _resolver) -> str:
    """Baja la imagen a `destino` y devuelve su extensión real. Si algo no cuadra, borra `destino` y lanza
    ImagenRechazada."""
    contexto = contexto or ssl.create_default_context()
    limite = time.monotonic() + PLAZO_TOTAL
    actual, host_inicial = url, None
    try:
        for _ in range(MAX_REDIRECCIONES + 1):
            conexion, respuesta, host = _peticion(actual, host_inicial, cabeceras, contexto, resolver, permitida)
            host_inicial = host_inicial or host
            try:
                if respuesta.status in _REDIRECCIONES:
                    actual = urllib.parse.urljoin(actual, respuesta.getheader("Location") or "")
                    continue
                if respuesta.status != 200:
                    raise ImagenRechazada(f"El sitio respondió {respuesta.status}")
                return _guardar(respuesta, destino, maximo, parar, limite)
            finally:
                conexion.close()
        raise ImagenRechazada("Demasiadas redirecciones")
    except ImagenRechazada:
        destino.unlink(missing_ok=True)
        raise
    except (OSError, http.client.HTTPException, ValueError) as e:  # ssl.SSLError y socket.timeout son OSError
        destino.unlink(missing_ok=True)
        raise ImagenRechazada(f"No se pudo bajar la imagen: {e}") from None
