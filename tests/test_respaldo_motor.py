"""Tanda 72.1: el respaldo con gallery-dl dentro del motor (vista previa y descarga), con un gallery-dl falso.

El gallery-dl falso es un script de Python: con -j imprime NEGI_GDL_FICHA y sale con NEGI_GDL_J_CODIGO; si no,
escribe en la carpeta de -D los archivos de NEGI_GDL_ARCHIVOS (JSON: [[nombre, bytes en hex], ...]) y sale con
NEGI_GDL_CODIGO. Con NEGI_GDL_COLGAR se queda esperando para siempre. Cada llamada queda en NEGI_GDL_LLAMADAS.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from descargador import motor
from test_imagenes import jpeg
from test_publicaciones import FICHAS, entorno  # noqa: F401 - el yt-dlp falso de la tanda 72

TUIT = "https://x.com/nasa/status/99"

FALSO_GDL = r"""
import json, os, sys, time
a = sys.argv[1:]
with open(os.environ["NEGI_GDL_LLAMADAS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(a) + "\n")
if "-j" in a:
    print(open(os.environ["NEGI_GDL_FICHA"], encoding="utf-8").read())
    sys.exit(int(os.environ.get("NEGI_GDL_J_CODIGO", "0")))
carpeta = a[a.index("-D") + 1]
os.makedirs(carpeta, exist_ok=True)
for nombre, datos in json.loads(os.environ.get("NEGI_GDL_ARCHIVOS", "[]")):
    open(os.path.join(carpeta, nombre), "wb").write(bytes.fromhex(datos))
    sys.stdout.flush()
if os.environ.get("NEGI_GDL_COLGAR"):
    while True:
        time.sleep(0.1)
sys.exit(int(os.environ.get("NEGI_GDL_CODIGO", "0")))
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

    def archivos(*lista):
        monkeypatch.setenv("NEGI_GDL_ARCHIVOS", json.dumps([[n, d.hex()] for n, d in lista]))

    g.archivos = archivos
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

    def tarda(comando, timeout):
        raise subprocess.TimeoutExpired(comando, timeout)

    monkeypatch.setattr(motor, "_correr", tarda)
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


def test_respaldo_guarda_las_fotos(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(100, 80)), ("02.jpg", jpeg(30, 20)))
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and (listo["fotos"], listo["videos"], listo["incompleta"]) == (2, 0, False)
    sub = entorno.carpeta / "hola [99]"
    assert sorted(p.name for p in sub.iterdir()) == ["01 [99].jpg", "02 [99].jpg"]
    assert (sub / "01 [99].jpg").read_bytes() == jpeg(100, 80)
    assert _sin_ytdlp_descarga(entorno) and _temporales_negi(entorno.carpeta) == []
    bajada = [a for a in gdl.llamadas() if "-D" in a][0]
    assert bajada[-2:] == ["--", TUIT] and "--config-ignore" in bajada


def test_respaldo_una_foto_sin_subcarpeta(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert Path(listo["archivo"]) == entorno.carpeta / "hola [99].jpg"


def test_respaldo_sin_ficha_usa_el_id_del_enlace(entorno, gdl, monkeypatch, tmp_path):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")  # yt-dlp no da ficha
    vacia = tmp_path / "gdl-vacia.json"
    vacia.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("NEGI_GDL_FICHA", str(vacia))  # gallery-dl -j tampoco
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    listo = entorno.descargar("https://www.tiktok.com/@a/photo/754", "imagen")[-1]
    assert Path(listo["archivo"]) == entorno.carpeta / "Imagen [754].jpg"


def test_respaldo_descarta_lo_que_no_es_imagen(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.mp4", b"\0\0\0\x18ftypmp42" + b"\0" * 64), ("02.jpg", b"<html>no</html>"),
                 ("03.jpg", b"MZ\x90\0" + b"\0" * 60))
    fin = entorno.descargar(TUIT, "imagen")[-1]
    assert fin == {"tipo": "error", "texto": motor.SIN_IMAGEN}
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []


def test_respaldo_que_falla_en_imagen_da_error_claro(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    monkeypatch.setenv("NEGI_GDL_CODIGO", "4")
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
    monkeypatch.setenv("NEGI_GDL_CODIGO", "1")
    assert entorno.descargar(TUIT, "max")[-1]["tipo"] == "listo"  # el yt-dlp falso baja «el video»
    assert not _sin_ytdlp_descarga(entorno)
    assert _temporales_negi(entorno.carpeta) == []


def test_respaldo_codigo_malo_con_fotos_es_incompleta(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    monkeypatch.setenv("NEGI_GDL_CODIGO", "1")
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1 and listo["incompleta"] is True


def test_respaldo_fuera_de_la_lista_no_se_usa(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    entorno.usar_ficha("ig_foto.json")
    assert entorno.descargar("https://www.instagram.com/p/x/", "imagen")[-1]["tipo"] == "error"
    assert gdl.llamadas() == []


def test_respaldo_goteando_se_corta_al_plazo(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    monkeypatch.setattr(motor, "PLAZO_PUBLICACION", 1.5)
    listo = entorno.descargar(TUIT, "imagen", timeout=30)[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1 and listo["incompleta"] is True
    assert _temporales_negi(entorno.carpeta) == []


def test_respaldo_se_corta_en_su_tope_total(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    monkeypatch.setattr(motor, "TOPE_PUBLICACION", 5)
    listo = entorno.descargar(TUIT, "imagen", timeout=30)[-1]
    assert listo["tipo"] == "listo" and listo["incompleta"] is True


def test_respaldo_cancelado_no_deja_nada(entorno, gdl, monkeypatch):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    monkeypatch.setenv("NEGI_GDL_COLGAR", "1")
    eventos, fin = [], motor.threading.Event()

    def al(ev):
        eventos.append(ev)
        if ev["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    d = motor.Descarga(TUIT, "imagen", str(entorno.carpeta), al)
    d.iniciar()
    for _ in range(200):  # espera a que gallery-dl esté bajando (llamada con -D)
        if any("-D" in a for a in gdl.llamadas()) and d.proceso is not None:
            break
        motor.time.sleep(0.05)
    pid = d.proceso.pid
    d.cancelar()
    assert fin.wait(20)
    assert eventos[-1] == {"tipo": "cancelado"}
    assert _temporales_negi(entorno.carpeta) == []
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []
    vivo = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
    assert str(pid) not in vivo


def test_respaldo_en_maxima_si_ytdlp_falla_y_hay_fotos(entorno, gdl, monkeypatch):
    """X con «Máxima calidad»: yt-dlp no guarda nada y gallery-dl sí trae la foto: se guarda la foto."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Unsupported URL", 1))
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    listo = entorno.descargar(TUIT, "max")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1


def test_respaldo_en_maxima_si_ytdlp_falla_sin_fotos_da_el_error_de_ytdlp(entorno, gdl, monkeypatch):
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Private video", 1))
    monkeypatch.setenv("NEGI_GDL_CODIGO", "1")
    fin = entorno.descargar(TUIT, "max")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Private video")}


def test_x_en_imagen_no_pide_ficha_a_ytdlp(entorno, gdl):
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    assert entorno.descargar(TUIT, "imagen")[-1]["tipo"] == "listo"
    assert entorno.llamadas() == []  # yt-dlp nunca da las fotos de X: ni ficha


def test_x_en_maxima_no_pide_ficha_a_ytdlp(entorno, gdl):
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    assert entorno.descargar(TUIT, "max")[-1]["tipo"] == "listo"
    assert not any("-J" in a for a in entorno.llamadas())  # el video de X va directo, como antes de la 72.1
    assert gdl.llamadas() == []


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


def test_respaldo_en_mp3_no_guarda_fotos(entorno, gdl, monkeypatch):
    """Quien pide MP3 no recibe JPG con un «listo»: sigue el error de yt-dlp como antes de la 72.1."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Unsupported URL", 1))
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    fin = entorno.descargar(TUIT, "mp3")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Unsupported URL")}
    assert gdl.llamadas() == []
    assert [p for p in entorno.carpeta.rglob("*") if p.is_file()] == []


def test_respaldo_en_mp3_con_tiktok_de_fotos_no_guarda_fotos(entorno, gdl, monkeypatch):
    monkeypatch.setenv("NEGI_J_CODIGO", "1")
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    entorno.descargar("https://www.tiktok.com/@a/photo/754", "mp3")  # el yt-dlp falso «baja» su audio
    assert gdl.llamadas() == []
    assert list(entorno.carpeta.rglob("*.jpg")) == []


def test_respaldo_sin_ficha_de_fotos_en_maxima_no_baja_con_gallery_dl(entorno, gdl, monkeypatch, tmp_path):
    """Un tuit de video: -j no trae fotos y gallery-dl bajaría el mp4 entero para tirarlo."""
    monkeypatch.setattr(motor.Descarga, "_intento", lambda self, *a, **k: ([], "ERROR: Private video", 1))
    vacia = tmp_path / "gdl-vacia.json"
    vacia.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("NEGI_GDL_FICHA", str(vacia))
    gdl.archivos(("01.jpg", jpeg(10, 10)))
    fin = entorno.descargar(TUIT, "max")[-1]
    assert fin == {"tipo": "error", "texto": motor.mensaje_amigable("ERROR: Private video")}
    assert not any("-D" in a for a in gdl.llamadas())
