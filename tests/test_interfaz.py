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


# --- Tanda 2.2 (break-ui): datos extremos y lector de pantalla ---

def _funcion_js(nombre: str) -> str:
    js = leer_ui("app.js")
    encontrado = re.search(r"^(?:async )?function " + nombre + r"\(.*?\n\}", js, re.S | re.M)
    assert encontrado, f"falta function {nombre} en app.js"
    return encontrado.group(0)


def _correr_js(codigo: str) -> str:
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node no está instalado")
    return subprocess.run([node, "-e", codigo], capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.parametrize("n, esperado", [(1, "1 video"), (2, "2 videos"), (5000, "5,000 videos"), (0, "0 videos"), ("undefined", "0 videos")])
def test_cantidad_de_videos_en_singular_y_plural(n, esperado):
    salida = _correr_js(_funcion_js("contarVideos") + f"\nprocess.stdout.write(contarVideos({n}))")
    assert salida == esperado
    sin_funcion = leer_ui("app.js").replace(_funcion_js("contarVideos"), "")
    assert not re.search(r"\$\{[^}]*\}\s+videos", sin_funcion), "queda un plural fijo"


@pytest.mark.parametrize("selector", [".mensaje", ".aviso"])
def test_textos_sin_espacios_se_parten(selector):
    """Un enlace largo dentro de un error ensanchaba la ventana de 480 a 514 px."""
    assert "overflow-wrap: anywhere" in _bloque(leer_ui("estilos.css"), selector)


def test_barras_de_progreso_dicen_de_que_video_son():
    js = _funcion_js("crearElemento")
    assert re.search(r'barra\.setAttribute\("aria-label", `[^`]*\$\{e\.titulo\}', js)


def test_barra_indeterminada_no_anuncia_un_valor_viejo():
    assert 'removeAttribute("aria-valuenow")' in _funcion_js("ponerProgreso")


def test_titulos_con_direccion_automatica():
    """Títulos en árabe o hebreo se alinean y recortan del lado correcto."""
    assert 'id="vista-titulo" dir="auto"' in leer_ui("index.html")
    for funcion in ("crearElemento", "cargarHistorial"):
        assert 'titulo.dir = "auto"' in _funcion_js(funcion)


def test_canal_largo_no_esconde_duracion_ni_tamano():
    html, css = leer_ui("index.html"), leer_ui("estilos.css")
    assert re.search(r'id="vista-meta"[^>]*>\s*<span[^>]*id="vista-canal"', html)
    assert 'id="vista-datos"' in html
    assert "flex-shrink: 0" in _bloque(css, ".vista-datos")
    assert "text-overflow: ellipsis" in _bloque(css, ".vista-canal")


def test_campo_de_enlace_con_anillo_de_foco():
    assert "outline: 2px solid var(--acento)" in _bloque(leer_ui("estilos.css"), "input[type=url]:focus-visible")


def test_nombre_de_archivo_recortado_se_puede_leer_completo():
    assert '$("listo-archivo").title' in leer_ui("app.js")


# --- Tanda 72: formato «Imagen» para fotos y carruseles ---

def test_hay_radio_imagen_escondido_de_entrada():
    html = leer_ui("index.html")
    assert re.search(r'<label class="formato" id="formato-imagen" hidden>\s*<input type="radio" name="modo" value="imagen">', html)
    assert '<symbol id="i-imagen"' in html


def test_app_js_habilita_formatos_por_tipo():
    js = leer_ui("app.js")
    assert "function habilitarFormatos(tipo)" in js
    for tipo, modos in {"imagen": '["imagen"]', "fotos_musica": '["imagen", "mp3"]',
                        "carrusel": '["max", "mp4", "mp3", "imagen"]', "video": '["max", "mp4", "mp3"]'}.items():
        assert f"{tipo}: {modos}" in js
    assert "habilitarFormatos(r.tipo" in js


def test_textos_de_fotos():
    js = leer_ui("app.js")
    assert 'imagen: "Imagen"' in js  # NOMBRE_MODO para la cola y el historial
    assert "function textoGuardados(fotos, videos)" in js
    assert '"Fotos con música"' in js and "Carrusel · " in js


def test_cuatro_formatos_en_dos_columnas():
    css = leer_ui("estilos.css")
    assert '.formatos[data-visibles="4"]' in css and '.formatos[data-visibles="1"]' in css


def test_fotos_guardadas_en_femenino_y_boton_ver():
    """Tanda 72: «3 fotos guardadas» (no «guardados») y el botón dice «Ver» si solo hay fotos."""
    js = (UI / "app.js").read_text(encoding="utf-8")
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert '"guardadas"' in js
    assert '<span id="reproducir-texto">Reproducir</span>' in html
    assert '$("reproducir-texto").textContent = soloFotos ? "Ver" : "Reproducir"' in js


# --- Tanda 72.1: varias fotos que solo gallery-dl entiende (tipo «imagen» con fotos > 1) ---

@pytest.mark.parametrize("r, esperado", [('{tipo: "imagen", fotos: 1}', "Imagen"), ('{tipo: "imagen"}', "Imagen"),
                                         ('{tipo: "imagen", fotos: 5}', "5 fotos")])
def test_insignia_de_varias_fotos_del_respaldo(r, esperado):
    js = "\n".join(_funcion_js(f) for f in ("contar", "textoInsignia"))
    assert _correr_js(js + f"\nprocess.stdout.write(textoInsignia({r}))") == esperado
