"""Registro de los errores que la app tolera sin molestar a la usuaria (antes se tragaban en silencio).

Vive en %LOCALAPPDATA%\\DescargadorDeVideos\\registro\\negi.log y rota solo: nunca pasa de unos 2 MB.
No se guardan enlaces ni nada que salga de la red a propósito; solo qué falló y dónde.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import shutil
import time
from pathlib import Path

from . import rutas

ARCHIVO = "negi.log"
TAMANO_MAX = 512 * 1024  # bytes por archivo antes de rotar
COPIAS = 3  # negi.log.1 … negi.log.3
TOPE_SIN_ROTAR = 4  # si no se puede rotar, el archivo crece como mucho hasta 4 veces TAMANO_MAX
LARGO_MAX = 4000  # caracteres por entrada: un error con un texto gigante no llena el registro
REINTENTO_ROTAR = 60  # segundos entre intentos de rotar cuando ni renombrar ni copiar se pudo

_raiz = logging.getLogger("descargador")
# Lo que un visor o splitlines() toman como salto de línea (o escapes de color de consola) se cambia por «?».
# Tanda 2.5 (privacidad): de un enlace solo queda el servidor (esquema://servidor/…), venga de donde venga.
_ENLACE = re.compile(r"(\b[A-Za-z][\w+.-]{0,15}://[^/\s'\"<>]+)[^\s'\"<>]*")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]")


class _Formato(logging.Formatter):
    """Una entrada = una línea con fecha. Lo que venga después (traceback o saltos metidos en un título o
    en un error) va sangrado, así nadie puede fabricar una entrada falsa con un salto de línea."""

    def format(self, record: logging.LogRecord) -> str:
        texto = super().format(record)
        if len(texto) > LARGO_MAX:
            texto = texto[:LARGO_MAX] + " …[recortado]"
        texto = _ENLACE.sub(r"\1/…", texto)  # después de recortar: nunca sobre un texto enorme
        texto = _CONTROL.sub("?", texto.replace("\r\n", "\n").replace("\r", "\n"))
        return texto.replace("\n", "\n    ")


class _Rotativo(logging.handlers.RotatingFileHandler):
    """Si otra ventana de Negi tiene el archivo abierto, Windows no deja renombrarlo para rotar. Entonces se copia a
    negi.log.1 y se vacía (las copias viejas ya se movieron). Si ni eso se puede, se sigue en el mismo archivo,
    pero nunca más allá de TOPE_SIN_ROTAR veces el tamaño normal."""

    _atascado = False
    _proximo_intento = 0.0

    def shouldRollover(self, record: logging.LogRecord) -> bool:  # noqa: N802 - nombre de logging
        # Atascado: no se reintenta en cada línea (cada intento mueve .1→.2→.3 y acabaría borrando las copias).
        if self._atascado and time.monotonic() < self._proximo_intento:
            return False
        return bool(super().shouldRollover(record))

    def doRollover(self) -> None:  # noqa: N802 - nombre de logging
        try:
            super().doRollover()
            self._atascado = False
            return
        except OSError:
            pass
        try:
            shutil.copyfile(self.baseFilename, self.rotation_filename(self.baseFilename + ".1"))
            modo, self._atascado = "w", False
        except OSError:
            modo, self._atascado = "a", True
            self._proximo_intento = time.monotonic() + REINTENTO_ROTAR
        if self.stream is None:
            self.stream = open(self.baseFilename, modo, encoding=self.encoding, errors=self.errors)  # noqa: SIM115

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if self.shouldRollover(record):
                self.doRollover()
            if self._atascado and self.stream.tell() >= self.maxBytes * TOPE_SIN_ROTAR:
                return  # la otra ventana sigue abierta y ya se llegó al tope: no se llena el disco
            logging.FileHandler.emit(self, record)
        except Exception:  # noqa: BLE001 - igual que logging: el registro nunca tumba la app
            self.handleError(record)


def _es_enlace(ruta: Path) -> bool:
    return ruta.is_symlink() or ruta.is_junction()


def configurar() -> Path | None:
    """Prepara el registro una sola vez. Si no se puede (sin permiso, carpeta convertida en enlace), la app
    sigue igual, sin registro. Devuelve la ruta del archivo o None."""
    for h in _raiz.handlers:
        if isinstance(h, _Rotativo):
            return Path(h.baseFilename)
    try:
        carpeta = rutas.dir_datos() / "registro"
        if _es_enlace(carpeta):
            return None  # alguien la redirigió a otra carpeta: no se escribe fuera de la de Negi
        carpeta.mkdir(exist_ok=True)
        archivo = carpeta / ARCHIVO
        if _es_enlace(archivo):
            return None
        manejador = _Rotativo(
            archivo, maxBytes=TAMANO_MAX, backupCount=COPIAS, encoding="utf-8", delay=True)
    except OSError:
        return None
    manejador.setFormatter(_Formato("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    _raiz.addHandler(manejador)
    _raiz.setLevel(logging.INFO)
    return archivo


def cerrar() -> None:
    """Suelta el archivo (al cerrar la app o en las pruebas)."""
    for h in list(_raiz.handlers):
        if isinstance(h, _Rotativo):
            _raiz.removeHandler(h)
            h.close()
