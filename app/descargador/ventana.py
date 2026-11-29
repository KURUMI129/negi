"""Tamaño de la ventana de Negi según el espacio libre de la pantalla (sin la barra de tareas)."""

from __future__ import annotations

import ctypes

ANCHO, ALTO = 560, 680            # tamaño preferido
ANCHO_MIN, ALTO_MIN = 480, 520    # lo mínimo usable
MARGEN_ALTO = 60                  # barra de título y aire para que nada quede fuera
MARGEN_ANCHO = 20


def _limitar(valor: int, minimo: int, maximo: int) -> int:
    return max(minimo, min(maximo, valor))


def tamano_ventana(area_ancho, area_alto) -> tuple[int, int]:
    """Devuelve (ancho, alto) que caben en el área de trabajo. Si el área es desconocida, el tamaño preferido."""
    if not isinstance(area_ancho, int) or not isinstance(area_alto, int) or area_ancho <= 0 or area_alto <= 0:
        return ANCHO, ALTO
    return (_limitar(area_ancho - MARGEN_ANCHO, ANCHO_MIN, ANCHO),
            _limitar(area_alto - MARGEN_ALTO, ALTO_MIN, ALTO))


def area_de_trabajo() -> tuple[int, int]:
    """Área libre de la pantalla principal en píxeles lógicos (0, 0 si no se puede saber)."""
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

        r = RECT()
        SPI_GETWORKAREA = 0x0030
        if not ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            return 0, 0
        # Solo si el proceso trabaja en píxeles físicos (DPI-aware) hay que pasarlos a lógicos.
        escala = (ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100 or 1) \
            if ctypes.windll.user32.IsProcessDPIAware() else 1
        return int((r.r - r.l) / escala), int((r.b - r.t) / escala)
    except (AttributeError, OSError):
        return 0, 0
