"""Actualiza Negi desde GitHub Releases: busca la última versión, baja el instalador,
comprueba su huella SHA-256 y lo ejecuta en silencio."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

# Repositorio público donde se publican las versiones ("usuario/repositorio").
REPO = "KURUMI129/negi"
INSTALADOR = "Negi-Setup.exe"
MAX_TAMANO = 400 * 1024 * 1024  # el instalador real pesa ~114 MB; nada más grande se acepta
ORIGENES_PERMITIDOS = ("https://github.com/", "https://objects.githubusercontent.com/")
_HASH = re.compile(r"\b[0-9a-fA-F]{64}\b")
PREFIJO_CARPETA = "negi-instalador-"
VIDA_CARPETA = 24 * 3600  # una carpeta de instalador más vieja ya no se está usando


def _numeros(version: str) -> tuple[int, ...] | None:
    v = version.strip().lstrip("vV")
    if not re.fullmatch(r"\d+(\.\d+)*", v):
        return None
    return tuple(int(x) for x in v.split("."))


def es_mas_nueva(remota: str, local: str) -> bool:
    r, l = _numeros(remota), _numeros(local)
    if r is None or l is None:
        return False
    largo = max(len(r), len(l))
    return r + (0,) * (largo - len(r)) > l + (0,) * (largo - len(l))


def leer_lanzamiento(datos: dict) -> dict | None:
    """Extrae versión, notas y enlaces del JSON de GitHub. Solo acepta enlaces de GitHub."""
    archivos = {a.get("name"): a.get("browser_download_url", "") for a in datos.get("assets") or []}
    instalador, huella = archivos.get(INSTALADOR, ""), archivos.get(INSTALADOR + ".sha256", "")
    if not (destino_permitido(instalador) and destino_permitido(huella)):
        return None
    return {"version": (datos.get("tag_name") or "").lstrip("vV"), "notas": datos.get("body") or "",
            "instalador": instalador, "sha256": huella}


HOSTS_PERMITIDOS = {"github.com", "api.github.com", "objects.githubusercontent.com",
                    "release-assets.githubusercontent.com"}


def destino_permitido(url: str) -> bool:
    """Solo https y solo servidores de GitHub (también para cada redirección)."""
    p = urllib.parse.urlsplit(url)
    return p.scheme == "https" and (p.hostname or "").lower() in HOSTS_PERMITIDOS


class _SoloGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not destino_permitido(newurl):
            raise urllib.error.URLError(f"redirección no permitida: {urllib.parse.urlsplit(newurl).hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_abridor = urllib.request.build_opener(_SoloGitHub)


def _abrir(url: str, timeout: float = 15):
    if not destino_permitido(url):
        raise urllib.error.URLError("dirección no permitida")
    req = urllib.request.Request(url, headers={"User-Agent": "Negi", "Accept": "application/vnd.github+json"})
    return _abridor.open(req, timeout=timeout)


def elegir_mas_nueva(lanzamientos: list[dict]) -> dict | None:
    """La versión publicada (no borrador ni de prueba) más nueva que traiga el instalador de Windows.
    Así una versión que solo trae el APK de Android no confunde a la app de Windows."""
    mejor = None
    for datos in lanzamientos:
        if not isinstance(datos, dict) or datos.get("draft") or datos.get("prerelease"):
            continue
        info = leer_lanzamiento(datos)
        if info and _numeros(info["version"]) and (mejor is None or es_mas_nueva(info["version"], mejor["version"])):
            mejor = info
    return mejor


def buscar(version_local: str) -> dict | None:
    """Devuelve la info de una versión más nueva, o None (sin internet, sin versión nueva, repo sin configurar)."""
    if REPO.startswith("PENDIENTE"):
        return None
    try:
        with _abrir(f"https://api.github.com/repos/{REPO}/releases?per_page=20") as r:
            datos = json.load(r)
        info = elegir_mas_nueva(datos if isinstance(datos, list) else [])
    except (OSError, ValueError) as e:
        logging.getLogger(__name__).info("No se pudo buscar una versión nueva de Negi: %s", e)
        return None
    return info if info and es_mas_nueva(info["version"], version_local) else None


def verificar(archivo: Path, texto_huella: str) -> bool:
    m = _HASH.search(texto_huella or "")
    if not m:
        return False
    h = hashlib.sha256()
    with open(archivo, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest().lower() == m.group(0).lower()


def barrer_instaladores_viejos() -> None:
    """Borra las carpetas de instaladores de Negi de días anteriores (nunca enlaces ni carpetas de otros)."""
    try:
        carpetas = list(Path(tempfile.gettempdir()).glob(PREFIJO_CARPETA + "*"))
    except OSError:
        return
    limite = time.time() - VIDA_CARPETA
    for c in carpetas:
        try:
            if c.is_symlink() or c.is_junction() or not c.is_dir() or c.stat().st_mtime > limite:
                continue
            shutil.rmtree(c, ignore_errors=True)
        except OSError as e:
            logging.getLogger(__name__).warning("No se pudo revisar el instalador viejo %s: %s", c.name, e)


def descargar_e_instalar(info: dict, al_progreso: Callable[[float], None]) -> str | None:
    """Baja el instalador, lo verifica y lo lanza. Devuelve None si todo bien, o un mensaje de error."""
    if _numeros(info.get("version", "")) is None:  # solo números y puntos: nunca una ruta
        return "La versión publicada no es válida; no se instaló nada."
    barrer_instaladores_viejos()
    # Carpeta nueva con nombre al azar: nadie puede dejar preparado un "Negi-Setup-x.exe" con el nombre de siempre.
    try:
        carpeta = Path(tempfile.mkdtemp(prefix=PREFIJO_CARPETA, dir=tempfile.gettempdir()))
    except OSError:
        return "No hay espacio o permiso en la carpeta temporal para bajar la actualización."
    destino = carpeta / f"Negi-Setup-{info['version']}.exe"
    try:
        with _abrir(info["sha256"]) as r:
            huella = r.read(4096).decode("utf-8", "replace")
        with _abrir(info["instalador"], timeout=60) as r, open(destino, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            if total > MAX_TAMANO:
                raise OSError("archivo demasiado grande")
            hecho = 0
            for bloque in iter(lambda: r.read(1 << 20), b""):
                hecho += len(bloque)
                if hecho > MAX_TAMANO:  # el servidor mintió sobre el tamaño
                    raise OSError("archivo demasiado grande")
                f.write(bloque)
                if total:
                    al_progreso(hecho * 100 / total)
    except (OSError, ValueError) as e:
        logging.getLogger(__name__).warning("Falló la descarga de la actualización de Negi: %s", e)
        shutil.rmtree(carpeta, ignore_errors=True)
        return "No se pudo descargar la actualización. Revisa tu conexión e inténtalo más tarde."
    if not verificar(destino, huella):
        shutil.rmtree(carpeta, ignore_errors=True)
        return "La actualización descargada no pasó la verificación de seguridad y se borró."
    # El instalador cierra Negi, lo actualiza y lo vuelve a abrir solo.
    try:
        subprocess.Popen([str(destino), "/SILENT", "/CURRENTUSER", "/NORESTART"], close_fds=True)
    except OSError as e:
        logging.getLogger(__name__).warning("Windows no dejó abrir el instalador: %s", e)
        shutil.rmtree(carpeta, ignore_errors=True)
        return "Windows no dejó abrir el instalador (¿lo bloqueó el antivirus?). Inténtalo más tarde."
    return None
