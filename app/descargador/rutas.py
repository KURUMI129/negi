"""Dónde vive cada cosa, tanto instalada como en desarrollo."""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
from pathlib import Path, PureWindowsPath

CARPETA_DATOS = "DescargadorDeVideos"
CARPETA_BUILD = "DescargadorDeVideos-build"


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def es_ruta_local(ruta: object) -> bool:
    r"""Ruta absoluta en una unidad del equipo (C:\...). Rechaza rutas de red (\\servidor, //servidor,
    \\?\UNC) y relativas: abrirlas o solo comprobar si existen puede conectar con un servidor ajeno."""
    if not isinstance(ruta, str) or not ruta:
        return False
    p = PureWindowsPath(ruta)
    return bool(re.fullmatch(r"[A-Za-z]:", p.drive)) and p.is_absolute()


# Programas de Windows por ruta completa. Con un nombre suelto, CreateProcess busca primero junto al .exe y en la
# carpeta actual: un taskkill.exe dejado ahí se ejecutaría en vez del de Windows.
# https://docs.python.org/3.13/library/subprocess.html#popen-constructor («use a fully qualified path»)
_PROGRAMAS_WINDOWS = {
    "taskkill.exe": ("System32", "taskkill.exe"),
    "schtasks.exe": ("System32", "schtasks.exe"),
    "explorer.exe": ("explorer.exe",),
    "powershell.exe": ("System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
}


def dir_windows() -> Path:
    """Carpeta de Windows según el sistema, no según %SystemRoot% (una variable la puede cambiar cualquiera)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        largo = ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buf, len(buf))
        if 0 < largo < len(buf):
            return Path(buf.value)
    except (AttributeError, OSError):
        pass  # fuera de Windows (no se usa) o API no disponible
    return Path(r"C:\Windows")


def programa_windows(nombre: str) -> str:
    """Ruta completa de un programa de Windows que usa Negi (taskkill, schtasks, explorer o powershell)."""
    return str(dir_windows().joinpath(*_PROGRAMAS_WINDOWS[nombre]))


def es_instalada() -> bool:
    return bool(getattr(sys, "frozen", False))


def dir_herramientas() -> Path:
    """ffmpeg, ffprobe, deno y la copia inicial de yt-dlp."""
    if es_instalada():
        return Path(sys.executable).parent / "herramientas"
    return _localappdata() / CARPETA_BUILD / "herramientas"


def dir_ui() -> Path:
    if es_instalada():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "descargador" / "ui"
    return Path(__file__).parent / "ui"


def dir_datos() -> Path:
    """Carpeta escribible del usuario: yt-dlp activo y ajustes."""
    personalizada = os.environ.get("DESCARGADOR_DATOS")
    carpeta = Path(personalizada) if personalizada else _localappdata() / CARPETA_DATOS
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def herramienta(nombre: str) -> Path:
    return dir_herramientas() / nombre


_candado_copia = threading.Lock()


def ytdlp_activo() -> Path:
    """Copia de yt-dlp que se puede actualizar sola. Si falta o está vacía, se restaura.

    Se copia a un archivo temporal y luego se renombra: nadie puede ejecutar una copia a medias.
    """
    activo = dir_datos() / "bin" / "yt-dlp.exe"
    with _candado_copia:
        if not activo.is_file() or activo.stat().st_size == 0:
            activo.parent.mkdir(parents=True, exist_ok=True)
            temporal = activo.with_name(f"yt-dlp.{os.getpid()}.tmp")
            shutil.copy2(herramienta("yt-dlp.exe"), temporal)
            os.replace(temporal, activo)
    return activo
