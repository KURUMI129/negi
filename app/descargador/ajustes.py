"""Recuerda la carpeta y el formato elegidos."""

from __future__ import annotations

import ctypes
import json
import logging
import threading
import uuid
from pathlib import Path

from . import rutas

MODOS = ("max", "mp4", "mp3", "imagen")  # "imagen": fotos y carruseles (tanda 72)
# "" = la máxima disponible. Video: alto en píxeles. Audio MP3: kbps.
CALIDADES = ("", "2160", "1440", "1080", "720", "480", "320", "192", "128")
TEMAS = ("miku-teto", "clasico")  # el primero es el de fábrica
SI_NO = ("si", "no")
LARGO_MAXIMO = 64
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


def cargar() -> dict:
    a = _por_defecto()
    try:
        guardados = json.loads(_archivo().read_text(encoding="utf-8"))
        if isinstance(guardados, dict):
            a.update({k: v for k, v in guardados.items() if k in a and isinstance(v, str)})
    except FileNotFoundError:
        pass  # primera vez: se usan los de fábrica
    except (OSError, ValueError) as e:
        logging.getLogger(__name__).warning("No se pudieron leer los ajustes; se usan los de fábrica: %s", e)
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


def _escribir(a: dict) -> None:
    temporal = _archivo().with_suffix(".tmp")
    temporal.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(_archivo())


def guardar(a: dict) -> None:
    with _candado:
        _escribir(a)


def actualizar(cambios: dict) -> dict:
    """Tanda 2.5: lee lo guardado, cambia solo estas claves y lo guarda; devuelve el resultado. Así la ventana no
    borra lo que anotó el notificador (o al revés) con una copia vieja. El notificador corre en otro proceso: entre
    los dos solo queda el hueco de un instante, no el de toda la sesión."""
    with _candado:
        a = {**cargar(), **cambios}
        _escribir(a)
        return a
