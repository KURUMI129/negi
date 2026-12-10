"""Habla con yt-dlp.exe: vista previa, descarga con progreso, cancelar y actualizar."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from . import imagenes, red_imagenes, respaldo, rutas
from .errores import limpiar, mensaje_amigable

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FORMATOS = {
    "max": ["-f", "bv*+ba/b", "--merge-output-format", "mkv"],
    "mp4": ["-f", "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/bv*+ba/b", "--merge-output-format", "mp4"],
    "mp3": ["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "0"],
}

AUDIO_KBPS = (320, 192, 128)

# Título recortado a 150 bytes: evita pasar el límite de rutas de Windows con títulos larguísimos.
PLANTILLA_NOMBRE = "%(title).150B [%(id)s].%(ext)s"
PLANTILLA_PROGRESO = ("download:PROG %(progress._percent_str)s|%(progress._speed_str)s|"
                      "%(progress._eta_str)s|%(info.vcodec)s|%(info.id)s")
PLANTILLA_PROCESO = "postprocess:POST %(progress.postprocessor)s"

LIMITE_SISTEMA = 30  # segundos para taskkill: si se cuelga, la app sigue
INACTIVIDAD = 30 * 60  # yt-dlp o ffmpeg sin escribir nada en este tiempo: la descarga se colgó
MARGEN_DISCO = 2**30  # se detiene si el disco baja de 1 GB libre (un video sin fin lo llenaría)
CADA_VIGILANTE = 2.0
PREFIJO_TEMPORAL = ".negi-temporal-"
_TEMPORAL_NEGI = re.compile(r"\.negi-temporal-[0-9a-f]{16}")
VIDA_TEMPORAL = 24 * 3600  # una carpeta temporal más vieja que esto quedó de un cierre inesperado

# Un solo candado para yt-dlp.exe: -U lo toma mientras cambia el programa, y una descarga lo toma un instante para
# anotarse en _en_uso. Así «¿hay descargas usándolo?» y «empiezo -U» pasan bajo el mismo candado, sin huecos.
_candado_actualizar = threading.Lock()
_en_uso = 0  # descargas con yt-dlp.exe abierto; solo se cambia con _candado_actualizar tomado

# yt-dlp cortos (vista previa, versión, -U) que siguen vivos: al cerrar Negi se esperan o se matan.
_vivos: set[subprocess.Popen] = set()
_candado_vivos = threading.Lock()
_cerrando = False  # Negi se está cerrando: no se empieza otro -U (moriría a medias con la app)
ESPERA_RESTAURAR = 10  # segundos que el cierre espera a que -U, ya detenido, deje yt-dlp.exe sano

log = logging.getLogger(__name__)


class MotorOcupado(Exception):
    """-U tiene yt-dlp.exe y no lo soltó a tiempo (revisión final de la tanda 2.5)."""


class ErrorDescarga(Exception):
    """Error ya traducido a un mensaje entendible."""


def _entorno() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _comunes() -> list[str]:
    args = ["--encoding", "utf-8", "--color", "never", "--no-warnings", "--socket-timeout", "15",
            "--ffmpeg-location", str(rutas.dir_herramientas()),
            # ffmpeg solo une, convierte o incrusta archivos ya bajados: que no abra la red aunque el sitio mande una
            # lista HLS o ffconcat disfrazada de video. yt-dlp pone «ffmpeg_i» delante de cada entrada de ffmpeg.
            # https://github.com/yt-dlp/yt-dlp#post-processing-options · https://ffmpeg.org/ffmpeg-protocols.html
            # No hay «--ppa ffprobe:…»: en yt-dlp 2026.10.26 ningún comando de ffprobe lee esos argumentos
            # (postprocessor/ffmpeg.py, get_audio_codec y get_metadata_object). ffprobe 9 ya rechaza una lista
            # disfrazada de audio o video; lo vigila test_ataque_ffprobe_no_sigue_una_lista_disfrazada_de_audio.
            "--ppa", "ffmpeg_i:-protocol_whitelist file"]
    deno = rutas.herramienta("deno.exe")
    if deno.is_file():
        args += ["--js-runtimes", f"deno:{deno}"]
    return args


def _comando(args: list[str]) -> list[str]:
    # Sin --ignore-config, un yt-dlp.conf dejado en Descargas (o en el directorio actual) agregaba opciones
    # como --exec; los plugins se cargarían de carpetas similares.
    return [str(rutas.ytdlp_activo()), "--ignore-config", "--no-plugin-dirs", *args]


def _matar_arbol(pid: int) -> None:
    """yt-dlp.exe abre un proceso hijo (y ffmpeg otro): hay que cerrar todo el árbol."""
    try:
        subprocess.run([rutas.programa_windows("taskkill.exe"), "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=SIN_VENTANA, timeout=LIMITE_SISTEMA)
    except (subprocess.TimeoutExpired, OSError) as e:
        log.warning("taskkill no pudo cerrar el proceso %s: %s", pid, e)  # la app sigue igual


def formato(modo: str, calidad: int | None = None) -> list[str]:
    """Selector de formato. Para video, `calidad` = alto máximo en píxeles (si el video no la tiene,
    baja la mejor). Para MP3, `calidad` = kbps (320/192/128); sin calidad = la máxima (VBR 0)."""
    if modo == "mp3":
        if calidad in AUDIO_KBPS:
            return [*FORMATOS["mp3"][:-1], f"{int(calidad)}K"]
        return FORMATOS["mp3"]
    if not calidad:
        return FORMATOS[modo]
    h = f"[height<={int(calidad)}]"
    if modo == "max":
        selector = f"bv*{h}+ba/b{h}/bv*+ba/b"
    else:
        selector = f"bv*{h}[vcodec^=avc1]+ba[acodec^=mp4a]/bv*{h}+ba/b{h}/bv*+ba/b"
    return ["-f", selector, *FORMATOS[modo][2:]]


# Español → inglés → idioma original (auto "-orig"). Sin "es.*": eso incluye traducciones automáticas
# (es-en…), que YouTube limita con error 429. "-orig" va acotado a una etiqueta de idioma (sin comas: yt-dlp
# separa la lista por ellas): la clave la pone el sitio y yt-dlp la pega al nombre del archivo, y con ".*-orig"
# "exe:x-orig" creaba "T [id].exe" vacío y un flujo NTFS oculto con datos del sitio.
IDIOMAS_SUBTITULOS = "es,es-419,es-ES,es-MX,es-US,en,en-US,en-GB,[a-z][a-z][a-z]?(?:-[A-Za-z0-9]+)?(?:-[A-Za-z0-9]+)?-orig"


_FALLO_SUBTITULOS = re.compile(r"^\s*ERROR:.*unable to download (?:video )?subtitles", re.IGNORECASE)


def fallo_de_subtitulos(linea_error: str) -> bool:
    """¿La descarga falló por los subtítulos? Solo el mensaje exacto de yt-dlp, nunca un título que diga 'subtitle'."""
    return bool(_FALLO_SUBTITULOS.search(linea_error or ""))


def _segundos(x: float) -> str:
    """Segundos para yt-dlp sin redondear (':g' convertía 12345.678 en 12345.7). 'inf' = hasta el final."""
    return "inf" if x == float("inf") else f"{x:.3f}".rstrip("0").rstrip(".")


def _opciones_extra(modo: str, subtitulos: str, recorte: tuple[float, float] | None) -> list[str]:
    extra: list[str] = []
    if recorte:
        subtitulos = "no"  # yt-dlp no recorta ni desplaza los subtítulos: quedarían desfasados
    if subtitulos in ("dentro", "aparte") and modo != "mp3":
        extra += ["--write-subs", "--write-auto-subs", "--sub-langs", IDIOMAS_SUBTITULOS, "--convert-subs", "srt"]
        if subtitulos == "dentro":
            extra.append("--embed-subs")
    if recorte:
        inicio, fin = (float(x) for x in recorte)  # números ya validados: nunca texto libre
        extra += ["--download-sections", f"*{_segundos(inicio)}-{_segundos(fin)}", "--force-keyframes-at-cuts"]
    return extra


def argumentos(modo: str, carpeta: str, url: str, lista: bool = False, calidad: int | None = None,
               subtitulos: str = "no", recorte: tuple[float, float] | None = None,
               temporal: str | None = None, items: str | None = None,
               plantilla: str = PLANTILLA_NOMBRE) -> list[str]:
    """Argumentos para yt-dlp (sin el ejecutable). `temporal`: carpeta propia de esta descarga para los archivos
    a medias y los subtítulos; al terminar o cancelar se borra entera y no hace falta adivinar qué es basura."""
    return [
        *_comunes(),
        *formato(modo, calidad),
        *_opciones_extra(modo, subtitulos, recorte),
        # --no-playlist no frena una página con varios videos: sin --playlist-items 1 bajaría todos.
        *(["--yes-playlist", "--playlist-items", items] if items
          else ["--yes-playlist"] if lista else ["--no-playlist", "--playlist-items", "1"]),
        "--windows-filenames",
        "--newline", "--progress",
        "--progress-template", PLANTILLA_PROGRESO,
        "--progress-template", PLANTILLA_PROCESO,
        "--print", "after_move:FIN %(filepath)s",
        "-P", carpeta,  # aparte de la plantilla: un "%" en el nombre de la carpeta no la rompe
        *(["-P", f"temp:{temporal}", "-P", f"subtitle:{temporal}"] if temporal else []),
        "-o", plantilla,
        "--", url,
    ]


def _numero(texto: str) -> float | None:
    try:
        return float(texto.strip().rstrip("%"))
    except ValueError:
        return None


def leer_linea(linea: str) -> dict | None:
    linea = linea.rstrip("\r\n")
    if linea.startswith("PROG "):
        partes = linea[5:].split("|")
        if len(partes) != 5:
            return None
        pct, vel, eta, vcodec, ident = (p.strip() for p in partes)
        return {"tipo": "progreso", "pct": _numero(pct), "vel": vel, "eta": eta,
                "parte": "audio" if vcodec == "none" else "video", "id": ident}
    if linea.startswith("POST "):
        return {"tipo": "procesando", "paso": linea[5:].strip()}
    if linea.startswith("FIN "):
        return {"tipo": "fin", "archivo": linea[4:]}
    if linea.startswith("ERROR:") or "ERROR:" in linea[:20]:
        return {"tipo": "error", "texto": linea.strip()}
    return None


def _espacio_libre(carpeta: str) -> int:
    try:
        return shutil.disk_usage(carpeta).free
    except OSError:
        return MARGEN_DISCO + 1  # no se pudo medir: no se corta la descarga por eso


def barrer_temporales_viejas(carpeta: Path) -> None:
    """Borra las carpetas temporales de Negi que dejó un cierre inesperado. Solo las de nombre exacto, viejas
    y que no sean enlaces: nunca toca nada que no haya creado Negi."""
    limite = time.time() - VIDA_TEMPORAL
    try:
        candidatas = [c for c in carpeta.iterdir() if _TEMPORAL_NEGI.fullmatch(c.name)]
    except OSError:
        return
    for c in candidatas:
        try:
            if c.is_dir() and not c.is_symlink() and not c.is_junction() and c.stat().st_mtime < limite:
                shutil.rmtree(c, ignore_errors=True)
        except OSError as e:
            log.warning("No se pudo revisar la carpeta temporal vieja %s: %s", c, e)


def _ejecutar(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return _correr(_comando(args), timeout)


def _comando_gdl(args: list[str]) -> list[str]:
    """Tanda 72.1: gallery-dl.exe empaquetado, por ruta completa. Los argumentos salen siempre de respaldo.argumentos."""
    return [str(rutas.herramienta("gallery-dl.exe")), *args]


def _correr(comando: list[str], timeout: float) -> subprocess.CompletedProcess:
    p = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, creationflags=SIN_VENTANA, env=_entorno())
    with _candado_vivos:
        _vivos.add(p)
    try:
        salida, error = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _matar_arbol(p.pid)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            log.warning("%s no terminó ni después de cerrarlo", Path(comando[0]).name)
        raise
    finally:
        with _candado_vivos:
            _vivos.discard(p)
    return subprocess.CompletedProcess(p.args, p.returncode, salida, error)


MAX_SALIDA_GDL = 4 * 1024 * 1024  # «-j» de una publicación (hasta 50 fotos) son unos KB


def _vaciar_con_tope(flujo, destino: bytearray, al_pasarse: Callable[[], None]) -> None:
    """Lee la salida de gallery-dl hasta el final (si nadie la lee, se bloquea). Pasado MAX_SALIDA_GDL deja de guardar
    y avisa una sola vez: la ficha ya no sirve y hay que cortar."""
    pasado = False
    while bloque := flujo.read1(65536):
        if pasado:
            continue
        if len(destino) + len(bloque) > MAX_SALIDA_GDL:
            pasado = True
            al_pasarse()
        else:
            destino += bloque


_SIN_ENLACES = re.compile(r"(\b[A-Za-z][\w+.-]{0,15}://[^/\s'\"]+)[^\s'\"]*")
COLA_STDERR = 4096  # tanda 2.5: del stderr de gallery-dl basta el final, que es donde dice por qué falló


def _leer_cola(flujo, destino: bytearray, tope: int = COLA_STDERR) -> None:
    """Lee el stderr entero (si nadie lo lee, gallery-dl se bloquea) y guarda solo los últimos `tope` bytes."""
    while bloque := flujo.read1(65536):
        destino += bloque
        if len(destino) > tope:
            del destino[:-tope]


def _leer_stderr(proceso: subprocess.Popen) -> tuple[threading.Thread, bytearray]:
    cola: bytearray = bytearray()
    hilo = threading.Thread(target=_leer_cola, args=(proceso.stderr, cola), daemon=True)
    hilo.start()
    return hilo, cola


def _anotar_fallo_gdl(codigo: int | None, hilo: threading.Thread, cola: bytearray) -> None:
    """Si gallery-dl salió con error, el registro guarda lo último que dijo (antes solo quedaba «falló»)."""
    hilo.join(ESPERA_LECTOR)
    if codigo not in (0, None):
        texto = bytes(cola).decode("utf-8", "replace").strip() or "sin mensaje"
        texto = _SIN_ENLACES.sub(r"\1/…", texto)  # registro.py no guarda enlaces: solo el servidor
        log.warning("gallery-dl salió con %s: %s", codigo, texto)


def _correr_gdl_con_tope(comando: list[str], espera: float) -> tuple[int | None, bytes]:
    """gallery-dl de la vista previa: (código, salida); código None si tardó demasiado o su salida pasó el tope."""
    p = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                         creationflags=SIN_VENTANA, env=_entorno())
    hilo_error, cola = _leer_stderr(p)
    with _candado_vivos:
        _vivos.add(p)
    salida: bytearray = bytearray()
    cortes: list[str] = []

    def pasarse() -> None:
        cortes.append("salida")
        _matar_arbol(p.pid)

    lector = threading.Thread(target=_vaciar_con_tope, args=(p.stdout, salida, pasarse), daemon=True)
    lector.start()
    try:
        p.wait(espera)
    except subprocess.TimeoutExpired:
        cortes.append("plazo")
        _matar_arbol(p.pid)
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            log.warning("gallery-dl no terminó ni después de cerrarlo")
    finally:
        with _candado_vivos:
            _vivos.discard(p)
    lector.join(ESPERA_LECTOR)
    _anotar_fallo_gdl(p.returncode, hilo_error, cola)
    return (None if cortes else p.returncode), bytes(salida)


def _procesos_vivos() -> list[subprocess.Popen]:
    with _candado_vivos:
        return [p for p in _vivos if p.poll() is None]


def detener_al_cerrar(espera: float = 5) -> None:
    """Al cerrar Negi: espera un poco a los yt-dlp cortos que sigan (sobre todo -U); si no terminan, mata su árbol.
    Luego da tiempo a que -U, ya detenido, revise que yt-dlp.exe arranca y lo restaure si quedó roto."""
    global _cerrando
    _cerrando = True
    limite = time.monotonic() + espera
    for p in _procesos_vivos():
        try:
            p.wait(max(0.0, limite - time.monotonic()))
        except subprocess.TimeoutExpired:
            _matar_arbol(p.pid)
    if _candado_actualizar.acquire(timeout=ESPERA_RESTAURAR):
        _candado_actualizar.release()
    else:
        log.warning("Negi se cerró antes de que la actualización de yt-dlp terminara de revisarse")


ESPERA_APARTAR = 5  # segundos que la vista previa o «--version» esperan a que -U suelte yt-dlp
ACTUALIZANDO_MOTOR = "Se está actualizando el motor de descargas. Inténtalo en un momento."
VERSION_ACTUALIZANDO = "actualizando…"
ESPERA_VISTA = 45  # segundos para la ficha de la vista previa (yt-dlp y, si hace falta, gallery-dl)


def vista_previa(url: str) -> dict:
    url = url.strip()
    if not url:
        raise ErrorDescarga("Pega primero el enlace del video.")
    try:
        return _vista_ytdlp(url)
    except ErrorDescarga:
        # Tanda 72.1: en X, TikTok y Bluesky, si yt-dlp no puede, gallery-dl dice cuántas fotos hay (sin bajarlas).
        if respaldo.usa_respaldo(url) and (ficha := _ficha_respaldo(url, ESPERA_VISTA)):
            return resumen_respaldo(ficha)
        raise


def _ficha_respaldo(url: str, espera: float) -> respaldo.FichaRespaldo | None:
    """Ficha de «gallery-dl -j» en una carpeta propia (su caché nueva) que se borra al terminar. None si no hay fotos,
    tarda demasiado o gallery-dl no está."""
    temporal = Path(tempfile.mkdtemp(prefix=".negi-gdl-"))
    try:
        codigo, salida = _correr_gdl_con_tope(_comando_gdl(respaldo.argumentos(url, temporal)), espera)
    except (OSError, ValueError) as e:
        log.warning("gallery-dl no dio la ficha: %s", e)
        return None
    finally:
        shutil.rmtree(temporal, ignore_errors=True)
    if codigo is None:
        log.warning("gallery-dl no dio la ficha: tardó demasiado o su salida pasó el tope")
        return None
    # Con varias fotos y una que falla, gallery-dl sale con código ≠ 0 pero la ficha sirve: se mira lo que trae.
    # La miniatura sale de la ficha ya revisada: en Bluesky es el CDN, nunca el servidor que declara el autor.
    return respaldo.leer_ficha(salida.decode("utf-8", "replace"), url)


def resumen_respaldo(ficha: respaldo.FichaRespaldo) -> dict:
    """Mismo resumen que resumen_info, para una publicación que solo gallery-dl entiende: se ofrece solo «Imagen»."""
    fotos = len(ficha.fotos)
    return {"titulo": ficha.titulo or "Sin título", "canal": "", "duracion": None, "miniatura": ficha.miniatura,
            "alto_max": None, "es_lista": False, "cantidad": fotos, "tamano": None, "tipo": "imagen",
            "fotos": fotos, "videos": 0}


def _vista_ytdlp(url: str) -> dict:
    try:
        # Tanda 72: solo en sitios que publican fotos, una ficha sin video no es un error (las fotos vienen en
        # «thumbnails»). En los demás sigue el error de siempre, con su mensaje (p. ej. un directo que no empieza).
        extra = ["--ignore-no-formats-error"] if imagenes.puede_tener_imagenes(url) else []
        r = _ejecutar_apartando([*_comunes(), "-J", *extra, "--no-playlist", "--flat-playlist", "--", url],
                                ESPERA_VISTA)
    except MotorOcupado:
        raise ErrorDescarga(ACTUALIZANDO_MOTOR) from None
    except subprocess.TimeoutExpired:
        raise ErrorDescarga("La conexión tardó demasiado. Inténtalo de nuevo.") from None
    salida = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0 or not salida.strip():
        raise ErrorDescarga(mensaje_amigable(r.stderr.decode("utf-8", "replace") or "error desconocido"))
    resumen = resumen_info(json.loads(salida))
    if resumen["tipo"] == "sin_formatos" and (imagenes.puede_tener_imagenes(url) or respaldo.usa_respaldo(url)):
        raise ErrorDescarga(SIN_NADA)
    return resumen


def _tamano_estimado(info: dict) -> int | None:
    """Bytes aproximados del video en máxima calidad (video + audio), o None si no se sabe."""
    partes = info.get("requested_formats") or [info]
    total = sum(int(p.get("filesize") or p.get("filesize_approx") or 0) for p in partes if isinstance(p, dict))
    return total or None


def resumen_info(info: dict) -> dict:
    publicacion = imagenes.clasificar(info)
    es_carrusel = publicacion.tipo == "carrusel"
    es_lista = info.get("_type") == "playlist" and not es_carrusel
    altos = [f.get("height") for f in info.get("formats") or [] if f.get("height") and f.get("vcodec") != "none"]
    miniaturas = info.get("thumbnails") or []
    miniatura = info.get("thumbnail") or (miniaturas[-1].get("url") if miniaturas else "")
    if publicacion.elementos and not miniatura:
        miniatura = next((e.imagen for e in publicacion.elementos if e.imagen), "")
    return {
        "titulo": info.get("title") or "Sin título",
        "canal": info.get("channel") or info.get("uploader") or "",
        "duracion": info.get("duration"),
        "miniatura": miniatura or "",
        "alto_max": max(altos) if altos else None,
        "es_lista": es_lista,
        "cantidad": len(info.get("entries") or []) if es_lista else len(publicacion.elementos) or 1,
        "tamano": None if es_lista or es_carrusel else _tamano_estimado(info),
        "tipo": publicacion.tipo,
        "fotos": publicacion.fotos,
        "videos": publicacion.videos,
    }


SIN_NADA = "Esta publicación no tiene video ni fotos que Negi pueda guardar."
SIN_FOTOS = "Esta publicación no tiene fotos. Elige Máxima calidad o Compatible para guardar sus videos."
FALLARON_IMAGENES = "No se pudo guardar ninguna imagen de la publicación. Inténtalo de nuevo."
# Lo que va dentro de la subcarpeta de un carrusel: barra, «NN [id].webp» y un posible « (n)».
RESERVA_CARRUSEL = 1 + 2 + 3 + imagenes.MAX_ID + 5 + 5
RESERVA_REPETIDO = 5  # « (n)» si ya existe
SIN_IMAGEN = "Este enlace no tiene fotos para guardar como Imagen. Elige Máxima calidad, MP4 o MP3."
FALLO_RESPALDO = ("No se pudieron bajar las fotos de esta publicación. Puede ser privada o pedir iniciar sesión. "
                  "Inténtalo de nuevo más tarde.")
VUELTA_RESPALDO = 0.5  # segundos: cada cuánto mira el vigía de gallery-dl si toca cortar
# Revisión de seguridad L3: el id se acota como en Android (RESERVA_CARRUSEL ya supone 64).
PLANTILLA_CARRUSEL = "%(playlist_index)02d [%(id).64B].%(ext)s"
ESPERA_LECTOR = 5  # segundos para que el lector de gallery-dl termine de vaciar su salida
ESPERA_FICHA = 60  # segundos para que yt-dlp describa la publicación
# Revisión de seguridad M1: tope de las fotos de una publicación entera, además del de cada foto.
TOPE_PUBLICACION = 300 * 1024 * 1024  # bytes
PLAZO_PUBLICACION = 10 * 60  # segundos

MOTIVOS_PARADA = {
    "disco": "Se detuvo la descarga: el disco se estaba quedando sin espacio (queda menos de 1 GB libre).",
    "colgada": "La descarga dejó de avanzar y se detuvo. Inténtalo de nuevo.",
}


class Descarga:
    """Una descarga en segundo plano. Avisa con eventos dict a `al_evento`."""

    def __init__(self, url: str, modo: str, carpeta: str,
                 al_evento: Callable[[dict], None], lista: bool = False, calidad: int | None = None,
                 subtitulos: str = "no", recorte: tuple[float, float] | None = None) -> None:
        self.url, self.modo, self.carpeta, self.lista = url.strip(), modo, carpeta, lista
        self.calidad, self.subtitulos, self.recorte = calidad, subtitulos, recorte
        self.al_evento = al_evento
        self.proceso: subprocess.Popen | None = None
        self.cancelada = False
        # Carpeta propia (nombre elegido por Negi, nunca por el sitio) para lo que yt-dlp deja a medias.
        self._temporal = Path(carpeta) / f"{PREFIJO_TEMPORAL}{secrets.token_hex(8)}"
        self._motivo_parada: str | None = None  # el vigilante la detuvo: "disco" o "colgada"
        self._candado_parada = threading.Lock()  # cancelar y el vigilante nunca matan el proceso a la vez
        self._ultima_salida = time.monotonic()
        self._hilo: threading.Thread | None = None

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._trabajar, daemon=True)
        self._hilo.start()

    def esperar(self, timeout: float) -> None:
        """Espera a que el hilo termine (por ejemplo, para limpiar antes de cerrar la app)."""
        if self._hilo:
            self._hilo.join(timeout)

    def cancelar(self) -> None:
        self.cancelada = True
        if self.proceso:
            self._detener(self.proceso)

    def _detener(self, proceso: subprocess.Popen, motivo: str | None = None) -> bool:
        """Mata el árbol de yt-dlp una sola vez y solo si sigue vivo (si ya terminó bien, no cuenta como parada).
        Devuelve True si de verdad lo mató."""
        with self._candado_parada:
            if proceso.poll() is not None:
                return False
            if motivo:
                self._motivo_parada = motivo
            _matar_arbol(proceso.pid)
            return True

    def _limpiar(self) -> None:
        """Borra solo la carpeta temporal de esta descarga: nunca toca archivos de otros programas."""
        for intento in range(4):
            shutil.rmtree(self._temporal, ignore_errors=True)  # carpeta borrada o USB quitada: no pasa nada
            if not self._temporal.exists():
                return
            if intento < 3:
                time.sleep(0.3)  # ffmpeg aún tiene algo abierto: se reintenta
        log.warning("No se pudo borrar la carpeta temporal %s (¿OneDrive o el antivirus la tienen abierta?); "
                    "se intentará al empezar otra descarga en esa carpeta cuando tenga más de un día", self._temporal)

    def _recoger_subtitulos(self, archivos: list[str]) -> bool:
        """Con subtítulos aparte, lleva junto a cada video terminado sus .srt ("<video>.<idioma>.srt"), sin
        reemplazar uno que ya exista. Devuelve False si alguno no se pudo guardar por otro motivo."""
        if self.subtitulos != "aparte" or not archivos:
            return True
        try:
            subtitulos = list(self._temporal.glob("*.srt"))
        except OSError:
            return True  # la carpeta temporal no existe: no hubo subtítulos
        todo_bien = True
        for video in map(Path, archivos):
            suyo = re.compile(re.escape(video.stem) + r"\.[A-Za-z0-9-]+\.srt")
            for srt in (s for s in subtitulos if suyo.fullmatch(s.name)):
                try:
                    srt.rename(video.parent / srt.name)  # en Windows falla si ya existe: no se pisa nada
                except FileExistsError:
                    pass  # ya había uno con ese nombre (la misma descarga otra vez): se queda el que estaba
                except OSError as e:
                    todo_bien = False  # sin permiso, USB quitada, OneDrive bloqueado…
                    log.warning("No se pudo mover el subtítulo %s: %s", srt.name, e)
        return todo_bien

    def _es_de_esta_carpeta(self, ruta: str) -> bool:
        """Una línea FIN puede venir fabricada desde el id del video (dato del sitio con saltos de línea):
        solo cuenta si apunta a un archivo local dentro de la carpeta de esta descarga."""
        if not rutas.es_ruta_local(ruta):
            return False
        try:
            return Path(ruta).resolve().is_relative_to(Path(self.carpeta).resolve())
        except (OSError, ValueError):
            return False

    def _vigilar(self, proceso: subprocess.Popen, parar: threading.Event) -> None:
        """Detiene la descarga si el disco se está llenando (un sitio puede mandar un video sin fin y sin tamaño:
        --max-filesize no lo frena) o si yt-dlp lleva demasiado tiempo sin decir nada."""
        tamano, antes = -1, time.monotonic()
        while not parar.wait(CADA_VIGILANTE):
            ahora = time.monotonic()
            if ahora - antes > CADA_VIGILANTE * 10:
                self._ultima_salida = ahora  # la laptop estuvo suspendida: ese tiempo no cuenta como inactividad
            antes = ahora
            if proceso.poll() is not None:
                return
            nuevo = self._tamano_temporal()
            if nuevo != tamano:  # ffmpeg convierte sin escribir nada, pero su archivo crece: eso también es avance
                tamano, self._ultima_salida = nuevo, ahora
            if _espacio_libre(self.carpeta) < MARGEN_DISCO:
                motivo = "disco"
            elif ahora - self._ultima_salida > INACTIVIDAD:
                motivo = "colgada"
            else:
                continue
            self._detener(proceso, motivo)
            return

    def _tamano_temporal(self) -> int:
        try:
            return sum(p.stat().st_size for p in self._temporal.iterdir() if p.is_file())
        except OSError:
            return 0

    def _trabajar(self) -> None:
        try:
            self._trabajar_sin_red_de_seguridad()
        except Exception as e:  # noqa: BLE001 - revisión H1: la interfaz siempre recibe un final, pase lo que pase
            # Tanda 2.5 (privacidad): registro.py no guarda enlaces; solo el servidor del sitio
            log.exception("Falló la descarga de %s", _SIN_ENLACES.sub(r"\1/…", self.url))
            self._final_publicacion([], 0, 0, -1, str(e) or "Error inesperado")

    def _trabajar_sin_red_de_seguridad(self) -> None:
        suelta = not self.lista and not self.recorte
        # Tanda 72.1: gallery-dl es el respaldo de yt-dlp para las fotos de X, TikTok y Bluesky.
        con_respaldo = suelta and respaldo.usa_respaldo(self.url)
        camino_a = suelta and imagenes.puede_tener_imagenes(self.url)
        if camino_a:
            publicacion = self._pedir_publicacion()
            sin_nada = publicacion is None or publicacion.tipo == "sin_formatos"
            if sin_nada and con_respaldo and not self.cancelada and self._respaldo():
                return  # TikTok: yt-dlp no da las fotos de /photo/
            if publicacion is not None and publicacion.tipo != "video":
                self._publicacion(publicacion)
                return
            if self.cancelada:
                self._final([], "", -1, False)
                return
        elif con_respaldo and self.modo == "imagen":
            self._respaldo()  # X: yt-dlp nunca da sus fotos; con «Imagen» siempre avisa el final
            return
        if self.modo == "imagen":  # sin fotos que guardar: yt-dlp no sabe qué es «imagen» (revisión H1)
            self._final_publicacion([], 0, 0, -1, SIN_IMAGEN)
            return
        archivos, ultimo_error, codigo = self._intento()
        sin_subtitulos = False
        if (not self.cancelada and not self._motivo_parada and not archivos and self.subtitulos != "no"
                and fallo_de_subtitulos(ultimo_error)):
            # Los subtítulos fallaron (p. ej. YouTube limita con error 429): se baja el video igual, sin ellos.
            self.subtitulos, sin_subtitulos = "no", True
            archivos, ultimo_error, codigo = self._intento()
        # X con video: solo si yt-dlp no guardó nada se prueba si la publicación era de fotos.
        if (con_respaldo and not camino_a and not archivos and not self.cancelada and not self._motivo_parada
                and self._respaldo()):
            return
        self._final(archivos, ultimo_error, codigo, sin_subtitulos)

    def _intento(self, modo: str | None = None, destino: Path | None = None, items: str | None = None,
                 plantilla: str = PLANTILLA_NOMBRE) -> tuple[list[str], str, int]:
        archivos: list[str] = []
        ultimo_error = ""
        codigo = -1
        parar_vigilante = threading.Event()
        anotada = False
        try:
            Path(self.carpeta).mkdir(parents=True, exist_ok=True)
            barrer_temporales_viejas(Path(self.carpeta))
            anotada = _anotar_uso(lambda: self.cancelada)
            if not anotada:
                return archivos, ultimo_error, codigo
            self.proceso = subprocess.Popen(
                _comando(argumentos(modo or self.modo, str(destino or self.carpeta), self.url, self.lista,
                                    self.calidad, self.subtitulos, self.recorte, str(self._temporal),
                                    items=items, plantilla=plantilla)),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                creationflags=SIN_VENTANA, env=_entorno())
            if self.cancelada:  # canceló justo mientras arrancaba
                self.cancelar()
            self._ultima_salida = time.monotonic()
            threading.Thread(target=self._vigilar, args=(self.proceso, parar_vigilante), daemon=True).start()
            for crudo in self.proceso.stdout:
                self._ultima_salida = time.monotonic()
                evento = leer_linea(crudo.decode("utf-8", "replace"))
                if evento is None:
                    continue
                if evento["tipo"] == "fin":
                    if self._es_de_esta_carpeta(evento["archivo"]):
                        archivos.append(evento["archivo"])
                elif evento["tipo"] == "error":
                    ultimo_error = evento["texto"]
                else:
                    evento.pop("id", None)  # el id solo lo usa yt-dlp; la interfaz no lo necesita
                    self.al_evento(evento)
            codigo = self.proceso.wait()
        except (OSError, ValueError) as e:  # ValueError: enlace con caracter nulo u otro argumento inválido
            ultimo_error = str(e)
        finally:
            parar_vigilante.set()
            if anotada:
                _soltar_uso()
        return archivos, ultimo_error, codigo

    # --- tanda 72: fotos, carruseles y fotos con música -------------------------------
    def _pedir_publicacion(self) -> imagenes.Publicacion | None:
        """Ficha de la publicación (hasta 50 elementos). None si yt-dlp no la dio: entonces se descarga como
        siempre y es yt-dlp quien explica el error."""
        args = [*_comunes(), "-J", "--ignore-no-formats-error", "--yes-playlist", "--playlist-items",
                f"1:{imagenes.MAX_ELEMENTOS}", "--", self.url]
        if not _anotar_uso(lambda: self.cancelada):
            return None
        try:
            self.proceso = subprocess.Popen(_comando(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            stdin=subprocess.DEVNULL, creationflags=SIN_VENTANA, env=_entorno())
            if self.cancelada:  # canceló justo mientras arrancaba
                self.cancelar()
            try:
                salida, _ = self.proceso.communicate(timeout=ESPERA_FICHA)
            except subprocess.TimeoutExpired:
                self._detener(self.proceso)
                self.proceso.communicate()
                return None
            if self.proceso.returncode != 0 or self.cancelada:
                return None
            ficha = json.loads(salida.decode("utf-8", "replace"))
            return imagenes.clasificar(ficha) if isinstance(ficha, dict) else None
        except (OSError, ValueError, RecursionError) as e:  # JSON roto, nulo en el enlace o anidado sin fin (M4)
            log.warning("No se pudo leer la ficha de la publicación: %s", e)
            return None
        finally:
            self.proceso = None  # revisión M5: Cancelar no debe apuntar a un proceso que ya terminó
            _soltar_uso()

    def _publicacion(self, pub: imagenes.Publicacion) -> None:
        if pub.tipo == "sin_formatos":
            self._final_publicacion([], 0, 0, 0, SIN_NADA)
            return
        audio = self.modo == "mp3"  # «Imagen» guarda la pura imagen; la música solo con «Solo audio»
        fotos = [e for e in pub.elementos if e.tipo != "video" and self.modo != "mp3"]
        con_yt = [e for e in pub.elementos
                  if (e.tipo == "video" and self.modo != "imagen") or (e.tipo == "fotos_musica" and audio)]
        if not fotos and not con_yt:
            self._final_publicacion([], 0, 0, 0, SIN_FOTOS)
            return
        varios = len(pub.elementos) >= 2
        destino = self._destino_publicacion(pub, varios)
        guardadas: list[str] = []
        archivos: list[str] = []
        fallidas, codigo, error = 0, 0, ""
        try:
            guardadas, fallidas = self._bajar_imagenes(pub, fotos, destino, varios)
            archivos = list(guardadas)
            if con_yt and not self.cancelada and not self._motivo_parada:
                items = ",".join(str(e.indice) for e in con_yt) if varios else None
                destino.mkdir(parents=True, exist_ok=True)
                hechos, error, codigo = self._intento("mp3" if audio else self.modo, destino, items,
                                                     PLANTILLA_CARRUSEL if varios else PLANTILLA_NOMBRE)
                archivos += hechos
                if codigo != 0:
                    fallidas += max(1, len(con_yt) - len(hechos))
        finally:
            self._quitar_si_vacia(destino, varios)
        self._final_publicacion(archivos, len(guardadas), fallidas, codigo, error)

    def _destino_publicacion(self, pub: imagenes.Publicacion, varios: bool) -> Path:
        """2 o más elementos van a una subcarpeta con nombre libre; uno solo, a la carpeta elegida."""
        destino = Path(self.carpeta)
        if not varios:
            return destino
        sub = imagenes.recortar_para_ruta(destino, imagenes.nombre_seguro(pub.titulo, pub.id),
                                          reserva=RESERVA_CARRUSEL)
        return imagenes.destino_libre(destino, sub)

    @staticmethod
    def _quitar_si_vacia(destino: Path, varios: bool) -> None:
        if varios:
            try:
                destino.rmdir()  # solo si quedó vacía (cancelada o nada guardado): rmdir no borra contenido
            except OSError:
                pass

    def _bajar_imagenes(self, pub: imagenes.Publicacion, fotos: list, destino: Path,
                        varios: bool) -> tuple[list[str], int]:
        guardadas: list[str] = []
        fallidas = 0
        usados = 0
        inicio = time.monotonic()
        for n, e in enumerate(fotos, start=1):
            if self.cancelada or self._motivo_parada:
                break
            if usados >= TOPE_PUBLICACION or time.monotonic() - inicio >= PLAZO_PUBLICACION:
                fallidas += len(fotos) - n + 1  # lo que falta cuenta como "no se pudo guardar"
                log.warning("La publicación pasó su tope total; quedan %d imágenes sin bajar", len(fotos) - n + 1)
                break
            medir = destino if destino.exists() else Path(self.carpeta)
            if _espacio_libre(str(medir)) < MARGEN_DISCO + red_imagenes.MAX_IMAGEN:
                self._motivo_parada = "disco"
                break
            parte = self._temporal / f"imagen-{n}.part"
            try:
                self._temporal.mkdir(parents=True, exist_ok=True)
                ext = red_imagenes.bajar(e.imagen, e.cabeceras, parte, parar=lambda: self.cancelada)
                usados += parte.stat().st_size
                nombre = (imagenes.nombre_seguro(f"{e.indice:02d}", e.id, ext) if varios
                          else imagenes.nombre_seguro(pub.titulo, pub.id or e.id, ext))
                nombre = imagenes.recortar_para_ruta(destino, nombre, reserva=RESERVA_REPETIDO)
                destino.mkdir(parents=True, exist_ok=True)
                guardadas.append(str(self._mover_sin_pisar(parte, destino, nombre)))
            except (imagenes.ImagenRechazada, OSError) as err:
                if not self.cancelada:
                    fallidas += 1
                    log.warning("Una imagen de la publicación no se guardó: %s", err)
                continue
            self.al_evento({"tipo": "progreso", "pct": round(n / len(fotos) * 100, 1), "vel": "", "eta": "",
                            "parte": "imagen"})
        return guardadas, fallidas

    # --- tanda 72.1: respaldo con gallery-dl -------------------------------------------
    def _respaldo(self) -> bool:
        """gallery-dl SOLO describe la publicación («-j»); cada foto la baja red_imagenes como en el camino A (https,
        IP revisada, nada de red local, tope total, plazo y disco). Devuelve True si ya avisó el final; False si no hubo
        fotos y el modo no es «Imagen» (entonces sigue yt-dlp con su error de siempre)."""
        if self.modo == "mp3":
            return False  # quien pide MP3 no recibe fotos: sigue yt-dlp con su error de siempre
        try:
            self._temporal.mkdir(parents=True, exist_ok=True)
            codigo, salida = self._correr_gdl(respaldo.argumentos(self.url, self._temporal), ESPERA_FICHA)
            ficha = respaldo.leer_ficha(salida.decode("utf-8", "replace"), self.url) if codigo is not None else None
        finally:
            for sufijo in ("", "-journal", "-wal", "-shm"):  # la caché (pickle) y sus anexos no se reutilizan
                try:
                    (self._temporal / f"gdl-cache.sqlite3{sufijo}").unlink(missing_ok=True)
                except OSError:
                    pass
        if self.cancelada:
            self._final_publicacion([], 0, 0, -1, "")
            return True
        if ficha is None or codigo is None:
            if self.modo != "imagen":
                # Un tuit de video: nada que bajar aquí. Sigue yt-dlp, que vuelve a mirar el disco con su vigía.
                self._motivo_parada = None
                return False
            self._final_publicacion([], 0, 0, -1 if codigo is None else codigo,
                                    SIN_IMAGEN if codigo == 0 else FALLO_RESPALDO)
            return True
        pub = respaldo.publicacion(ficha if ficha.id else dataclasses.replace(ficha, id=_id_del_enlace(self.url)))
        varios = len(pub.elementos) >= 2
        destino = self._destino_publicacion(pub, varios)
        try:
            guardadas, fallidas = self._bajar_imagenes(pub, list(pub.elementos), destino, varios)
        finally:
            self._quitar_si_vacia(destino, varios)
        if not guardadas and self.modo != "imagen" and not self.cancelada and not self._motivo_parada:
            return False  # X en «Máxima»: ni la foto bajó; se avisa el error de yt-dlp
        self._final_publicacion(guardadas, len(guardadas), fallidas, codigo, "")
        return True

    def _correr_gdl(self, args: list[str], plazo: float) -> tuple[int | None, bytes]:
        """Corre «gallery-dl -j» como el proceso de esta descarga («Cancelar» lo mata) con un vigía de plazo y disco.
        Devuelve (código, salida); código None si no pudo arrancar o se cortó."""
        parar = threading.Event()
        try:
            self.proceso = subprocess.Popen(
                _comando_gdl(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                creationflags=SIN_VENTANA, env=_entorno())
        except (OSError, ValueError) as e:
            log.warning("No se pudo abrir gallery-dl: %s", e)
            return None, b""
        cortes: list[str] = []
        hilo_error, cola = _leer_stderr(self.proceso)
        try:
            if self.cancelada:  # canceló justo mientras arrancaba
                self.cancelar()
            proceso, salida = self.proceso, bytearray()

            def pasarse() -> None:
                cortes.append("salida")
                log.warning("gallery-dl se detuvo: salida enorme")
                self._detener(proceso)

            lector = threading.Thread(target=_vaciar_con_tope, args=(proceso.stdout, salida, pasarse), daemon=True)
            lector.start()
            vigia = (proceso, parar, time.monotonic() + plazo, cortes)
            threading.Thread(target=self._vigilar_respaldo, args=vigia, daemon=True).start()
            proceso.wait()
            lector.join(ESPERA_LECTOR)
            _anotar_fallo_gdl(None if self.cancelada else proceso.returncode, hilo_error, cola)
            return (None if cortes else proceso.returncode), bytes(salida)
        finally:
            parar.set()
            self.proceso = None

    def _vigilar_respaldo(self, proceso: subprocess.Popen, parar: threading.Event, limite: float,
                          cortes: list[str]) -> None:
        """Plazo de la ficha y margen de disco: si toca, mata el árbol de gallery-dl."""
        while not parar.wait(VUELTA_RESPALDO):
            if proceso.poll() is not None:
                return
            if time.monotonic() >= limite:
                corte, motivo = "plazo", None
            elif _espacio_libre(self.carpeta) < MARGEN_DISCO:
                corte, motivo = "disco", "disco"
            else:
                continue
            # Si gallery-dl terminó justo ahora (bien), no se mató nada: su ficha vale.
            if self._detener(proceso, motivo):
                cortes.append(corte)
                log.warning("gallery-dl se detuvo: %s", corte)
            return

    @staticmethod
    def _mover_sin_pisar(origen: Path, carpeta: Path, nombre: str) -> Path:
        for _ in range(20):  # otro programa puede crear el mismo nombre entre la consulta y el movimiento
            final = imagenes.destino_libre(carpeta, nombre)
            try:
                origen.rename(final)  # en Windows falla si ya existe: nunca pisa
                return final
            except FileExistsError:
                continue
        raise OSError("No se encontró un nombre libre para la imagen")

    def _final_publicacion(self, archivos: list[str], fotos: int, fallidas: int, codigo: int, error: str) -> None:
        try:
            self._limpiar()
            if self.cancelada:
                self.al_evento({"tipo": "cancelado"})
            elif not archivos:
                texto = (MOTIVOS_PARADA.get(self._motivo_parada or "")
                         or (error if error in (SIN_NADA, SIN_FOTOS, SIN_IMAGEN, FALLO_RESPALDO) else None)
                         or (mensaje_amigable(error) if error else None)
                         or (FALLARON_IMAGENES if fallidas else SIN_NADA))
                self.al_evento({"tipo": "error", "texto": texto})
            else:
                self.al_evento({"tipo": "listo", "archivo": archivos[-1], "cantidad": len(archivos),
                                "incompleta": fallidas > 0 or codigo != 0 or bool(self._motivo_parada),
                                "sin_subtitulos": False, "fotos": fotos, "videos": len(archivos) - fotos})
        except Exception as e:  # noqa: BLE001 - la interfaz siempre debe recibir un final
            self.al_evento({"tipo": "error", "texto": mensaje_amigable(str(e))})

    def _final(self, archivos: list[str], ultimo_error: str, codigo: int, sin_subtitulos: bool) -> None:
        try:
            try:
                sin_subtitulos = not self._recoger_subtitulos(archivos) or sin_subtitulos
            finally:
                self._limpiar()  # pase lo que pase, la carpeta temporal no queda huérfana
            if self.cancelada:
                self.al_evento({"tipo": "cancelado"})
            elif self._motivo_parada and not (archivos and codigo == 0):
                self.al_evento({"tipo": "error", "texto": MOTIVOS_PARADA[self._motivo_parada]})
            elif archivos and (codigo == 0 or self.lista):
                # En una lista, si falló algún video pero otros se guardaron, se avisa sin tratarlo como error.
                self.al_evento({"tipo": "listo", "archivo": archivos[-1], "cantidad": len(archivos),
                                "incompleta": codigo != 0, "sin_subtitulos": sin_subtitulos})
            else:
                self.al_evento({"tipo": "error",
                                "texto": mensaje_amigable(ultimo_error or f"yt-dlp terminó con código {codigo}")})
        except Exception as e:  # noqa: BLE001 - la interfaz siempre debe recibir un final
            self.al_evento({"tipo": "error", "texto": mensaje_amigable(str(e))})


def _id_del_enlace(url: str) -> str:
    """Último tramo de la ruta del enlace: el id del tuit o de la publicación de TikTok."""
    try:
        ruta = urllib.parse.urlsplit(url).path
    except ValueError:
        return "publicacion"
    return ruta.rstrip("/").rsplit("/", 1)[-1] or "publicacion"


def version_ytdlp() -> str:
    try:
        return _ejecutar_apartando(["--version"], 30).stdout.decode().strip()
    except MotorOcupado:
        return VERSION_ACTUALIZANDO
    except (OSError, subprocess.TimeoutExpired):
        return "?"


AL_DIA = "Ya tienes la versión más reciente."
NO_SE_PUDO_ACTUALIZAR = "No se pudo buscar actualizaciones. Revisa tu conexión e inténtalo más tarde."
OCUPADO_DESCARGANDO = "Espera a que terminen las descargas para actualizar."
CERRANDO = "Negi se está cerrando."


RESPALDO_RECIENTE = 15 * 60  # un respaldo más nuevo es de otra ventana de Negi que está actualizando ahora


def reparar_ytdlp() -> None:
    """Al arrancar: si quedó el respaldo de una actualización, Negi se cerró (o se fue la luz) a mitad de ella.
    Solo se vuelve a la versión anterior si el yt-dlp actual no arranca (el respaldo también pudo quedar a medias)."""
    activo = rutas.ytdlp_activo()
    respaldo = activo.with_suffix(".respaldo")
    try:
        if not respaldo.is_file() or time.time() - respaldo.stat().st_mtime < RESPALDO_RECIENTE:
            return
        if _arranca(activo):
            respaldo.unlink()
        else:
            os.replace(respaldo, activo)
    except OSError as e:
        log.warning("No se pudo revisar el respaldo de yt-dlp (se intenta en el próximo arranque): %s", e)


def revision_hecha(resultado: str) -> bool:
    """Solo cuenta como revisado hoy si de verdad se preguntó y respondió (no si estaba ocupado o falló)."""
    return resultado == AL_DIA or resultado.startswith("Actualizado")


def actualizar_ytdlp() -> str:
    """Actualiza la copia de yt-dlp con su mecanismo oficial. Nunca la deja rota ni corre dos veces a la vez."""
    if not _candado_actualizar.acquire(blocking=False):
        return "Ya se está buscando una actualización."
    try:
        if _cerrando:
            return CERRANDO
        if _en_uso:
            return OCUPADO_DESCARGANDO  # una descarga lo tiene abierto: cambiarlo ahora la rompería
        return _actualizar()
    except OSError as e:
        log.warning("Falló la actualización de yt-dlp: %s", e)
        return NO_SE_PUDO_ACTUALIZAR
    finally:
        _candado_actualizar.release()


def _anotar_uso(cancelada: Callable[[], bool]) -> bool:
    """Una descarga se anota antes de abrir yt-dlp.exe. Si -U lo está cambiando, espera (abrirlo a medias falla)
    sin dejar de escuchar a «Cancelar». Devuelve False si se canceló mientras esperaba."""
    global _en_uso
    while not _candado_actualizar.acquire(timeout=0.3):
        if cancelada():
            return False
    try:
        _en_uso += 1
    finally:
        _candado_actualizar.release()
    return True


def _ejecutar_apartando(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Tanda 2.5: como _ejecutar, pero anotado en _en_uso igual que una descarga, para que -U no cambie
    yt-dlp.exe mientras la vista previa o --version lo tienen abierto."""
    limite = time.monotonic() + ESPERA_APARTAR
    if not _anotar_uso(lambda: time.monotonic() > limite):  # sin tope, la vista podía esperar 4 min a -U
        raise MotorOcupado
    try:
        return _ejecutar(args, timeout=timeout)
    finally:
        _soltar_uso()


def _soltar_uso() -> None:
    # Nunca espera mucho: mientras haya descargas anotadas, -U no toma el candado más que un instante.
    global _en_uso
    with _candado_actualizar:
        _en_uso -= 1


def _actualizar() -> str:
    activo = rutas.ytdlp_activo()
    respaldo = activo.with_suffix(".respaldo")
    antes = activo.stat()
    _copiar_entero(activo, respaldo)  # si Negi se cierra a mitad de -U, reparar_ytdlp lo usa al volver a abrir
    try:
        r = _ejecutar(["-U"], timeout=180)
        texto = limpiar((r.stdout + r.stderr).decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired) as e:
        texto = f"ERROR: {e}"
    if _cambio(activo, antes) and not _arranca(activo):
        shutil.copy2(respaldo, activo)  # quedó vacío, truncado o dañado: se vuelve a la versión anterior
        _borrar(respaldo)
        return NO_SE_PUDO_ACTUALIZAR
    _borrar(respaldo)
    bajo = texto.lower()
    if "up to date" in bajo:
        return AL_DIA
    m = re.search(r"updated yt-dlp to\s+\S*?([\d.]+)", texto, re.IGNORECASE)
    if m:
        return f"Actualizado a la versión {m.group(1)}."
    return NO_SE_PUDO_ACTUALIZAR


def _copiar_entero(origen: Path, destino: Path) -> None:
    """Copia a un temporal y renombra: nunca queda un respaldo a medias con el nombre bueno (disco lleno)."""
    temporal = destino.with_name(destino.name + ".tmp")
    try:
        shutil.copy2(origen, temporal)
        os.replace(temporal, destino)
    except OSError:
        _borrar(temporal)
        raise


def _borrar(archivo: Path) -> None:
    try:
        archivo.unlink(missing_ok=True)
    except OSError as e:
        log.warning("No se pudo borrar %s: %s", archivo.name, e)  # no cambia el resultado de la actualización


def _cambio(activo: Path, antes) -> bool:
    try:
        ahora = activo.stat()
    except OSError:
        return True
    return (ahora.st_size, ahora.st_mtime_ns) != (antes.st_size, antes.st_mtime_ns)


def _arranca(activo: Path) -> bool:
    """El yt-dlp nuevo tiene que abrir y decir su versión; si no, la actualización llegó rota."""
    try:
        if activo.stat().st_size == 0:
            return False
        return _ejecutar(["--version"], timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
