"""Historial de descargas (últimas 100). Quitar algo del historial nunca borra el archivo."""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import uuid
from pathlib import Path

from . import rutas

MAXIMO = 100
_candado = threading.Lock()


def _archivo() -> Path:
    return rutas.dir_datos() / "historial.json"


def _leer(para_escribir: bool = False) -> list[dict]:
    """Con `para_escribir`, nunca devuelve [] sobre un historial que existe pero no se pudo leer: así una escritura
    no lo borra. Uno bloqueado (OneDrive, antivirus) lanza OSError; uno dañado se guarda aparte antes."""
    try:
        datos = json.loads(_archivo().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except OSError as e:
        if para_escribir:
            raise
        logging.getLogger(__name__).warning("No se pudo leer el historial: %s", e)
        return []
    except ValueError:
        datos = None
    if not isinstance(datos, list):
        if para_escribir:
            _apartar_corrupto()
        return []
    return [e for e in datos if isinstance(e, dict) and "id" in e]


def _apartar_corrupto() -> None:
    """Un historial dañado no se sobrescribe: se guarda aparte por si se quiere recuperar a mano. Si no se
    puede apartar, lanza OSError y la escritura no ocurre."""
    sello = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    _archivo().rename(_archivo().with_name(f"historial.corrupto-{sello}-{uuid.uuid4().hex[:4]}.json"))


def _escribir(lista: list[dict]) -> None:
    temporal = _archivo().with_suffix(".tmp")
    temporal.write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")
    temporal.replace(_archivo())


def cargar() -> list[dict]:
    """Lista del más nuevo al más viejo; `existe` dice si el archivo sigue en su lugar."""
    with _candado:
        lista = _leer()
    for e in lista:
        # Nunca se sondea una ruta de red: exists() sobre \\servidor\... conecta con ese servidor.
        e["existe"] = rutas.es_ruta_local(e.get("archivo")) and Path(e["archivo"]).exists()
    return lista


def agregar(entrada: dict) -> dict:
    nueva = {**entrada, "id": uuid.uuid4().hex[:12], "fecha": dt.datetime.now().isoformat(timespec="minutes")}
    nueva.pop("existe", None)
    with _candado:
        _escribir([nueva, *_leer(para_escribir=True)][:MAXIMO])
    return nueva


def quitar(ident: str) -> None:
    with _candado:
        _escribir([e for e in _leer(para_escribir=True) if e.get("id") != ident])


def contiene(ruta: str) -> bool:
    with _candado:
        return any(e.get("archivo") == ruta for e in _leer())
