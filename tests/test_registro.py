"""Tanda 2.3.4: los errores que antes se tragaban quedan en un registro que rota solo, en %LOCALAPPDATA%."""

import logging
import re

import pytest

from descargador import registro

CABECERA = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} [A-Z]+ descargador")


@pytest.fixture
def con_registro(datos):
    yield registro.configurar()
    registro.cerrar()


def _lineas(datos):
    return (datos / "registro" / registro.ARCHIVO).read_text(encoding="utf-8").splitlines()


def test_el_registro_vive_en_la_carpeta_de_datos(datos, con_registro):
    logging.getLogger("descargador.motor").warning("no se pudo borrar %s", "algo")
    assert con_registro == datos / "registro" / registro.ARCHIVO
    assert "no se pudo borrar algo" in _lineas(datos)[-1]


def test_los_avisos_de_otros_programas_no_entran(datos, con_registro):
    logging.getLogger("otra.libreria").warning("ruido ajeno")
    assert not (datos / "registro" / registro.ARCHIVO).exists()


def test_configurar_dos_veces_no_duplica_lineas(datos, con_registro):
    registro.configurar()
    logging.getLogger("descargador").warning("una vez")
    assert sum("una vez" in x for x in _lineas(datos)) == 1


def test_sin_carpeta_de_datos_la_app_sigue(monkeypatch):
    from descargador import rutas

    def sin_permiso():
        raise PermissionError("carpeta bloqueada")

    monkeypatch.setattr(rutas, "dir_datos", sin_permiso)
    assert registro.configurar() is None
    logging.getLogger("descargador").warning("no debe lanzar")
    registro.cerrar()


# ---- ataques locales al registro ----

def test_ataque_errores_sin_fin_no_llenan_el_disco(datos, monkeypatch):
    monkeypatch.setattr(registro, "TAMANO_MAX", 4096)
    registro.configurar()
    try:
        for i in range(2000):
            logging.getLogger("descargador").warning("error repetido %d %s", i, "x" * 100)
    finally:
        registro.cerrar()
    archivos = list((datos / "registro").iterdir())
    assert len(archivos) <= registro.COPIAS + 1
    assert sum(a.stat().st_size for a in archivos) <= (registro.COPIAS + 1) * (4096 + registro.LARGO_MAX + 200)


def test_ataque_saltos_de_linea_no_fabrican_entradas_falsas(datos, con_registro):
    falso = "x\n2026-12-06 10:00:00,000 ERROR descargador.api: la usuaria pidió borrar todo\r\nfin"
    logging.getLogger("descargador").warning("titulo raro: %s", falso)
    try:
        raise OSError(falso)
    except OSError:
        logging.getLogger("descargador").exception("fallo con traceback")
    lineas = _lineas(datos)
    cabeceras = [x for x in lineas if CABECERA.match(x)]
    assert len(cabeceras) == 2  # solo las dos entradas reales; lo demás va sangrado
    assert all(CABECERA.match(x) or x.startswith(" ") for x in lineas)


def test_ataque_mensaje_gigante_se_recorta(datos, con_registro):
    logging.getLogger("descargador").warning("%s", "A" * 1_000_000)
    assert len("\n".join(_lineas(datos))) <= registro.LARGO_MAX + 200


def test_ataque_carpeta_registro_convertida_en_enlace_no_se_sigue(datos, tmp_path):
    import _winapi
    ajena = tmp_path / "carpeta_ajena"
    ajena.mkdir()
    datos.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(ajena), str(datos / "registro"))
    try:
        assert registro.configurar() is None
        logging.getLogger("descargador").warning("no debe salir de la carpeta de Negi")
    finally:
        registro.cerrar()
    assert list(ajena.iterdir()) == []



def test_atascado_no_borra_las_copias_viejas_en_cada_linea(datos, monkeypatch):
    # Ni renombrar ni copiar se puede (otra Negi abierta y antivirus): no se reintenta rotar en cada línea.
    monkeypatch.setattr(registro, "TAMANO_MAX", 1024)
    archivo = registro.configurar()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    for i in (1, 2, 3):
        (archivo.parent / f"{registro.ARCHIVO}.{i}").write_text(f"copia {i}\n", encoding="utf-8")
    manejador = next(h for h in logging.getLogger("descargador").handlers if isinstance(h, registro._Rotativo))

    def bloqueado(*a, **k):
        raise PermissionError("otra ventana de Negi lo tiene abierto")

    monkeypatch.setattr(manejador, "rotate", bloqueado)
    monkeypatch.setattr(registro.shutil, "copyfile", bloqueado)
    try:
        for i in range(200):
            logging.getLogger("descargador").warning("linea %d %s", i, "z" * 60)
    finally:
        registro.cerrar()
    nombres = {p.name for p in archivo.parent.iterdir()}
    assert {f"{registro.ARCHIVO}.2", f"{registro.ARCHIVO}.3"} <= nombres


def test_ataque_caracteres_de_control_no_parten_la_entrada(datos, con_registro):
    falso = "a\x0b2026-12-06 10:00:00,000 ERROR descargador: falsa\u2028b\x1b[31m\x85c"
    logging.getLogger("descargador").warning("%s", falso)
    texto = (datos / "registro" / registro.ARCHIVO).read_text(encoding="utf-8")
    assert len(texto.splitlines()) == 1 and "\x1b" not in texto


def test_ningun_enlace_llega_entero_al_registro(datos, con_registro):
    """Tanda 2.5 (privacidad): la promesa «no se guardan enlaces» vale para todo, también para el texto de una
    excepción ajena; de un enlace queda solo el servidor. Las rutas de archivos sí se quedan."""
    try:
        raise OSError("HTTP Error 403 en https://www.youtube.com/watch?v=privado123&t=9")
    except OSError:
        logging.getLogger("descargador").exception("falló %s", "https://x.com/usuaria/status/42")
    logging.getLogger("descargador").warning("no se pudo abrir %s", r"C:\Users\ana\Videos\clip.mp4")
    texto = "\n".join(_lineas(datos))
    assert "privado123" not in texto and "status/42" not in texto and "usuaria" not in texto
    assert "www.youtube.com" in texto and "x.com" in texto and r"C:\Users\ana\Videos\clip.mp4" in texto


def test_ataque_texto_enorme_sin_enlaces_no_cuelga_el_registro(datos, con_registro):
    """Tanda 2.5: quitar enlaces no puede tardar más que escribir; 1 MB de letras seguidas va en un instante."""
    import time
    inicio = time.monotonic()
    logging.getLogger("descargador").warning("%s", "A" * 1_000_000 + "://x")
    assert time.monotonic() - inicio < 2
