"""Tanda 72: el cliente que baja imágenes no se deja llevar a la red local ni acepta archivos hostiles.

Servidor https local con un certificado de prueba para «imagenes.test» (hecho con openssl). La resolución de nombres se
sustituye para que «imagenes.test» apunte a 127.0.0.1.
"""

import http.server
import shutil
import ssl
import struct
import subprocess
import threading
import time
import zlib
from pathlib import Path

import pytest

from descargador import red_imagenes
from descargador.imagenes import ImagenRechazada

OPENSSL = shutil.which("openssl") or (r"C:\Program Files\Git\usr\bin\openssl.exe"
                                      if Path(r"C:\Program Files\Git\usr\bin\openssl.exe").is_file() else None)
pytestmark = pytest.mark.skipif(OPENSSL is None, reason="hace falta openssl para el certificado de prueba")


def png(ancho: int, alto: int, relleno: int = 64) -> bytes:
    trozo = b"IHDR" + struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + trozo + struct.pack(">I", zlib.crc32(trozo)) + b"\0" * relleno


def jpeg(ancho: int = 640, alto: int = 480) -> bytes:
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, alto, ancho, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + sof + b"\xff\xda" + b"\0" * 200 + b"\xff\xd9"


RUTAS: dict = {}


class Manejador(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        Manejador.vistas.append((self.path, dict(self.headers)))
        respuesta = RUTAS.get(self.path)
        if respuesta is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        estado, cabeceras, cuerpo = respuesta
        self.send_response(estado)
        for k, v in cabeceras.items():
            self.send_header(k, v)
        try:
            if callable(cuerpo):  # cuerpo enorme, por partes y sin Content-Length
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for trozo in cuerpo():
                    self.wfile.write(f"{len(trozo):x}\r\n".encode() + trozo + b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
            else:
                if "Content-Length" not in cabeceras:
                    self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
        except (ConnectionError, ssl.SSLError, OSError):
            pass  # el cliente cortó: es lo esperado en los ataques


Manejador.vistas = []


@pytest.fixture(scope="module")
def servidor(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("tls")
    cert, clave = carpeta / "cert.pem", carpeta / "clave.pem"
    subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                    "/CN=imagenes.test", "-addext", "subjectAltName=DNS:imagenes.test,DNS:otro.test",
                    "-keyout", str(clave), "-out", str(cert)], check=True, capture_output=True)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    s.handle_error = lambda *args: None  # el cliente rechaza a propósito: no ensuciar la salida
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, clave)
    s.socket = ctx.wrap_socket(s.socket, server_side=True)
    hilo = threading.Thread(target=s.serve_forever, daemon=True)
    hilo.start()
    cliente = ssl.create_default_context(cafile=str(cert))
    yield s.server_address[1], cliente
    s.shutdown()


@pytest.fixture
def bajar(servidor, tmp_path):
    puerto, contexto = servidor
    RUTAS.clear()
    Manejador.vistas.clear()

    def llamar(ruta, cabeceras=None, host="imagenes.test", **extra):
        extra.setdefault("permitida", lambda ip: True)
        extra.setdefault("resolver", lambda h, p: ["127.0.0.1"])
        return red_imagenes.bajar(f"https://{host}:{puerto}{ruta}", cabeceras or {}, tmp_path / "img.part",
                                  contexto=contexto, **extra)

    llamar.puerto = puerto
    llamar.destino = tmp_path / "img.part"
    return llamar


def test_baja_jpeg_y_devuelve_ext(bajar):
    RUTAS["/a.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    assert bajar("/a.jpg") == "jpg"
    assert bajar.destino.read_bytes() == jpeg()


def test_manda_solo_cabeceras_dadas_y_sin_compresion(bajar):
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    bajar("/a.jpg", {"Referer": "https://www.instagram.com/", "User-Agent": "Negi"})
    _, cabeceras = Manejador.vistas[-1]
    assert cabeceras.get("Referer") == "https://www.instagram.com/"
    assert cabeceras.get("Accept-Encoding") == "identity"
    assert "Cookie" not in cabeceras


def test_rechaza_http(bajar, tmp_path):
    with pytest.raises(ImagenRechazada):
        red_imagenes.bajar("http://imagenes.test/a.jpg", {}, tmp_path / "x")


def test_rechaza_ip_privada_literal_y_por_dns(bajar, tmp_path):
    with pytest.raises(ImagenRechazada):
        red_imagenes.bajar(f"https://127.0.0.1:{bajar.puerto}/a.jpg", {}, tmp_path / "x")
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    with pytest.raises(ImagenRechazada):  # el nombre resuelve a 127.0.0.1: la regla por defecto lo frena
        bajar("/a.jpg", permitida=red_imagenes.es_publica)
    assert not Manejador.vistas  # ni siquiera llegó a conectar


@pytest.mark.parametrize("ip, publica", [
    ("127.0.0.1", False), ("10.0.0.5", False), ("192.168.1.1", False), ("169.254.169.254", False),
    ("100.64.0.1", False), ("::1", False), ("fc00::1", False), ("fe80::1", False), ("0.0.0.0", False),
    ("224.0.0.1", False), ("8.8.8.8", True), ("2a03:2880:f12f:83:face:b00c:0:25de", True),
])
def test_es_publica(ip, publica):
    assert red_imagenes.es_publica(ip) is publica


def test_redireccion_al_mismo_servidor_se_sigue(bajar):
    RUTAS["/r"] = (302, {"Location": "/a.jpg", "Content-Length": "0"}, b"")
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    assert bajar("/r") == "jpg"


@pytest.mark.parametrize("destino", ["https://otro.test:{p}/a.jpg", "http://imagenes.test:{p}/a.jpg",
                                     "https://127.0.0.1:{p}/a.jpg", "file:///C:/Windows/win.ini"])
def test_redireccion_a_otro_host_o_http_rechazada(bajar, destino):
    RUTAS["/r"] = (302, {"Location": destino.format(p=bajar.puerto), "Content-Length": "0"}, b"")
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    with pytest.raises(ImagenRechazada):
        bajar("/r")
    assert not bajar.destino.exists()


def test_mas_de_3_redirecciones(bajar):
    for i in range(5):
        RUTAS[f"/r{i}"] = (302, {"Location": f"/r{i + 1}", "Content-Length": "0"}, b"")
    RUTAS["/r5"] = (200, {}, jpeg())
    with pytest.raises(ImagenRechazada):
        bajar("/r0")


def test_corta_al_pasar_tope_sin_content_length(bajar):
    def enorme():
        yield jpeg()[:-2]
        for _ in range(700):  # 700 × 64 KB ≈ 45 MB, más que el tope de 40 MB
            yield b"\0" * 65536
    RUTAS["/g.jpg"] = (200, {}, enorme)
    with pytest.raises(ImagenRechazada):
        bajar("/g.jpg")
    assert not bajar.destino.exists()


def test_content_length_que_pasa_el_tope_se_rechaza_antes(bajar):
    RUTAS["/g.jpg"] = (200, {"Content-Length": str(2 * 2**30)}, b"")
    with pytest.raises(ImagenRechazada):
        bajar("/g.jpg")


def test_rechaza_content_encoding_gzip(bajar):
    RUTAS["/z.jpg"] = (200, {"Content-Encoding": "gzip"}, jpeg())
    with pytest.raises(ImagenRechazada):
        bajar("/z.jpg")


def test_jpg_que_es_html_rechazado(bajar):
    RUTAS["/h.jpg"] = (200, {"Content-Type": "image/jpeg"}, b"<html><script>alert(1)</script></html>")
    with pytest.raises(ImagenRechazada):
        bajar("/h.jpg")
    assert not bajar.destino.exists()


def test_svg_rechazado(bajar):
    RUTAS["/s.svg"] = (200, {"Content-Type": "image/svg+xml"},
                       b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    with pytest.raises(ImagenRechazada):
        bajar("/s.svg")


def test_exe_con_mime_de_imagen_rechazado(bajar):
    RUTAS["/e.jpg"] = (200, {"Content-Type": "image/jpeg"}, b"MZ\x90\x00" + b"\0" * 4000)
    with pytest.raises(ImagenRechazada):
        bajar("/e.jpg")


def test_bomba_png_rechazada_sin_bajar_todo(bajar):
    def bomba():
        yield png(100_000, 100_000)
        for _ in range(600):
            yield b"\0" * 65536
    RUTAS["/b.png"] = (200, {}, bomba)
    with pytest.raises(ImagenRechazada):
        bajar("/b.png")
    assert not bajar.destino.exists()


def test_codigo_de_error_rechazado(bajar):
    with pytest.raises(ImagenRechazada):
        bajar("/no-existe.jpg")


def test_parar_cancela(bajar):
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    with pytest.raises(ImagenRechazada):
        bajar("/a.jpg", parar=lambda: True)
    assert not bajar.destino.exists()


def test_certificado_ajeno_rechazado(bajar, tmp_path):
    RUTAS["/a.jpg"] = (200, {}, jpeg())
    with pytest.raises(ImagenRechazada):  # sin el contexto de prueba, el certificado no es de confianza
        red_imagenes.bajar(f"https://imagenes.test:{bajar.puerto}/a.jpg", {}, tmp_path / "x",
                           permitida=lambda ip: True, resolver=lambda h, p: ["127.0.0.1"])


# --- Revisión ecc:python-review (tanda 72) -------------------------------------------
@pytest.mark.parametrize("ip", ["::7f00:1", "::a00:1", "64:ff9b::7f00:1", "64:ff9b:1::a00:1",
                                "2002:7f00:1::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2"])
def test_es_publica_rechaza_ipv4_escondida_en_ipv6(ip):
    """H/M1: IPv4 compatible, NAT64, 6to4 y Teredo llevan dentro una IPv4 que podría ser local."""
    assert red_imagenes.es_publica(ip) is False


def test_redireccion_a_otro_puerto_del_mismo_host_rechazada(bajar):
    """M3: mismo nombre pero otro puerto (p. ej. un servicio interno): no se sigue."""
    RUTAS["/r"] = (302, {"Location": f"https://imagenes.test:{bajar.puerto + 1}/a.jpg", "Content-Length": "0"}, b"")
    with pytest.raises(ImagenRechazada):
        bajar("/r")


def _goteo(espera):
    def cuerpo():
        yield jpeg()[:20]
        for _ in range(1000):
            time.sleep(espera)
            yield b"\0"
    return cuerpo


def test_goteo_lento_respeta_el_plazo_total(bajar, monkeypatch):
    """H2: un servidor que manda un byte cada poco no puede alargar la descarga más allá del plazo."""
    monkeypatch.setattr(red_imagenes, "PLAZO_TOTAL", 2)
    RUTAS["/goteo.jpg"] = (200, {}, _goteo(0.3))
    inicio = time.monotonic()
    with pytest.raises(ImagenRechazada):
        bajar("/goteo.jpg")
    assert time.monotonic() - inicio < 6
    assert not bajar.destino.exists()


def test_goteo_lento_responde_a_cancelar(bajar):
    """H2: Cancelar corta aunque el servidor no deje de gotear."""
    RUTAS["/goteo.jpg"] = (200, {}, _goteo(0.3))
    inicio = time.monotonic()
    with pytest.raises(ImagenRechazada):
        bajar("/goteo.jpg", parar=lambda: time.monotonic() - inicio > 1)
    assert time.monotonic() - inicio < 5


@pytest.fixture
def saludo_eterno():
    """Servidor TCP que acepta y nunca contesta al ClientHello: el saludo TLS se queda esperando."""
    import socket
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(4)
    abiertas = []
    parar = threading.Event()

    def aceptar():
        servidor.settimeout(0.2)
        while not parar.is_set():
            try:
                abiertas.append(servidor.accept()[0])
            except OSError:
                pass

    threading.Thread(target=aceptar, daemon=True).start()
    yield servidor.getsockname()[1]
    parar.set()
    for s in abiertas:
        s.close()
    servidor.close()


def test_ataque_saludo_tls_eterno_se_corta_al_cancelar(saludo_eterno, tmp_path):
    """Tanda 2.5: el vigía también corta mientras el servidor alarga el saludo TLS (antes esperaba 15 s)."""
    inicio = time.monotonic()
    with pytest.raises(ImagenRechazada, match="Cancelada"):
        red_imagenes.bajar(f"https://imagenes.test:{saludo_eterno}/a.jpg", {}, tmp_path / "img.part",
                           parar=lambda: time.monotonic() - inicio > 0.5, permitida=lambda ip: True,
                           resolver=lambda h, p: ["127.0.0.1"])
    assert time.monotonic() - inicio < 2


def test_ataque_saludo_tls_eterno_respeta_el_plazo(saludo_eterno, tmp_path, monkeypatch):
    monkeypatch.setattr(red_imagenes, "PLAZO_TOTAL", 1)
    inicio = time.monotonic()
    with pytest.raises(ImagenRechazada):
        red_imagenes.bajar(f"https://imagenes.test:{saludo_eterno}/a.jpg", {}, tmp_path / "img.part",
                           permitida=lambda ip: True, resolver=lambda h, p: ["127.0.0.1"])
    assert time.monotonic() - inicio < 3


def test_dns_lento_respeta_el_plazo(bajar, monkeypatch):
    """M2: un DNS que no contesta no deja la descarga colgada."""
    monkeypatch.setattr(red_imagenes, "PLAZO_TOTAL", 1)
    inicio = time.monotonic()
    with pytest.raises(ImagenRechazada):
        bajar("/a.jpg", resolver=lambda h, p: time.sleep(30) or ["127.0.0.1"])
    assert time.monotonic() - inicio < 5


def test_jpeg_con_exif_grande_se_acepta(bajar):
    """M7: el SOF puede llegar después de 64 KB de EXIF o de perfil de color; sigue siendo una foto válida."""
    app1 = b"\xff\xe1" + struct.pack(">H", 65000) + b"\0" * 64998
    foto = jpeg()
    RUTAS["/exif.jpg"] = (200, {}, foto[:2] + app1 + app1 + foto[2:])
    assert bajar("/exif.jpg") == "jpg"


def test_saludo_tls_fallido_cierra_el_socket(saludo_eterno):
    """Revisión final 2.5: si el saludo falla, el socket TLS se cierra ya (antes quedaba hasta el recolector)."""
    import ssl
    conexion = red_imagenes._ConexionFija("127.0.0.1", "imagenes.test", saludo_eterno, ssl.create_default_context())
    conexion.timeout = 0.3
    with pytest.raises(OSError):
        conexion.connect()
    assert conexion.sock is None
