"""Puente entre la interfaz (JavaScript) y el motor (Python)."""

from __future__ import annotations

import ctypes
import datetime as dt
import logging
import json
import os
import subprocess
import re
import shutil
import threading
import unicodedata
import urllib.parse
from pathlib import Path

from . import NOMBRE, VERSION, actualizador, ajustes, historial, motor, notificador, rutas
from .cola import Cola
from .errores import mensaje_amigable

log = logging.getLogger(__name__)

# Si al abrir no había red o la cola estaba ocupada, la revisión de yt-dlp se reintenta unas veces.
REINTENTO_REVISION = 20 * 60  # segundos entre intentos
REINTENTOS_REVISION = 3

# Lo único que "Reproducir" abre con su programa. yt-dlp deja pasar otras extensiones que el sitio elige
# (.svg, .m3u…) y abrirlas ejecutaría lo que el sitio quiera; esas se muestran en su carpeta.
EXTENSIONES_REPRODUCIBLES = frozenset({
    ".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".flv", ".3gp", ".ts", ".mpg", ".mpeg", ".wmv",
    ".mp3", ".m4a", ".opus", ".ogg", ".oga", ".wav", ".flac", ".aac", ".wma", ".mka",
})


def leer_portapapeles() -> str:
    """Texto del portapapeles de Windows (vacío si no hay texto)."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.restype = ctypes.c_void_p
    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(None):
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else ""
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def parpadear_ventana() -> None:
    """Hace parpadear en la barra de tareas la ventana de esta app (hasta que se le dé clic)."""
    user32 = ctypes.windll.user32
    pid_propio = os.getpid()
    encontradas: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def revisar(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value == pid_propio and user32.IsWindowVisible(ctypes.c_void_p(hwnd)) \
                and user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd)) > 0:
            encontradas.append(hwnd)
        return True

    user32.EnumWindows(revisar, None)

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                    ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]

    FLASHW_ALL, FLASHW_TIMERNOFG = 0x3, 0xC
    for hwnd in encontradas:
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_ALL | FLASHW_TIMERNOFG, 0, 0)
        user32.FlashWindowEx(ctypes.byref(info))


MAX_LARGO_URL = 2048


def validar_url(url: str) -> str | None:
    """Solo enlaces web normales (http/https). Nada de archivos locales, rutas de red,
    caracteres de control ni textos gigantes."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or len(url) > MAX_LARGO_URL or "\\" in url:
        return None
    # Caracteres de control o invisibles (ancho cero, texto al revés, BOM…) pueden disfrazar el dominio real.
    if any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cf" for c in url):
        return None
    if "://" not in url:
        url = "https://" + url
    p = urllib.parse.urlsplit(url)
    if p.scheme.lower() not in ("http", "https") or "." not in (p.hostname or ""):
        return None
    return url


SUBTITULOS = ("no", "dentro", "aparte")
_TIEMPO = re.compile(r"^(\d{1,2}):(\d{1,2}):(\d{1,2}(?:\.\d{1,3})?)$|^(\d{1,4}):(\d{1,2}(?:\.\d{1,3})?)$|^(\d{1,5}(?:\.\d{1,3})?)$")
MAX_SEGUNDOS = 24 * 3600
MAX_DURACION_SITIO = 30 * 24 * 3600  # más que esto no es un video real


def leer_tiempo(texto: str) -> float | None:
    """'1:20' → 80.0 · '01:02:03' → 3723.0 · '90' → 90.0. Solo dígitos ASCII, ':' y '.', máximo 24 h."""
    if not isinstance(texto, str) or len(texto) > 16:
        return None
    m = _TIEMPO.match(texto.strip())
    if not m or not texto.strip().isascii():
        return None
    h, mi, s, mi2, s2, solo = m.groups()
    if solo is not None:
        total = float(solo)
    elif mi2 is not None:
        if float(s2) >= 60:
            return None
        total = int(mi2) * 60 + float(s2)
    else:
        if int(mi) >= 60 or float(s) >= 60:
            return None
        total = int(h) * 3600 + int(mi) * 60 + float(s)
    return total if 0 <= total <= MAX_SEGUNDOS else None


def _duracion_creible(duracion) -> float | None:
    """La duración la manda el sitio: solo se usa si es un número normal (ni infinito, ni 1e308, ni negativo)."""
    if isinstance(duracion, bool) or not isinstance(duracion, (int, float)):
        return None
    return float(duracion) if 0 < duracion <= MAX_DURACION_SITIO else None


def _leer_recorte(desde: str, hasta: str, duracion) -> tuple[tuple[float, float] | None, str | None]:
    desde, hasta = (desde or "").strip(), (hasta or "").strip()
    if not desde and not hasta:
        return None, None
    duracion = _duracion_creible(duracion)
    ini = leer_tiempo(desde) if desde else 0.0
    fin = leer_tiempo(hasta) if hasta else float("inf")  # sin «Hasta»: hasta el final real del video
    if ini is None or fin is None:
        return None, "Escribe los tiempos así: 1:20 o 1:02:03."
    if ini >= fin:
        return None, "«Desde» debe ser antes que «Hasta»."
    if duracion is not None and (ini >= duracion or (fin != float("inf") and fin > duracion + 1)):
        m, s = divmod(int(duracion), 60)
        campo = "«Desde»" if ini >= duracion else "«Hasta»"
        return None, f"{campo} pasa del final del video ({m}:{s:02d})."
    return (ini, fin), None


class Api:
    """Métodos que la interfaz puede llamar con `pywebview.api.<nombre>()`."""

    MAX_COLA = 100  # más que suficiente para una persona; evita congelar la ventana

    def __init__(self) -> None:
        self._ventana = None
        self._ajustes = ajustes.cargar()
        self._recientes: set[str] = set()  # archivos terminados en esta sesión
        self._cola = Cola(self._emitir)
        self._version_nueva: dict | None = None
        self._revisado = False  # la revisión al abrir se hace una vez, aunque la página se recargue
        self._candado_revision = threading.Lock()
        self._cerrando = threading.Event()  # al cerrar Negi: se dejan de reintentar revisiones

    # --- uso interno -----------------------------------------------------
    def _conectar(self, ventana) -> None:
        self._ventana = ventana

    def _emitir(self, evento: dict) -> None:
        if evento["tipo"] == "listo":
            self._recientes.add(evento["archivo"])
        if self._ventana:
            self._ventana.evaluate_js(f"window.alEvento({json.dumps(evento, ensure_ascii=False)})")

    def _descargando(self) -> bool:
        return self._cola.ocupada()

    def _ruta_permitida(self, ruta: str) -> bool:
        """La interfaz solo puede abrir archivos que esta app descargó (no cualquier ruta)."""
        return rutas.es_ruta_local(ruta) and (ruta in self._recientes or historial.contiene(ruta))

    # --- llamadas desde la interfaz -------------------------------------
    def info(self) -> dict:
        return {"nombre": NOMBRE, "version": VERSION, **self._ajustes}

    def vista_previa(self, url: str) -> dict:
        url = validar_url(url)
        if url is None:
            return {"ok": False, "error": "Ese texto no es un enlace válido de una página de videos."}
        try:
            return {"ok": True, **motor.vista_previa(url)}
        except motor.ErrorDescarga as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001 - nunca dejar la interfaz colgada
            return {"ok": False, "error": mensaje_amigable(str(e))}

    def error_recorte(self, desde: str = "", hasta: str = "", duracion=None) -> str | None:
        """Mensaje claro si el recorte no tiene sentido; None si está bien (o si no se pidió recorte)."""
        return _leer_recorte(desde, hasta, duracion)[1]

    def agregar_a_cola(self, url: str, modo: str, calidad: str = "", lista: bool = False,
                       titulo: str = "", miniatura: str = "", al_frente: bool = False,
                       subtitulos: str = "no", desde: str = "", hasta: str = "", duracion=None) -> str | None:
        url = validar_url(url)
        if url is None or modo not in ajustes.MODOS or calidad not in ajustes.CALIDADES:
            return None
        if subtitulos not in SUBTITULOS:
            return None
        if modo == "imagen":  # las fotos se guardan tal cual: sin calidad, recorte ni subtítulos
            calidad, subtitulos, desde, hasta = "", "no", "", ""
        recorte, error = _leer_recorte(desde, hasta, duracion)
        if error:
            return None
        if recorte:
            subtitulos = "no"  # yt-dlp no recorta ni desplaza los subtítulos: quedarían desfasados (igual que Android)
        if len(self._cola.elementos()) >= self.MAX_COLA:
            return None
        es_kbps = bool(calidad) and int(calidad) in motor.AUDIO_KBPS
        if calidad and (modo == "mp3") != es_kbps:
            calidad = ""  # kbps en un video o píxeles en un audio: se usa la máxima
        carpeta = self._ajustes["carpeta"]
        if not Path(carpeta).is_dir():
            carpeta = ajustes.cargar()["carpeta"]  # vuelve a Descargas si la carpeta ya no existe
        self._guardar(modo=modo, calidad=calidad, carpeta=carpeta)
        return self._cola.agregar(url.strip(), modo, int(calidad) if calidad else None, carpeta,
                                  titulo=titulo, miniatura=miniatura, lista=lista, al_frente=al_frente,
                                  subtitulos=subtitulos, recorte=recorte)

    def descargar(self, url: str, modo: str, calidad: str = "", lista: bool = False,
                  titulo: str = "", miniatura: str = "", subtitulos: str = "no", desde: str = "",
                  hasta: str = "", duracion=None) -> str | None:
        """'Descargar ahora': entra al frente de la cola."""
        return self.agregar_a_cola(url, modo, calidad, lista, titulo, miniatura, True,
                                   subtitulos, desde, hasta, duracion)

    def revisar_espacio(self, tamano) -> dict:
        """¿Cabe el video? Mientras descarga se necesita cerca del doble (imagen + sonido + unión)."""
        carpeta = self._ajustes["carpeta"] if Path(self._ajustes["carpeta"]).is_dir() else ajustes.carpeta_descargas()
        try:
            libre = shutil.disk_usage(carpeta).free
        except OSError as e:
            log.warning("No se pudo medir el espacio libre: %s", e)
            return {"suficiente": True, "libre": None, "necesario": None}
        necesario = 2 * int(tamano) if isinstance(tamano, (int, float)) and tamano > 0 else None
        return {"suficiente": necesario is None or libre >= necesario, "libre": libre, "necesario": necesario}

    def quitar_de_cola(self, ident: str) -> None:
        self._cola.quitar(ident)

    def cola(self) -> list[dict]:
        return self._cola.elementos()

    def _cancelar_y_esperar(self, timeout: float = 10) -> None:
        """Al cerrar la app: vacía la cola y deja que la descarga actual borre sus archivos a medias."""
        self._cola.cancelar_todo_y_esperar(timeout)

    def _al_cerrar_app(self) -> None:
        """Al cerrar Negi: no se empiezan más revisiones y un yt-dlp -U en marcha se espera o se detiene."""
        self._cerrando.set()
        motor.detener_al_cerrar(espera=5)

    def historial(self) -> list[dict]:
        return historial.cargar()

    def quitar_historial(self, ident: str) -> None:
        try:
            historial.quitar(ident)
        except OSError as e:  # el historial está bloqueado o dañado: mejor no tocarlo que perderlo
            log.warning("No se pudo quitar una entrada del historial: %s", e)

    def llamar_atencion(self) -> None:
        try:
            parpadear_ventana()
        except (OSError, AttributeError) as e:
            log.warning("No se pudo hacer parpadear la ventana: %s", e)

    def elegir_carpeta(self) -> str | None:
        import webview
        tipo = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
        if tipo is None:
            tipo = webview.FOLDER_DIALOG
        elegida = self._ventana.create_file_dialog(tipo, directory=self._ajustes["carpeta"])
        if not elegida:
            return None
        carpeta = elegida[0] if isinstance(elegida, (list, tuple)) else elegida
        self._guardar(carpeta=str(carpeta))
        return str(carpeta)

    def abrir_carpeta(self, archivo: str = "") -> None:
        try:
            if self._ruta_permitida(archivo) and Path(archivo).exists():
                # La ruta resuelta (la que se autorizó): explorer parte por comas una cadena cruda sin comillas.
                explorer = rutas.programa_windows("explorer.exe")
                subprocess.Popen([explorer, "/select,", str(Path(archivo).resolve())])
            elif Path(self._ajustes["carpeta"]).is_dir():
                os.startfile(self._ajustes["carpeta"])
            else:
                os.startfile(ajustes.carpeta_descargas())
        except OSError as e:
            log.warning("Windows no abrió la carpeta: %s", e)

    def reproducir(self, archivo: str) -> bool:
        try:
            if self._ruta_permitida(archivo) and Path(archivo).exists():
                if Path(archivo).suffix.lower() not in EXTENSIONES_REPRODUCIBLES:
                    self.abrir_carpeta(archivo)  # la extensión la eligió el sitio: se muestra, no se abre
                else:
                    os.startfile(archivo)
                return True
        except OSError as e:
            log.warning("Windows no abrió el archivo: %s", e)
        return False

    def portapapeles(self) -> str:
        try:
            return leer_portapapeles().strip()
        except OSError as e:
            log.warning("No se pudo leer el portapapeles: %s", e)
            return ""

    def version_motor(self) -> str:
        return motor.version_ytdlp()

    def buscar_actualizacion(self) -> str:
        if self._cola.ocupada():
            return "Espera a que terminen las descargas para actualizar."
        resultado = motor.actualizar_ytdlp()
        if motor.revision_hecha(resultado):
            self._guardar(ultima_revision=dt.date.today().isoformat())
        return resultado

    def abrir_licencias(self) -> None:
        carpeta = rutas.dir_herramientas().parent / "licencias"
        try:
            if carpeta.is_dir():
                os.startfile(carpeta)
        except OSError as e:
            log.warning("No se abrió la carpeta de licencias: %s", e)

    # --- actualizaciones de la app (GitHub Releases) ----------------------
    def actualizar_app(self) -> str | None:
        """Baja e instala la versión nueva. Devuelve un mensaje de error o None si arrancó bien."""
        if self._cola.ocupada():
            return "Espera a que terminen las descargas para actualizar Negi."
        info = self._version_nueva or actualizador.buscar(VERSION)
        if not info:
            return "Ya tienes la versión más reciente de Negi."

        def trabajo() -> None:
            try:
                error = actualizador.descargar_e_instalar(
                    info, lambda pct: self._emitir({"tipo": "actualizando", "pct": pct}))
            except Exception:  # noqa: BLE001 - la interfaz nunca debe quedarse en "actualizando"
                logging.getLogger(__name__).exception("Falló la actualización de Negi")
                error = "No se pudo actualizar Negi. Inténtalo más tarde."
            if error:
                self._emitir({"tipo": "actualizando", "error": error})
            elif self._ventana:
                self._ventana.destroy()  # el instalador reemplaza los archivos y vuelve a abrir Negi

        threading.Thread(target=trabajo, daemon=True).start()
        return None

    # --- apariencia --------------------------------------------------------
    def cambiar_tema(self, nombre) -> bool:
        """Ajustes: "miku-teto" o "clasico". Cualquier otro valor se rechaza sin guardar."""
        if not isinstance(nombre, str) or nombre not in ajustes.TEMAS:
            return False
        self._guardar(tema=nombre)
        return True

    def cambiar_celebracion(self, activo) -> bool:
        """Ajustes: celebración de Miku y Teto al terminar la cola. Solo acepta verdadero/falso."""
        if not isinstance(activo, bool):
            return False
        self._guardar(celebrar="si" if activo else "no")
        return True

    # --- revisión automática al abrir ------------------------------------
    def cambiar_aviso_cerrada(self, activo: bool) -> bool:
        """Casilla de Ajustes: avisar de versiones nuevas aunque Negi esté cerrada (tarea diaria de Windows)."""
        self._guardar(aviso_cerrada="si" if activo else "no")
        if not rutas.es_instalada():
            return True  # en desarrollo no se crea la tarea
        import sys
        return notificador.registrar_tarea(Path(sys.executable)) if activo else notificador.borrar_tarea()

    def _revisar_al_abrir(self) -> None:
        with self._candado_revision:
            if self._revisado:
                return  # la página se recargó (F5 o un error de la interfaz): ya se revisó al abrir
            self._revisado = True
        if rutas.es_instalada() and self._ajustes.get("aviso_cerrada") != "no":
            threading.Thread(target=self.cambiar_aviso_cerrada, args=(True,), daemon=True).start()

        def buscar_app() -> None:
            actualizador.barrer_instaladores_viejos()  # el instalador de la última actualización ya no hace falta
            self._version_nueva = actualizador.buscar(VERSION)
            if self._version_nueva:
                self._emitir({"tipo": "version_nueva", "version": self._version_nueva["version"],
                              "notas": self._version_nueva["notas"][:400]})

        threading.Thread(target=buscar_app, daemon=True).start()
        hoy = dt.date.today().isoformat()
        if self._ajustes.get("ultima_revision") == hoy:
            return

        def trabajo() -> None:
            # Sin red o con descargas en curso (no se cambia yt-dlp mientras se usa) se reintenta más tarde.
            for intento in range(REINTENTOS_REVISION + 1):
                if intento and self._cerrando.wait(REINTENTO_REVISION):
                    return
                if self._cerrando.is_set():
                    return
                if self._cola.ocupada():
                    continue
                resultado = motor.actualizar_ytdlp()
                if resultado.startswith("Actualizado"):
                    self._emitir({"tipo": "aviso", "texto": "Se actualizó el motor de descargas. " + resultado})
                if motor.revision_hecha(resultado):
                    self._guardar(ultima_revision=hoy)
                    return
                log.info("La revisión de yt-dlp al abrir no se completó (%s); se reintenta", resultado)

        threading.Thread(target=trabajo, daemon=True).start()

    def _guardar(self, **cambios: str) -> None:
        """Guarda solo estas claves sobre lo que haya en el archivo (tanda 2.5: sin pisar al notificador)."""
        self._ajustes.update(cambios)  # la ventana ve el cambio aunque el disco falle
        try:
            self._ajustes = ajustes.actualizar(cambios)
        except OSError as e:
            log.warning("No se pudieron guardar los ajustes: %s", e)
