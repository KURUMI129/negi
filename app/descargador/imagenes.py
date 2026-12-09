"""Tanda 72: publicaciones de imágenes (fotos, carruseles, fotos con música).

yt-dlp describe una foto de Instagram, un pin o una publicación de Reddit como una ficha sin formatos de video y con
la imagen en «thumbnails» (con --ignore-no-formats-error). Aquí se clasifica esa ficha y se revisa cada imagen por sus
bytes antes de guardarla. Todo es puro: sin red ni disco, salvo destino_libre.
Fuentes: yt-dlp 2026.10.26 extractor/instagram.py (_extract_product_media, raise_no_formats), pinterest.py,
reddit.py y tiktok.py.
"""

from __future__ import annotations

import re
import struct
import unicodedata
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

# Solo estos sitios pasan por el camino de imágenes: en los demás, una ficha sin formatos es un error como siempre
# (un directo de YouTube que aún no empieza no debe guardarse como «imagen»). Valor de «extractor_key» de yt-dlp.
SITIOS_IMAGEN = frozenset({"Instagram", "Pinterest", "Reddit", "TikTok"})
MAX_ELEMENTOS = 50  # un carrusel de Instagram tiene como mucho 20; más es un sitio hostil
MAX_LADO = 20_000
MAX_CABECERA = 256 * 1024  # bytes del principio que se miran; el SOF puede ir tras un EXIF grande
MAX_PIXELES = 150_000_000  # una bomba de descompresión anuncia medidas enormes en pocos bytes
CABECERAS_PERMITIDAS = {"user-agent": "User-Agent", "referer": "Referer", "accept": "Accept"}
MAX_TITULO = 150  # bytes, como PLANTILLA_NOMBRE del motor
MAX_ID = 64
LARGO_RUTA = 240  # Windows acepta 260 caracteres por ruta; se deja margen (revisión M6)
MIN_RAIZ = 8
_PROHIBIDOS = re.compile(r'[\\/:*?"<>|]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_EXTENSIONES = {".jpg", ".png", ".gif", ".webp", ".mp4", ".mkv", ".mp3", ".m4a", ".webm", ".opus"}
_DOMINIOS = ("instagram.com", "reddit.com", "redd.it", "tiktok.com", "pin.it")
_PINTEREST = re.compile(r"(?:^|\.)pinterest\.[a-z]{2,3}(?:\.[a-z]{2})?$")
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


class ImagenRechazada(Exception):
    """El archivo no es una imagen aceptable (tipo, medidas, tamaño o red)."""


@dataclass(frozen=True)
class Elemento:
    indice: int  # posición en la lista de yt-dlp (para --playlist-items), desde 1
    id: str
    tipo: str  # "video", "imagen" o "fotos_musica"
    imagen: str | None
    cabeceras: dict


@dataclass(frozen=True)
class Publicacion:
    tipo: str  # "video", "imagen", "fotos_musica", "carrusel" o "sin_formatos"
    titulo: str
    id: str
    elementos: tuple[Elemento, ...]

    @property
    def fotos(self) -> int:
        return sum(1 for e in self.elementos if e.tipo != "video")

    @property
    def videos(self) -> int:
        return sum(1 for e in self.elementos if e.tipo == "video")


# --- clasificar ------------------------------------------------------------------
def mejor_imagen(entrada: dict) -> str | None:
    """La imagen más grande (ancho × alto) de la ficha, solo por https. Sin medidas, la última (yt-dlp ordena de
    peor a mejor)."""
    miniaturas = entrada.get("thumbnails") if isinstance(entrada, dict) else None
    if not isinstance(miniaturas, list):
        return None
    candidatas = []
    for orden, m in enumerate(miniaturas):
        url = m.get("url") if isinstance(m, dict) else None
        if not isinstance(url, str) or not url.lower().startswith("https://"):
            continue
        ancho, alto = m.get("width"), m.get("height")
        area = ancho * alto if isinstance(ancho, int) and isinstance(alto, int) and ancho > 0 and alto > 0 else 0
        candidatas.append((area, orden, url))
    return max(candidatas)[2] if candidatas else None


def _cabeceras(entrada: dict, padre: dict) -> dict:
    """Solo User-Agent, Referer y Accept de la ficha: nunca Cookie ni Authorization, ni valores con saltos de línea."""
    origen = entrada.get("http_headers") or padre.get("http_headers")
    if not isinstance(origen, dict):
        return {}
    limpias = {}
    for clave, valor in origen.items():
        nombre = CABECERAS_PERMITIDAS.get(str(clave).lower())
        if nombre and isinstance(valor, str) and len(valor) <= 1024 and not re.search(r"[\r\n\0]", valor):
            limpias[nombre] = valor
    return limpias


def _tipo_entrada(entrada: dict) -> str | None:
    formatos = [f for f in entrada.get("formats") or [] if isinstance(f, dict)]
    if any(f.get("vcodec") != "none" for f in formatos):
        return "video"  # vcodec ausente (None) también: Instagram no siempre lo dice
    imagen = mejor_imagen(entrada)
    if formatos:
        return "fotos_musica" if imagen else "video"  # solo audio: con imagen son fotos con música
    return "imagen" if imagen else None


def _elemento(indice: int, entrada: dict, padre: dict) -> Elemento | None:
    tipo = _tipo_entrada(entrada)
    if tipo is None:
        return None
    return Elemento(indice, str(entrada.get("id") or indice), tipo,
                    None if tipo == "video" else mejor_imagen(entrada), _cabeceras(entrada, padre))


def clasificar(ficha: dict) -> Publicacion:
    titulo, ident = str(ficha.get("title") or ""), str(ficha.get("id") or "")
    sitio = ficha.get("extractor_key")
    entradas = ficha.get("entries") if ficha.get("_type") == "playlist" else None
    if sitio not in SITIOS_IMAGEN:
        if entradas is None and not ficha.get("formats"):
            return Publicacion("sin_formatos", titulo, ident, ())
        return Publicacion("video", titulo, ident, ())
    if entradas is None:
        elemento = _elemento(1, ficha, ficha)
        if elemento is None:
            return Publicacion("sin_formatos", titulo, ident, ())
        return Publicacion(elemento.tipo, titulo, ident, (elemento,) if elemento.tipo != "video" else ())
    if not isinstance(entradas, list):
        return Publicacion("sin_formatos", titulo, ident, ())
    elementos = []
    for posicion, entrada in enumerate(entradas[:MAX_ELEMENTOS], start=1):
        if isinstance(entrada, dict) and entrada.get("_type", "video") == "video":
            elemento = _elemento(posicion, entrada, ficha)
            if elemento:
                elementos.append(elemento)
    if not elementos:
        return Publicacion("sin_formatos", titulo, ident, ())
    tipo = "carrusel" if len(elementos) >= 2 else elementos[0].tipo
    return Publicacion(tipo, titulo, ident, tuple(elementos))


# --- revisar bytes -----------------------------------------------------------------
def _medidas_jpeg(d: bytes) -> tuple[int, int]:
    i = 2
    while i + 4 <= len(d):
        if d[i] != 0xFF:
            raise ImagenRechazada("JPEG dañado")
        marcador = d[i + 1]
        if marcador == 0xFF:  # relleno
            i += 1
            continue
        if marcador == 0x01 or 0xD0 <= marcador <= 0xD7:
            i += 2
            continue
        if marcador in (0xD9, 0xDA):
            break  # fin o comienzo de los datos sin haber visto las medidas
        largo = struct.unpack(">H", d[i + 2:i + 4])[0]
        if largo < 2 or i + 2 + largo > len(d):
            break
        if marcador in _SOF:
            if largo < 7:
                break
            alto, ancho = struct.unpack(">HH", d[i + 5:i + 9])
            return ancho, alto
        i += 2 + largo
    raise ImagenRechazada("JPEG sin medidas")


def _medidas_webp(d: bytes) -> tuple[int, int]:
    trozo = d[12:16]
    if trozo == b"VP8 " and len(d) >= 30 and d[23:26] == b"\x9d\x01\x2a":
        ancho, alto = struct.unpack("<HH", d[26:30])
        return ancho & 0x3FFF, alto & 0x3FFF
    if trozo == b"VP8L" and len(d) >= 25 and d[20] == 0x2F:
        bits = struct.unpack("<I", d[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if trozo == b"VP8X" and len(d) >= 30:
        return int.from_bytes(d[24:27], "little") + 1, int.from_bytes(d[27:30], "little") + 1
    raise ImagenRechazada("WebP sin medidas")


def revisar_imagen(cabecera: bytes) -> tuple[str, int, int]:
    """(extensión, ancho, alto) según los primeros bytes; nunca por la extensión ni el MIME del servidor.
    No dibuja la imagen: las medidas salen de la cabecera y se rechazan las de una bomba de descompresión."""
    d = bytes(cabecera[:MAX_CABECERA])
    if d.startswith(b"\xff\xd8\xff"):
        ext, (ancho, alto) = "jpg", _medidas_jpeg(d)
    elif d.startswith(b"\x89PNG\r\n\x1a\n") and len(d) >= 24 and d[12:16] == b"IHDR":
        ext, (ancho, alto) = "png", struct.unpack(">II", d[16:24])
    elif d[:6] in (b"GIF87a", b"GIF89a") and len(d) >= 10:
        ext, (ancho, alto) = "gif", struct.unpack("<HH", d[6:10])
    elif d[:4] == b"RIFF" and d[8:12] == b"WEBP":
        ext, (ancho, alto) = "webp", _medidas_webp(d)
    else:
        raise ImagenRechazada("No es una imagen JPEG, PNG, GIF ni WebP")
    if not (1 <= ancho <= MAX_LADO and 1 <= alto <= MAX_LADO) or ancho * alto > MAX_PIXELES:
        raise ImagenRechazada(f"Imagen de medidas no aceptadas ({ancho} × {alto})")
    return ext, ancho, alto


# --- nombres -----------------------------------------------------------------------
def _limpio(texto: str, maximo: int) -> str:
    sin_raros = "".join(c for c in str(texto) if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    sin_raros = re.sub(r"\s+", " ", _PROHIBIDOS.sub("_", sin_raros))
    recortado = sin_raros.encode("utf-8")[:maximo].decode("utf-8", "ignore")
    return recortado.strip(" .")


def nombre_seguro(titulo: str, ident: str, ext: str = "") -> str:
    """Nombre que elige Negi: sin caracteres prohibidos ni invisibles, sin nombres reservados de Windows y con la
    extensión del tipo real. El título y el id vienen del sitio: no se confía en ninguno."""
    base = _limpio(titulo, MAX_TITULO) or "Imagen"
    ident = _limpio(ident, MAX_ID)
    if ident:
        base = f"{base} [{ident}]"
    if base.split(".")[0].rstrip().upper() in _RESERVADOS:
        base += "_"
    return f"{base}.{ext}" if ext else base


def recortar_para_ruta(carpeta: Path, nombre: str, reserva: int = 0) -> str:
    """Acorta la raíz de `nombre` (no su extensión) para que `carpeta/nombre` más `reserva` caracteres (lo que irá
    detrás: « (2)» o los nombres de una subcarpeta) quepa en LARGO_RUTA. Nunca deja menos de MIN_RAIZ caracteres."""
    sufijo = Path(nombre).suffix if Path(nombre).suffix.lower() in _EXTENSIONES else ""
    raiz = nombre[: len(nombre) - len(sufijo)]
    cabe = LARGO_RUTA - len(str(carpeta)) - 1 - len(sufijo) - reserva
    if len(raiz) <= cabe:
        return nombre
    raiz = raiz[: max(MIN_RAIZ, cabe)].rstrip(" .") or "Imagen"
    if raiz.split(".")[0].rstrip().upper() in _RESERVADOS:
        raiz += "_"
    return raiz + sufijo


def destino_libre(carpeta: Path, nombre: str) -> Path:
    """Ruta que aún no existe: «nombre (2).ext», «nombre (3).ext»… Nunca se pisa un archivo."""
    destino = carpeta / nombre
    if not destino.exists():
        return destino
    sufijo = Path(nombre).suffix if Path(nombre).suffix.lower() in _EXTENSIONES else ""
    raiz = nombre[: len(nombre) - len(sufijo)]
    n = 2
    while (carpeta / f"{raiz} ({n}){sufijo}").exists():
        n += 1
    return carpeta / f"{raiz} ({n}){sufijo}"


def puede_tener_imagenes(url: str) -> bool:
    """¿El enlace es de un sitio cuyas publicaciones pueden ser solo imágenes? Solo para no pedir una ficha de más en
    un video de YouTube; quien decide de verdad es el «extractor_key» de la ficha."""
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in _DOMINIOS) or bool(_PINTEREST.search(host))
