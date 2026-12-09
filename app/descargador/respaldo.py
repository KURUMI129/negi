"""Tanda 72.1: gallery-dl como respaldo de yt-dlp para las fotos de X, TikTok y Bluesky.

Solo entra cuando yt-dlp no puede (un tuit con foto da «Unsupported URL»; yt-dlp no acepta tiktok.com/@…/photo/…).
Aquí todo es puro: qué sitios, los argumentos fijos, leer la ficha de «-j» y elegir las imágenes ya bajadas.
Fuente: gallery-dl 1.32.22, option.py (opciones), job.py (DataJob: lista de mensajes [2, kwdict] y [3, url, kwdict])
y extractor/common.py (la caché se lee con pickle.loads).
"""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from . import imagenes

SITIOS_RESPALDO = ("x.com", "twitter.com", "tiktok.com", "bsky.app")
MAX_ELEMENTOS = imagenes.MAX_ELEMENTOS
_MENSAJE_URL = 3  # gallery_dl.message.Message.Url
_EXT_FOTO = frozenset({"jpg", "jpeg", "png", "webp", "gif"})
_CLAVES_TITULO = ("content", "desc", "title")
_CLAVES_ID = ("tweet_id", "id", "post_id")

# Siempre y en este orden: no hay forma de quitarlas ni de añadir otras desde fuera.
#  --config-ignore: un config.json en %APPDATA%\gallery-dl o en HOME puede activar el postprocesador «exec».
#  --no-postprocessors, --no-input: nada se ejecuta ni se pregunta.
#  --cache-file: la caché por defecto se lee con pickle; una plantada ejecutaría código. Se usa una nueva por trabajo.
_FIJAS = ["--config-ignore", "--no-postprocessors", "--no-input", "--no-colors", "--no-mtime",
          "--http-timeout", "15", "--filesize-max", "50M", "--range", f"1-{MAX_ELEMENTOS}"]


@dataclass(frozen=True)
class FichaRespaldo:
    titulo: str
    id: str
    fotos: int
    miniatura: str


def usa_respaldo(url: str) -> bool:
    """¿El enlace es de un sitio donde gallery-dl puede dar las fotos que yt-dlp no da?"""
    try:
        host = (urllib.parse.urlsplit(url.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in SITIOS_RESPALDO)


def argumentos(url: str, temporal: Path, *, ficha: bool) -> list[str]:
    """Argumentos de gallery-dl (sin el programa). La URL va después de «--»: nunca se lee como opción.
    El nombre de cada archivo lo pone Negi ({num}.{extension}), nunca el sitio."""
    destino = ["-j"] if ficha else ["-D", str(temporal / "gdl"), "-f", "{num:>02}.{extension}"]
    return [*_FIJAS, "--cache-file", str(temporal / "gdl-cache.sqlite3"), *destino, "--", url]


def _texto(datos: dict, claves: tuple[str, ...]) -> str:
    for clave in claves:
        valor = datos.get(clave)
        if isinstance(valor, (str, int)) and not isinstance(valor, bool) and str(valor).strip():
            return str(valor).strip()
    return ""


def leer_ficha(salida: str) -> FichaRespaldo | None:
    """Ficha de «gallery-dl -j». None si no es la lista esperada o si no trae ninguna foto."""
    try:
        mensajes = json.loads(salida)
    except (ValueError, RecursionError):
        return None
    if not isinstance(mensajes, list):
        return None
    fotos: list[tuple[str, dict]] = []
    for m in mensajes:
        if (isinstance(m, list) and len(m) >= 3 and m[0] == _MENSAJE_URL and isinstance(m[1], str)
                and isinstance(m[2], dict) and str(m[2].get("extension", "")).lower() in _EXT_FOTO):
            fotos.append((m[1], m[2]))
            if len(fotos) >= MAX_ELEMENTOS:
                break
    if not fotos:
        return None
    url, datos = fotos[0]
    return FichaRespaldo(_texto(datos, _CLAVES_TITULO), _texto(datos, _CLAVES_ID), len(fotos), url)


def elegir_imagenes(carpeta: Path) -> list[tuple[Path, str]]:
    """Las imágenes de verdad que dejó gallery-dl, en orden: se revisan por sus bytes (como el camino A) y lo demás
    (videos, HTML o un .exe disfrazado) se ignora. Sin bajar a subcarpetas ni seguir enlaces."""
    try:
        archivos = sorted((p for p in carpeta.iterdir() if p.is_file() and not p.is_symlink()), key=lambda p: p.name)
    except OSError:
        return []
    elegidas: list[tuple[Path, str]] = []
    for archivo in archivos:
        try:
            with archivo.open("rb") as f:
                ext, _, _ = imagenes.revisar_imagen(f.read(imagenes.MAX_CABECERA))
        except (OSError, imagenes.ImagenRechazada):
            continue
        elegidas.append((archivo, ext))
        if len(elegidas) >= MAX_ELEMENTOS:
            break
    return elegidas
