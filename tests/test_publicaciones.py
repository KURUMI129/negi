"""Tanda 72: la descarga de fotos, carruseles y fotos con música (motor + cola), con un yt-dlp falso.

El yt-dlp falso es un script de Python: con -J imprime la ficha de NEGI_FICHA; si no, crea un archivo por cada
elemento pedido y lo anuncia con «FIN ruta». Cada llamada queda anotada en NEGI_LLAMADAS.
"""

import json
import sys
import threading
from pathlib import Path

import pytest

from descargador import motor, red_imagenes
from descargador.imagenes import ImagenRechazada

FICHAS = Path(__file__).parent / "fichas"
IG = "https://www.instagram.com/p/CARR1/"

FALSO = r"""
import json, os, sys
a = sys.argv[1:]
with open(os.environ["NEGI_LLAMADAS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(a) + "\n")
if "-J" in a:
    print(open(os.environ["NEGI_FICHA"], encoding="utf-8").read())
    sys.exit(int(os.environ.get("NEGI_J_CODIGO", "0")))
carpeta = a[a.index("-P") + 1]
ext = "mp3" if "-x" in a else "mp4"
if "--playlist-items" in a and "--yes-playlist" in a:
    for i in a[a.index("--playlist-items") + 1].split(","):
        ruta = os.path.join(carpeta, f"{int(i):02d} [v{i}].{ext}")
        open(ruta, "wb").write(b"x")
        print("FIN " + ruta)
else:
    ruta = os.path.join(carpeta, f"Titulo [id].{ext}")
    open(ruta, "wb").write(b"x")
    print("FIN " + ruta)
"""


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    llamadas = tmp_path / "llamadas.txt"
    llamadas.touch()
    monkeypatch.setenv("NEGI_LLAMADAS", str(llamadas))
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", FALSO, *args])
    bajadas: list[str] = []

    def bajar_falso(url, cabeceras, destino, **kw):
        if kw.get("parar", lambda: False)():
            raise ImagenRechazada("Cancelada")
        if "falla" in url:
            raise ImagenRechazada("no es imagen")
        bajadas.append(url)
        Path(destino).write_bytes(b"\xff\xd8\xff")
        return "jpg"

    monkeypatch.setattr(red_imagenes, "bajar", bajar_falso)
    carpeta = tmp_path / "Descargas"
    carpeta.mkdir()

    class E:
        pass

    e = E()
    e.carpeta, e.bajadas = carpeta, bajadas

    def usar_ficha(nombre=None, datos=None):
        ruta = tmp_path / "ficha.json"
        ruta.write_text(json.dumps(datos) if datos is not None else (FICHAS / nombre).read_text(encoding="utf-8"),
                        encoding="utf-8")
        monkeypatch.setenv("NEGI_FICHA", str(ruta))

    def llamadas_hechas():
        return [json.loads(x) for x in llamadas.read_text(encoding="utf-8").splitlines()]

    def descargar(url, modo, timeout=20, **kw):
        eventos, fin = [], threading.Event()

        def al(ev):
            eventos.append(ev)
            if ev["tipo"] in ("listo", "error", "cancelado"):
                fin.set()

        d = motor.Descarga(url, modo, str(e.carpeta), al, **kw)
        e.descarga = d
        d.iniciar()
        assert fin.wait(timeout)
        return eventos

    e.usar_ficha, e.llamadas, e.descargar = usar_ficha, llamadas_hechas, descargar
    return e


def test_video_normal_no_pide_ficha(entorno):
    entorno.usar_ficha("youtube_video.json")
    eventos = entorno.descargar("https://www.youtube.com/watch?v=KwniaGoYz8E", "mp4")
    assert eventos[-1]["tipo"] == "listo"
    assert not any("-J" in a for a in entorno.llamadas())
    assert entorno.bajadas == []


def test_ficha_de_video_sigue_camino_de_hoy(entorno):
    tiktok_video = {"id": "1", "title": "baile", "extractor_key": "TikTok",
                    "formats": [{"format_id": "h264", "vcodec": "h264", "acodec": "aac"}]}
    entorno.usar_ficha(datos=tiktok_video)
    eventos = entorno.descargar("https://www.tiktok.com/@a/video/1", "mp4")
    assert eventos[-1]["tipo"] == "listo"
    descarga = [a for a in entorno.llamadas() if "-J" not in a][0]
    assert "--no-playlist" in descarga and "%(title).150B [%(id)s].%(ext)s" in descarga


def test_si_la_ficha_falla_se_intenta_como_siempre(entorno, monkeypatch):
    entorno.usar_ficha(datos={"roto": True})
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    eventos = entorno.descargar("https://www.instagram.com/reel/x/", "mp4")
    assert eventos[-1]["tipo"] == "listo"  # el yt-dlp falso baja igual: Negi no se rindió por la ficha


def test_foto_sola_guarda_jpg_en_carpeta(entorno):
    entorno.usar_ficha("ig_foto.json")
    eventos = entorno.descargar("https://www.instagram.com/p/FOTO1/", "imagen")
    listo = eventos[-1]
    assert listo["tipo"] == "listo"
    assert Path(listo["archivo"]) == entorno.carpeta / "Post by teto_fan [FOTO1].jpg"
    assert Path(listo["archivo"]).read_bytes() == b"\xff\xd8\xff"
    assert (listo["fotos"], listo["videos"], listo["incompleta"]) == (1, 0, False)
    assert entorno.bajadas == ["https://scontent.cdninstagram.com/FOTO1_1080.jpg"]
    assert [a for a in entorno.llamadas() if "-J" not in a] == []  # sin video: yt-dlp solo dio la ficha


def test_la_ficha_se_pide_acotada_y_sin_config(entorno):
    entorno.usar_ficha("ig_foto.json")
    entorno.descargar("https://www.instagram.com/p/FOTO1/", "imagen")
    ficha = [a for a in entorno.llamadas() if "-J" in a][0]
    assert "--ignore-no-formats-error" in ficha
    assert ficha[ficha.index("--playlist-items") + 1] == "1:50"
    assert ficha[-2:] == ["--", "https://www.instagram.com/p/FOTO1/"]


def test_foto_no_pisa_la_que_ya_existe(entorno):
    entorno.usar_ficha("ig_foto.json")
    (entorno.carpeta / "Post by teto_fan [FOTO1].jpg").write_bytes(b"vieja")
    listo = entorno.descargar("https://www.instagram.com/p/FOTO1/", "imagen")[-1]
    assert Path(listo["archivo"]).name == "Post by teto_fan [FOTO1] (2).jpg"
    assert (entorno.carpeta / "Post by teto_fan [FOTO1].jpg").read_bytes() == b"vieja"


def test_carrusel_crea_subcarpeta_y_numera(entorno):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    listo = entorno.descargar(IG, "imagen")[-1]
    sub = entorno.carpeta / "Post by teto_fan [CARR1]"
    assert sorted(p.name for p in sub.iterdir()) == ["01 [E1].jpg", "03 [E3].jpg"]
    assert Path(listo["archivo"]).parent == sub
    assert (listo["fotos"], listo["videos"], listo["cantidad"]) == (2, 0, 2)
    assert [a for a in entorno.llamadas() if "-J" not in a] == []  # modo Imagen: el video no se baja


def test_carrusel_mixto_modo_mp4_baja_fotos_y_videos(entorno):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    listo = entorno.descargar(IG, "mp4")[-1]
    sub = entorno.carpeta / "Post by teto_fan [CARR1]"
    assert sorted(p.name for p in sub.iterdir()) == ["01 [E1].jpg", "02 [v2].mp4", "03 [E3].jpg"]
    video = [a for a in entorno.llamadas() if "-J" not in a][0]
    assert video[video.index("--playlist-items") + 1] == "2"
    assert video[video.index("-P") + 1] == str(sub)
    assert "--ignore-config" not in video  # lo pone _comando (aquí sustituido); ver test_motor
    assert (listo["fotos"], listo["videos"], listo["incompleta"]) == (2, 1, False)


def test_carrusel_solo_de_videos_en_subcarpeta(entorno):
    entorno.usar_ficha("ig_carrusel_videos.json")
    listo = entorno.descargar(IG, "max")[-1]
    sub = entorno.carpeta / "Post by instagram [BQ0eAlwhDrw]"
    assert len(list(sub.iterdir())) == 3 and listo["videos"] == 3


def test_carrusel_solo_videos_en_modo_imagen_es_error(entorno):
    entorno.usar_ficha("ig_carrusel_videos.json")
    ultimo = entorno.descargar(IG, "imagen")[-1]
    assert ultimo["tipo"] == "error" and "foto" in ultimo["texto"].lower()
    assert not (entorno.carpeta / "Post by instagram [BQ0eAlwhDrw]").exists()


def test_fotos_musica_modo_imagen_guarda_solo_la_imagen(entorno):
    """Pedido de la usuaria: «Imagen» guarda la pura imagen, sin el audio (la música va con «Solo audio»)."""
    entorno.usar_ficha("tiktok_fotos.json")
    listo = entorno.descargar("https://www.tiktok.com/@a/photo/7253412088251534594", "imagen")[-1]
    nombres = sorted(p.name for p in entorno.carpeta.iterdir() if not p.name.startswith(".negi"))
    assert nombres == ["fotitos [7253412088251534594].jpg"]
    assert [a for a in entorno.llamadas() if "-J" not in a] == []  # yt-dlp no baja ninguna música
    assert listo["tipo"] == "listo" and listo["cantidad"] == 1 and listo["fotos"] == 1


def test_modo_mp3_no_baja_imagenes(entorno):
    entorno.usar_ficha("tiktok_fotos.json")
    listo = entorno.descargar("https://www.tiktok.com/@a/photo/7253412088251534594", "mp3")[-1]
    assert entorno.bajadas == []
    assert Path(listo["archivo"]).suffix == ".mp3"


def test_una_imagen_falla_listo_incompleta(entorno):
    ficha = json.loads((FICHAS / "ig_carrusel_mixto.json").read_text(encoding="utf-8"))
    ficha["entries"][0]["thumbnails"][0]["url"] = "https://scontent.cdninstagram.com/falla.jpg"
    entorno.usar_ficha(datos=ficha)
    listo = entorno.descargar(IG, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["incompleta"] is True and listo["fotos"] == 1


def test_todas_fallan_es_error(entorno):
    ficha = json.loads((FICHAS / "ig_foto.json").read_text(encoding="utf-8"))
    for t in ficha["thumbnails"]:
        t["url"] = t["url"].replace("FOTO1", "falla")
    entorno.usar_ficha(datos=ficha)
    ultimo = entorno.descargar("https://www.instagram.com/p/FOTO1/", "imagen")[-1]
    assert ultimo["tipo"] == "error"
    assert [p for p in entorno.carpeta.iterdir() if not p.name.startswith(".negi")] == []


def test_cancelar_carrusel_limpia(entorno, monkeypatch):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    original = red_imagenes.bajar

    def cancela_en_la_segunda(url, cabeceras, destino, **kw):
        if "E3" in url:
            entorno.descarga.cancelar()
        return original(url, cabeceras, destino, **kw)

    monkeypatch.setattr(red_imagenes, "bajar", cancela_en_la_segunda)
    ultimo = entorno.descargar(IG, "imagen")[-1]
    assert ultimo["tipo"] == "cancelado"
    assert [p.name for p in entorno.carpeta.iterdir()] == ["Post by teto_fan [CARR1]"]
    assert [p.name for p in (entorno.carpeta / "Post by teto_fan [CARR1]").iterdir()] == ["01 [E1].jpg"]


def test_cancelar_sin_nada_guardado_no_deja_subcarpeta(entorno, monkeypatch):
    entorno.usar_ficha("ig_carrusel_mixto.json")

    def cancela(url, cabeceras, destino, **kw):
        entorno.descarga.cancelar()
        raise ImagenRechazada("Cancelada")

    monkeypatch.setattr(red_imagenes, "bajar", cancela)
    assert entorno.descargar(IG, "imagen")[-1]["tipo"] == "cancelado"
    assert list(entorno.carpeta.iterdir()) == []


def test_imagenes_respetan_margen_disco(entorno, monkeypatch):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    monkeypatch.setattr(motor, "_espacio_libre", lambda carpeta: motor.MARGEN_DISCO)
    ultimo = entorno.descargar(IG, "imagen")[-1]
    assert ultimo["tipo"] == "error" and ultimo["texto"] == motor.MOTIVOS_PARADA["disco"]
    assert entorno.bajadas == []


def test_progreso_de_imagenes(entorno):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    eventos = entorno.descargar(IG, "imagen")
    progresos = [e["pct"] for e in eventos if e["tipo"] == "progreso"]
    assert progresos == [50.0, 100.0]


def test_vista_previa_resume_tipo_fotos_videos():
    ficha = json.loads((FICHAS / "ig_carrusel_mixto.json").read_text(encoding="utf-8"))
    r = motor.resumen_info(ficha)
    assert (r["tipo"], r["fotos"], r["videos"], r["es_lista"], r["cantidad"]) == ("carrusel", 2, 1, False, 3)
    assert r["miniatura"] == "https://scontent.cdninstagram.com/E1_1080.jpg"
    assert motor.resumen_info(json.loads((FICHAS / "youtube_video.json").read_text(encoding="utf-8")))["tipo"] == "video"


def test_vista_previa_solo_ignora_formatos_en_sitios_de_imagen(monkeypatch):
    pedidas = []

    def ejecutar(args, timeout):
        pedidas.append(args)
        return motor.subprocess.CompletedProcess(args, 0, (FICHAS / "ig_foto.json").read_bytes(), b"")

    monkeypatch.setattr(motor, "_ejecutar", ejecutar)
    assert motor.vista_previa("https://www.instagram.com/p/FOTO1/")["tipo"] == "imagen"
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: pedidas.append(a) or motor.subprocess.CompletedProcess(
        a, 0, (FICHAS / "youtube_video.json").read_bytes(), b""))
    motor.vista_previa("https://www.youtube.com/watch?v=KwniaGoYz8E")
    assert "--ignore-no-formats-error" in pedidas[0]
    assert "--ignore-no-formats-error" not in pedidas[1]


def test_vista_previa_sitio_de_imagen_sin_nada_que_guardar(monkeypatch):
    vacia = json.dumps({"id": "x", "title": "t", "extractor_key": "Instagram", "formats": []}).encode()
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: motor.subprocess.CompletedProcess(a, 0, vacia, b""))
    with pytest.raises(motor.ErrorDescarga):
        motor.vista_previa("https://www.instagram.com/p/x/")


# --- Revisión ecc:python-review (tanda 72): el modo Imagen siempre termina ----------------
def _sin_descarga(entorno):
    return [a for a in entorno.llamadas() if "-J" not in a] == []


def test_modo_imagen_en_youtube_da_error_claro_sin_bajar_nada(entorno):
    """H1: «Imagen» con un enlace sin fotos no cae en yt-dlp (KeyError) ni deja la interfaz colgada."""
    fin = entorno.descargar("https://www.youtube.com/watch?v=abc", "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.SIN_IMAGEN}
    assert _sin_descarga(entorno)


def test_modo_imagen_con_ficha_de_video_da_error_claro(entorno):
    entorno.usar_ficha(datos={"id": "V", "title": "v", "extractor_key": "Instagram",
                              "formats": [{"vcodec": "avc1"}], "thumbnails": []})
    fin = entorno.descargar(IG, "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.SIN_IMAGEN}
    assert _sin_descarga(entorno)


def test_modo_imagen_si_la_ficha_falla_da_error_claro(entorno, monkeypatch):
    entorno.usar_ficha("ig_foto.json")
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    fin = entorno.descargar(IG, "imagen")[-1]
    assert fin["tipo"] == "error"
    assert _sin_descarga(entorno)


def test_modo_imagen_en_lista_da_error_claro(entorno):
    fin = entorno.descargar(IG, "imagen", lista=True)[-1]
    assert fin == {"tipo": "error", "texto": motor.SIN_IMAGEN}


def test_ficha_json_muy_anidada_no_tumba_el_hilo(entorno, monkeypatch, tmp_path):
    """M4: json.loads lanza RecursionError con miles de niveles; no es OSError ni ValueError."""
    ruta = tmp_path / "honda.json"
    ruta.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    monkeypatch.setenv("NEGI_FICHA", str(ruta))
    fin = entorno.descargar(IG, "imagen")[-1]
    assert fin["tipo"] == "error"


def test_un_fallo_inesperado_igual_avisa_a_la_interfaz(entorno, monkeypatch):
    """H1: cualquier excepción en el hilo termina en un evento de error, no en silencio."""
    def revienta(self):
        raise RuntimeError("inesperado")

    monkeypatch.setattr(motor.Descarga, "_pedir_publicacion", revienta)
    fin = entorno.descargar(IG, "max")[-1]
    assert fin["tipo"] == "error"


def test_carpeta_y_titulo_largos_no_pasan_de_260_caracteres(entorno, monkeypatch):
    """M6: Descargas con una ruta larga + título largo no deben dar rutas que Windows no acepta."""
    profunda = entorno.carpeta / ("x" * 30) / ("y" * 30)
    profunda.mkdir(parents=True)
    entorno.carpeta = profunda
    titulo = "Ñ" * 300
    entorno.usar_ficha(datos={"_type": "playlist", "id": "C" * 80, "title": titulo, "extractor_key": "Instagram",
                              "entries": [{"id": "E" * 80, "formats": [],
                                           "thumbnails": [{"url": f"https://cdn/{i}.jpg"}]} for i in range(2)]})
    fin = entorno.descargar(IG, "imagen")[-1]
    assert fin["tipo"] == "listo"
    rutas = [p for p in profunda.rglob("*") if p.is_file()]
    assert len(rutas) == 2
    assert all(len(str(p)) < 250 for p in rutas), max(len(str(p)) for p in rutas)


# --- Revision de seguridad de la tanda 72 ---

def test_publicacion_enorme_se_corta_en_su_tope_total(entorno, monkeypatch):
    # M1: ademas del tope de cada foto, uno por publicacion (50 x 40 MB serian 2 GB).
    entorno.usar_ficha("ig_carrusel_mixto.json")
    monkeypatch.setattr(motor, "TOPE_PUBLICACION", 3)  # cada foto falsa pesa 3 bytes
    listo = entorno.descargar(IG, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1 and listo["incompleta"] is True
    assert len(entorno.bajadas) == 1


def test_publicacion_lenta_se_corta_en_su_plazo_total(entorno, monkeypatch):
    entorno.usar_ficha("ig_carrusel_mixto.json")
    monkeypatch.setattr(motor, "PLAZO_PUBLICACION", 0)
    assert entorno.descargar(IG, "imagen")[-1]["tipo"] == "error"
    assert entorno.bajadas == []


def test_plantilla_del_carrusel_acota_el_id():
    # L3: un id hostil de miles de caracteres romperia la ruta (Android ya usa %(id).64B).
    assert "%(id).64B" in motor.PLANTILLA_CARRUSEL


def test_un_fallo_inesperado_no_deja_el_enlace_en_el_registro(entorno, monkeypatch, caplog):
    """Tanda 2.5 (privacidad): registro.py promete no guardar enlaces; del fallo queda solo el servidor."""
    def revienta(self):
        raise RuntimeError("inesperado")

    monkeypatch.setattr(motor.Descarga, "_pedir_publicacion", revienta)
    with caplog.at_level("ERROR"):
        entorno.descargar(IG, "max")
    texto = caplog.text
    assert "Falló la descarga" in texto and "instagram.com" in texto
    ruta = IG.split("instagram.com", 1)[1]
    assert ruta.strip("/") and ruta not in texto
