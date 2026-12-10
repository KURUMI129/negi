import json
import os
from pathlib import Path

import pytest

from descargador import ajustes

DESCARGAS = ajustes.carpeta_descargas()


def test_carpeta_descargas_es_la_de_windows():
    # Respeta la carpeta Descargas real aunque el usuario la haya movido a otro disco.
    assert Path(DESCARGAS).is_dir()


def test_guardar_desde_varios_hilos_no_pierde_ajustes(datos):
    import threading
    errores = []

    def guardar(i):
        try:
            for _ in range(30):
                ajustes.guardar({"carpeta": DESCARGAS, "modo": "max", "ultima_revision": str(i)})
        except Exception as e:  # noqa: BLE001
            errores.append(e)

    hilos = [threading.Thread(target=guardar, args=(i,)) for i in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []


def test_ajustes_por_defecto_sin_archivo(datos):
    a = ajustes.cargar()
    assert a == {"carpeta": DESCARGAS, "modo": "max", "calidad": "", "ultima_revision": "",
                 "subtitulos": "no", "aviso_cerrada": "si", "ultima_avisada": "",
                 "tema": "miku-teto", "celebrar": "si"}


def test_ajustes_por_defecto_si_json_corrupto(datos):
    datos.mkdir(parents=True)
    (datos / "ajustes.json").write_text("{esto no es json", encoding="utf-8")
    assert ajustes.cargar()["modo"] == "max"


def test_ajustes_ida_y_vuelta(datos, tmp_path):
    destino = tmp_path / "Videos 🎬"
    destino.mkdir()
    guardados = {"carpeta": str(destino), "modo": "mp3", "calidad": "720", "ultima_revision": "2026-11-10",
                 "subtitulos": "dentro", "aviso_cerrada": "no", "ultima_avisada": "1.5.0",
                 "tema": "clasico", "celebrar": "no"}
    ajustes.guardar(guardados)
    assert ajustes.cargar() == guardados


def test_ajustes_acepta_calidades_de_audio(datos):
    for kbps in ("320", "192", "128"):
        ajustes.guardar({"carpeta": DESCARGAS, "modo": "mp3", "calidad": kbps, "ultima_revision": ""})
        assert ajustes.cargar()["calidad"] == kbps


def test_ajustes_calidad_invalida_vuelve_a_maxima(datos):
    ajustes.guardar({"carpeta": DESCARGAS, "modo": "max", "calidad": "9999", "ultima_revision": ""})
    assert ajustes.cargar()["calidad"] == ""


def test_ajustes_carpeta_borrada_vuelve_a_descargas(datos, tmp_path):
    ajustes.guardar({"carpeta": str(tmp_path / "ya_no_existe"), "modo": "mp4", "ultima_revision": ""})
    a = ajustes.cargar()
    assert a["carpeta"] == DESCARGAS
    assert a["modo"] == "mp4"


def test_ajustes_modo_invalido_vuelve_a_max(datos):
    ajustes.guardar({"carpeta": DESCARGAS, "modo": "raro", "ultima_revision": ""})
    assert ajustes.cargar()["modo"] == "max"


# --- tanda Miku × Teto: tema y celebración -------------------------------
import json as _json

import pytest as _pytest


def _escribir(datos, contenido) -> None:
    datos.mkdir(parents=True, exist_ok=True)
    (datos / "ajustes.json").write_text(_json.dumps(contenido), encoding="utf-8")


def test_tema_y_celebrar_por_defecto(datos):
    a = ajustes.cargar()
    assert a["tema"] == "miku-teto" and a["celebrar"] == "si"


@_pytest.mark.parametrize("malo", ["<img src=x onerror=alert(1)>", "CLASICO", "", "x" * 10_000, "miku-teto\" onload=\"x"])
def test_tema_invalido_vuelve_al_defecto(datos, malo):
    _escribir(datos, {"tema": malo})
    assert ajustes.cargar()["tema"] == "miku-teto"


@_pytest.mark.parametrize("malo", [5, None, ["clasico"], {"a": 1}])
def test_tema_de_otro_tipo_vuelve_al_defecto(datos, malo):
    _escribir(datos, {"tema": malo, "celebrar": malo})
    a = ajustes.cargar()
    assert a["tema"] == "miku-teto" and a["celebrar"] == "si"


def test_tema_clasico_se_respeta(datos):
    _escribir(datos, {"tema": "clasico", "celebrar": "no"})
    a = ajustes.cargar()
    assert a["tema"] == "clasico" and a["celebrar"] == "no"


def test_celebrar_invalido_vuelve_a_si(datos):
    _escribir(datos, {"celebrar": "quizas"})
    assert ajustes.cargar()["celebrar"] == "si"


# --- Tanda 2.5: la ventana y el notificador no se pisan los ajustes ---

def test_actualizar_solo_cambia_las_claves_dadas(datos):
    ajustes.guardar({**ajustes.cargar(), "tema": "clasico", "ultima_avisada": "1.5.0"})
    resultado = ajustes.actualizar({"celebrar": "no"})
    guardado = ajustes.cargar()
    assert resultado == guardado
    assert (guardado["celebrar"], guardado["tema"], guardado["ultima_avisada"]) == ("no", "clasico", "1.5.0")


def test_ataque_ventana_y_notificador_no_se_pisan(datos, monkeypatch):
    """La ventana tenía su copia vieja: al cambiar el tema borraba lo que el notificador acababa de anotar."""
    from descargador import actualizador, notificador
    from descargador.api import Api
    api = Api()  # carga su copia ahora
    monkeypatch.setattr(actualizador, "buscar", lambda v: {"version": "1.5.1", "notas": ""})
    monkeypatch.setattr(notificador, "mostrar_notificacion", lambda *a: None)
    assert notificador.revisar_y_avisar("1.5.0") == "1.5.1"
    assert api.cambiar_tema("clasico") is True
    guardado = ajustes.cargar()
    assert (guardado["tema"], guardado["ultima_avisada"]) == ("clasico", "1.5.1")


def test_hilos_a_la_vez_no_pierden_cambios(datos):
    import threading

    def poner(clave, valores):
        for v in valores:
            ajustes.actualizar({clave: v})

    a = threading.Thread(target=poner, args=("ultima_revision", [str(i) for i in range(200)]))
    b = threading.Thread(target=poner, args=("ultima_avisada", [f"1.{i}" for i in range(200)]))
    a.start(); b.start(); a.join(); b.join()
    guardado = ajustes.cargar()
    assert (guardado["ultima_revision"], guardado["ultima_avisada"]) == ("199", "1.199")


# --- Revisión final de la tanda 2.5 ---

def test_actualizar_no_guarda_los_de_fabrica_si_leer_falla(datos, monkeypatch):
    """Importante 1: un PermissionError al leer no debe convertirse en «ajustes de fábrica» guardados."""
    ajustes.guardar({**ajustes.cargar(), "tema": "clasico", "aviso_cerrada": "no"})
    leer = Path.read_text

    def bloqueado(self, *a, **k):
        if self.name == "ajustes.json":
            raise PermissionError("el antivirus lo tiene abierto")
        return leer(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", bloqueado)
    with pytest.raises(OSError):
        ajustes.actualizar({"celebrar": "no"})
    monkeypatch.setattr(Path, "read_text", leer)
    a = ajustes.cargar()
    assert (a["tema"], a["aviso_cerrada"]) == ("clasico", "no")


def test_actualizar_respeta_la_carpeta_de_un_disco_desconectado(datos):
    archivo = datos / "ajustes.json"
    datos.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps({"carpeta": "Z:/disco-externo/videos", "tema": "clasico"}), encoding="utf-8")
    ajustes.actualizar({"celebrar": "no"})
    guardado = json.loads(archivo.read_text(encoding="utf-8"))
    assert guardado["carpeta"] == "Z:/disco-externo/videos" and guardado["celebrar"] == "no"


ESCRITOR = """
import sys
sys.path.insert(0, sys.argv[1])
from descargador import ajustes
for i in range(40):
    if sys.argv[2] == "tema":
        ajustes.actualizar({"tema": "clasico" if i % 2 else "miku-teto"})
    else:
        ajustes.actualizar({"ultima_avisada": f"1.5.{i}"})
"""


def test_ataque_dos_procesos_guardan_a_la_vez(datos):
    """Importante 2: la ventana y el notificador son procesos distintos; ninguno pierde su cambio ni falla."""
    import subprocess
    import sys as _sys
    app = str(Path(__file__).resolve().parent.parent / "app")
    entorno = {**os.environ, "DESCARGADOR_DATOS": str(datos)}
    procesos = [subprocess.Popen([_sys.executable, "-c", ESCRITOR, app, clave], env=entorno,
                                 stderr=subprocess.PIPE) for clave in ("tema", "avisada")]
    errores = [p.communicate(timeout=120)[1].decode("utf-8", "replace") for p in procesos]
    assert [p.returncode for p in procesos] == [0, 0], errores
    guardado = json.loads((datos / "ajustes.json").read_text(encoding="utf-8"))
    assert (guardado["tema"], guardado["ultima_avisada"]) == ("clasico", "1.5.39")
