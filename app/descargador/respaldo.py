"""Tanda 72.1: gallery-dl como respaldo de yt-dlp para las fotos de X, TikTok y Bluesky.

Solo entra cuando yt-dlp no puede (un tuit con foto da «Unsupported URL»; yt-dlp no acepta tiktok.com/@…/photo/…).
gallery-dl SOLO describe la publicación («-j»): nunca baja nada. Cada foto la baja Negi con su propio cliente
(red_imagenes: https, IP revisada en cada salto, nada de red local) y solo si su servidor está en la lista del sitio.
Bluesky (revisión final de la 72.1 y su arreglo): gallery-dl arma la URL con el servidor que declara el autor en su
documento DID (sin validarlo: podría ser una IP de la red local). Esa URL ni se mira: la foto se pide al CDN de
Bluesky con el «did» del autor y el «cid» de la foto, que se revisan con su forma exacta.
Aquí todo es puro: qué sitios, los argumentos fijos y leer la ficha de «-j».
Fuente: gallery-dl 1.32.22, option.py (opciones), job.py (DataJob: lista de mensajes [2, kwdict] y [3, url, kwdict]),
extractor/bluesky.py (did en author.did, cid de la foto en «filename») y extractor/common.py (caché con pickle).
"""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from . import imagenes

SITIOS_RESPALDO = ("x.com", "twitter.com", "tiktok.com", "bsky.app")
MAX_ELEMENTOS = imagenes.MAX_ELEMENTOS
_MENSAJE_URL = 3  # gallery_dl.message.Message.Url
_EXT_FOTO = frozenset({"jpg", "jpeg", "png", "webp", "gif"})
_CLAVES_TITULO = ("content", "desc", "text", "title")
_CLAVES_ID = ("tweet_id", "id", "post_id")
# Solo enlaces de UNA publicación: un perfil o una búsqueda bajaría hasta 50 fotos de publicaciones distintas.
_UNA_PUBLICACION = {
    "x.com": re.compile(r"/(?:[^/]+|i/web)/status(?:es)?/\d+(?:/.*)?"),
    "twitter.com": re.compile(r"/(?:[^/]+|i/web)/status(?:es)?/\d+(?:/.*)?"),
    "tiktok.com": re.compile(r"/@[^/]+/(?:photo|video)/\d+/?|/t/\w+/?"),
    # Un handle o un did:plc. Un «did:web:<host>» en el enlace haría que gallery-dl pida https://<host>/.well-known/
    # did.json (un GET a un servidor que elige quien manda el enlace, quizá en la red local) antes de dar la ficha.
    "bsky.app": re.compile(r"/profile/(?:[A-Za-z0-9.-]+|did:plc:[a-z2-7]+)/post/[A-Za-z0-9]+/?"),
}
_TIKTOK_CORTO = ("vm.tiktok.com", "vt.tiktok.com")  # los enlaces que da «Compartir» en la app de TikTok

# Servidores de donde se acepta bajar una foto, según el sitio del ENLACE (no lo que diga gallery-dl).
# Nombre exacto o, si empieza con «.», cualquier subdominio de ese nombre (no el nombre pelón).
_SERVIDORES = {
    "x.com": ("pbs.twimg.com",),
    "twitter.com": ("pbs.twimg.com",),
    "tiktok.com": (".tiktokcdn.com", ".tiktokcdn-us.com"),
    "bsky.app": ("cdn.bsky.app",),
}
# Bluesky: did:plc (24 caracteres base32) o did:web (un nombre de dominio, sin puerto ni ruta) y un CID v1 en base32.
_DID = re.compile(r"did:(?:plc:[a-z2-7]{24}|web:[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)")
_CID = re.compile(r"b[a-z2-7]{20,100}")
_CDN_BSKY = "https://cdn.bsky.app/img/feed_fullsize/plain/{did}/{cid}@jpeg"

# Siempre y en este orden: no hay forma de quitarlas ni de añadir otras desde fuera.
#  --config-ignore: un config.json en %APPDATA%\gallery-dl o en HOME puede activar el postprocesador «exec».
#  --no-postprocessors, --no-input: nada se ejecuta ni se pregunta.
#  --cache-file: la caché por defecto se lee con pickle; una plantada ejecutaría código. Se usa una nueva por trabajo.
_FIJAS = ["--config-ignore", "--no-postprocessors", "--no-input", "--no-colors",
          "--http-timeout", "15", "--range", f"1-{MAX_ELEMENTOS}"]


@dataclass(frozen=True)
class FichaRespaldo:
    titulo: str
    id: str
    fotos: tuple[str, ...]  # URLs ya revisadas (servidor de la lista del sitio), en orden

    @property
    def miniatura(self) -> str:
        return self.fotos[0]


def _sitio(url: str) -> str | None:
    """El sitio de la lista al que pertenece un enlace de UNA publicación, o None."""
    url = url.strip()
    # Como Android (java.net.URI): «https://evil.com\@x.com/...» o caracteres invisibles no son un enlace de la lista.
    if not url.isascii() or not url.isprintable() or "\\" in url or " " in url:
        return None
    try:
        partes = urllib.parse.urlsplit(url)
        host = (partes.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if partes.scheme.lower() not in ("http", "https"):
        return None  # «r://» activaría el extractor recursivo de gallery-dl
    if host in _TIKTOK_CORTO:
        return "tiktok.com" if re.fullmatch(r"/\w+/?", partes.path) else None
    sitio = next((d for d in SITIOS_RESPALDO if host == d or host.endswith("." + d)), None)
    return sitio if sitio is not None and _UNA_PUBLICACION[sitio].fullmatch(partes.path) else None


def usa_respaldo(url: str) -> bool:
    """¿El enlace es de un sitio donde gallery-dl puede dar las fotos que yt-dlp no da?"""
    return _sitio(url) is not None


def argumentos(url: str, temporal: Path) -> list[str]:
    """Argumentos de gallery-dl (sin el programa): solo «-j». La URL va después de «--»: nunca se lee como opción."""
    return [*_FIJAS, "--cache-file", str(temporal / "gdl-cache.sqlite3"), "-j", "--", url]


def _texto(datos: dict, claves: tuple[str, ...]) -> str:
    for clave in claves:
        valor = datos.get(clave)
        if isinstance(valor, (str, int)) and not isinstance(valor, bool) and str(valor).strip():
            return str(valor).strip()
    return ""


def _servidor_permitido(host: str, permitidos: tuple[str, ...]) -> bool:
    return any((host.endswith(p) and len(host) > len(p)) if p.startswith(".") else host == p for p in permitidos)


def _url_de_la_lista(url: str, sitio: str) -> str | None:
    """La URL tal cual si es https a un servidor de la lista del sitio (sin usuario, puerto ni caracteres raros)."""
    if not url.isprintable() or "\\" in url or " " in url:
        return None
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if p.scheme != "https" or not p.hostname or p.netloc != p.hostname:
        return None  # usuario, puerto (aun vacío), mayúsculas o punto final: solo la forma exacta
    return url if _servidor_permitido(p.hostname, _SERVIDORES[sitio]) else None


def _url_bluesky(datos: dict) -> str | None:
    """La foto en el CDN de Bluesky. La URL que arma gallery-dl (servidor del autor) no se usa nunca."""
    autor = datos.get("author")
    did = autor.get("did") if isinstance(autor, dict) else None
    cid = datos.get("filename")
    if not (isinstance(did, str) and isinstance(cid, str) and _DID.fullmatch(did) and _CID.fullmatch(cid)):
        return None
    return _CDN_BSKY.format(did=did, cid=cid)


def _url_foto(sitio: str, url: str, datos: dict) -> str | None:
    return _url_bluesky(datos) if sitio == "bsky.app" else _url_de_la_lista(url, sitio)


def leer_ficha(salida: str, enlace: str) -> FichaRespaldo | None:
    """Ficha de «gallery-dl -j» del enlace. Solo quedan las fotos con URL segura; None si no queda ninguna."""
    sitio = _sitio(enlace)
    if sitio is None:
        return None
    try:
        mensajes = json.loads(salida)
    except (ValueError, RecursionError):
        return None
    if not isinstance(mensajes, list):
        return None
    fotos: list[tuple[str, dict]] = []
    for m in mensajes:
        if not (isinstance(m, list) and len(m) >= 3 and m[0] == _MENSAJE_URL and isinstance(m[1], str)
                and isinstance(m[2], dict) and str(m[2].get("extension", "")).lower() in _EXT_FOTO):
            continue
        if (segura := _url_foto(sitio, m[1], m[2])) is not None:
            fotos.append((segura, m[2]))
            if len(fotos) >= MAX_ELEMENTOS:
                break
    if not fotos:
        return None
    datos = fotos[0][1]
    return FichaRespaldo(_texto(datos, _CLAVES_TITULO), _texto(datos, _CLAVES_ID), tuple(u for u, _ in fotos))


def publicacion(ficha: FichaRespaldo) -> imagenes.Publicacion:
    """La ficha como una publicación del camino A (tanda 72): se baja, nombra y guarda igual que las demás."""
    elementos = tuple(imagenes.Elemento(n, ficha.id, "imagen", url, {})
                      for n, url in enumerate(ficha.fotos, start=1))
    return imagenes.Publicacion("carrusel" if len(elementos) >= 2 else "imagen", ficha.titulo, ficha.id, elementos)
