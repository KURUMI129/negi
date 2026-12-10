"""Tanda 2.5: axe-core revisa la interfaz de PC en cada estado, con los dos temas y en claro y oscuro.

La página se abre en Chromium (el mismo motor que WebView2) con un puente falso (tests/a11y/api_falsa.js).
Antes de revisar, cada estado comprueba que de verdad llegó a esa pantalla: así una página vacía no pasa en verde.
Para correrla: `npm ci --ignore-scripts` dentro de tests/a11y (axe-core 4.14.1, versión fija).
"""
import time
from collections.abc import Callable
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
INDEX = RAIZ / "app" / "descargador" / "ui" / "index.html"
A11Y = Path(__file__).resolve().parent / "a11y"
AXE = A11Y / "node_modules" / "axe-core" / "axe.min.js"
PUENTE = A11Y / "api_falsa.js"
REGLAS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]
ESPERA_MS = 5000

sync_api = pytest.importorskip("playwright.sync_api")
if not AXE.is_file():
    pytest.skip("corre npm ci --ignore-scripts en tests/a11y", allow_module_level=True)


def _esperar(page, expresion: str, arg=None) -> None:
    """Como wait_for_function, pero con evaluate: la CSP de la página (sin 'unsafe-eval') no deja que Playwright
    evalúe texto dentro de ella, y evaluate entra por el protocolo de depuración."""
    limite = time.monotonic() + ESPERA_MS / 1000
    while not page.evaluate(expresion, arg):
        if time.monotonic() > limite:
            raise sync_api.TimeoutError(f"la página no llegó al estado: {expresion[:80]}")
        time.sleep(0.05)


def _visible(page, selector: str) -> None:
    page.wait_for_selector(selector, state="visible", timeout=ESPERA_MS)


def _arrancada(page) -> None:
    _esperar(page, "() => document.getElementById('v-app').textContent === '1.5.1'")


def _vista(page, url: str, titulo: str) -> None:
    _arrancada(page)
    page.fill("#enlace", url)
    page.press("#enlace", "Enter")
    _esperar(
        page, "t => { const v = document.getElementById('vista');"
        " return !v.hidden && !v.classList.contains('cargando')"
        " && document.getElementById('vista-titulo').textContent === window.__negiDatos[t]; }",
        titulo)


def _inicio(page) -> None:
    _arrancada(page)
    _visible(page, "#enlace")


def _vista_video(page) -> None:
    _vista(page, "https://videos.prueba/watch?v=1", "LARGO")


def _vista_fotos(page) -> None:
    _vista(page, "https://fotos.prueba/p/1", "ARABE")


def _cola(page) -> None:
    _arrancada(page)
    page.evaluate("""() => {
        const d = window.__negiDatos;
        window.alEvento({tipo: "cola", elementos: [
            {id: "1", titulo: d.LARGO, modo: "max", calidad: "1080", estado: "descargando", miniatura: d.MINI},
            {id: "2", titulo: d.ARABE, modo: "mp3", calidad: "320", estado: "espera", miniatura: ""}]});
        window.alEvento({tipo: "progreso", id: "1", parte: "video", pct: 42.5, vel: "3.2MiB/s", eta: "00:41"});
        window.alEvento({tipo: "error", titulo: d.ARABE, texto: "El video es privado."});
    }""")
    _esperar(page, "() => document.querySelectorAll('#cola-lista .elemento').length === 2")
    _visible(page, "#mensaje")


def _listo(page) -> None:
    _arrancada(page)
    page.evaluate("""() => window.alEvento({tipo: "listo", archivo: "C:\\\\v\\\\Miku.mp4", titulo: "Miku",
                                             quedan: 0, cantidad: 1})""")
    _visible(page, "#panel-listo")


def _historial(page) -> None:
    _arrancada(page)
    page.click("#tab-historial")
    _esperar(page, "() => document.querySelectorAll('#historial-lista .elemento').length === 2")


def _ajustes(page) -> None:
    _arrancada(page)
    page.click("#btn-ajustes")
    _esperar(page, "() => document.getElementById('v-motor').textContent === '2026.12.06'")
    _visible(page, "#hoja[open]")


def _aviso(page) -> None:
    _arrancada(page)
    page.evaluate("() => window.alEvento({tipo: 'aviso', texto: 'Agregado a la cola: ' + window.__negiDatos.LARGO})")
    _esperar(page, "() => document.getElementById('aviso').matches(':popover-open')")


ESTADOS: dict[str, Callable] = {
    "inicio": _inicio, "vista_video": _vista_video, "vista_fotos": _vista_fotos, "cola": _cola,
    "listo": _listo, "historial": _historial, "ajustes": _ajustes, "aviso": _aviso,
}
TEMAS = ["miku-teto", "clasico"]
ESQUEMAS = ["light", "dark"]


@pytest.fixture(scope="module")
def navegador():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _abrir(navegador, tema: str, esquema: str, roto: bool = False):
    contexto = navegador.new_context(color_scheme=esquema, reduced_motion="reduce",
                                     viewport={"width": 900, "height": 760}, locale="es-MX")
    contexto.add_init_script(f"window.__negiTema = {tema!r};" + ("window.__negiPrueba = 'roto';" if roto else ""))
    contexto.add_init_script(path=str(PUENTE))
    page = contexto.new_page()
    page.goto(INDEX.as_uri())
    return contexto, page


def revisar(page) -> list[dict]:
    """Infracciones de axe en la página tal como está (sin apagar ninguna regla)."""
    page.evaluate(AXE.read_text(encoding="utf-8"))
    return page.evaluate(
        "r => axe.run(document, {runOnly: {type: 'tag', values: r}, resultTypes: ['violations']})"
        ".then(x => x.violations.map(v => ({id: v.id, impact: v.impact, ayuda: v.helpUrl,"
        " nodos: v.nodes.map(n => n.target.join(' ') + ' → ' + n.failureSummary)})))",
        REGLAS)


def _explicar(infracciones: list[dict]) -> str:
    lineas = []
    for v in infracciones:
        lineas.append(f"- {v['id']} ({v['impact']}) {v['ayuda']}")
        lineas.extend(f"    {n}" for n in v["nodos"][:5])
    return "\n".join(lineas)


@pytest.mark.parametrize("esquema", ESQUEMAS)
@pytest.mark.parametrize("tema", TEMAS)
@pytest.mark.parametrize("estado", list(ESTADOS))
def test_sin_infracciones(navegador, estado, tema, esquema):
    contexto, page = _abrir(navegador, tema, esquema)
    try:
        ESTADOS[estado](page)
        infracciones = revisar(page)
    finally:
        contexto.close()
    assert infracciones == [], "axe encontró:\n" + _explicar(infracciones)


def test_cordura_falla_si_no_llega_al_estado(navegador):
    """Con el puente roto la app no arranca: el estado debe fallar en vez de dejar revisar una página vacía."""
    contexto, page = _abrir(navegador, "miku-teto", "light", roto=True)
    try:
        with pytest.raises(sync_api.TimeoutError):
            _inicio(page)
    finally:
        contexto.close()
