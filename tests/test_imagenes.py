"""Tanda 72: clasificar publicaciones, revisar imágenes por sus bytes y poner nombres seguros."""

import json
import struct
import zlib
from pathlib import Path

import pytest

from descargador import imagenes
from descargador.imagenes import ImagenRechazada, clasificar, revisar_imagen

FICHAS = Path(__file__).parent / "fichas"


def ficha(nombre: str) -> dict:
    return json.loads((FICHAS / nombre).read_text(encoding="utf-8"))


# --- cabeceras mínimas de imagen ---------------------------------------------
def png(ancho: int, alto: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)
    trozo = b"IHDR" + ihdr
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + trozo + struct.pack(">I", zlib.crc32(trozo)) + b"\0" * 32


def jpeg(ancho: int, alto: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, alto, ancho, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xda" + b"\0" * 16


def gif(ancho: int, alto: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", ancho, alto) + b"\0" * 16


def webp_vp8(ancho: int, alto: int) -> bytes:
    datos = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", ancho, alto) + b"\0" * 10
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(datos)) + b"WEBP" + b"VP8 " + struct.pack("<I", len(datos)) + datos


def webp_vp8l(ancho: int, alto: int) -> bytes:
    bits = (ancho - 1) | ((alto - 1) << 14)
    datos = b"\x2f" + struct.pack("<I", bits) + b"\0" * 10
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(datos)) + b"WEBP" + b"VP8L" + struct.pack("<I", len(datos)) + datos


def webp_vp8x(ancho: int, alto: int) -> bytes:
    datos = b"\0\0\0\0" + (ancho - 1).to_bytes(3, "little") + (alto - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(datos)) + b"WEBP" + b"VP8X" + struct.pack("<I", len(datos)) + datos


# --- clasificar ----------------------------------------------------------------
def test_clasifica_foto_instagram():
    p = clasificar(ficha("ig_foto.json"))
    assert p.tipo == "imagen"
    assert len(p.elementos) == 1
    assert p.elementos[0].imagen == "https://scontent.cdninstagram.com/FOTO1_1080.jpg"
    assert (p.fotos, p.videos) == (1, 0)


def test_clasifica_carrusel_mixto():
    p = clasificar(ficha("ig_carrusel_mixto.json"))
    assert p.tipo == "carrusel"
    assert (p.fotos, p.videos) == (2, 1)
    assert [e.indice for e in p.elementos] == [1, 2, 3]
    assert [e.tipo for e in p.elementos] == ["imagen", "video", "imagen"]
    assert p.id == "CARR1"


def test_clasifica_carrusel_real_de_videos():
    p = clasificar(ficha("ig_carrusel_videos.json"))
    assert p.tipo == "carrusel"
    assert (p.fotos, p.videos) == (0, 3)


def test_clasifica_tiktok_fotos_musica():
    p = clasificar(ficha("tiktok_fotos.json"))
    assert p.tipo == "fotos_musica"
    assert p.elementos[0].tipo == "fotos_musica"
    assert p.elementos[0].imagen == "https://p16-sign.tiktokcdn.com/portada.jpeg"


def test_clasifica_pin_de_imagen():
    p = clasificar(ficha("pinterest_pin.json"))
    assert p.tipo == "imagen"
    assert p.elementos[0].imagen == "https://i.pinimg.com/originals/a.jpg"


def test_ficha_de_video_es_video():
    assert clasificar(ficha("youtube_video.json")).tipo == "video"


def test_lista_youtube_no_es_carrusel():
    assert clasificar(ficha("youtube_lista.json")).tipo == "video"


def test_sitio_fuera_de_lista_sin_formatos_da_error():
    assert clasificar(ficha("youtube_directo_sin_empezar.json")).tipo == "sin_formatos"
    sin = {**ficha("soundcloud_audio.json"), "formats": []}
    assert clasificar(sin).tipo == "sin_formatos"


def test_audio_fuera_de_lista_sigue_siendo_video():
    assert clasificar(ficha("soundcloud_audio.json")).tipo == "video"


def test_sitio_de_lista_sin_formatos_ni_imagen_es_sin_formatos():
    assert clasificar({"id": "x", "extractor_key": "Instagram", "formats": [], "thumbnails": []}).tipo == "sin_formatos"


def test_carrusel_recorta_a_50():
    entrada = {"id": "e", "formats": [], "thumbnails": [{"url": "https://a.cdninstagram.com/x.jpg"}]}
    grande = {"_type": "playlist", "id": "G", "extractor_key": "Instagram",
              "entries": [{**entrada, "id": f"e{i}"} for i in range(5000)]}
    p = clasificar(grande)
    assert len(p.elementos) == imagenes.MAX_ELEMENTOS == 50


def test_entradas_raras_no_rompen():
    rara = {"_type": "playlist", "id": "R", "extractor_key": "Instagram",
            "entries": [None, "texto", 5, {"id": "ok", "formats": [], "thumbnails": [{"url": "https://a.b/x.jpg"}]}]}
    p = clasificar(rara)
    assert [e.id for e in p.elementos] == ["ok"]


def test_mejor_imagen_ignora_http_y_elige_mayor():
    assert imagenes.mejor_imagen(ficha("ig_foto.json")) == "https://scontent.cdninstagram.com/FOTO1_1080.jpg"
    assert imagenes.mejor_imagen({"thumbnails": [{"url": "http://a.b/x.jpg"}]}) is None
    assert imagenes.mejor_imagen({"thumbnails": "no es lista"}) is None


def test_mejor_imagen_sin_medidas_toma_la_ultima():
    sin = {"thumbnails": [{"url": "https://a.b/1.jpg"}, {"url": "https://a.b/2.jpg"}]}
    assert imagenes.mejor_imagen(sin) == "https://a.b/2.jpg"


def test_cabeceras_solo_permitidas():
    cab = clasificar(ficha("ig_foto.json")).elementos[0].cabeceras
    assert set(cab) == {"User-Agent", "Referer", "Accept"}


def test_cabeceras_con_saltos_de_linea_se_descartan():
    f = {**ficha("ig_foto.json"), "http_headers": {"Referer": "https://x\r\nCookie: a=1", "User-Agent": "ok"}}
    assert clasificar(f).elementos[0].cabeceras == {"User-Agent": "ok"}


# --- revisar bytes -------------------------------------------------------------
@pytest.mark.parametrize("cabecera, esperado", [
    (jpeg(1080, 1350), ("jpg", 1080, 1350)),
    (png(640, 480), ("png", 640, 480)),
    (gif(320, 200), ("gif", 320, 200)),
    (webp_vp8(800, 600), ("webp", 800, 600)),
    (webp_vp8l(500, 400), ("webp", 500, 400)),
    (webp_vp8x(1920, 1080), ("webp", 1920, 1080)),
])
def test_revisar_imagen_tipos(cabecera, esperado):
    assert revisar_imagen(cabecera) == esperado


@pytest.mark.parametrize("cabecera", [
    b"<!DOCTYPE html><html><body>hola</body></html>",
    b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
    b"MZ\x90\x00" + b"\0" * 60,
    b"",
    b"\xff\xd8\xff",  # JPEG cortado sin SOF
    png(100_000, 100_000),
    png(20_001, 10),
    png(13_000, 13_000),
    png(0, 10),
    jpeg(20_001, 10),
    webp_vp8x(16_000, 16_000),
])
def test_revisar_imagen_rechaza(cabecera):
    with pytest.raises(ImagenRechazada):
        revisar_imagen(cabecera)


def test_revisar_jpeg_con_segmento_que_se_sale_no_cuelga():
    malo = b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", 60000) + b"\0" * 10
    with pytest.raises(ImagenRechazada):
        revisar_imagen(malo)


# --- nombres -------------------------------------------------------------------
def test_nombre_seguro():
    n = imagenes.nombre_seguro("..\\..\\x/y:z*?\"<>|", "ab1", "jpg")
    assert n.endswith(" [ab1].jpg")
    assert not any(c in n for c in '\\/:*?"<>|')
    assert imagenes.nombre_seguro("CON", "", "") == "CON_"
    assert imagenes.nombre_seguro("nul.txt", "", "") == "nul.txt_"
    assert imagenes.nombre_seguro("a‮b\x07c​", "i", "png") == "abc [i].png"
    largo = imagenes.nombre_seguro("ñ" * 300, "i", "jpg")
    assert len(largo.split(" [i]")[0].encode("utf-8")) <= 150


def test_nombre_seguro_titulo_vacio_o_puntos():
    for titulo in ("", "...", "🎵🎵", "   "):
        n = imagenes.nombre_seguro(titulo, "", "")
        assert n and not n.endswith((".", " "))
    assert imagenes.nombre_seguro("...", "id9", "gif") == "Imagen [id9].gif"


def test_id_tramposo_tambien_se_limpia():
    n = imagenes.nombre_seguro("t", "..\\..\\evil", "jpg")
    assert "\\" not in n and "/" not in n


def test_destino_libre_no_pisa(tmp_path):
    assert imagenes.destino_libre(tmp_path, "a.jpg") == tmp_path / "a.jpg"
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert imagenes.destino_libre(tmp_path, "a.jpg") == tmp_path / "a (2).jpg"
    (tmp_path / "a (2).jpg").write_bytes(b"x")
    assert imagenes.destino_libre(tmp_path, "a.jpg") == tmp_path / "a (3).jpg"
    (tmp_path / "carpeta").mkdir()
    assert imagenes.destino_libre(tmp_path, "carpeta") == tmp_path / "carpeta (2)"


@pytest.mark.parametrize("url, esperado", [
    ("https://www.instagram.com/p/abc/", True),
    ("https://instagram.com/reel/abc", True),
    ("https://www.pinterest.es/pin/1/", True),
    ("https://pin.it/abc", True),
    ("https://www.reddit.com/r/a/comments/b/", True),
    ("https://redd.it/abc", True),
    ("https://www.tiktok.com/@a/photo/1", True),
    ("https://vm.tiktok.com/ZM/", True),
    ("https://www.youtube.com/watch?v=a", False),
    ("https://evil-instagram.com/p/a", False),
    ("https://instagram.com.evil.net/p/a", False),
    ("no es url", False),
])
def test_puede_tener_imagenes(url, esperado):
    assert imagenes.puede_tener_imagenes(url) is esperado


def test_recortar_para_ruta(tmp_path):
    """M6: el nombre se acorta para que carpeta + nombre + lo reservado quepa en LARGO_RUTA."""
    carpeta = tmp_path / ("c" * 100)
    nombre = imagenes.nombre_seguro("Ñ" * 300, "I" * 64, "jpg")
    corto = imagenes.recortar_para_ruta(carpeta, nombre, reserva=20)
    assert corto.endswith(".jpg") and len(str(carpeta / corto)) + 20 <= max(imagenes.LARGO_RUTA,
                                                                           len(str(carpeta)) + 1 + 8 + 4)
    assert imagenes.recortar_para_ruta(tmp_path, "corto.jpg") == "corto.jpg"
    sin_ext = imagenes.recortar_para_ruta(tmp_path / ("d" * 200), "Titulo largo [ID]", reserva=0)
    assert len(sin_ext) >= 8 and not sin_ext.endswith((" ", "."))
    assert imagenes.recortar_para_ruta(tmp_path / ("d" * 220), "CON_ y mas texto.jpg").split(".")[0].upper() != "CON"
