"""Ataques reales contra Negi (pruebas de seguridad locales, autorizadas por la dueña).

Cada prueba intenta tumbar o abusar de la app; si alguna falla, hay una vulnerabilidad.
"""

import sys
import threading

import pytest

from descargador import motor, rutas
from descargador.api import Api

_EXPLORER = rutas.programa_windows("explorer.exe")


@pytest.fixture
def api(datos):
    return Api()


# ---- 1. Caracter nulo: no debe dejar la descarga ni la cola colgadas ----

def test_ataque_nulo_en_descarga_termina_con_error(monkeypatch, tmp_path):
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", "pass", *args])
    final = threading.Event()
    eventos = []

    def al(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            final.set()

    motor.Descarga("https://x.com/v\x00--exec calc", "max", str(tmp_path), al).iniciar()
    assert final.wait(10), "la descarga se quedó colgada para siempre"
    assert eventos[-1]["tipo"] == "error"


def test_ataque_nulo_en_vista_previa(api):
    r = api.vista_previa("https://x.com/v\x00")
    assert r["ok"] is False


# ---- 2/3. Enlaces gigantes o que no son de internet ----

@pytest.mark.parametrize("url", [
    "https://x.com/" + "a" * 1_000_000,           # 1 MB
    "file:///C:/Windows/win.ini",                  # leer archivos locales
    "FILE:///C:/Users",                            # mayúsculas
    "javascript:alert(1)",
    "\\\\servidor\\compartido\\x.mp4",            # ruta de red de Windows
    "C:\\Windows\\System32\\calc.exe",
    "https://x.com/\nv",                           # salto de línea
    "https://you​tube.com/watch?v=1",         # espacio invisible que disfraza el dominio
    "https://‮moc.ebutuoy/watch?v=1",         # texto al revés (RTL override)
    "https://youtube.com﻿/watch?v=1",          # marca invisible BOM
])
def test_ataque_enlaces_no_validos_se_rechazan(api, url):
    assert api.agregar_a_cola(url, "max", "") is None
    assert api.vista_previa(url)["ok"] is False
    assert api.cola() == []


def test_enlace_normal_sigue_funcionando(api, monkeypatch):
    monkeypatch.setattr(api._cola, "agregar", lambda *a, **k: "id1")
    assert api.agregar_a_cola("https://www.youtube.com/watch?v=jNQXAC9IVRw", "max", "") == "id1"
    assert api.agregar_a_cola("youtu.be/jNQXAC9IVRw", "max", "") == "id1"  # sin https:// también vale


# ---- 5. La ventana solo ve las funciones que necesita ----

def test_superficie_minima_expuesta_a_la_ventana():
    publicos = {n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))}
    assert publicos == {
        "abrir_carpeta", "abrir_licencias", "actualizar_app", "agregar_a_cola", "buscar_actualizacion",
        "cambiar_aviso_cerrada", "cambiar_celebracion", "cambiar_tema", "cola", "descargar", "elegir_carpeta", "error_recorte", "historial", "info", "llamar_atencion", "portapapeles",
        "quitar_de_cola", "quitar_historial", "reproducir", "revisar_espacio", "version_motor", "vista_previa"}


# ---- 6. Actualizador contra un servidor malicioso (simulado) ----

def test_ataque_redireccion_a_sitio_malicioso():
    import urllib.error
    import urllib.request
    from descargador import actualizador
    req = urllib.request.Request("https://github.com/KURUMI129/negi/releases/download/v9/Negi-Setup.exe")
    with pytest.raises(urllib.error.URLError):
        actualizador._SoloGitHub().redirect_request(req, None, 302, "Found", {}, "https://malo.example/virus.exe")
    with pytest.raises(urllib.error.URLError):
        actualizador._SoloGitHub().redirect_request(req, None, 302, "Found", {}, "http://release-assets.githubusercontent.com/x")


class _RespuestaFalsa:
    def __init__(self, cuerpo: bytes, largo: int | None = None):
        import io
        self._b = io.BytesIO(cuerpo)
        self.headers = {"Content-Length": str(largo if largo is not None else len(cuerpo))}

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _info():
    from descargador import actualizador
    return {"version": "9.9.9", "notas": "", "sha256": "https://github.com/x/negi/releases/download/v9.9.9/h",
            "instalador": "https://github.com/x/negi/releases/download/v9.9.9/Negi-Setup.exe"}


def test_ataque_archivo_gigante_no_llena_el_disco(monkeypatch, tmp_path):
    from descargador import actualizador
    monkeypatch.setattr(actualizador.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(actualizador, "MAX_TAMANO", 1024)
    lanzados = []
    monkeypatch.setattr(actualizador.subprocess, "Popen", lambda *a, **k: lanzados.append(a))

    def abrir(url, timeout=15):
        if url.endswith("/h"):
            return _RespuestaFalsa(b"0" * 64)
        return _RespuestaFalsa(b"x" * 10_000, largo=0)  # miente sobre el tamaño

    monkeypatch.setattr(actualizador, "_abrir", abrir)
    assert actualizador.descargar_e_instalar(_info(), lambda p: None) is not None
    assert lanzados == [] and list(tmp_path.iterdir()) == []


def test_ataque_huella_falsa_no_instala(monkeypatch, tmp_path):
    from descargador import actualizador
    monkeypatch.setattr(actualizador.tempfile, "gettempdir", lambda: str(tmp_path))
    lanzados = []
    monkeypatch.setattr(actualizador.subprocess, "Popen", lambda *a, **k: lanzados.append(a))
    monkeypatch.setattr(actualizador, "_abrir", lambda url, timeout=15: _RespuestaFalsa(
        b"f" * 64 if url.endswith("/h") else b"VIRUS"))
    assert actualizador.descargar_e_instalar(_info(), lambda p: None) is not None
    assert lanzados == [] and list(tmp_path.iterdir()) == []


def test_ataque_bajar_a_version_vieja():
    from descargador import actualizador
    vieja = {"tag_name": "v0.1.0", "assets": [
        {"name": "Negi-Setup.exe", "browser_download_url": "https://github.com/x/negi/releases/download/v0.1.0/Negi-Setup.exe"},
        {"name": "Negi-Setup.exe.sha256", "browser_download_url": "https://github.com/x/negi/releases/download/v0.1.0/h"}]}
    info = actualizador.elegir_mas_nueva([vieja])
    assert info and not actualizador.es_mas_nueva(info["version"], "1.3.0")


# ---- 7. Recorte: tiempos maliciosos o imposibles ----

@pytest.mark.parametrize("texto,esperado", [
    ("1:20", 80.0), ("01:02:03", 3723.0), ("90", 90.0), ("0:05.5", 5.5), (" 2:00 ", 120.0),
])
def test_leer_tiempo_valido(texto, esperado):
    from descargador.api import leer_tiempo
    assert leer_tiempo(texto) == esperado


@pytest.mark.parametrize("texto", [
    "1:20; calc", "--exec calc", "-5", "1:99", "99999:99", "25:00:00", "1:2:3:4", "1e9", "1:20\x00",
    "１:２０", "a" * 5000, "", "nan", "inf",
])
def test_ataque_tiempos_maliciosos(texto):
    from descargador.api import leer_tiempo
    assert leer_tiempo(texto) is None


def test_recorte_imposible_se_explica(api):
    assert api.error_recorte("2:00", "1:00", 300) == "«Desde» debe ser antes que «Hasta»."
    assert api.error_recorte("0:10", "9:00", 300) == "«Hasta» pasa del final del video (5:00)."
    assert api.error_recorte("1:20; calc", "", 300) == "Escribe los tiempos así: 1:20 o 1:02:03."
    assert api.error_recorte("", "", 300) is None
    assert api.error_recorte("1:00", "", 300) is None  # sin «Hasta» = hasta el final


def test_ataque_recorte_no_llega_a_la_cola(api, monkeypatch):
    llamadas = []
    monkeypatch.setattr(api._cola, "agregar", lambda *a, **k: llamadas.append(k) or "x")
    assert api.agregar_a_cola("https://x.com/v", "max", "", desde="1:00; calc", hasta="2:00") is None
    assert api.agregar_a_cola("https://x.com/v", "max", "", subtitulos="--exec") is None
    assert llamadas == []
    assert api.agregar_a_cola("https://x.com/v", "max", "", subtitulos="dentro", desde="1:20", hasta="2:05",
                              duracion=300) == "x"
    assert llamadas[-1]["recorte"] == (80.0, 125.0)
    assert llamadas[-1]["subtitulos"] == "no"  # con recorte se desactivan (yt-dlp los deja desfasados)


# ---- 4. Inundar la cola ----

def test_ataque_inundar_la_cola(api, monkeypatch):
    agregados = []
    monkeypatch.setattr(api._cola, "agregar", lambda *a, **k: agregados.append(1) or str(len(agregados)))
    monkeypatch.setattr(api._cola, "elementos", lambda: [{}] * len(agregados))
    resultados = [api.agregar_a_cola(f"https://x.com/{i}", "max", "") for i in range(5000)]
    assert len(agregados) <= Api.MAX_COLA
    assert resultados[-1] is None


# ---- Tanda Miku × Teto: ajustes de apariencia manipulados ----
import json
import re
from pathlib import Path

def test_ataque_ajustes_json_enorme_no_rompe_el_arranque(datos):
    from descargador import ajustes
    datos.mkdir(parents=True, exist_ok=True)
    (datos / "ajustes.json").write_text('{"tema": "' + "A" * 10_000_000 + '", "celebrar": "si"}', encoding="utf-8")
    a = ajustes.cargar()
    assert a["tema"] == "miku-teto" and len(json.dumps(a)) < 5_000


def test_ataque_ajustes_json_con_tipos_y_claves_raras(datos):
    from descargador import ajustes
    datos.mkdir(parents=True, exist_ok=True)
    (datos / "ajustes.json").write_text(json.dumps({
        "tema": {"__proto__": "clasico"}, "celebrar": True, "__class__": "x", "tema ": "clasico",
        "carpeta": ["C:\\"]}), encoding="utf-8")
    a = ajustes.cargar()
    assert a["tema"] == "miku-teto" and a["celebrar"] == "si"
    assert "__class__" not in a and "tema " not in a


def test_ataque_cambiar_tema_desde_la_ventana_con_basura(datos):
    api = Api()
    for malo in ("clasico; background:url(//evil)", "miku-teto\n", " clasico", "CLASICO", "\u200bclasico",
                 "clasico\"><script>", 1e309, True, b"clasico", object()):
        assert api.cambiar_tema(malo) is False
    assert api.info()["tema"] == "miku-teto"


def test_la_interfaz_solo_acepta_temas_de_la_lista():
    js = (Path(__file__).resolve().parent.parent / "app" / "descargador" / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'const TEMAS = ["miku-teto", "clasico"];' in js
    assert "TEMAS.includes(nombre) ? nombre : TEMAS[0]" in js
    # innerHTML solo con texto fijo, nunca con datos
    for linea in re.findall(r"innerHTML\s*=\s*(.+)", js):
        assert re.fullmatch(r"'[^'`$]*';", linea.strip()), linea


def test_ataque_textos_libres_enormes_no_llegan_a_la_ventana(datos):
    datos.mkdir(parents=True, exist_ok=True)
    (datos / "ajustes.json").write_text(json.dumps({"ultima_revision": "9" * 20_000_000, "ultima_avisada": "1" * 500}),
                                        encoding="utf-8")
    info = Api().info()
    assert info["ultima_revision"] == "" and info["ultima_avisada"] == "" and len(json.dumps(info)) < 5_000


# ---- Tanda 2.3 (auditoría de seguridad del 2026-12-04): ataques confirmados en local ----

RED_UNC = "\\\\127.0.0.1\\negiprueba\\x.mp4"  # ruta de red de prueba (loopback)


def _final_de(descarga_args, monkeypatch, falso, carpeta, lista=False):
    """Corre motor.Descarga con un yt-dlp falso (script de Python) y devuelve el evento final."""
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", falso, *args])
    eventos, fin = [], threading.Event()

    def al(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    motor.Descarga(*descarga_args, str(carpeta), al, lista=lista).iniciar()
    assert fin.wait(20), "la descarga no terminó"
    return eventos[-1]


def test_todo_comando_de_ytdlp_ignora_conf_y_plugins(monkeypatch):
    # También -U y --version: un yt-dlp.conf o un plugin no deben colarse por la vía de actualizar.
    from pathlib import Path
    vistos = []

    class Proceso:
        returncode = 0

        def __init__(self, cmd, **_):
            self.args = cmd
            vistos.append(cmd)

        def communicate(self, timeout=None):
            return b"Latest version: x\nyt-dlp is up to date", b""

    monkeypatch.setattr(motor.rutas, "ytdlp_activo", lambda: Path("C:/no/existe/yt-dlp.exe"))
    monkeypatch.setattr(motor.subprocess, "Popen", Proceso)
    monkeypatch.setattr(motor.shutil, "copy2", lambda *a, **k: None)
    motor.version_ytdlp()
    motor._ejecutar(["-U"], timeout=5)
    assert vistos and all(c[1:3] == ["--ignore-config", "--no-plugin-dirs"] for c in vistos)


def test_ataque_una_pagina_con_varios_videos_no_baja_todos_si_se_pidio_uno():
    # --no-playlist no frena una página con varios <video> (lo comprobó la auditoría con yt-dlp real): si la
    # persona dijo "solo este video", el sitio no puede convertirlo en una lista.
    args = motor.argumentos("max", "C:/x", "https://example.com/v", lista=False)
    i = args.index("--playlist-items")
    assert args[i + 1] == "1"
    assert "--playlist-items" not in motor.argumentos("max", "C:/x", "https://example.com/v", lista=True)


def test_negi_no_pide_componentes_remotos_para_el_js_del_sitio():
    # deno corre el JS del sitio sin permisos; los componentes EJS remotos cambiarían qué código corre ahí.
    args = motor.argumentos("max", "C:/x", "https://example.com/v")
    assert "--remote-components" not in args and "--enable-file-urls" not in args


def test_ataque_ytdlp_conf_en_descargas_no_se_carga(monkeypatch):
    # Un yt-dlp.conf con --exec dejado en Descargas (o en el directorio actual) ejecutaba comandos.
    from pathlib import Path

    from descargador import rutas
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: Path("C:/negi/yt-dlp.exe"))
    for args in (["--version"], ["-U"], motor.argumentos("max", "C:/x", "https://x.com/v")):
        comando = motor._comando(args)
        assert "--ignore-config" in comando and "--no-plugin-dirs" in comando


def test_ataque_id_con_saltos_no_fabrica_un_archivo_terminado(monkeypatch, tmp_path):
    # El id del video (dato del sitio) con saltos de línea fabricaba líneas "FIN <ruta>" que Negi aceptaba.
    falso = ("print('PROG  50.0%|1MiB/s|00:01|avc1|p')\n"
             f"print({'FIN ' + RED_UNC!r})\n"
             f"print({r'FIN C:\Windows\win.ini'!r})\n"
             "raise SystemExit(1)\n")
    final = _final_de(("https://x.com/lista", "max"), monkeypatch, falso, tmp_path, lista=True)
    assert final["tipo"] == "error", final


def test_lista_con_un_archivo_real_dentro_de_la_carpeta_sigue_avisando(monkeypatch, tmp_path):
    falso = ("import sys, pathlib\n"
             "c = pathlib.Path(sys.argv[sys.argv.index('-P') + 1])\n"
             "(c / 'v [a].mp4').write_bytes(b'x')\n"
             "print('FIN ' + str(c / 'v [a].mp4'))\n"
             "raise SystemExit(1)\n")
    final = _final_de(("https://x.com/lista", "max"), monkeypatch, falso, tmp_path, lista=True)
    assert final["tipo"] == "listo" and final["archivo"] == str(tmp_path / "v [a].mp4")


@pytest.mark.parametrize("ruta", [RED_UNC, "//127.0.0.1/negiprueba/x.mp4",
                                  "\\\\?\\UNC\\127.0.0.1\\negiprueba\\x.mp4", "relativo.mp4"])
def test_ataque_no_se_abren_rutas_de_red_ni_relativas(api, ruta):
    api._recientes.add(ruta)  # aunque una descarga la hubiera dado por buena
    assert api._ruta_permitida(ruta) is False


def test_ataque_historial_no_sondea_rutas_de_red(datos, monkeypatch):
    from pathlib import Path

    from descargador import historial
    historial.agregar({"titulo": "t", "archivo": RED_UNC})
    sondeos, original = [], Path.exists
    monkeypatch.setattr(Path, "exists", lambda self, *a, **k: sondeos.append(str(self)) or original(self, *a, **k))
    entradas = historial.cargar()
    assert entradas[0]["existe"] is False and sondeos == []


def _llamar_por_el_puente(funciones, js_api, nombre, *params):
    """Usa el despachador real de pywebview (js_bridge_call) como lo haría una página en la ventana."""
    from types import SimpleNamespace

    from webview import util
    respuestas, hecho = [], threading.Event()
    ventana = SimpleNamespace(_functions={f.__name__: f for f in funciones}, _js_api=js_api,
                              evaluate_js=lambda js: (respuestas.append(js), hecho.set()))
    util.js_bridge_call(ventana, nombre, list(params), "x")
    hecho.wait(3)
    return respuestas


@pytest.mark.parametrize("nombre", ["_recientes.add", "_ventana.gui.os.system", "_cola.agregar",
                                    "reproducir.__self__._recientes.add", "reproducir.__globals__.clear",
                                    "__class__.__init__", "info.__func__.__globals__.clear"])
def test_ataque_el_puente_no_alcanza_nada_privado(api, nombre):
    from descargador import puente
    antes = set(api._recientes)
    respuestas = _llamar_por_el_puente(puente.funciones(api, lambda: True), puente.SinAtributos(), nombre, "C:/x")
    assert respuestas == [] and api._recientes == antes


def test_el_puente_expone_solo_las_funciones_publicas(api):
    from descargador import puente
    nombres = {f.__name__ for f in puente.funciones(api, lambda: True)}
    assert nombres == {n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))}
    assert dir(puente.SinAtributos()) == []
    respuestas = _llamar_por_el_puente(puente.funciones(api, lambda: True), puente.SinAtributos(), "info")
    assert respuestas and "isError" not in respuestas[0]


def test_ataque_pagina_ajena_no_puede_usar_el_puente(api, monkeypatch):
    from descargador import api as api_mod
    from descargador import puente
    leidos = []
    monkeypatch.setattr(api_mod, "leer_portapapeles", lambda: leidos.append(1) or "secreto")
    respuestas = _llamar_por_el_puente(puente.funciones(api, lambda: False), puente.SinAtributos(), "portapapeles")
    assert leidos == [] and respuestas and "isError" in respuestas[0]


class _VentanaFalsa:
    """Lo mínimo de webview.Window que usa puente.exponer."""

    def __init__(self, real_url, actual):
        self.real_url, self.actual, self.funciones = real_url, actual, {}

    def get_current_url(self):
        return self.actual

    def expose(self, *funciones):
        self.funciones.update({f.__name__: f for f in funciones})


def test_el_puente_no_queda_bloqueado_si_la_primera_llamada_llega_sin_url(api):
    from descargador import puente
    ventana = _VentanaFalsa(None, None)
    puente.exponer(ventana, api)
    with pytest.raises(PermissionError):
        ventana.funciones["info"]()
    ventana.real_url = ventana.actual = "http://127.0.0.1:5000/index.html"
    assert ventana.funciones["info"]() == api.info()


def test_el_puente_no_cambia_de_pagina_de_confianza(api):
    from descargador import puente
    ventana = _VentanaFalsa("http://127.0.0.1:5000/index.html", "http://127.0.0.1:5000/index.html")
    puente.exponer(ventana, api)
    ventana.funciones["info"]()
    ventana.real_url = ventana.actual = "http://127.0.0.1:6000/ajena.html"  # p. ej. tras un load_url
    with pytest.raises(PermissionError):
        ventana.funciones["info"]()


def test_el_puente_expone_solo_metodos_no_otros_invocables(api):
    from descargador import puente

    class ConExtra(type(api)):
        Clase = dict  # invocable de clase que no es un método
    extra = ConExtra.__new__(ConExtra)
    assert "Clase" not in {f.__name__ for f in puente.funciones(extra, lambda: True)}


def test_la_ventana_usa_el_puente_seguro():
    from pathlib import Path
    fuente = (Path(motor.__file__).parent / "__main__.py").read_text(encoding="utf-8")
    assert "js_api=api" not in fuente and "puente.SinAtributos()" in fuente and "puente.exponer(" in fuente


def test_los_scripts_de_la_interfaz_compilan():
    # Un error de sintaxis deja la interfaz muerta aunque las búsquedas de texto de estas pruebas pasen.
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node no está instalado")
    for js in sorted((Path(motor.__file__).parent / "ui").glob("*.js")):
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"{js.name}: {r.stderr}"


def test_ataque_soltar_un_enlace_no_navega_la_ventana():
    import re
    from pathlib import Path
    js = (Path(motor.__file__).parent / "ui" / "app.js").read_text(encoding="utf-8")
    for evento in ("dragover", "drop"):
        assert re.search(rf'document\.addEventListener\("{evento}",[^\n]*preventDefault', js), evento


def test_ataque_reproducir_no_abre_un_svg_o_m3u_que_eligio_el_sitio(datos, tmp_path, monkeypatch):
    # yt-dlp deja pasar .svg y .m3u (los sirve el sitio como "video"); abrirlos con su programa ejecuta lo que el
    # sitio quiera (scripts en el navegador, rutas en el reproductor). Solo se reproducen extensiones de video/audio.
    import os
    import subprocess
    from descargador import historial
    abiertos, carpetas = [], []
    monkeypatch.setattr(os, "startfile", lambda r: abiertos.append(r), raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: carpetas.append(cmd))
    for ext in ("svg", "m3u", "html"):
        f = tmp_path / f"clip [clip].{ext}"
        f.write_bytes(b"x")
        historial.agregar({"titulo": "c", "archivo": str(f), "miniatura": "", "modo": "max", "calidad": None})
        assert Api().reproducir(str(f)) is True, ext  # no dice "no se encontró": muestra el archivo en su carpeta
    assert abiertos == []
    assert len(carpetas) == 3 and all(c[:2] == [_EXPLORER, "/select,"] for c in carpetas)


def test_ataque_la_clave_de_idioma_del_sitio_no_mete_dos_puntos_en_el_nombre():
    # '.*-orig' aceptaba 'exe:x-orig': yt-dlp creaba 'T [id].exe' vacío y un flujo NTFS oculto con datos del sitio.
    import re
    patrones = [re.compile(p) for p in motor.IDIOMAS_SUBTITULOS.split(",")]
    acepta = lambda clave: any(p.fullmatch(clave) for p in patrones)  # noqa: E731  (así compara yt-dlp)
    for mala in ("exe:x-orig", "../x-orig", "a b-orig", "es\\x-orig", "x" * 80 + "-orig"):
        assert not acepta(mala), mala
    for buena in ("es", "en-US", "ja-orig", "en-orig", "zh-Hans-orig", "pt-BR-orig"):
        assert acepta(buena), buena


def test_ataque_explorer_recibe_la_ruta_resuelta_no_la_cruda(api, tmp_path, monkeypatch):
    # Python colapsa '..' al autorizar; explorer parte por comas la cadena cruda sin comillas. Se le da la resuelta.
    import subprocess
    from pathlib import Path
    llamadas = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: llamadas.append(cmd))
    (tmp_path / "v.mp4").write_bytes(b"x")
    cruda = str(tmp_path / "zz,x" / ".." / "v.mp4")
    api._recientes.add(cruda)
    api.abrir_carpeta(cruda)
    assert llamadas == [[_EXPLORER, "/select,", str(Path(cruda).resolve())]]


# ---- Tanda 2.3.1: al cancelar solo se borra lo de esta descarga; un .srt previo no se pisa ----

FALSO_LENTO = (
    "import sys, os, time, pathlib\n"
    "a = sys.argv\n"
    "carpeta = a[a.index('-P') + 1]\n"
    "tmp = next((x[5:] for x in a if x.startswith('temp:')), carpeta)\n"
    "os.makedirs(tmp, exist_ok=True)\n"
    "pathlib.Path(tmp, 'Video [SubsPlease].mp4.part').write_bytes(b'x')\n"
    "print('PROG 10%|1KiB/s|00:10|avc1|SubsPlease', flush=True)\n"  # el id lo elige el sitio
    "time.sleep(60)\n")


def test_ataque_cancelar_no_borra_archivos_de_otros_programas(monkeypatch, tmp_path):
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", FALSO_LENTO, *args])
    carpeta = tmp_path / "Descargas"
    eventos, fin = [], threading.Event()
    d = None

    def al(e):
        eventos.append(e)
        if e["tipo"] == "progreso" and not (carpeta / "navegador.zip.part").exists():
            # Mientras Negi descarga, otros programas guardan cosas en la misma carpeta.
            (carpeta / "Serie [SubsPlease] 1080p.mkv").write_bytes(b"de otro programa")
            (carpeta / "navegador.zip.part").write_bytes(b"descarga del navegador")
            d.cancelar()
        if e["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    d = motor.Descarga("https://x.com/v", "max", str(carpeta), al)
    d.iniciar()
    assert fin.wait(30), "la descarga no terminó"
    assert eventos[-1]["tipo"] == "cancelado"
    assert sorted(p.name for p in carpeta.iterdir()) == ["Serie [SubsPlease] 1080p.mkv", "navegador.zip.part"]


FALSO_SUBS = (
    "import sys, pathlib\n"
    "a = sys.argv\n"
    "carpeta = a[a.index('-P') + 1]\n"
    "subs = next((x[9:] for x in a if x.startswith('subtitle:')), carpeta)\n"
    "pathlib.Path(subs).mkdir(parents=True, exist_ok=True)\n"
    "pathlib.Path(subs, 'V [x].es.srt').write_text('del sitio', encoding='utf-8')\n"  # yt-dlp lo sobrescribe
    "pathlib.Path(carpeta, 'V [x].mp4').write_bytes(b'v')\n"
    "print('FIN ' + str(pathlib.Path(carpeta, 'V [x].mp4')))\n")


def _bajar_con_subs(monkeypatch, carpeta, subtitulos):
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", FALSO_SUBS, *args])
    eventos, fin = [], threading.Event()

    def al(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    motor.Descarga("https://x.com/v", "max", str(carpeta), al, subtitulos=subtitulos).iniciar()
    assert fin.wait(20), "la descarga no terminó"
    return eventos[-1]


def test_ataque_subtitulos_no_reemplazan_un_srt_que_ya_existia(monkeypatch, tmp_path):
    tmp_path.joinpath("V [x].es.srt").write_text("ORIGINAL", encoding="utf-8")
    assert _bajar_con_subs(monkeypatch, tmp_path, "aparte")["tipo"] == "listo"
    assert tmp_path.joinpath("V [x].es.srt").read_text(encoding="utf-8") == "ORIGINAL"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["V [x].es.srt", "V [x].mp4"]


def test_subtitulos_aparte_quedan_junto_al_video(monkeypatch, tmp_path):
    assert _bajar_con_subs(monkeypatch, tmp_path, "aparte")["tipo"] == "listo"
    assert tmp_path.joinpath("V [x].es.srt").read_text(encoding="utf-8") == "del sitio"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["V [x].es.srt", "V [x].mp4"]


def test_subtitulos_dentro_no_dejan_un_srt_suelto(monkeypatch, tmp_path):
    assert _bajar_con_subs(monkeypatch, tmp_path, "dentro")["tipo"] == "listo"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["V [x].mp4"]


# ---- Tanda 2.3.2: fiabilidad ----

FALSO_SIN_FIN = (
    "import time\n"
    "while True:\n"
    "    print('PROG    NA|10MiB/s|NA|avc1|x', flush=True)\n"  # un video que nunca termina ni dice su tamaño
    "    time.sleep(0.05)\n")


def _descarga_vigilada(monkeypatch, carpeta, falso):
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", falso, *args])
    monkeypatch.setattr(motor, "CADA_VIGILANTE", 0.1)
    eventos, fin = [], threading.Event()

    def al(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    motor.Descarga("https://x.com/v", "max", str(carpeta), al).iniciar()
    assert fin.wait(20), "la descarga no se detuvo"
    return eventos[-1]


def test_ataque_un_video_sin_fin_no_llena_el_disco(monkeypatch, tmp_path):
    libres = iter([50 * 2**30, 10 * 2**30, 2**29])  # el disco se va llenando
    monkeypatch.setattr(motor, "_espacio_libre", lambda carpeta: next(libres, 2**29))
    final = _descarga_vigilada(monkeypatch, tmp_path, FALSO_SIN_FIN)
    assert final["tipo"] == "error" and "espacio" in final["texto"]


def test_una_descarga_colgada_se_detiene(monkeypatch, tmp_path):
    monkeypatch.setattr(motor, "INACTIVIDAD", 1)
    final = _descarga_vigilada(monkeypatch, tmp_path, "import time; time.sleep(60)")
    assert final["tipo"] == "error" and "dejó de avanzar" in final["texto"]


def test_vigilante_no_convierte_en_error_una_descarga_que_termino_bien(tmp_path):
    eventos = []
    d = motor.Descarga("https://x.com/v", "max", str(tmp_path), eventos.append)
    d._motivo_parada = "disco"  # el vigilante llegó tarde: yt-dlp ya había terminado bien
    d._final([str(tmp_path / "v.mp4")], "", 0, False)
    assert eventos[-1]["tipo"] == "listo"


FALSO_FFMPEG_CALLADO = (
    "import sys, time, pathlib\n"
    "a = sys.argv\n"
    "tmp = pathlib.Path(next(x[5:] for x in a if x.startswith('temp:')))\n"
    "tmp.mkdir(parents=True, exist_ok=True)\n"
    "carpeta = a[a.index('-P') + 1]\n"
    "with open(tmp / 'v.mp3', 'wb') as f:\n"  # convierte sin escribir nada en pantalla, pero el archivo crece
    "    for _ in range(25):\n"
    "        f.write(b'x' * 1000); f.flush(); time.sleep(0.1)\n"
    "pathlib.Path(carpeta, 'v.mp3').write_bytes(b'x')\n"
    "print('FIN ' + str(pathlib.Path(carpeta, 'v.mp3')))\n")


def test_vigilante_no_corta_una_conversion_larga_que_avanza_en_silencio(monkeypatch, tmp_path):
    monkeypatch.setattr(motor, "INACTIVIDAD", 1)
    final = _descarga_vigilada(monkeypatch, tmp_path, FALSO_FFMPEG_CALLADO)
    assert final["tipo"] == "listo"


# --- Tanda 2.3.3: el actualizador de la PC ---------------------------------------------------------------------------
class _HiloInmediato:
    def __init__(self, target, args=(), daemon=None):
        self._t, self._a = target, args

    def start(self):
        self._t(*self._a)


def _api_revisando(monkeypatch, resultado="Ya tienes la versión más reciente."):
    from descargador import actualizador, api as api_mod, rutas
    llamadas = {"app": 0, "motor": 0}
    monkeypatch.setattr(api_mod.threading, "Thread", _HiloInmediato)
    monkeypatch.setattr(api_mod, "REINTENTO_REVISION", 0, raising=False)  # en la app real: minutos
    monkeypatch.setattr(rutas, "es_instalada", lambda: False)
    monkeypatch.setattr(actualizador, "buscar", lambda v: llamadas.__setitem__("app", llamadas["app"] + 1))
    monkeypatch.setattr(motor, "actualizar_ytdlp", lambda: llamadas.__setitem__("motor", llamadas["motor"] + 1)
                        or resultado)
    api = Api()
    monkeypatch.setattr(api, "_guardar", lambda **cambios: api._ajustes.update(cambios))  # solo en memoria
    return api, llamadas


def test_ataque_recargar_la_pagina_no_repite_la_revision(datos, monkeypatch):
    api, llamadas = _api_revisando(monkeypatch)
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()  # la página se recargó (F5 o un error de la interfaz): no se busca otra vez
    assert llamadas == {"app": 1, "motor": 1}


def test_revision_ocupada_no_cuenta_como_hecha(datos, monkeypatch):
    api, _ = _api_revisando(monkeypatch, "Ya se está buscando una actualización.")
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert "ultima_revision" not in api._ajustes


def test_revision_al_abrir_no_cambia_yt_dlp_mientras_hay_descargas(datos, monkeypatch):
    api, llamadas = _api_revisando(monkeypatch)
    monkeypatch.setattr(api._cola, "ocupada", lambda: True)
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert llamadas["motor"] == 0 and "ultima_revision" not in api._ajustes


def test_ataque_instalador_plantado_en_temp_no_se_usa(monkeypatch, tmp_path):
    import hashlib
    from descargador import actualizador
    monkeypatch.setattr(actualizador.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(actualizador.tempfile, "tempdir", str(tmp_path))
    plantado = tmp_path / "Negi-Setup-9.9.9.exe"
    plantado.write_bytes(b"PLANTADO")  # otro programa lo dejó listo con el nombre fijo de siempre
    bueno = b"INSTALADOR BUENO"
    lanzados = []
    monkeypatch.setattr(actualizador.subprocess, "Popen", lambda a, **k: lanzados.append(Path(a[0])))
    monkeypatch.setattr(actualizador, "_abrir", lambda url, timeout=15: _RespuestaFalsa(
        hashlib.sha256(bueno).hexdigest().encode() if url.endswith("/h") else bueno))
    assert actualizador.descargar_e_instalar(_info(), lambda p: None) is None
    assert plantado.read_bytes() == b"PLANTADO"
    assert len(lanzados) == 1 and lanzados[0] != plantado and lanzados[0].read_bytes() == bueno
    assert lanzados[0].parent.parent == tmp_path and lanzados[0].parent.name.startswith("negi-instalador-")


def test_descarga_espera_a_que_termine_la_actualizacion_de_yt_dlp(monkeypatch, tmp_path):
    import time
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", "print('hola')"])
    d = motor.Descarga("https://x.com/v", "max", str(tmp_path), lambda e: None)
    with motor._candado_actualizar:  # -U está cambiando yt-dlp.exe: arrancarlo ahora fallaría
        hilo = threading.Thread(target=d._trabajar, daemon=True)
        hilo.start()
        time.sleep(1)
        assert d.proceso is None
    hilo.join(30)
    assert d.proceso is not None


def test_instaladores_viejos_se_borran_y_lo_ajeno_no(monkeypatch, tmp_path):
    import os
    import time
    from descargador import actualizador
    monkeypatch.setattr(actualizador.tempfile, "gettempdir", lambda: str(tmp_path))
    viejo, nuevo, ajeno = (tmp_path / n for n in ("negi-instalador-viejo", "negi-instalador-nuevo", "otra-app"))
    for c in (viejo, nuevo, ajeno):
        c.mkdir()
        (c / "Negi-Setup-1.0.0.exe").write_bytes(b"x")
    hace_dos_dias = time.time() - 2 * 24 * 3600
    for c in (viejo, ajeno):
        os.utime(c, (hace_dos_dias, hace_dos_dias))
    actualizador.barrer_instaladores_viejos()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["negi-instalador-nuevo", "otra-app"]


def test_buscar_actualizacion_a_mano_que_falla_no_cuenta_como_hecha(datos, monkeypatch):
    monkeypatch.setattr(motor, "actualizar_ytdlp", lambda: "No se pudo buscar actualizaciones. Revisa tu conexión.")
    api = Api()
    monkeypatch.setattr(api, "_guardar", lambda **cambios: None)
    api._ajustes.pop("ultima_revision", None)
    api.buscar_actualizacion()
    assert "ultima_revision" not in api._ajustes


def test_cancelar_mientras_espera_la_actualizacion_no_se_cuelga(monkeypatch, tmp_path):
    import time
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", "print('hola')"])
    eventos = []
    d = motor.Descarga("https://x.com/v", "max", str(tmp_path), eventos.append)
    with motor._candado_actualizar:
        hilo = threading.Thread(target=d._trabajar, daemon=True)
        hilo.start()
        time.sleep(0.5)
        inicio = time.monotonic()
        d.cancelar()
        hilo.join(5)
        assert not hilo.is_alive() and time.monotonic() - inicio < 3
    assert d.proceso is None and eventos[-1]["tipo"] == "cancelado"


def test_instalador_que_windows_no_deja_abrir_no_rompe_ni_deja_basura(monkeypatch, tmp_path):
    import hashlib
    from descargador import actualizador
    monkeypatch.setattr(actualizador.tempfile, "gettempdir", lambda: str(tmp_path))
    bueno = b"INSTALADOR BUENO"

    def bloqueado(*a, **k):
        raise OSError("el antivirus bloqueó el archivo")

    monkeypatch.setattr(actualizador.subprocess, "Popen", bloqueado)
    monkeypatch.setattr(actualizador, "_abrir", lambda url, timeout=15: _RespuestaFalsa(
        hashlib.sha256(bueno).hexdigest().encode() if url.endswith("/h") else bueno))
    assert actualizador.descargar_e_instalar(_info(), lambda p: None)
    assert list(tmp_path.iterdir()) == []


def test_sin_carpeta_temporal_el_instalador_avisa(monkeypatch, tmp_path):
    from descargador import actualizador

    def lleno(**k):
        raise OSError("disco lleno")

    monkeypatch.setattr(actualizador.tempfile, "mkdtemp", lleno)
    assert actualizador.descargar_e_instalar(_info(), lambda p: None)


def test_al_abrir_se_barren_los_instaladores_viejos(datos, monkeypatch):
    from descargador import actualizador
    api, _ = _api_revisando(monkeypatch)
    barridos = []
    monkeypatch.setattr(actualizador, "barrer_instaladores_viejos", lambda: barridos.append(1))
    api._revisar_al_abrir()
    assert barridos == [1]


# ---- Tanda 2.3.4: la revisión al abrir se reintenta y los errores tragados quedan en el registro ----

def test_revision_al_abrir_se_reintenta_si_la_cola_estaba_ocupada(datos, monkeypatch):
    api, llamadas = _api_revisando(monkeypatch)
    estados = iter([True, False])
    monkeypatch.setattr(api._cola, "ocupada", lambda: next(estados, False))
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert llamadas["motor"] == 1 and "ultima_revision" in api._ajustes


def test_revision_al_abrir_se_reintenta_si_no_habia_red(datos, monkeypatch):
    api, llamadas = _api_revisando(monkeypatch)
    respuestas = iter(["No se pudo buscar actualizaciones. Revisa tu conexión.", "Ya tienes la versión más reciente."])
    monkeypatch.setattr(motor, "actualizar_ytdlp", lambda: next(respuestas))
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert "ultima_revision" in api._ajustes


def test_los_reintentos_tienen_limite(datos, monkeypatch):
    from descargador import api as api_mod
    api, llamadas = _api_revisando(monkeypatch, "No se pudo buscar actualizaciones. Revisa tu conexión.")
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert llamadas["motor"] == api_mod.REINTENTOS_REVISION + 1


def test_al_cerrar_negi_se_dejan_de_reintentar(datos, monkeypatch):
    api, llamadas = _api_revisando(monkeypatch, "No se pudo buscar actualizaciones. Revisa tu conexión.")
    monkeypatch.setattr(motor, "detener_al_cerrar", lambda espera: None)
    api._al_cerrar_app()
    api._ajustes.pop("ultima_revision", None)
    api._revisar_al_abrir()
    assert llamadas["motor"] <= 1


def test_al_cerrar_negi_se_detiene_el_yt_dlp_U(datos, monkeypatch):
    detenidos = []
    monkeypatch.setattr(motor, "detener_al_cerrar", lambda espera: detenidos.append(espera))
    Api()._al_cerrar_app()
    assert detenidos


def test_guardar_ajustes_que_falla_queda_en_el_registro(datos, monkeypatch, caplog):
    from descargador import ajustes
    api = Api()

    def bloqueado(_cambios):
        raise PermissionError("OneDrive tiene el archivo abierto")

    monkeypatch.setattr(ajustes, "actualizar", bloqueado)  # tanda 2.5: se guarda por clave
    with caplog.at_level("WARNING", logger="descargador"):
        api._guardar(tema="clasico")
    assert api._ajustes["tema"] == "clasico"  # la ventana conserva el cambio aunque el disco falle
    assert any("OneDrive" in r.getMessage() for r in caplog.records)


def test_ajustes_danados_quedan_en_el_registro(datos, caplog):
    from descargador import ajustes
    datos.mkdir(parents=True, exist_ok=True)
    (datos / "ajustes.json").write_text("{roto", encoding="utf-8")
    with caplog.at_level("WARNING", logger="descargador"):
        ajustes.cargar()
    assert caplog.records


def test_historial_que_falla_al_terminar_queda_en_el_registro(monkeypatch, caplog):
    from descargador import cola as cola_mod, historial

    def bloqueado(_e):
        raise PermissionError("historial bloqueado")

    monkeypatch.setattr(historial, "agregar", bloqueado)
    c = cola_mod.Cola(lambda e: None)
    c._actual = {"id": "a", "titulo": "t", "miniatura": "", "modo": "max", "calidad": None}
    with caplog.at_level("WARNING", logger="descargador"):
        c._al_evento("a", {"tipo": "listo", "archivo": "C:\v.mkv"})
    assert any("historial" in r.getMessage() for r in caplog.records)


def test_ataque_otra_negi_con_el_registro_abierto_no_hace_perder_entradas(datos, monkeypatch):
    # Dos ventanas de Negi: la otra tiene negi.log abierto y Windows no deja renombrarlo para rotar.
    import logging
    from descargador import registro
    monkeypatch.setattr(registro, "TAMANO_MAX", 2048)
    archivo = registro.configurar()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    otra = open(archivo, "a", encoding="utf-8")
    try:
        for i in range(300):
            logging.getLogger("descargador").warning("error %d %s", i, "y" * 80)
        logging.getLogger("descargador").warning("ultima entrada")
        texto = "".join(p.read_text(encoding="utf-8") for p in archivo.parent.iterdir())
    finally:
        otra.close()
        registro.cerrar()
    assert "ultima entrada" in texto
    assert sum(p.stat().st_size for p in archivo.parent.iterdir()) <= (registro.COPIAS + 1) * 2048 * 5


# ---- Tanda 2.3.5: los programas de Windows van por ruta completa y ffmpeg solo abre archivos locales ----

def _copia_de_python_como(carpeta, nombre):
    """Programa falso: una copia de python.exe con el nombre de un programa de Windows."""
    import shutil
    falso = carpeta / nombre
    shutil.copy2(sys.executable, falso)
    return falso


def test_ataque_taskkill_falso_en_la_carpeta_actual_no_se_ejecuta(monkeypatch, tmp_path):
    # Windows busca un nombre suelto primero junto al .exe y en la carpeta actual: un taskkill.exe dejado ahí
    # (p. ej. en Descargas) se ejecutaba en vez del de Windows, y la descarga cancelada seguía viva.
    import subprocess
    _copia_de_python_como(tmp_path, "taskkill.exe")
    monkeypatch.chdir(tmp_path)
    # Una PC común no tiene esta variable (la terminal de desarrollo sí, y escondía el ataque).
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    victima = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        motor._matar_arbol(victima.pid)
        assert victima.wait(timeout=15) is not None  # el taskkill de verdad la cerró
    finally:
        if victima.poll() is None:
            victima.kill()


def test_ataque_systemroot_falso_no_cambia_el_programa_que_se_ejecuta(monkeypatch, tmp_path):
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setenv("windir", str(tmp_path))
    for nombre in ("taskkill.exe", "schtasks.exe", "explorer.exe", "powershell.exe"):
        ruta = rutas.programa_windows(nombre)
        assert not ruta.lower().startswith(str(tmp_path).lower()), nombre
        assert Path(ruta).is_file(), ruta


def test_schtasks_y_powershell_por_ruta_completa(monkeypatch):
    import subprocess
    from descargador import notificador
    llamadas = []
    monkeypatch.setattr(subprocess, "run",
                        lambda a, **k: llamadas.append(a) or subprocess.CompletedProcess(a, 0, b"", b""))
    notificador.borrar_tarea()
    notificador.mostrar_notificacion("t", "x")
    assert [c[0] for c in llamadas] == [rutas.programa_windows("schtasks.exe"),
                                        rutas.programa_windows("powershell.exe")]


def test_ningun_programa_de_windows_se_llama_por_nombre_suelto():
    import re
    for archivo in (Path(motor.__file__).parent).glob("*.py"):
        texto = archivo.read_text(encoding="utf-8")
        assert not re.search(r'\[\s*"(taskkill|explorer|schtasks|powershell|cmd)(\.exe)?"', texto), archivo.name


def test_ffmpeg_de_los_postprocesos_solo_abre_archivos_locales(tmp_path):
    # yt-dlp pone «ffmpeg_i» delante de cada entrada de ffmpeg al unir, convertir o incrustar.
    a = motor.argumentos("max", str(tmp_path), "https://www.youtube.com/watch?v=jNQXAC9IVRw")
    assert a[a.index("--ppa") + 1] == "ffmpeg_i:-protocol_whitelist file"


def test_ataque_la_lista_de_protocolos_de_negi_corta_a_ffmpeg_aunque_quiera_salir_a_la_red(tmp_path):
    # ffmpeg 9 ya rechaza solo las trampas comunes (HLS o ffconcat dentro de un .mkv), así que para probar la lista
    # se usa un formato que SÍ sale a la red sin ella (concat sin modo seguro): con la lista de Negi ya no.
    import http.server
    import subprocess
    ffmpeg = rutas.herramienta("ffmpeg.exe")
    if not ffmpeg.is_file():
        pytest.skip("falta ffmpeg.exe (se baja con empaquetado/binarios.ps1)")
    a = motor.argumentos("max", str(tmp_path), "https://www.youtube.com/watch?v=jNQXAC9IVRw")
    exe, _, opciones = a[a.index("--ppa") + 1].partition(":")
    assert exe == "ffmpeg_i"
    lista_de_negi = opciones.split()
    pedidas = []

    class Espia(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pedidas.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *a):
            pass

    servidor = http.server.HTTPServer(("127.0.0.1", 0), Espia)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    trampa = tmp_path / "v.txt"
    trampa.write_text(f"ffconcat version 1.0\nfile 'http://127.0.0.1:{servidor.server_address[1]}/b.mp4'\n",
                      encoding="utf-8")

    def abrir(extra):
        pedidas.clear()
        subprocess.run([str(ffmpeg), "-y", "-f", "concat", "-safe", "0", *extra, "-i", f"file:{trampa}",
                        "-f", "null", "-"], capture_output=True, timeout=30)
        return list(pedidas)

    try:
        sin_lista = abrir(["-protocol_whitelist", "file,http,tcp"])
        con_lista = abrir(lista_de_negi)
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert sin_lista, "control: sin la lista ffmpeg debió pedir la dirección"
    assert con_lista == []


# ---- 2.3.6: un pip.ini plantado no desvía la compilación ----

def test_ataque_un_pip_ini_plantado_no_desvia_la_compilacion(tmp_path):
    # --isolated solo ignora las variables PIP_* y el pip.ini del usuario: pip sigue leyendo el global
    # (C:\ProgramData\pip\pip.ini, donde cualquier usuario del equipo puede crear la carpeta) y el del entorno.
    # Uno plantado ahí añade un índice ajeno a la instalación de compilar.ps1. Las huellas impiden que cambie un
    # paquete, pero el índice ajeno ve qué se instala y puede tumbar la compilación. Todo en 127.0.0.1.
    import http.server
    import os
    import re
    import subprocess
    from pathlib import Path
    compilar = (Path(__file__).resolve().parent.parent / "compilar.ps1").read_text(encoding="utf-8-sig")
    m = re.search(r"\$env:PIP_CONFIG_FILE\s*=\s*'([^']*)'", compilar)
    entorno_de_compilar = {"PIP_CONFIG_FILE": m.group(1)} if m else {}

    pedidas = {"legitimo": [], "atacante": []}

    def servidor(nombre):
        class Registro(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                pedidas[nombre].append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Registro)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s

    legitimo, atacante = servidor("legitimo"), servidor("atacante")
    try:
        venv = tmp_path / "venv"
        subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", "--system-site-packages", str(venv)],
                       check=True, capture_output=True, timeout=120)
        py = venv / "Scripts" / "python.exe"
        if subprocess.run([str(py), "-I", "-c", "import pip"], capture_output=True, timeout=60).returncode:
            pytest.skip("el Python base no trae pip")
        # El pip.ini del entorno se lee igual que el global y es el único que la prueba puede plantar sin tocar el
        # sistema.
        (venv / "pip.ini").write_text(
            f"[install]\nextra-index-url = http://127.0.0.1:{atacante.server_address[1]}/simple\n", encoding="utf-8")
        req = tmp_path / "req.txt"
        req.write_text("negi-trampa==1.0 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
        env.update(entorno_de_compilar)
        subprocess.run([str(py), "-I", "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                        "--isolated", "--require-hashes", "--no-deps", "--only-binary", ":all:", "--retries", "0",
                        "--index-url", f"http://127.0.0.1:{legitimo.server_address[1]}/simple", "-r", str(req)],
                       capture_output=True, timeout=120, env=env)
    finally:
        for s in (legitimo, atacante):
            s.shutdown()
            s.server_close()
    assert pedidas["legitimo"], "control: pip debió consultar el índice de la compilación"
    assert pedidas["atacante"] == [], "un pip.ini plantado desvió la compilación a otro índice"


@pytest.mark.parametrize("nombre,lista", [
    ("lista.mp3", "#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{base}/seg.ts\n#EXT-X-ENDLIST\n"),
    ("lista.webm", '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
                   'mediaPresentationDuration="PT1S"><Period><AdaptationSet mimeType="audio/mp4"><Representation '
                   'id="a" bandwidth="1"><BaseURL>{base}/a.m4a</BaseURL></Representation></AdaptationSet></Period></MPD>'),
    ("lista.mp4", "ffconcat version 1.0\nfile '{base}/b.mp4'\n"),
])
def test_ataque_ffprobe_no_sigue_una_lista_disfrazada_de_audio(tmp_path, nombre, lista):
    # yt-dlp pasa el archivo bajado a ffprobe (ExtractAudio, FixupM4a, duración) y, en la 2026.10.26, ffprobe no
    # recibe ningún --ppa (get_audio_codec y get_metadata_object no llaman a _configuration_args). La defensa es
    # que ffprobe 9 rechaza solo una lista HLS, DASH o ffconcat con extensión de audio o video: esta prueba
    # avisa si una versión nueva deja de hacerlo. El control (la misma lista por http) sí llega al servidor.
    import http.server
    import subprocess
    ffprobe = rutas.herramienta("ffprobe.exe")
    if not ffprobe.is_file():
        pytest.skip("falta ffprobe.exe (se baja con empaquetado/binarios.ps1)")
    pedidas = []

    class Espia(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pedidas.append(self.path)
            self.send_response(200)
            self.end_headers()
            if self.path.endswith(".m3u8"):
                self.wfile.write(lista.format(base=base).encode())

        def log_message(self, *a):
            pass

    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Espia)
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    trampa = tmp_path / nombre
    trampa.write_text(lista.format(base=base), encoding="utf-8")
    try:
        if nombre == "lista.mp3":  # control: la misma lista HLS abierta por http sí pide sus segmentos
            subprocess.run([str(ffprobe), "-show_streams", f"{base}/control.m3u8"], capture_output=True, timeout=30)
            assert "/seg.ts" in pedidas, "control: ffprobe debió seguir la lista servida por http"
            pedidas.clear()
        for opciones in (["-show_streams"], ["-hide_banner", "-show_format", "-show_streams", "-print_format", "json"]):
            subprocess.run([str(ffprobe), *opciones, f"file:{trampa}"], capture_output=True, timeout=30)
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert pedidas == []
