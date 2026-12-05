"""Lo único que la ventana puede llamar desde JavaScript.

pywebview resuelve el nombre que manda la página con getattr por cada punto ("_recientes.add",
"_ventana.gui.os.system"...). Por eso la ventana no recibe el objeto Api: recibe funciones sueltas, una por
método público, y un js_api vacío que no tiene ningún atributo. Cada función revisa además que la página que
la llama sea la interfaz de Negi y no otra que haya entrado en la ventana (por ejemplo, al soltar un enlace).
"""

from __future__ import annotations

import inspect
from typing import Any, Callable
from urllib.parse import urlsplit


class SinAtributos:
    """js_api vacío: cualquier nombre que pida la página (incluso __class__) no existe."""

    __slots__ = ()

    def __getattribute__(self, nombre: str) -> Any:
        raise AttributeError(nombre)

    def __dir__(self) -> list[str]:
        return []


def _publicos(api: object) -> list[str]:
    tipo = type(api)
    return sorted(n for n in dir(tipo) if not n.startswith("_") and inspect.isfunction(getattr(tipo, n)))


def _envolver(nombre: str, metodo: Callable[..., Any], es_de_confianza: Callable[[], bool]) -> Callable[..., Any]:
    def llamada(*args: Any) -> Any:
        if not es_de_confianza():
            raise PermissionError("Solo la interfaz de Negi puede usar esta función.")
        return metodo(*args)

    llamada.__name__ = llamada.__qualname__ = nombre
    return llamada


def funciones(api: object, es_de_confianza: Callable[[], bool]) -> list[Callable[..., Any]]:
    """Una función por cada método público de `api`, con el mismo nombre."""
    return [_envolver(n, getattr(api, n), es_de_confianza) for n in _publicos(api)]


def _misma_pagina(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    x, y = urlsplit(a), urlsplit(b)
    return (x.scheme, x.netloc, x.path) == (y.scheme, y.netloc, y.path)


def exponer(ventana: Any, api: object) -> None:
    """Expone las funciones de `api` en la ventana; solo responden mientras la ventana muestra la interfaz."""
    interfaz: dict[str, str] = {}

    def es_de_confianza() -> bool:
        # real_url es la dirección con que pywebview sirve index.html; se fija la primera vez que existe, para
        # que un load_url posterior (que también cambia real_url) no convierta otra página en "la interfaz".
        if "url" not in interfaz and ventana.real_url:
            interfaz["url"] = ventana.real_url
        return _misma_pagina(ventana.get_current_url(), interfaz.get("url"))

    ventana.expose(*funciones(api, es_de_confianza))
