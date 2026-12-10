"""Tanda 2.3.5: la compilación de PC solo usa piezas con versión y huella SHA-256 fijas."""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from descargador import rutas

RAIZ = Path(__file__).resolve().parent.parent
EMPAQUETADO = RAIZ / "empaquetado"
HUELLA_PIP = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def _leer(archivo: Path) -> str:
    return archivo.read_text(encoding="utf-8-sig")


def _requisitos(archivo: Path) -> list[str]:
    """Cada requisito unido con sus líneas de continuación (las que terminan en «\\»)."""
    bloques, actual = [], ""
    for linea in _leer(archivo).splitlines():
        if not linea.strip() or linea.lstrip().startswith("#"):
            continue
        actual += linea.rstrip().rstrip("\\") + " "
        if not linea.rstrip().endswith("\\"):
            bloques.append(actual.strip())
            actual = ""
    return bloques


def _nombre(bloque: str) -> str:
    return bloque.split("==")[0].strip().lower().replace("_", "-")


# ---- Dependencias de Python ----

@pytest.mark.parametrize("archivo", ["requisitos-pc.txt", "requisitos-construir.txt"])
def test_cada_dependencia_tiene_version_fija_y_huella(archivo):
    bloques = _requisitos(EMPAQUETADO / archivo)
    assert bloques
    for b in bloques:
        assert re.match(r"^[A-Za-z0-9_.\-]+==\d[^\s;]*", b), f"sin versión fija: {b}"
        assert HUELLA_PIP.search(b), f"sin huella: {b}"


def test_la_lista_cubre_lo_que_va_dentro_de_negi():
    nombres = {_nombre(b) for b in _requisitos(EMPAQUETADO / "requisitos-pc.txt")}
    for n in ("pywebview", "pythonnet", "clr-loader", "pyinstaller", "proxy-tools", "bottle", "cffi", "pycparser"):
        assert n in nombres, n


def test_setuptools_para_construir_tambien_lleva_huella():
    assert {_nombre(b) for b in _requisitos(EMPAQUETADO / "requisitos-construir.txt")} == {"setuptools"}


def test_compilar_instala_solo_con_huellas_en_su_propio_entorno():
    texto = _leer(RAIZ / "compilar.ps1")
    # Las dos instalaciones usan $pip, que lleva --require-hashes y --no-deps, y cada una toma su lista con -r.
    assert re.search(r"\$pip = @\([^)]*'--require-hashes'[^)]*'--no-deps'", texto)
    assert len(re.findall(r"^\s*& \$py @pip .*-r \$req", texto, re.M)) == 2
    for parte in ("requisitos-pc.txt", "requisitos-construir.txt", "--no-deps", "--only-binary", "--no-build-isolation",
                  "-m venv"):
        assert parte in texto, parte
    # Ni las pruebas ni PyInstaller usan el Python del sistema (con paquetes sin verificar).
    assert not re.search(r"^\s*python\s", texto, re.M)


# ---- Programas que se descargan (yt-dlp, ffmpeg, deno) ----

def test_binarios_con_version_y_huella_escritas_en_el_script():
    texto = _leer(EMPAQUETADO / "binarios.ps1")
    assert "releases/latest" not in texto  # siempre la misma versión, no «la última que haya»
    assert "/master/" not in texto and "/main/" not in texto
    # La huella no se baja del mismo sitio que el archivo: si el sitio cae en malas manos, cambiarían las dos.
    assert ".sha256" not in texto and "SHA2-256SUMS" not in texto
    assert len(set(re.findall(r"'[0-9a-f]{64}'", texto))) >= 6  # 3 programas + 3 licencias


def _verificar(archivo: Path, huella: str) -> subprocess.CompletedProcess:
    """Llama a Verificar de huellas.ps1; las rutas van por variables de entorno (un apóstrofo no rompe nada)."""
    import os
    env = {**os.environ, "T_SCRIPT": str(EMPAQUETADO / "huellas.ps1"), "T_ARCHIVO": str(archivo), "T_HUELLA": huella}
    return subprocess.run([rutas.programa_windows("powershell.exe"), "-NoProfile", "-NonInteractive",
                           "-ExecutionPolicy", "Bypass", "-Command",
                           ". $env:T_SCRIPT; Verificar $env:T_ARCHIVO $env:T_HUELLA"],
                          capture_output=True, text=True, timeout=120, env=env)


def test_ataque_binario_alterado_detiene_la_compilacion(tmp_path):
    alterado = tmp_path / "yt-dlp.exe"
    alterado.write_bytes(b"programa cambiado por un atacante")
    buena = hashlib.sha256(b"programa original").hexdigest()
    r = _verificar(alterado, buena)
    assert r.returncode != 0
    assert not alterado.exists()  # no queda a mano para copiarlo por error


def test_binario_con_su_huella_pasa(tmp_path):
    bueno = tmp_path / "yt-dlp.exe"
    bueno.write_bytes(b"programa original")
    r = _verificar(bueno, hashlib.sha256(b"programa original").hexdigest())
    assert r.returncode == 0, r.stderr
    assert bueno.exists()


# ---- Instalador ----

def test_accesos_directos_con_carpeta_de_trabajo_fija():
    texto = _leer(EMPAQUETADO / "instalador.iss")
    iconos = re.search(r"^\[Icons\]\n(.*?)^\[", texto, re.S | re.M).group(1)
    lineas = [l for l in iconos.splitlines() if l.startswith("Name:")]
    assert lineas and all('WorkingDir: "{app}"' in l for l in lineas)


def test_desinstalador_llama_a_schtasks_por_ruta_completa():
    texto = _leer(EMPAQUETADO / "instalador.iss")
    assert 'Filename: "{sys}\\schtasks.exe"' in texto
    assert 'Filename: "schtasks.exe"' not in texto


# ---- Revisión de seguridad de la tanda 2.3.5 ----

def test_compilar_verifica_las_herramientas_siempre():
    # Antes se saltaba binarios.ps1 si ya había un yt-dlp.exe: se empaquetaba lo que hubiera, sin huella.
    texto = _leer(RAIZ / "compilar.ps1")
    assert not re.search(r"Test-Path .*yt-dlp\.exe", texto)
    assert re.search(r"^& powershell .*binarios\.ps1", texto, re.M)


def test_binarios_vacia_herramientas_antes_de_copiar():
    # Expand-Archive -Force no borra restos de otra versión: se empieza de una carpeta vacía.
    texto = _leer(EMPAQUETADO / "binarios.ps1")
    assert "Remove-Item (Join-Path $herramientas '*')" in texto


def test_compilar_no_carga_modulos_de_la_carpeta_actual():
    # «python -m pip» busca primero en la carpeta actual: un pip\__init__.py en Descargas se ejecutaría.
    texto = _leer(RAIZ / "compilar.ps1")
    assert re.search(r"^Set-Location \$raiz", texto, re.M)
    llamadas = re.findall(r"^\s*& (?:\$py|py -3\.13)\b.*$", texto, re.M)
    assert llamadas and all(" -I " in l or "@pip" in l for l in llamadas), llamadas
    assert re.search(r"\$pip = @\('-I', '-m', 'pip'", texto)


# ---- Tanda 72.1: gallery-dl como respaldo de fotos ----

HUELLA_GALLERYDL = "93b935caee40296ce1d0a0498bd8cd711d9da77502e7c213bef2db6e1a9655b7"
HUELLA_LICENCIA_GALLERYDL = "8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643"


def test_gallerydl_con_huella_fija():
    texto = _leer(EMPAQUETADO / "binarios.ps1")
    assert "'1.32.22'" in texto
    assert f"'{HUELLA_GALLERYDL}'" in texto and f"'{HUELLA_LICENCIA_GALLERYDL}'" in texto
    assert re.search(r"BajarVerificado \"https://codeberg\.org/mikf/gallery-dl/releases/download/v\$\(\$VerGalleryDl"
                     r"\.Version\)/gallery-dl\.exe\"", texto)
    assert "gallery-dl-LICENSE.txt" in texto


def test_creditos_gallerydl():
    for archivo in (RAIZ / "app" / "descargador" / "ui" / "index.html", RAIZ / "README.md"):
        texto = _leer(archivo)
        assert "gallery-dl" in texto and "GPL-2.0" in texto, archivo.name


def test_gallerydl_nunca_con_actualizar():
    # Sin actualizador propio en esta tanda: gallery-dl se actualiza con cada versión de Negi. motor.py sí usa -U,
    # pero para yt-dlp; gallery-dl solo se llama con los argumentos fijos de respaldo.py, que no lo tienen.
    assert '"-U"' not in _leer(RAIZ / "app" / "descargador" / "respaldo.py")
    assert '"--update"' not in _leer(RAIZ / "app" / "descargador" / "respaldo.py")
    for py in (RAIZ / "app" / "descargador").glob("*.py"):
        texto = _leer(py)
        for llamada in re.findall(r"_comando_gdl\((.*)", texto):  # la definición y _correr_gdl pasan «args»
            assert llamada.startswith(("respaldo.argumentos(", "args: list", "args)")), (py.name, llamada)
        for llamada in re.findall(r"self\._correr_gdl\((.*)", texto):
            assert llamada.startswith("respaldo.argumentos("), (py.name, llamada)


def test_la_version_es_la_misma_en_los_tres_archivos():
    """Tanda 2.5: la app, el ejecutable y el instalador dicen la misma versión, y es la que se va a publicar."""
    from descargador import VERSION
    spec = re.findall(r'StringStruct\("(?:File|Product)Version", "([^"]+)"\)', _leer(EMPAQUETADO / "app.spec"))
    iss = re.findall(r'#define Version "([^"]+)"', _leer(EMPAQUETADO / "instalador.iss"))
    assert VERSION == "1.5.1"
    assert spec == [VERSION, VERSION] and iss == [VERSION]


def test_la_version_numerica_del_exe_coincide():
    """Windows muestra filevers/prodvers en Propiedades → Detalles; también tienen que decir 1.5.1."""
    from descargador import VERSION
    numeros = tuple(int(n) for n in VERSION.split(".")) + (0,)
    tuplas = re.findall(r"(?:filevers|prodvers)=\(([^)]*)\)", _leer(EMPAQUETADO / "app.spec"))
    assert [tuple(int(n) for n in t.split(",")) for t in tuplas] == [numeros, numeros]
