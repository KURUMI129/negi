"""Tanda 72.1: gallery-dl como respaldo de fotos (módulo puro: sitios, argumentos fijos, ficha -j e imágenes)."""

import json
from pathlib import Path

import pytest

from descargador import respaldo
from descargador.respaldo import FichaRespaldo, argumentos, leer_ficha, publicacion, usa_respaldo

FICHAS = Path(__file__).parent / "fichas"
TUIT = "https://x.com/nasa/status/99"
TIKTOK = "https://www.tiktok.com/@a/photo/754"
BSKY = "https://bsky.app/profile/jay.bsky.team/post/3n3ayhzmo4s2p"
DID = "did:plc:oky5czdrnfjpqslsw2a5iclo"
CID = "bafkreib3sk7i3qc5evwqwwwxwho4x3bgt35n4q6qcqamnbuf2pwmawcd24"
CDN_BSKY = f"https://cdn.bsky.app/img/feed_fullsize/plain/{DID}/{CID}@jpeg"
PROHIBIDAS = {"--cookies", "--cookies-from-browser", "--filter", "--exec", "-o", "--option", "-U", "--update",
              "--config", "-c", "--write-log", "--Print"}


@pytest.mark.parametrize("url", ["https://x.com/a/status/1", "https://mobile.twitter.com/a/status/1",
                                 "https://www.tiktok.com/@a/photo/7",
                                 "https://X.COM./a/status/1", "https://bsky.app/profile/a.bsky.social/post/3k",
                                 "https://bsky.app/profile/did:plc:abc/post/3k/", BSKY])
def test_usa_respaldo_sitios(url):
    assert usa_respaldo(url)


@pytest.mark.parametrize("url", ["https://x.com.evil.net/a", "https://notx.com/a", "https://youtube.com/watch?v=1",
                                 "no es url", "", "https://[::1/a", "https://instagram.com/p/1"])
def test_usa_respaldo_fuera_de_la_lista(url):
    assert not usa_respaldo(url)


def test_argumentos_fijos(tmp_path):
    """Solo «-j»: gallery-dl describe la publicación y Negi baja cada foto con su propio cliente (red_imagenes)."""
    url = "https://x.com/a/status/1"
    assert argumentos(url, tmp_path) == [
        "--config-ignore", "--no-postprocessors", "--no-input", "--no-colors",
        "--http-timeout", "15", "--range", "1-50",
        "--cache-file", str(tmp_path / "gdl-cache.sqlite3"), "-j", "--", url]


def test_argumentos_sin_opciones_prohibidas(tmp_path):
    args = argumentos("https://x.com/a/status/1", tmp_path)
    assert not (PROHIBIDAS | {"-D", "-d", "-f", "--destination", "--directory"}) & set(args[:args.index("--")])


def test_argumentos_url_con_guion(tmp_path):
    malo = "-o exec.command=calc"
    args = argumentos(malo, tmp_path)
    assert args[-2:] == ["--", malo] and args.count(malo) == 1


def test_argumentos_ruta_con_espacios_y_acentos(tmp_path):
    temporal = tmp_path / "Mis Imágenes"
    args = argumentos("https://x.com/a/status/1", temporal)
    assert args[args.index("--cache-file") + 1] == str(temporal / "gdl-cache.sqlite3")


def test_leer_ficha_tuit():
    salida = (FICHAS / "gdl-tuit.json").read_text(encoding="utf-8")
    assert leer_ficha(salida, TUIT) == FichaRespaldo("hola", "99", (
        "https://pbs.twimg.com/media/AAA.jpg?name=orig", "https://pbs.twimg.com/media/BBB.png?name=orig"))


def test_leer_ficha_tiktok_usa_desc_e_id():
    salida = json.dumps([[3, "https://p16-sign.tiktokcdn.com/1.jpeg", {"desc": "fotos", "id": "754", "extension": "jpeg"}],
                         [3, "https://p19.tiktokcdn-us.com/2.jpeg", {"desc": "fotos", "id": "754", "extension": "jpeg"}]])
    ficha = leer_ficha(salida, TIKTOK)
    assert ficha == FichaRespaldo("fotos", "754", ("https://p16-sign.tiktokcdn.com/1.jpeg",
                                                   "https://p19.tiktokcdn-us.com/2.jpeg"))
    assert ficha.miniatura == "https://p16-sign.tiktokcdn.com/1.jpeg"


def test_leer_ficha_bluesky_de_verdad_va_al_cdn():
    """Ficha real de gallery-dl 1.32.22: la foto se pide al CDN de Bluesky, nunca al servidor que declara el autor."""
    salida = (FICHAS / "gdl-bluesky.json").read_text(encoding="utf-8")
    ficha = leer_ficha(salida, BSKY)
    assert ficha.id == "3n3ayhzmo4s2p" and ficha.titulo
    assert ficha.fotos == (CDN_BSKY,)
    assert "bsky.network" not in repr(ficha) and "getBlob" not in repr(ficha)


@pytest.mark.parametrize("servidor", ["http://127.0.0.1:8080", "https://192.168.1.1", "http://[::1]",
                                      "https://router.local", "file://", "http://169.254.169.254"])
def test_bluesky_ignora_el_servidor_del_autor(servidor):
    """SSRF de la revisión final de la 72.1: el «serviceEndpoint» del documento DID lo escribe el autor."""
    url = f"{servidor}/xrpc/com.atproto.sync.getBlob?did={DID}&cid={CID}"
    salida = json.dumps([[3, url, {"author": {"did": DID}, "filename": CID, "extension": "jpeg", "post_id": "3k"}]])
    ficha = leer_ficha(salida, BSKY)
    assert ficha.fotos == (CDN_BSKY,) and ficha.miniatura == CDN_BSKY
    assert "xrpc" not in repr(ficha)


@pytest.mark.parametrize("did,cid", [
    ("did:plc:../../x", CID), ("did:plc:abc?x=1", CID), ("did:plc:" + "a" * 23, CID), ("did:key:abc", CID),
    ("did:web:a/b", CID), ("did:web:a%3A8080", CID), ("did:web:a b", CID), (5, CID), (None, CID),
    (DID, "bafy/../../x"), (DID, CID + "@png"), (DID, CID + "#x"), (DID, CID + "?x"), (DID, ""), (DID, "QmNoEsCidV1"),
    (DID, CID.upper()), (DID + "\n", CID), (DID, CID + "\n"), (DID, 5)])
def test_bluesky_did_o_cid_raros_no_se_usan(did, cid):
    salida = json.dumps([[3, "https://cdn.bsky.app/x.jpg", {"author": {"did": did}, "filename": cid,
                                                             "extension": "jpeg"}]])
    assert leer_ficha(salida, BSKY) is None


@pytest.mark.parametrize("autor", [None, "did:plc:x", [], {"handle": "a"}])
def test_bluesky_sin_autor_no_se_usa(autor):
    salida = json.dumps([[3, "https://cdn.bsky.app/x.jpg", {"author": autor, "filename": CID, "extension": "jpeg"}]])
    assert leer_ficha(salida, BSKY) is None


def test_bluesky_did_web_valido():
    salida = json.dumps([[3, "u", {"author": {"did": "did:web:fotos.ejemplo.mx"}, "filename": CID, "extension": "png"}]])
    assert leer_ficha(salida, BSKY).fotos == (
        f"https://cdn.bsky.app/img/feed_fullsize/plain/did:web:fotos.ejemplo.mx/{CID}@jpeg",)


@pytest.mark.parametrize("url", ["https://pbs.twimg.com.evil.net/a.jpg", "https://evilpbs.twimg.com/a.jpg",
                                 "http://pbs.twimg.com/a.jpg", "https://127.0.0.1/a.jpg", "https://[::1]/a.jpg",
                                 "https://u:p@pbs.twimg.com/a.jpg", "https://pbs.twimg.com:8443/a.jpg",
                                 "https://p16.tiktokcdn.com/a.jpg", "https://cdn.bsky.app/a.jpg",
                                 "https://pbs.twimg.com\\@evil.net/a.jpg", "//pbs.twimg.com/a.jpg",
                                 "https://pbs.twimg.com/a.jpg\n", "https://pbs.twimg.com/a.jpg#\r\nX: y", "",
                                 "https://pbs.twimg.com./a.jpg", "https://pbs.twimg.com:/a.jpg"])
def test_x_solo_acepta_su_servidor(url):
    salida = json.dumps([[3, url, {"tweet_id": 1, "extension": "jpg"}]])
    assert leer_ficha(salida, TUIT) is None


@pytest.mark.parametrize("url", ["https://tiktokcdn.com.evil.net/a", "https://eviltiktokcdn.com/a",
                                 "https://p16.tiktokcdn-eu.com/a", "https://pbs.twimg.com/a.jpg",
                                 "https://p16.tiktokcdn.com:444/a", "https://10.0.0.1/a", "https://tiktokcdn.com./a",
                                 "https://tiktokcdn.com/a"])
def test_tiktok_solo_acepta_sus_servidores(url):
    salida = json.dumps([[3, url, {"id": "7", "extension": "jpeg"}]])
    assert leer_ficha(salida, TIKTOK) is None


def test_tiktok_corto_usa_la_lista_de_tiktok():
    salida = json.dumps([[3, "https://p16.tiktokcdn.com/1.jpeg", {"id": "7", "extension": "jpeg"}]])
    assert leer_ficha(salida, "https://vm.tiktok.com/ZMabc/").fotos == ("https://p16.tiktokcdn.com/1.jpeg",)


def test_una_foto_mala_no_tumba_las_buenas():
    salida = json.dumps([[3, "https://127.0.0.1/a.jpg", {"tweet_id": 1, "extension": "jpg"}],
                         [3, "https://pbs.twimg.com/b.jpg", {"tweet_id": 1, "extension": "jpg"}]])
    assert leer_ficha(salida, TUIT).fotos == ("https://pbs.twimg.com/b.jpg",)


def test_leer_ficha_fuera_de_la_lista_no_da_nada():
    salida = (FICHAS / "gdl-tuit.json").read_text(encoding="utf-8")
    assert leer_ficha(salida, "https://www.instagram.com/p/1/") is None


@pytest.mark.parametrize("salida", ["", "{}", "[[3]]", "[" * 10000, "no json",
                                    json.dumps([[3, "https://pbs.twimg.com/1.mp4", {"extension": "mp4"}]]),
                                    json.dumps([[3, 5, {"extension": "jpg"}]]),
                                    json.dumps([[3, "https://pbs.twimg.com/1.jpg", "no es dict"]]),
                                    json.dumps([[9, "https://pbs.twimg.com/1.jpg", {"extension": "jpg"}], "basura",
                                                None])])
def test_ficha_respaldo_malformada(salida):
    assert leer_ficha(salida, TUIT) is None


def test_leer_ficha_texto_raro_no_rompe():
    salida = json.dumps([[3, "https://pbs.twimg.com/1.jpg", {"content": ["no", "texto"], "tweet_id": {"x": 1},
                                                             "extension": "jpg"}]])
    assert leer_ficha(salida, TUIT) == FichaRespaldo("", "", ("https://pbs.twimg.com/1.jpg",))


def test_leer_ficha_tope():
    salida = json.dumps([[3, f"https://pbs.twimg.com/{i}.jpg", {"extension": "jpg"}] for i in range(80)])
    assert len(leer_ficha(salida, TUIT).fotos) == respaldo.MAX_ELEMENTOS == 50


def test_publicacion_carrusel_y_suelta():
    ficha = FichaRespaldo("hola", "99", ("https://pbs.twimg.com/1.jpg", "https://pbs.twimg.com/2.jpg"))
    pub = publicacion(ficha)
    assert (pub.tipo, pub.titulo, pub.id, pub.fotos) == ("carrusel", "hola", "99", 2)
    assert [(e.indice, e.id, e.tipo, e.imagen, e.cabeceras) for e in pub.elementos] == [
        (1, "99", "imagen", "https://pbs.twimg.com/1.jpg", {}), (2, "99", "imagen", "https://pbs.twimg.com/2.jpg", {})]
    assert publicacion(FichaRespaldo("", "", ("https://pbs.twimg.com/1.jpg",))).tipo == "imagen"


@pytest.mark.parametrize("url", ["https://bsky.app/profile/did:web:127.0.0.1/post/3k",
                                 "https://bsky.app/profile/did:web:evil.example/post/3k",
                                 "https://bsky.app/profile/a%2Fb/post/3k"])
def test_ataque_enlace_bluesky_con_did_web_no_se_usa(url):
    """Con «did:web:<host>» en el enlace, gallery-dl pediría https://<host>/.well-known/did.json (quizá en la red local)
    solo para dar la ficha. Solo se aceptan handles y did:plc."""
    assert usa_respaldo("https://bsky.app/profile/did:plc:oky5czdrnfjpqslsw2a5iclo/post/3k")  # CONTROL
    assert not usa_respaldo(url)


@pytest.mark.parametrize("url", ["https://evil.com\\@x.com/a/status/1", "https://x.com/a/status/\u0661",
                                 "https://x.com/a/status/1\u200b", "https://x.com/a b/status/1"])
def test_enlace_raro_no_usa_el_respaldo(url):
    """Como Android (java.net.URI): barra invertida, dígitos no ASCII o caracteres invisibles no son de la lista."""
    assert not usa_respaldo(url)


# --- revisión final de la 72.1 ----------------------------------------------------------
@pytest.mark.parametrize("url", ["https://x.com/a/status/1/photo/1", "https://twitter.com/i/web/status/1",
                                 "https://www.tiktok.com/@a/video/7", "https://vt.tiktok.com/ZSabc12/",
                                 "https://www.tiktok.com/t/ZTabc/"])
def test_usa_respaldo_enlaces_de_una_publicacion(url):
    assert usa_respaldo(url)


@pytest.mark.parametrize("url", ["https://x.com/nasa", "https://x.com/nasa/media", "https://x.com/search?q=gato",
                                 "https://x.com/i/status/abc", "https://www.tiktok.com/@a",
                                 "https://bsky.app/profile/a", "https://bsky.app/profile/a/post/b/likes"])
def test_usa_respaldo_no_con_perfiles_ni_busquedas(url):
    """Un perfil bajaría hasta 50 fotos de tuits distintos y sus nombres {num} chocarían entre sí."""
    assert not usa_respaldo(url)



@pytest.mark.parametrize("url", ["r://x.com/a/status/1", "ftp://x.com/a/status/1", "file://x.com/a/status/1",
                                 "//x.com/a/status/1", "x.com/a/status/1"])
def test_usa_respaldo_solo_http(url):
    """«r://» activa el extractor recursivo de gallery-dl, que sigue cualquier enlace de la página."""
    assert not usa_respaldo(url)
