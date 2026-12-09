"""Tanda 72: ataques de punta a punta a la descarga de imágenes.

Cada prueba recorre el camino entero que haría Negi con un enlace de Instagram: un yt-dlp falso entrega la ficha
(con las direcciones de las imágenes) y el cliente de verdad (`red_imagenes.bajar`) las baja de un servidor https
local que se porta mal. Va aparte de `test_ataques.py` porque ese archivo ya pasa de las 1 000 líneas.
"""

import json
import sys
import threading
from pathlib import Path

import pytest

from descargador import motor, red_imagenes
from test_publicaciones import FALSO
from test_red_imagenes import OPENSSL, RUTAS, Manejador, jpeg, png, servidor  # noqa: F401 - servidor es fixture

pytestmark = pytest.mark.skipif(OPENSSL is None, reason="hace falta openssl para el certificado de prueba")

IG = "https://www.instagram.com/p/ATAQUE/"
_bajar_real = red_imagenes.bajar


@pytest.fixture
def negi(servidor, monkeypatch, tmp_path):  # noqa: F811 - usa la fixture importada
    """Negi con yt-dlp falso y el cliente real apuntando al servidor hostil («imagenes.test» → 127.0.0.1)."""
    puerto, contexto = servidor
    RUTAS.clear()
    Manejador.vistas.clear()
    llamadas = tmp_path / "llamadas.txt"
    llamadas.touch()
    monkeypatch.setenv("NEGI_LLAMADAS", str(llamadas))
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", FALSO, *args])
    estado = {"permitida": lambda ip: True}

    def bajar_contra_el_servidor(url, cabeceras, destino, **kw):
        return _bajar_real(url, cabeceras, destino, contexto=contexto, permitida=estado["permitida"],
                           resolver=lambda h, p: ["127.0.0.1"], **kw)

    monkeypatch.setattr(red_imagenes, "bajar", bajar_contra_el_servidor)
    carpeta = tmp_path / "Descargas"
    carpeta.mkdir()

    class N:
        pass

    n = N()
    n.carpeta, n.estado = carpeta, estado
    n.url = lambda ruta, host="imagenes.test": f"https://{host}:{puerto}{ruta}"

    def foto(ruta, titulo="Post by teto_fan", ident="F1"):
        return {"id": ident, "title": titulo, "extractor_key": "Instagram", "formats": [],
                "thumbnails": [{"url": n.url(ruta), "width": 1080, "height": 1080}]}

    def carrusel(rutas, titulo="Post by teto_fan"):
        entradas = [{"id": f"E{i}", "title": "x", "formats": [],
                     "thumbnails": [{"url": n.url(r), "width": 1080, "height": 1080}]}
                    for i, r in enumerate(rutas, start=1)]
        return {"_type": "playlist", "id": "CARR", "title": titulo, "extractor_key": "Instagram",
                "entries": entradas}

    def descargar(ficha, modo="imagen", timeout=60):
        ruta = tmp_path / "ficha.json"
        ruta.write_text(json.dumps(ficha), encoding="utf-8")
        monkeypatch.setenv("NEGI_FICHA", str(ruta))
        eventos, fin = [], threading.Event()

        def al(ev):
            eventos.append(ev)
            if ev["tipo"] in ("listo", "error", "cancelado"):
                fin.set()

        d = motor.Descarga(IG, modo, str(carpeta), al)
        d.iniciar()
        assert fin.wait(timeout)
        return eventos[-1]

    def guardados():
        return sorted(str(p.relative_to(carpeta)) for p in carpeta.rglob("*") if p.is_file())

    n.foto, n.carrusel, n.descargar, n.guardados = foto, carrusel, descargar, guardados
    return n


def _sin_rastro(n):
    """Tras un ataque no queda nada en Descargas: ni archivo, ni .part, ni subcarpeta vacía."""
    assert list(n.carpeta.iterdir()) == []


def test_ataque_bomba_de_descompresion(negi):
    RUTAS["/bomba.jpg"] = (200, {"Content-Type": "image/png"}, png(100_000, 100_000))
    fin = negi.descargar(negi.foto("/bomba.jpg"))
    assert fin["tipo"] == "error"
    _sin_rastro(negi)


def test_ataque_2_gb_sin_tamano_se_corta_en_el_tope(negi):
    enviados = {"bytes": 0}

    def sin_fin():
        yield jpeg()
        trozo = b"\0" * 65536
        while enviados["bytes"] < 2 * 2**30:
            enviados["bytes"] += len(trozo)
            yield trozo

    RUTAS["/enorme.jpg"] = (200, {"Content-Type": "image/jpeg"}, sin_fin)
    fin = negi.descargar(negi.foto("/enorme.jpg"))
    assert fin["tipo"] == "error"
    assert enviados["bytes"] < red_imagenes.MAX_IMAGEN + 16 * 2**20  # no se tragó los 2 GB
    _sin_rastro(negi)


@pytest.mark.parametrize("cuerpo, tipo", [
    (b"<!doctype html><script>alert(1)</script>", "image/jpeg"),             # .jpg que es HTML
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/svg+xml"),
    (b"MZ\x90\x00" + b"\0" * 400, "image/jpeg"),                              # EXE con MIME de imagen
])
def test_ataque_tipo_falso_no_se_guarda(negi, cuerpo, tipo):
    RUTAS["/x.jpg"] = (200, {"Content-Type": tipo}, cuerpo)
    fin = negi.descargar(negi.foto("/x.jpg"))
    assert fin["tipo"] == "error"
    _sin_rastro(negi)


def test_ataque_gzip_rechazado(negi):
    RUTAS["/g.jpg"] = (200, {"Content-Type": "image/jpeg", "Content-Encoding": "gzip"}, jpeg())
    assert negi.descargar(negi.foto("/g.jpg"))["tipo"] == "error"
    _sin_rastro(negi)


@pytest.mark.parametrize("destino", ["http://imagenes.test/a.jpg", "https://127.0.0.1/a.jpg",
                                     "https://otro.test/a.jpg"])
def test_ataque_redireccion_fuera(negi, destino):
    RUTAS["/r.jpg"] = (302, {"Location": destino, "Content-Length": "0"}, b"")
    assert negi.descargar(negi.foto("/r.jpg"))["tipo"] == "error"
    assert [v[0] for v in Manejador.vistas] == ["/r.jpg"]  # no fue a ningún otro sitio
    _sin_rastro(negi)


def test_ataque_imagen_en_la_red_local_ni_se_pide(negi):
    """Con la regla real (solo direcciones públicas), un host que resuelve a 127.0.0.1 no recibe ni una petición."""
    negi.estado["permitida"] = red_imagenes.es_publica
    RUTAS["/local.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    assert negi.descargar(negi.foto("/local.jpg"))["tipo"] == "error"
    assert Manejador.vistas == []
    _sin_rastro(negi)


@pytest.mark.parametrize("titulo, ident", [
    ("..\\..\\..\\Windows\\System32\\evil", "..\\x"),
    ("CON", "NUL"),
    ("foto‮gpj.exe", "id​‮"),
    ("a/b:c*d?e\"f<g>h|i", "j/k"),
    ("", ""),
])
def test_ataque_nombres_tramposos_quedan_dentro_y_limpios(negi, titulo, ident):
    RUTAS["/ok.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    fin = negi.descargar(negi.foto("/ok.jpg", titulo=titulo, ident=ident))
    assert fin["tipo"] == "listo"
    archivos = list(negi.carpeta.iterdir())
    assert len(archivos) == 1 and archivos[0].is_file() and archivos[0].parent == negi.carpeta
    nombre = archivos[0].name
    assert nombre.endswith(".jpg") and "‮" not in nombre and "​" not in nombre
    assert Path(nombre).stem.split(".")[0].upper() not in ("CON", "NUL", "PRN", "AUX")


def test_ataque_carrusel_de_5000_baja_solo_50(negi):
    RUTAS["/c.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    fin = negi.descargar(negi.carrusel(["/c.jpg"] * 5000), timeout=120)
    assert fin["tipo"] == "listo" and fin["fotos"] == 50
    assert len(Manejador.vistas) == 50
    assert len(negi.guardados()) == 50


def test_ataque_una_mala_en_el_carrusel_no_tira_las_buenas(negi):
    RUTAS["/buena.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    RUTAS["/mala.jpg"] = (200, {"Content-Type": "image/jpeg"}, b"<html>")
    fin = negi.descargar(negi.carrusel(["/buena.jpg", "/mala.jpg", "/buena.jpg"]))
    assert fin["tipo"] == "listo" and fin["incompleta"] and fin["fotos"] == 2
    assert all(n.endswith(".jpg") for n in negi.guardados()) and len(negi.guardados()) == 2
    assert not any(n.endswith(".part") for n in negi.guardados())


@pytest.mark.parametrize("ruta", ["/a.jpg\r\nX-Inyectada: 1", "/a.jpg HTTP/1.1\r\nHost: otro"])
def test_ataque_salto_de_linea_en_la_direccion(negi, ruta):
    RUTAS["/a.jpg"] = (200, {"Content-Type": "image/jpeg"}, jpeg())
    assert negi.descargar(negi.foto(ruta))["tipo"] == "error"
    assert all("X-Inyectada" not in str(v) for v in Manejador.vistas)
    _sin_rastro(negi)


def test_ataque_direccion_con_usuario_no_engana(negi):
    """«https://imagenes.test@127.0.0.1/…» va en realidad a 127.0.0.1: con la regla real no se pide."""
    negi.estado["permitida"] = red_imagenes.es_publica
    ficha = negi.foto("/a.jpg")
    ficha["thumbnails"][0]["url"] = ficha["thumbnails"][0]["url"].replace("https://", "https://cdn.instagram.com@")
    assert negi.descargar(ficha)["tipo"] == "error"
    assert Manejador.vistas == []
    _sin_rastro(negi)
