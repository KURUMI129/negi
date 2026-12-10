"""Tanda 72.1: el respaldo con gallery-dl dentro del motor (vista previa y descarga), con un gallery-dl falso.

El gallery-dl falso es un script de Python: imprime NEGI_GDL_FICHA y sale con NEGI_GDL_J_CODIGO (Negi solo le pide
«-j»; las fotos las baja red_imagenes, que aquí es el falso de test_publicaciones). Con NEGI_GDL_COLGAR se queda
esperando para siempre. Cada llamada queda en NEGI_GDL_LLAMADAS.
"""

import http.server
import json
import os
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from descargador import motor, red_imagenes
from test_imagenes import jpeg
from test_publicaciones import FICHAS, entorno  # noqa: F401 - el yt-dlp falso de la tanda 72

TUIT = "https://x.com/nasa/status/99"

FALSO_GDL = r"""
import json, os, sys, time
a = sys.argv[1:]
with open(os.environ["NEGI_GDL_LLAMADAS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(a) + "\n")
if os.environ.get("NEGI_GDL_COLGAR"):
    while True:
        time.sleep(0.1)
print(open(os.environ["NEGI_GDL_FICHA"], encoding="utf-8").read())
if os.environ.get("NEGI_GDL_STDERR"):
    sys.stderr.write(os.environ["NEGI_GDL_STDERR"])
sys.exit(int(os.environ.get("NEGI_GDL_J_CODIGO", "0")))
"""


@pytest.fixture
def gdl(monkeypatch, tmp_path):
    llamadas = tmp_path / "gdl-llamadas.txt"
    llamadas.touch()
    monkeypatch.setenv("NEGI_GDL_LLAMADAS", str(llamadas))
    monkeypatch.setenv("NEGI_GDL_FICHA", str(FICHAS / "gdl-tuit.json"))
    monkeypatch.setattr(motor, "_comando_gdl", lambda args: [sys.executable, "-c", FALSO_GDL, *args])
    temporales = tmp_path / "temp"
    temporales.mkdir()
    monkeypatch.setattr(motor.tempfile, "tempdir", str(temporales))

    class G:
        pass

    g = G()
    g.temporales = temporales
    g.llamadas = lambda: [json.loads(x) for x in llamadas.read_text(encoding="utf-8").splitlines()]

    def ficha(mensajes):
        ruta = tmp_path / "gdl-ficha.json"
        ruta.write_text(json.dumps(mensajes), encoding="utf-8")
        monkeypatch.setenv("NEGI_GDL_FICHA", str(ruta))

    g.ficha = ficha
    return g


def _ytdlp_falla(monkeypatch, texto=b"ERROR: Unsupported URL: https://t.co/x"):
    pedidas = []

    def ejecutar(args, timeout):
        pedidas.append(args)
        return subprocess.CompletedProcess(args, 1, b"", texto)

    monkeypatch.setattr(motor, "_ejecutar", ejecutar)
    return pedidas


# --- vista previa --------------------------------------------------------------------
def test_vista_previa_usa_respaldo_si_ytdlp_falla(gdl, monkeypatch):
    _ytdlp_falla(monkeypatch)
    r = motor.vista_previa(TUIT)
    assert (r["tipo"], r["fotos"], r["videos"], r["titulo"], r["cantidad"]) == ("imagen", 2, 0, "hola", 2)
    assert (r["es_lista"], r["tamano"], r["duracion"]) == (False, None, None)
    assert r["miniatura"] == "https://pbs.twimg.com/media/AAA.jpg?name=orig"
    pedida = gdl.llamadas()[0]
    assert "-j" in pedida and "--config-ignore" in pedida and pedida[-2:] == ["--", TUIT]


def test_vista_previa_sin_respaldo_fuera_de_la_lista(gdl, monkeypatch):
    _ytdlp_falla(monkeypatch, b"ERROR: Private video")
    with pytest.raises(motor.ErrorDescarga):
        motor.vista_previa("https://vimeo.com/1")
    assert gdl.llamadas() == []


def test_vista_previa_respaldo_sin_fotos_da_el_error_de_ytdlp(gdl, monkeypatch, tmp_path):
    _ytdlp_falla(monkeypatch, b"ERROR: Private video")
    sin_fotos = tmp_path / "vacia.json"
    sin_fotos.write_text(json.dumps([[3, "https://v/1.mp4", {"extension": "mp4"}]]), encoding="utf-8")
    monkeypatch.setenv("NEGI_GDL_FICHA", str(sin_fotos))
    with pytest.raises(motor.ErrorDescarga) as e:
        motor.vista_previa(TUIT)
    assert str(e.value) == motor.mensaje_amigable("ERROR: Private video")


def test_vista_previa_respaldo_con_codigo_malo_pero_fotos_sirve(gdl, monkeypatch):
    _ytdlp_falla(monkeypatch)
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "4")
    assert motor.vista_previa(TUIT)["fotos"] == 2


def test_vista_previa_ytdlp_sin_formatos_en_x_prueba_el_respaldo(gdl, monkeypatch):
    vacia = json.dumps({"id": "99", "title": "t", "extractor_key": "Twitter", "formats": []}).encode()
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: subprocess.CompletedProcess(a, 0, vacia, b""))
    assert motor.vista_previa(TUIT)["tipo"] == "imagen"


def test_vista_previa_respaldo_que_tarda(gdl, monkeypatch):
    _ytdlp_falla(monkeypatch, b"ERROR: Private video")
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    monkeypatch.setattr(motor, "ESPERA_VISTA", 1.5)
    with pytest.raises(motor.ErrorDescarga) as e:
        motor.vista_previa(TUIT)
    assert str(e.value) == motor.mensaje_amigable("ERROR: Private video")


def test_vista_previa_respaldo_borra_su_temporal(gdl, monkeypatch):
    _ytdlp_falla(monkeypatch)
    motor.vista_previa(TUIT)
    pedida = gdl.llamadas()[0]
    cache = Path(pedida[pedida.index("--cache-file") + 1])
    assert cache.parent.parent == gdl.temporales and cache.parent.name.startswith(".negi-gdl-")
    assert list(gdl.temporales.iterdir()) == []


def test_vista_previa_respaldo_con_el_programa_que_no_existe(monkeypatch, tmp_path):
    _ytdlp_falla(monkeypatch, b"ERROR: Private video")
    monkeypatch.setattr(motor, "_comando_gdl", lambda args: [str(tmp_path / "no-existe.exe"), *args])
    with pytest.raises(motor.ErrorDescarga):
        motor.vista_previa(TUIT)


@pytest.mark.gdl_real
def test_comando_gdl_usa_el_programa_empaquetado(monkeypatch, tmp_path):
    monkeypatch.setattr(motor.rutas, "dir_herramientas", lambda: tmp_path)
    assert motor._comando_gdl(["--", TUIT]) == [str(tmp_path / "gallery-dl.exe"), "--", TUIT]


# --- descarga ------------------------------------------------------------------------
TUIT_SIN_FORMATOS = {"id": "99", "title": "t", "extractor_key": "Twitter", "formats": []}


def _sin_ytdlp_descarga(entorno):
    return [a for a in entorno.llamadas() if "-J" not in a] == []


def _temporales_negi(carpeta: Path) -> list[Path]:
    return [p for p in carpeta.rglob(".negi-temporal-*")]


AAA = "https://pbs.twimg.com/media/AAA.jpg?name=orig"
BBB = "https://pbs.twimg.com/media/BBB.png?name=orig"


def _solo_ficha(gdl) -> bool:
    """gallery-dl solo describe: nunca recibe una carpeta donde bajar."""
    return all("-j" in a and "-D" not in a for a in gdl.llamadas())


def test_respaldo_guarda_las_fotos(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and (listo["fotos"], listo["videos"], listo["incompleta"]) == (2, 0, False)
    sub = entorno.carpeta / "hola [99]"
    assert sorted(p.name for p in sub.iterdir()) == ["01 [99].jpg", "02 [99].jpg"]
    assert entorno.bajadas == [AAA, BBB]  # las bajó red_imagenes (el cliente blindado), no gallery-dl
    assert _sin_ytdlp_descarga(entorno) and _temporales_negi(entorno.carpeta) == []
    assert _solo_ficha(gdl)
    pedida = gdl.llamadas()[0]
    assert pedida[-2:] == ["--", TUIT] and "--config-ignore" in pedida


def test_respaldo_una_foto_sin_subcarpeta(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.ficha([[3, AAA, {"tweet_id": 99, "content": "hola", "extension": "jpg"}]])
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert Path(listo["archivo"]) == entorno.carpeta / "hola [99].jpg"


def test_respaldo_sin_id_en_la_ficha_usa_el_del_enlace(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    gdl.ficha([[3, "https://p16.tiktokcdn.com/1.jpeg", {"extension": "jpeg"}]])
    listo = entorno.descargar("https://www.tiktok.com/@a/photo/754", "imagen")[-1]
    assert Path(listo["archivo"]) == entorno.carpeta / "Imagen [754].jpg"


def test_respaldo_sin_fotos_en_la_ficha_da_error_claro(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")  # yt-dlp no da ficha
    gdl.ficha([])
    fin = entorno.descargar("https://www.tiktok.com/@a/photo/754", "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.SIN_IMAGEN}
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []


def test_respaldo_foto_que_no_baja_deja_la_publicacion_incompleta(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.ficha([[3, "https://pbs.twimg.com/media/falla.jpg", {"tweet_id": 99, "extension": "jpg"}],
               [3, AAA, {"tweet_id": 99, "extension": "jpg"}]])
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1 and listo["incompleta"] is True


def test_respaldo_que_falla_en_imagen_da_error_claro(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.ficha([])
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "4")
    fin = entorno.descargar(TUIT, "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.FALLO_RESPALDO}
    assert _sin_ytdlp_descarga(entorno)


def test_respaldo_no_entra_si_la_ficha_trae_video(entorno, gdl):
    entorno.usar_ficha(datos={"id": "99", "title": "t", "extractor_key": "Twitter",
                              "formats": [{"format_id": "h264", "vcodec": "avc1"}]})
    assert entorno.descargar(TUIT, "mp4")[-1]["tipo"] == "listo"
    assert gdl.llamadas() == []


def test_respaldo_en_maxima_sin_fotos_sigue_con_ytdlp(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.ficha([])
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "1")
    assert entorno.descargar(TUIT, "max")[-1]["tipo"] == "listo"  # el yt-dlp falso baja «el video»
    assert not _sin_ytdlp_descarga(entorno)
    assert _temporales_negi(entorno.carpeta) == []


def test_respaldo_codigo_malo_con_fotos_es_incompleta(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "1")
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 2 and listo["incompleta"] is True


def test_respaldo_fuera_de_la_lista_no_se_usa(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    entorno.usar_ficha("ig_foto.json")
    assert entorno.descargar("https://www.instagram.com/p/x/", "imagen")[-1]["tipo"] == "error"
    assert gdl.llamadas() == []


def test_respaldo_ficha_colgada_se_corta_al_plazo(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    monkeypatch.setattr(motor, "ESPERA_FICHA", 1.5)
    fin = entorno.descargar(TUIT, "imagen", timeout=30)[-1]
    assert fin == {"tipo": "error", "texto": motor.FALLO_RESPALDO}
    assert _temporales_negi(entorno.carpeta) == []


def test_respaldo_se_corta_en_su_tope_total(entorno, gdl, monkeypatch):
    """El tope total por publicación de la tanda 72 vale también para el respaldo (antes lo medía un vigía)."""
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    monkeypatch.setattr(motor, "TOPE_PUBLICACION", 2)  # el red_imagenes falso escribe 3 bytes por foto
    listo = entorno.descargar(TUIT, "imagen", timeout=30)[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1 and listo["incompleta"] is True
    assert entorno.bajadas == [AAA]


def test_respaldo_cancelado_no_deja_nada(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    eventos, fin = [], motor.threading.Event()

    def al(ev):
        eventos.append(ev)
        if ev["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    d = motor.Descarga(TUIT, "imagen", str(entorno.carpeta), al)
    d.iniciar()
    for _ in range(200):  # espera a que gallery-dl esté describiendo
        if gdl.llamadas() and d.proceso is not None:
            break
        motor.time.sleep(0.05)
    pid = d.proceso.pid
    d.cancelar()
    assert fin.wait(20)
    assert eventos[-1] == {"tipo": "cancelado"}
    assert _temporales_negi(entorno.carpeta) == []
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == [] and entorno.bajadas == []
    vivo = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
    assert str(pid) not in vivo


def test_respaldo_en_maxima_si_ytdlp_falla_y_hay_fotos(entorno, gdl, monkeypatch):
    """X con «Máxima calidad»: yt-dlp no guarda nada y gallery-dl sí trae la foto: se guarda la foto."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Unsupported URL", 1))
    listo = entorno.descargar(TUIT, "max")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 2


def test_respaldo_en_maxima_si_ytdlp_falla_y_las_fotos_no_bajan_da_el_error_de_ytdlp(entorno, gdl, monkeypatch):
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Private video", 1))
    gdl.ficha([[3, "https://pbs.twimg.com/media/falla.jpg", {"tweet_id": 99, "extension": "jpg"}]])
    fin = entorno.descargar(TUIT, "max")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Private video")}
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []


def test_x_en_imagen_no_pide_ficha_a_ytdlp(entorno, gdl):
    assert entorno.descargar(TUIT, "imagen")[-1]["tipo"] == "listo"
    assert entorno.llamadas() == []  # yt-dlp nunca da las fotos de X: ni ficha


def test_x_en_maxima_no_pide_ficha_a_ytdlp(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    assert entorno.descargar(TUIT, "max")[-1]["tipo"] == "listo"
    assert not any("-J" in a for a in entorno.llamadas())  # el video de X va directo, como antes de la 72.1
    assert gdl.llamadas() == []


# --- Bluesky: el servidor del autor nunca se toca ----------------------------------------------------------
BSKY = "https://bsky.app/profile/jay.bsky.team/post/3n3ayhzmo4s2p"
CDN_BSKY = ("https://cdn.bsky.app/img/feed_fullsize/plain/did:plc:oky5czdrnfjpqslsw2a5iclo/"
            "bafkreib3sk7i3qc5evwqwwwxwho4x3bgt35n4q6qcqamnbuf2pwmawcd24@jpeg")


@pytest.fixture
def trampa():
    """Un servidor en 127.0.0.1 que cuenta cada conexión: hace de «serviceEndpoint» en la red local."""
    visitas: list[str] = []

    class Anotar(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - nombre que pide http.server
            visitas.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(jpeg(10, 10))

        def log_message(self, *a):
            pass

    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Anotar)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}", visitas
    servidor.shutdown()
    servidor.server_close()


def _ficha_bluesky_con_servidor(base: str) -> list:
    """La ficha REAL de gallery-dl con el getBlob apuntando a «base»: lo que daría un autor que declara ese
    servidor en su documento DID (gallery-dl usa el serviceEndpoint sin validarlo)."""
    mensajes = json.loads((FICHAS / "gdl-bluesky.json").read_text(encoding="utf-8"))
    for m in mensajes:
        if m[0] == 3:
            m[1] = base + m[1][m[1].index("/xrpc/"):]
    return mensajes


def test_ataque_bluesky_service_endpoint_local_nunca_se_pide(entorno, gdl, monkeypatch, trampa):
    base, visitas = trampa
    mensajes = _ficha_bluesky_con_servidor(base)
    # CONTROL: lo que hacía gallery-dl al bajar (pedir la URL de la ficha) sí llega a la red local.
    url_mala = next(m[1] for m in mensajes if m[0] == 3)
    with urllib.request.urlopen(url_mala, timeout=5) as r:
        assert r.status == 200
    assert len(visitas) == 1, "el control falló: la trampa no recibió la petición"
    visitas.clear()

    gdl.ficha(mensajes)
    _ytdlp_falla(monkeypatch)
    vista = motor.vista_previa(BSKY)
    assert vista["miniatura"] == CDN_BSKY and vista["fotos"] == 1
    listo = entorno.descargar(BSKY, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1
    assert entorno.bajadas == [CDN_BSKY]
    assert visitas == []  # ni la vista previa ni la descarga tocaron el servidor del autor
    assert _solo_ficha(gdl)


def test_ataque_bluesky_red_imagenes_de_verdad_rechaza_la_red_local(trampa, tmp_path):
    """Si algún día la URL del autor llegara a red_imagenes, tampoco saldría: solo https y nada de red local."""
    base, visitas = trampa
    url = base + "/xrpc/com.atproto.sync.getBlob?did=x&cid=y"
    for intento in (url, url.replace("http://", "https://")):
        with pytest.raises(red_imagenes.ImagenRechazada):
            red_imagenes.bajar(intento, {}, tmp_path / "x.part")
    assert visitas == []


# --- revisión final de la 72.1 ----------------------------------------------------------
def test_correr_que_no_cierra_ni_matandolo_da_timeout(monkeypatch):
    """Antes salía NameError («args») y la vista previa reventaba con un error sin traducir."""
    class Terco:
        args = ["gallery-dl.exe"]
        pid = 1234
        returncode = None

        def __init__(self, *a, **k):
            pass

        def communicate(self, timeout=None):
            raise subprocess.TimeoutExpired("gallery-dl.exe", timeout)

        def poll(self):
            return None

    monkeypatch.setattr(motor.subprocess, "Popen", Terco)
    monkeypatch.setattr(motor, "_matar_arbol", lambda pid: None)
    with pytest.raises(subprocess.TimeoutExpired):
        motor._correr(["gallery-dl.exe", "-j"], 0.01)


def test_ataque_salida_enorme_de_gdl_se_corta(entorno, gdl, monkeypatch, tmp_path):
    """Una publicación con una salida «-j» gigante no se junta entera en memoria: pasado el tope se corta y no hay
    ficha (en la vista previa sale el error de yt-dlp; con «Imagen», el aviso claro)."""
    grande = tmp_path / "grande.json"
    grande.write_text(json.dumps([[3, "https://pbs.twimg.com/media/A.jpg?x=" + "a" * 5000,
                                   {"extension": "jpg", "tweet_id": 99}]] * 40), encoding="utf-8")
    monkeypatch.setenv("NEGI_GDL_FICHA", str(grande))
    # CONTROL: con el tope de siempre (4 MiB) esta ficha de ~200 KB sí sirve.
    _ytdlp_falla(monkeypatch, b"ERROR: Private video")
    assert motor.vista_previa(TUIT)["fotos"] == 40
    monkeypatch.setattr(motor, "MAX_SALIDA_GDL", 10_000)
    with pytest.raises(motor.ErrorDescarga):
        motor.vista_previa(TUIT)
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    fin = entorno.descargar(TUIT, "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.FALLO_RESPALDO}
    assert entorno.bajadas == []


def test_respaldo_en_mp3_no_guarda_fotos(entorno, gdl, monkeypatch):
    """Quien pide MP3 no recibe JPG con un «listo»: sigue el error de yt-dlp como antes de la 72.1."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Unsupported URL", 1))
    fin = entorno.descargar(TUIT, "mp3")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Unsupported URL")}
    assert gdl.llamadas() == []
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []


def test_respaldo_en_mp3_con_tiktok_de_fotos_no_guarda_fotos(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    entorno.descargar("https://www.tiktok.com/@a/photo/754", "mp3")  # el yt-dlp falso «baja» su audio
    assert gdl.llamadas() == []
    assert list(entorno.carpeta.rglob("*.jpg")) == []


def test_respaldo_sin_ficha_de_fotos_en_maxima_no_baja_nada(entorno, gdl, monkeypatch):
    """Un tuit de video: -j no trae fotos; nadie baja el mp4 solo para tirarlo."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Private video", 1))
    gdl.ficha([[3, "https://video.twimg.com/1.mp4", {"tweet_id": 99, "extension": "mp4"}]])
    fin = entorno.descargar(TUIT, "max")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Private video")}
    assert entorno.bajadas == [] and _solo_ficha(gdl)


# --- Tanda 2.5: si gallery-dl falla, el registro dice por qué ---

def test_leer_cola_guarda_solo_el_final():
    import io
    datos = b"x" * (10 * 1024 * 1024) + b"ERROR: el final"
    destino = bytearray()
    motor._leer_cola(io.BufferedReader(io.BytesIO(datos)), destino)
    assert len(destino) == motor.COLA_STDERR and bytes(destino).endswith(b"ERROR: el final")


def test_fallo_de_gallery_dl_en_la_vista_queda_en_el_registro(gdl, monkeypatch, caplog):
    _ytdlp_falla(monkeypatch)
    gdl.ficha([])
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "1")
    monkeypatch.setenv("NEGI_GDL_STDERR", "[gallery-dl][error] sin red")
    with caplog.at_level("WARNING"), pytest.raises(motor.ErrorDescarga):
        motor.vista_previa(TUIT)
    assert "sin red" in caplog.text


def test_fallo_de_gallery_dl_en_la_descarga_queda_en_el_registro(entorno, gdl, monkeypatch, caplog):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.ficha([])
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "1")
    monkeypatch.setenv("NEGI_GDL_STDERR", "[gallery-dl][error] 404 no encontrado")
    with caplog.at_level("WARNING"):
        entorno.descargar(TUIT, "imagen")
    assert "404 no encontrado" in caplog.text


def test_el_registro_no_guarda_enlaces_de_gallery_dl(gdl, monkeypatch, caplog):
    """Revisión final 2.5: registro.py promete no guardar enlaces; del error de gallery-dl queda solo el servidor."""
    _ytdlp_falla(monkeypatch)
    gdl.ficha([])
    monkeypatch.setenv("NEGI_GDL_J_CODIGO", "1")
    monkeypatch.setenv("NEGI_GDL_STDERR", "HttpError: '403 Forbidden' for 'https://cdn.prueba/v/foto.jpg?oe=firma123'")
    with caplog.at_level("WARNING"), pytest.raises(motor.ErrorDescarga):
        motor.vista_previa(TUIT)
    assert "403 Forbidden" in caplog.text and "cdn.prueba" in caplog.text
    assert "firma123" not in caplog.text and "foto.jpg" not in caplog.text
