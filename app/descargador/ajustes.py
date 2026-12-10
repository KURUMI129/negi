"""Recuerda la carpeta y el formato elegidos."""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import msvcrt
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import rutas

MODOS = ("max", "mp4", "mp3", "imagen")  # "imagen": fotos y carruseles (tanda 72)
# "" = la máxima disponible. Video: alto en píxeles. Audio MP3: kbps.
CALIDADES = ("", "2160", "1440", "1080", "720", "480", "320", "192", "128")
TEMAS = ("miku-teto", "clasico")  # el primero es el de fábrica
SI_NO = ("si", "no")
LARGO_MAXIMO = 64
CLAVES = ("carpeta", "modo", "calidad", "ultima_revision", "subtitulos", "aviso_cerrada",
          "ultima_avisada", "tema", "celebrar")
REINTENTOS = 5  # Windows niega el replace un instante si otro proceso está leyendo
_candado = threading.Lock()

# {374DE290-123F-4565-9164-39C4925E467B} = carpeta "Descargas" de Windows
_FOLDERID_DOWNLOADS = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")


def carpeta_descargas() -> str:
    """La carpeta Descargas real del usuario, aunque la haya movido a otro disco."""
    try:
        guid = (ctypes.c_byte * 16).from_buffer_copy(_FOLDERID_DOWNLOADS.bytes_le)
        ruta = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ruta)) == 0:
            try:
                if ruta.value and Path(ruta.value).is_dir():
                    return ruta.value
            finally:
                ctypes.windll.ole32.CoTaskMemFree(ruta)
    except (AttributeError, OSError) as e:
        logging.getLogger(__name__).warning("Windows no dijo dónde está Descargas: %s", e)
    return str(Path.home() / "Downloads")


def _por_defecto() -> dict:
    return {"carpeta": carpeta_descargas(), "modo": "max", "calidad": "", "ultima_revision": "",
            "subtitulos": "no", "aviso_cerrada": "si", "ultima_avisada": "",
            "tema": TEMAS[0], "celebrar": "si"}


def _archivo() -> Path:
    return rutas.dir_datos() / "ajustes.json"


def _guardados() -> dict:
    """Lo que hay en el archivo tal cual (solo claves conocidas y de texto), sin corregir nada. Lanza OSError si no se
    pudo leer: quien guarda no debe tomar eso por «no hay ajustes» (revisión final de la tanda 2.5)."""
    try:
        datos = json.loads(_archivo().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}  # primera vez: se usan los de fábrica
    except ValueError as e:
        logging.getLogger(__name__).warning("No se pudieron leer los ajustes; se usan los de fábrica: %s", e)
        return {}
    if not isinstance(datos, dict):
        return {}
    return {k: v for k, v in datos.items() if k in CLAVES and isinstance(v, str)}


def _normalizar(a: dict) -> dict:
    """Lo que ve la app: valores válidos y una carpeta que exista. No se guarda así (un disco desconectado vuelve)."""
    a = dict(a)
    if a["modo"] not in MODOS:
        a["modo"] = "max"
    if a["calidad"] not in CALIDADES:
        a["calidad"] = ""
    for clave in ("ultima_revision", "ultima_avisada"):  # textos libres: nada enorme llega a la ventana
        if len(a[clave]) > LARGO_MAXIMO:
            a[clave] = ""
    if a["tema"] not in TEMAS:
        a["tema"] = TEMAS[0]
    if a["celebrar"] not in SI_NO:
        a["celebrar"] = "si"
    if not Path(a["carpeta"]).is_dir():
        a["carpeta"] = _por_defecto()["carpeta"]
    return a


def cargar() -> dict:
    a = _por_defecto()
    try:
        a.update(_guardados())
    except OSError as e:
        logging.getLogger(__name__).warning("No se pudieron leer los ajustes; se usan los de fábrica: %s", e)
    return _normalizar(a)


@contextlib.contextmanager
def _candado_disco():
    """Candado entre hilos Y entre procesos (la ventana y el notificador): un archivo .lock bloqueado con msvcrt."""
    with _candado, open(_archivo().with_suffix(".lock"), "a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # reintenta solo unos 10 s y luego lanza OSError
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _escribir(a: dict) -> None:
    """Escribe en un temporal propio (dos procesos no comparten el mismo) y lo cambia por el archivo de una vez."""
    destino = _archivo()
    fd, nombre = tempfile.mkstemp(dir=destino.parent, prefix="ajustes-", suffix=".tmp")
    temporal = Path(nombre)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(a, f, ensure_ascii=False, indent=2)
        for intento in range(REINTENTOS):
            try:
                temporal.replace(destino)
                return
            except PermissionError:
                if intento == REINTENTOS - 1:
                    raise
                time.sleep(0.05)
    finally:
        temporal.unlink(missing_ok=True)


def guardar(a: dict) -> None:
    with _candado_disco():
        _escribir(a)


def actualizar(cambios: dict) -> dict:
    """Tanda 2.5: cambia solo estas claves sobre lo que hay en el archivo, con un candado que también vale entre la
    ventana y el notificador. Si el archivo no se puede leer, lanza OSError y no escribe nada: guardar los ajustes de
    fábrica encima borraría los de la usuaria. Devuelve los ajustes tal como los ve la app."""
    with _candado_disco():
        a = {**_por_defecto(), **_guardados(), **cambios}
        _escribir(a)
    return _normalizar(a)
