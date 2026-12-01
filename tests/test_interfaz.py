"""Revisiones estáticas de la interfaz (HTML/CSS/JS) que no necesitan abrir la ventana."""
import re
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parent.parent / "app" / "descargador" / "ui"


def leer_ui(nombre: str) -> str:
    return (UI / nombre).read_text(encoding="utf-8")


def _bloque(css: str, selector: str) -> str:
    """Devuelve la regla completa (con sus bloques anidados) que empieza la línea con ese selector."""
    encontrado = re.search(r"^" + re.escape(selector) + r" \{", css, re.MULTILINE)
    assert encontrado, f"no hay regla {selector}"
    nivel = 0
    for i in range(encontrado.end() - 1, len(css)):
        nivel += {"{": 1, "}": -1}.get(css[i], 0)
        if nivel == 0:
            return css[encontrado.start():i + 1]
    raise AssertionError(f"regla {selector} sin cerrar")


# --- Tanda 2.1: el esqueleto de carga giraba con los destellos de la celebración ---

def test_keyframes_sin_nombres_repetidos():
    nombres = re.findall(r"@keyframes\s+([\w-]+)", leer_ui("estilos.css"))
    repetidos = sorted({n for n in nombres if nombres.count(n) > 1})
    assert repetidos == [], f"@keyframes repetidos (el último pisa al primero): {repetidos}"


def test_animaciones_usadas_estan_definidas():
    css = leer_ui("estilos.css")
    definidas = set(re.findall(r"@keyframes\s+([\w-]+)", css))
    # Nombres en "animation:" (vaya donde vaya en el atajo) y en "animation-name:".
    palabras_css = {"none", "both", "forwards", "backwards", "infinite", "linear", "ease", "ease-in", "ease-out",
                    "ease-in-out", "alternate", "reverse", "normal", "running", "paused", "var", "important"}
    usadas = set()
    for valor in re.findall(r"animation(?:-name)?:\s*([^;}]+)", css):
        usadas |= {p for p in re.findall(r"(?<![\w(-])([a-z][a-z-]*)\b", valor) if p not in palabras_css}
    usadas -= {"cubic-bezier", "steps"}
    assert usadas <= definidas, f"sin @keyframes: {sorted(usadas - definidas)}"


# --- Tanda 2.1: la barra de progreso no seguía el tema ---

@pytest.mark.parametrize("selector", [".barra-relleno", ".barra-progreso.indeterminada::after"])
def test_barra_usa_colores_del_tema(selector):
    regla = _bloque(leer_ui("estilos.css"), selector)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", regla), f"{selector} tiene colores fijos"
    assert "var(--acento)" in regla and "var(--rosa)" in regla


# --- Tanda 2.1: la hoja de Ajustes dejaba escapar el foco con Tab ---

def test_ajustes_es_dialog_nativo():
    html = leer_ui("index.html")
    etiqueta = re.search(r'<dialog[^>]*id="hoja"[^>]*>', html)
    assert etiqueta, "Ajustes debe ser un <dialog>"
    assert 'aria-labelledby="hoja-titulo"' in etiqueta.group(0)
    assert 'closedby="any"' in etiqueta.group(0)
    # El <dialog> modal ya da estas cosas; repetirlas confunde a los lectores de pantalla.
    assert "role=" not in etiqueta.group(0) and "aria-modal" not in etiqueta.group(0)
    assert 'id="velo"' not in html


def test_ajustes_se_abre_como_modal():
    js = leer_ui("app.js")
    assert "showModal()" in js
    assert '"velo"' not in js
    # Esc y el foco de vuelta los maneja el navegador: no debe quedar el manejo a mano de la hoja.
    assert not re.search(r'"Escape"[^\n]*hoja', js)


def test_hoja_cerrada_no_se_dibuja():
    """Un display fijo en .hoja pisaría el display:none del <dialog> cerrado y la hoja nunca se iría."""
    css = leer_ui("estilos.css")
    assert ".velo" not in css
    assert not re.search(r"(?<![-\w])display\s*:", _bloque(css, ".hoja"))
    assert "display: flex" in _bloque(css, ".hoja[open]")


# --- Tanda 2.1 (revisión): el aviso flotante quedaba debajo de la hoja de Ajustes ---

def test_aviso_es_popover_para_verse_sobre_ajustes():
    """La hoja <dialog> vive en la capa superior: solo otro elemento de esa capa (popover) se ve encima."""
    etiqueta = re.search(r'<div[^>]*id="aviso"[^>]*>', leer_ui("index.html")).group(0)
    assert 'popover="manual"' in etiqueta and 'role="status"' in etiqueta
    cuerpo = re.search(r"function aviso\(texto\) \{(.*?)\n\}", leer_ui("app.js"), re.S).group(1)
    assert "showPopover()" in cuerpo and "hidePopover()" in cuerpo
