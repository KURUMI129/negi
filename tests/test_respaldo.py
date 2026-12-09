"""Tanda 72.1: gallery-dl como respaldo de fotos (módulo puro: sitios, argumentos fijos, ficha -j e imágenes)."""

import json
from pathlib import Path

import pytest

from descargador import respaldo
from descargador.respaldo import FichaRespaldo, argumentos, elegir_imagenes, leer_ficha, usa_respaldo
from test_imagenes import jpeg, webp_vp8

FICHAS = Path(__file__).parent / "fichas"
PROHIBIDAS = {"--cookies", "--cookies-from-browser", "--filter", "--exec", "-o", "--option", "-U", "--update",
              "--config", "-c", "--write-log", "--Print"}


@pytest.mark.parametrize("url", ["https://x.com/a/status/1", "https://mobile.twitter.com/a/status/1",
                                 "https://www.tiktok.com/@a/photo/7",
                                 "https://X.COM./a/status/1"])
def test_usa_respaldo_sitios(url):
    assert usa_respaldo(url)


@pytest.mark.parametrize("url", ["https://x.com.evil.net/a", "https://notx.com/a", "https://youtube.com/watch?v=1",
                                 "no es url", "", "https://[::1/a", "https://instagram.com/p/1"])
def test_usa_respaldo_fuera_de_la_lista(url):
    assert not usa_respaldo(url)


def test_argumentos_fijos(tmp_path):
    url = "https://x.com/a/status/1"
    assert argumentos(url, tmp_path, ficha=False) == [
        "--config-ignore", "--no-postprocessors", "--no-input", "--no-colors", "--no-mtime",
        "--http-timeout", "15", "--filesize-max", "50M", "--range", "1-50",
        "--cache-file", str(tmp_path / "gdl-cache.sqlite3"),
        "-D", str(tmp_path / "gdl"), "-f", "{num:>02}.{extension}", "--", url]


def test_argumentos_ficha(tmp_path):
    args = argumentos("https://x.com/a/status/1", tmp_path, ficha=True)
    assert "-j" in args and "-D" not in args and "-f" not in args
    assert args[args.index("--cache-file") + 1] == str(tmp_path / "gdl-cache.sqlite3")
    assert args[-2:] == ["--", "https://x.com/a/status/1"]


@pytest.mark.parametrize("ficha", [False, True])
def test_argumentos_sin_opciones_prohibidas(tmp_path, ficha):
    args = argumentos("https://x.com/a/status/1", tmp_path, ficha=ficha)
    assert not PROHIBIDAS & set(args[:args.index("--")])


def test_argumentos_url_con_guion(tmp_path):
    malo = "-o exec.command=calc"
    args = argumentos(malo, tmp_path, ficha=False)
    assert args[-2:] == ["--", malo] and args.count(malo) == 1


def test_argumentos_ruta_con_espacios_y_acentos(tmp_path):
    temporal = tmp_path / "Mis Imágenes"
    args = argumentos("https://x.com/a/status/1", temporal, ficha=False)
    assert args[args.index("-D") + 1] == str(temporal / "gdl")


def test_leer_ficha_tuit():
    salida = (FICHAS / "gdl-tuit.json").read_text(encoding="utf-8")
    assert leer_ficha(salida) == FichaRespaldo("hola", "99", 2, "https://pbs.twimg.com/media/AAA.jpg?name=orig")


def test_leer_ficha_tiktok_usa_desc_e_id():
    salida = json.dumps([[3, "https://p16.tiktokcdn.com/1.jpeg", {"desc": "fotos", "id": "754", "extension": "jpeg"}]])
    assert leer_ficha(salida) == FichaRespaldo("fotos", "754", 1, "https://p16.tiktokcdn.com/1.jpeg")


def test_leer_ficha_sin_titulo():
    salida = json.dumps([[3, "https://cdn.bsky.app/a.webp", {"post_id": "3k", "extension": "webp"}]])
    assert leer_ficha(salida) == FichaRespaldo("", "3k", 1, "https://cdn.bsky.app/a.webp")


@pytest.mark.parametrize("salida", ["", "{}", "[[3]]", "[" * 10000, "no json",
                                    json.dumps([[3, "u", {"extension": "mp4"}]]),
                                    json.dumps([[3, 5, {"extension": "jpg"}]]),
                                    json.dumps([[3, "u", "no es dict"]]),
                                    json.dumps([[9, "u", {"extension": "jpg"}], "basura", None])])
def test_ficha_respaldo_malformada(salida):
    assert leer_ficha(salida) is None


def test_leer_ficha_texto_raro_no_rompe():
    salida = json.dumps([[3, "https://a/1.jpg", {"content": ["no", "texto"], "tweet_id": {"x": 1},
                                                 "extension": "jpg"}]])
    assert leer_ficha(salida) == FichaRespaldo("", "", 1, "https://a/1.jpg")


def test_leer_ficha_tope():
    salida = json.dumps([[3, f"https://a/{i}.jpg", {"extension": "jpg"}] for i in range(80)])
    assert leer_ficha(salida).fotos == respaldo.MAX_ELEMENTOS == 50


def test_elegir_imagenes(tmp_path):
    carpeta = tmp_path / "Mis Imágenes"
    carpeta.mkdir()
    (carpeta / "01.jpg").write_bytes(jpeg(100, 80))
    (carpeta / "02.mp4").write_bytes(b"\0\0\0\x18ftypmp42" + b"\0" * 64)
    (carpeta / "03.png").write_bytes(b"<html><script>alert(1)</script></html>")
    (carpeta / "04.webp").write_bytes(webp_vp8(50, 40))
    (carpeta / "05.jpg").mkdir()
    (carpeta / "05.jpg" / "06.jpg").write_bytes(jpeg(10, 10))
    assert elegir_imagenes(carpeta) == [(carpeta / "01.jpg", "jpg"), (carpeta / "04.webp", "webp")]


def test_elegir_imagenes_tope(tmp_path):
    for i in range(80):
        (tmp_path / f"{i:03}.jpg").write_bytes(jpeg(10, 10))
    assert len(elegir_imagenes(tmp_path)) == 50


def test_elegir_imagenes_sin_carpeta(tmp_path):
    assert elegir_imagenes(tmp_path / "no-existe") == []


# --- revisión final de la 72.1 ----------------------------------------------------------
@pytest.mark.parametrize("url", ["https://x.com/a/status/1/photo/1", "https://twitter.com/i/web/status/1",
                                 "https://www.tiktok.com/@a/video/7", "https://vt.tiktok.com/ZSabc12/",
                                 "https://www.tiktok.com/t/ZTabc/"])
def test_usa_respaldo_enlaces_de_una_publicacion(url):
    assert usa_respaldo(url)


@pytest.mark.parametrize("url", ["https://x.com/nasa", "https://x.com/nasa/media", "https://x.com/search?q=gato",
                                 "https://x.com/i/status/abc", "https://www.tiktok.com/@a",
                                 "https://bsky.app/profile/a", "https://bsky.app/profile/a/post/b/likes"])
def test_usa_respaldo_no_con_perfiles_ni_busquedas(url):
    """Un perfil bajaría hasta 50 fotos de tuits distintos y sus nombres {num} chocarían entre sí."""
    assert not usa_respaldo(url)


def test_elegir_imagenes_ignora_partes_a_medio_bajar(tmp_path):
    """gallery-dl baja a «NN.ext.part» y renombra al terminar: un corte deja la parte con cabecera buena."""
    (tmp_path / "01.jpg").write_bytes(jpeg(10, 10))
    (tmp_path / "02.jpg.part").write_bytes(jpeg(10, 10))
    (tmp_path / "foto.jpg").write_bytes(jpeg(10, 10))
    assert elegir_imagenes(tmp_path) == [(tmp_path / "01.jpg", "jpg")]


@pytest.mark.parametrize("url", ["https://bsky.app/profile/a.bsky.social/post/3k", "https://bsky.app/profile/a/post/b"])
def test_usa_respaldo_no_con_bluesky(url):
    """gallery-dl baja las fotos de Bluesky del servidor que declara el autor (su documento DID), sin validarlo:
    podría ser una IP de la red local. Hasta bajarlas con el cliente blindado de Negi, Bluesky no usa el respaldo."""
    assert not usa_respaldo(url)


@pytest.mark.parametrize("url", ["r://x.com/a/status/1", "ftp://x.com/a/status/1", "file://x.com/a/status/1",
                                 "//x.com/a/status/1", "x.com/a/status/1"])
def test_usa_respaldo_solo_http(url):
    """«r://» activa el extractor recursivo de gallery-dl, que sigue cualquier enlace de la página."""
    assert not usa_respaldo(url)
