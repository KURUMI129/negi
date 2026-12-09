"""Tanda 72.1: ataques reales al respaldo con gallery-dl (solo a lo nuevo; los de la tanda 72 no se repiten).

Con el gallery-dl.exe de verdad (1.32.22, el que se empaqueta) y siempre en local: la URL es «http://127.0.0.1:9/x»,
que ningún extractor acepta, así que nada sale a internet. Cada ataque tiene su CONTROL: la misma trampa sin la
protección de Negi sí funciona, para que la prueba no pase por casualidad.
"""

import json
import os
import pickle
import sqlite3
import subprocess
from pathlib import Path

import pytest

from descargador import motor, respaldo, rutas
from test_imagenes import jpeg
from test_publicaciones import entorno  # noqa: F401 - yt-dlp falso de la tanda 72
from test_respaldo_motor import TUIT, TUIT_SIN_FORMATOS, gdl  # noqa: F401 - gallery-dl falso

LOCAL = "http://127.0.0.1:9/x"
pytestmark = pytest.mark.gdl_real


@pytest.fixture
def gdl_exe():
    exe = rutas.herramienta("gallery-dl.exe")
    if not exe.is_file():
        exe = Path(os.environ.get("LOCALAPPDATA", "")) / "DescargadorDeVideos-build" / "herramientas" / "gallery-dl.exe"
    if not exe.is_file():
        pytest.skip("falta gallery-dl.exe: corre empaquetado/binarios.ps1")
    return exe


@pytest.fixture
def casa(tmp_path):
    """Un usuario de mentira: APPDATA y HOME propios, para plantar trampas sin tocar las de verdad."""
    appdata, home = tmp_path / "appdata", tmp_path / "home"
    (appdata / "gallery-dl").mkdir(parents=True)
    home.mkdir()
    env = {**os.environ, "APPDATA": str(appdata), "USERPROFILE": str(home), "HOME": str(home)}
    env.pop("XDG_CONFIG_HOME", None)
    return appdata, home, env


class _Pickle:
    def __init__(self, testigo: Path):
        self.testigo = testigo

    def __reduce__(self):
        return (open, (str(self.testigo), "w"))  # abrir en "w" crea el archivo: prueba de que se ejecutó


def _correr(exe: Path, args: list[str], env: dict, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(exe), *args], capture_output=True, env=env, cwd=cwd, timeout=60,
                          stdin=subprocess.DEVNULL, creationflags=motor.SIN_VENTANA)


def _plantar_config(appdata: Path, testigo: Path) -> None:
    malo = appdata / "malo.py"
    malo.write_text(f"open({str(testigo)!r}, 'w').write('pwned')\n", encoding="utf-8")
    (appdata / "gallery-dl" / "config.json").write_text(json.dumps({"globals": str(malo)}), encoding="utf-8")


def test_ataque_config_plantado_no_se_ejecuta(gdl_exe, casa, tmp_path):
    appdata, home, env = casa
    testigo = tmp_path / "pwned-config.txt"
    _plantar_config(appdata, testigo)
    _correr(gdl_exe, ["-j", "--", LOCAL], env, tmp_path)  # CONTROL: sin --config-ignore el código corre
    assert testigo.exists(), "el control falló: la trampa no se probó de verdad"
    testigo.unlink()
    temporal = tmp_path / "trabajo"
    temporal.mkdir()
    for ficha in (True, False):
        _correr(gdl_exe, respaldo.argumentos(LOCAL, temporal, ficha=ficha), env, tmp_path)
    assert not testigo.exists()


def test_ataque_config_en_home_tampoco(gdl_exe, casa, tmp_path):
    appdata, home, env = casa
    testigo = tmp_path / "pwned-home.txt"
    malo = home / "malo.py"
    malo.write_text(f"open({str(testigo)!r}, 'w').write('pwned')\n", encoding="utf-8")
    (home / "gallery-dl.conf").write_text(json.dumps({"globals": str(malo)}), encoding="utf-8")
    _correr(gdl_exe, ["-j", "--", LOCAL], env, tmp_path)  # CONTROL
    assert testigo.exists(), "el control falló: gallery-dl no leyó ~/gallery-dl.conf"
    testigo.unlink()
    temporal = tmp_path / "trabajo"
    temporal.mkdir()
    _correr(gdl_exe, respaldo.argumentos(LOCAL, temporal, ficha=True), env, tmp_path)
    assert not testigo.exists()


def _plantar_cache(ruta: Path, testigo: Path) -> None:
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE data (key TEXT PRIMARY KEY, value TEXT, expires INTEGER)")
    con.execute("INSERT INTO data VALUES (?, ?, 0)",
                ("gallery_dl.extractor.twitter._guest_token", pickle.dumps(_Pickle(testigo))))
    con.commit()
    con.close()


def test_ataque_cache_pickle_plantada_no_se_lee(gdl_exe, casa, tmp_path):
    appdata, home, env = casa
    testigo = tmp_path / "pwned-cache.txt"
    _plantar_cache(appdata / "gallery-dl" / "cache.sqlite3", testigo)
    _correr(gdl_exe, ["--config-ignore", "--cache-show", "ALL"], env, tmp_path)  # CONTROL: lee la caché con pickle
    assert testigo.exists(), "el control falló: gallery-dl no leyó la caché plantada"
    testigo.unlink()
    temporal = tmp_path / "trabajo"
    temporal.mkdir()
    args = respaldo.argumentos(LOCAL, temporal, ficha=True)
    fijas = args[:args.index("-j")]  # las opciones de Negi, incluida --cache-file dentro de la carpeta del trabajo
    _correr(gdl_exe, [*fijas, "--cache-show", "ALL"], env, tmp_path)
    assert not testigo.exists()
    assert Path(fijas[fijas.index("--cache-file") + 1]).parent == temporal


@pytest.mark.parametrize("url", ["--exec=cmd /c echo pwned", "-oglobals=MALO", "--config=MALO", "-U"])
def test_ataque_url_con_opciones(gdl_exe, casa, tmp_path, url):
    appdata, home, env = casa
    testigo = tmp_path / "pwned-url.txt"
    malo = tmp_path / "malo.py"
    malo.write_text(f"open({str(testigo)!r}, 'w').write('pwned')\n", encoding="utf-8")
    url = url.replace("MALO", str(malo))
    temporal = tmp_path / "trabajo"
    temporal.mkdir()
    r = _correr(gdl_exe, respaldo.argumentos(url, temporal, ficha=True), env, tmp_path)
    assert not testigo.exists()
    assert r.returncode != 0  # la trató como una URL que no entiende, no como una opción
    if url.startswith("-oglobals"):
        _correr(gdl_exe, ["--config-ignore", url, "-j", "--", LOCAL], env, tmp_path)  # CONTROL: sin «--» sí corre
        assert testigo.exists()


# --- con el flujo completo de la descarga (gallery-dl falso: los archivos los decide el ataque) ---------------
def test_ataque_archivo_disfrazado_con_una_foto_buena(entorno, gdl):  # noqa: F811
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(("01.jpg", b"<svg onload=alert(1)>"), ("02.jpg", b"MZ\x90\0PE" + b"\0" * 80),
                 ("03.jpg", jpeg(10, 10)), ("04.png", b"<!doctype html>"))
    listo = entorno.descargar(TUIT, "imagen")[-1]
    assert listo["tipo"] == "listo" and listo["fotos"] == 1
    guardados = [p for p in entorno.carpeta.rglob("*") if p.is_file()]
    assert len(guardados) == 1 and guardados[0].read_bytes() == jpeg(10, 10)


def test_ataque_mas_de_50(entorno, gdl):  # noqa: F811
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos(*[(f"{i:03}.jpg", jpeg(10, 10)) for i in range(80)])
    listo = entorno.descargar(TUIT, "imagen", timeout=60)[-1]
    assert listo["fotos"] == 50
    assert len([p for p in entorno.carpeta.rglob("*") if p.is_file()]) == 50


@pytest.mark.parametrize("nombre", ["con.jpg", "a‮gpj.exe", "..jpg", "sin-extension", " .jpg"])
def test_ataque_nombres_raros_se_ignoran(entorno, gdl, nombre):  # noqa: F811
    """Solo vale el nombre que Negi le impone a gallery-dl (NN.ext); lo demás no se guarda ni con el nombre de Negi."""
    entorno.usar_ficha(datos=TUIT_SIN_FORMATOS)
    gdl.archivos((nombre, jpeg(10, 10)))
    assert entorno.descargar(TUIT, "imagen")[-1] == {"tipo": "error", "texto": motor.SIN_IMAGEN}
    assert [q for q in entorno.carpeta.rglob("*") if q.is_file()] == []
