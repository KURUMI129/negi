import pytest

from descargador.ventana import tamano_ventana


@pytest.mark.parametrize("area,esperado", [
    ((1536, 864), (560, 680)),   # pantalla de esta laptop (1920x1080 al 125 %)
    ((1366, 728), (560, 668)),   # laptop común 1366x768 menos la barra de tareas
    ((1280, 680), (560, 620)),   # pantalla chica: cabe dejando margen
    ((1024, 560), (560, 520)),   # muy chica: nunca menos del mínimo usable
    ((500, 900), (480, 680)),    # muy angosta: el ancho también cabe
    ((3840, 2100), (560, 680)),  # pantalla enorme: no crece de más
])
def test_tamano_cabe_en_la_pantalla(area, esperado):
    assert tamano_ventana(*area) == esperado


def test_area_desconocida_usa_valores_seguros():
    assert tamano_ventana(0, 0) == (560, 680)
    assert tamano_ventana(-5, None) == (560, 680)
