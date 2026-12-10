"""Tanda 72: baja UNA imagen de una publicación con las mismas guardias que las miniaturas de Android (tanda 2.4.1).

La URL la elige el sitio, así que se trata como hostil:
- solo https y certificado válido;
- la IP se resuelve y se revisa aquí, y se conecta a esa misma IP, para que el DNS no cambie de idea a mitad
  (DNS rebinding); nada de red local, loopback, link-local, CGNAT ni multicast;
- como mucho 3 redirecciones y siempre al mismo servidor;
- sin compresión (una respuesta gzip de 50 KB puede ser de 50 MB);
- tope de bytes contado al leer, sin fiarse de Content-Length;
- los primeros bytes deciden si es imagen (imagenes.revisar_imagen), nunca el MIME del servidor;
- un vigía cierra la conexión al vencer el plazo o al cancelar, aunque el servidor gotee un byte cada poco
  (revisión ecc:python-review, H2), y el DNS también tiene plazo.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from .imagenes import MAX_CABECERA, ImagenRechazada, revisar_imagen

MAX_IMAGEN = 40 * 2**20
MAX_REDIRECCIONES = 3
TIEMPO_LECTURA = 15  # segundos sin recibir nada
PLAZO_TOTAL = 60  # segundos para una imagen entera
BLOQUE = 65536
_REDIRECCIONES = {301, 302, 303, 307, 308}
VUELTA_VIGIA = 0.2  # cada cuánto mira el vigía si hay que cortar
# IPv6 que llevan una IPv4 dentro (compatible, NAT64, 6to4, Teredo): la IPv4 podría ser local (revisión M1).
_IPV6_CON_IPV4 = tuple(ipaddress.ip_network(r) for r in ("::/96", "64:ff9b::/96", "64:ff9b:1::/48",
                                                            "2002::/16", "2001::/32"))


def es_publica(ip: str) -> bool:
    try:
        direccion = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(direccion, ipaddress.IPv6Address) and direccion.ipv4_mapped:
        direccion = direccion.ipv4_mapped
    if isinstance(direccion, ipaddress.IPv6Address) and any(direccion in red for red in _IPV6_CON_IPV4):
        return False
    return direccion.is_global and not direccion.is_multicast


def _resolver(host: str, puerto: int) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)]


class _Vigia:
    """Hilo que cierra la conexión en curso si vence el plazo o se cancela. Sin él, una lectura que recibe un byte
    cada 10 s nunca llega al timeout por lectura y el plazo total solo se miraría entre bloques."""

    def __init__(self, limite: float, parar: Callable[[], bool]) -> None:
        self.limite, self.parar = limite, parar
        self.motivo: str | None = None
        self._conexion: http.client.HTTPConnection | None = None
        self._fin = threading.Event()
        self._candado = threading.Lock()
        threading.Thread(target=self._vigilar, daemon=True, name="vigia-imagen").start()

    def cortar_si_toca(self) -> None:
        if self.motivo is None:
            if self.parar():
                self.motivo = "Cancelada"
            elif time.monotonic() > self.limite:
                self.motivo = "La imagen tardó demasiado"
        if self.motivo is not None:
            with self._candado:
                if self._conexion is not None:
                    _cerrar_a_la_fuerza(self._conexion)

    def vigilar(self, conexion: http.client.HTTPConnection) -> None:
        with self._candado:
            self._conexion = conexion
        self.cortar_si_toca()

    def restante(self) -> float:
        return max(0.05, self.limite - time.monotonic())

    def terminar(self) -> None:
        self._fin.set()

    def _vigilar(self) -> None:
        while not self._fin.wait(VUELTA_VIGIA):
            self.cortar_si_toca()


def _cerrar_a_la_fuerza(conexion: http.client.HTTPConnection) -> None:
    crudo = conexion.sock
    if crudo is None:
        return
    try:
        crudo.shutdown(socket.SHUT_RDWR)  # despierta al hilo que está esperando en recv
    except OSError:
        pass
    crudo.close()


class _ConexionFija(http.client.HTTPSConnection):
    """HTTPS hacia una IP ya revisada, pero con el nombre del servidor para el certificado y la cabecera Host."""

    def __init__(self, ip: str, host: str, puerto: int, contexto: ssl.SSLContext) -> None:
        super().__init__(host, puerto, timeout=TIEMPO_LECTURA, context=contexto)
        self._ip = ip

    def connect(self) -> None:
        crudo = socket.create_connection((self._ip, self.port), self.timeout)
        # Tanda 2.5: el socket TLS queda a la vista del vigía ANTES del saludo; si no, Cancelar esperaba
        # TIEMPO_LECTURA. wrap_socket le quita el descriptor a «crudo», así que cerrar «crudo» no servía.
        self.sock = self._context.wrap_socket(crudo, server_hostname=self.host, do_handshake_on_connect=False)
        try:
            self.sock.do_handshake()
        except BaseException:  # wrap_socket con el saludo dentro lo cerraba solo; así sigue igual
            self.sock.close()
            self.sock = None
            raise


def _resolver_con_plazo(host: str, puerto: int, resolver: Callable[[str, int], list[str]],
                        vigia: _Vigia) -> list[str]:
    """getaddrinfo no tiene plazo ni se puede cancelar: se espera en otro hilo (revisión M2)."""
    resultado: dict = {}

    def resolver_aparte() -> None:
        try:
            resultado["ips"] = resolver(host, puerto)
        except OSError as e:
            resultado["error"] = e

    hilo = threading.Thread(target=resolver_aparte, daemon=True, name="dns-imagen")
    hilo.start()
    while hilo.is_alive():
        hilo.join(VUELTA_VIGIA)
        vigia.cortar_si_toca()
        if vigia.motivo:
            raise ImagenRechazada(vigia.motivo)
    if "error" in resultado:
        raise ImagenRechazada(f"No se encontró el servidor de la imagen: {resultado['error']}")
    return list(resultado.get("ips") or [])


def _ip_permitida(host: str, puerto: int, resolver: Callable[[str, int], list[str]],
                  permitida: Callable[[str], bool], vigia: _Vigia) -> str:
    candidatas = [host] if _es_ip(host) else _resolver_con_plazo(host, puerto, resolver, vigia)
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


def _peticion(url: str, servidor_inicial: tuple[str, int] | None, cabeceras: dict[str, str],
              contexto: ssl.SSLContext, resolver: Callable[[str, int], list[str]],
              permitida: Callable[[str], bool], vigia: _Vigia,
              ) -> tuple[http.client.HTTPSConnection, http.client.HTTPResponse, tuple[str, int]]:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        raise ImagenRechazada("La imagen no va por https")
    servidor = (p.hostname.lower(), p.port or 443)
    if servidor_inicial is not None and servidor != servidor_inicial:  # mismo nombre Y mismo puerto (revisión M3)
        raise ImagenRechazada("La imagen redirige a otro servidor")
    host, puerto = servidor
    conexion = _ConexionFija(_ip_permitida(host, puerto, resolver, permitida, vigia), host, puerto, contexto)
    conexion.timeout = min(TIEMPO_LECTURA, vigia.restante())
    vigia.vigilar(conexion)
    ruta = (p.path or "/") + (f"?{p.query}" if p.query else "")
    conexion.request("GET", ruta, headers={**cabeceras, "Accept-Encoding": "identity"})
    vigia.cortar_si_toca()  # si el vigía cortó mientras conectaba, el socket nuevo se cierra aquí
    return conexion, conexion.getresponse(), servidor


def _guardar(respuesta: http.client.HTTPResponse, destino: Path, maximo: int, parar: Callable[[], bool],
             limite: float) -> str:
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
            trozo = respuesta.read1(BLOQUE)  # lo que haya llegado, sin esperar a juntar el bloque entero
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
                    if len(principio) >= MAX_CABECERA:  # el EXIF de una foto puede ir antes de las medidas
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
    actual, servidor_inicial = url, None
    vigia = _Vigia(limite, parar)
    try:
        for _ in range(MAX_REDIRECCIONES + 1):
            conexion, respuesta, servidor = _peticion(actual, servidor_inicial, cabeceras, contexto, resolver,
                                                      permitida, vigia)
            servidor_inicial = servidor_inicial or servidor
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
    except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
        # ssl.SSLError y socket.timeout son OSError; AttributeError: http.client tras cerrar el vigía el socket
        destino.unlink(missing_ok=True)
        raise ImagenRechazada(vigia.motivo or f"No se pudo bajar la imagen: {e}") from None
    finally:
        vigia.terminar()
