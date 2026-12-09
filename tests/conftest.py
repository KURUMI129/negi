import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))


def pytest_configure(config):
    config.addinivalue_line("markers", "red: necesita internet (descarga real de YouTube)")
    config.addinivalue_line("markers", "gdl_real: usa _comando_gdl de verdad (sin el bloqueo de pruebas)")


@pytest.fixture
def datos(tmp_path, monkeypatch):
    """Carpeta de datos aislada para cada prueba."""
    carpeta = tmp_path / "datos"
    monkeypatch.setenv("DESCARGADOR_DATOS", str(carpeta))
    return carpeta


@pytest.fixture(autouse=True)
def sin_gallery_dl_real(request, monkeypatch):
    """Tanda 72.1: ninguna prueba abre el gallery-dl.exe de verdad (iría a internet). Cada prueba que lo necesita pone
    su gallery-dl falso; el resto recibe un programa que no existe (el respaldo no arranca y no pasa nada)."""
    if "gdl_real" in request.keywords:
        return
    from descargador import motor
    monkeypatch.setattr(motor, "_comando_gdl", lambda args: [str(Path(__file__).parent / "no-existe-gdl.exe"), *args])
