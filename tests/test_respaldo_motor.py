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


def test_comando_gdl_usa_el_programa_empaquetado(monkeypatch, tmp_path):
    monkeypatch.setattr(motor.rutas, "dir_herramientas", lambda: tmp_path)
    assert motor._comando_gdl(["--", TUIT]) == [str(tmp_path / "gallery-dl.exe"), "--", TUIT]
