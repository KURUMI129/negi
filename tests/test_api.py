from descargador import historial
from descargador.api import Api


def test_api_no_abre_rutas_ajenas(datos, tmp_path, monkeypatch):
    import os
    abiertos = []
    monkeypatch.setattr(os, "startfile", lambda r: abiertos.append(r), raising=False)
    ajeno = tmp_path / "otra cosa.exe"
    ajeno.write_bytes(b"x")
    api = Api()
    assert api.reproducir(str(ajeno)) is False
    assert abiertos == []


def test_api_reproduce_lo_del_historial(datos, tmp_path, monkeypatch):
    import os
    abiertos = []
    monkeypatch.setattr(os, "startfile", lambda r: abiertos.append(r), raising=False)
    video = tmp_path / "video.mkv"
    video.write_bytes(b"x")
    historial.agregar({"titulo": "v", "archivo": str(video), "miniatura": "", "modo": "max", "calidad": None})
    assert Api().reproducir(str(video)) is True
    assert abiertos == [str(video)]


def test_api_calidad_cruzada_se_vuelve_maxima(datos, monkeypatch):
    api = Api()
    recibidas = []
    monkeypatch.setattr(api._cola, "agregar", lambda url, modo, calidad, *a, **k: recibidas.append((modo, calidad)) or "x")
    api.agregar_a_cola("https://x.com/v", "max", "320")   # kbps en un video
    api.agregar_a_cola("https://x.com/v", "mp3", "1080")  # píxeles en un audio
    api.agregar_a_cola("https://x.com/v", "mp3", "192")
    api.agregar_a_cola("https://x.com/v", "mp4", "720")
    assert recibidas == [("max", None), ("mp3", None), ("mp3", 192), ("mp4", 720)]


def test_api_revisar_espacio(datos, monkeypatch):
    import collections
    import shutil
    Uso = collections.namedtuple("Uso", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Uso(10**12, 0, 3 * 10**9))
    api = Api()
    assert api.revisar_espacio(1 * 10**9) == {"suficiente": True, "libre": 3 * 10**9, "necesario": 2 * 10**9}
    assert api.revisar_espacio(2 * 10**9)["suficiente"] is False      # necesita ~4 GB, hay 3
    assert api.revisar_espacio(None)["suficiente"] is True            # tamaño desconocido: no se bloquea
    assert api.revisar_espacio("basura")["suficiente"] is True


def test_api_recorte_desactiva_subtitulos(datos, monkeypatch):
    # yt-dlp no desplaza ni recorta los subtítulos al cortar: quedarían desfasados y alargarían el video.
    api = Api()
    recibidas = []
    monkeypatch.setattr(api._cola, "agregar", lambda *a, **k: recibidas.append(k) or "x")
    api.agregar_a_cola("https://x.com/v", "max", "", subtitulos="dentro", desde="0:03", hasta="0:13", duracion=19)
    api.agregar_a_cola("https://x.com/v", "max", "", subtitulos="dentro")
    assert recibidas[0]["subtitulos"] == "no" and recibidas[0]["recorte"] == (3.0, 13.0)
    assert recibidas[1]["subtitulos"] == "dentro"


def test_api_cambiar_aviso_cerrada(datos, monkeypatch):
    from descargador import ajustes, notificador, rutas
    llamadas = []
    monkeypatch.setattr(rutas, "es_instalada", lambda: True)
    monkeypatch.setattr(notificador, "registrar_tarea", lambda exe: llamadas.append("registrar") or True)
    monkeypatch.setattr(notificador, "borrar_tarea", lambda: llamadas.append("borrar") or True)
    api = Api()
    assert api.cambiar_aviso_cerrada(False) is True and ajustes.cargar()["aviso_cerrada"] == "no"
    assert api.cambiar_aviso_cerrada(True) is True and ajustes.cargar()["aviso_cerrada"] == "si"
    assert llamadas == ["borrar", "registrar"]


def test_api_rechaza_calidad_o_modo_invalido(datos):
    api = Api()
    assert api.agregar_a_cola("https://x.com/v", "max", "9999") is None
    assert api.agregar_a_cola("https://x.com/v", "raro", "") is None
    assert api.cola() == []


def test_api_cambiar_tema(datos):
    from descargador import ajustes
    api = Api()
    assert api.info()["tema"] == "miku-teto"
    assert api.cambiar_tema("clasico") is True
    assert api.info()["tema"] == "clasico" and ajustes.cargar()["tema"] == "clasico"
    for malo in ("hacker", "", "<b>", 123, None, ["clasico"], {"x": 1}):
        assert api.cambiar_tema(malo) is False
    assert api.info()["tema"] == "clasico"


def test_api_cambiar_celebracion(datos):
    from descargador import ajustes
    api = Api()
    assert api.info()["celebrar"] == "si"
    assert api.cambiar_celebracion(False) is True and ajustes.cargar()["celebrar"] == "no"
    assert api.cambiar_celebracion(True) is True and api.info()["celebrar"] == "si"
    for malo in ("no", "false", 0, 1, None, [True]):
        assert api.cambiar_celebracion(malo) is False
    assert api.info()["celebrar"] == "si"


def test_recorte_no_cree_una_duracion_absurda_del_sitio():
    from descargador.api import _leer_recorte
    for absurda in (1e308, float("inf"), float("nan"), -5, True):
        recorte, error = _leer_recorte("1:30", "", absurda)
        assert error is None and recorte == (90.0, float("inf"))


def test_recorte_desde_despues_del_final():
    from descargador.api import _leer_recorte
    recorte, error = _leer_recorte("0:30", "", 19)
    assert recorte is None and "final" in error


def test_api_modo_imagen_aceptado_y_calidad_vacia(datos, monkeypatch):
    # Tanda 72: «Imagen» guarda las fotos tal cual: sin calidad, sin recorte y sin subtítulos.
    api = Api()
    recibidas = []
    monkeypatch.setattr(api._cola, "agregar", lambda url, modo, calidad, *a, **k: recibidas.append((modo, calidad, k)) or "x")
    assert api.agregar_a_cola("https://www.instagram.com/p/x/", "imagen", "1080", subtitulos="dentro",
                              desde="0:01", hasta="0:05", duracion=10) == "x"
    modo, calidad, k = recibidas[0]
    assert (modo, calidad, k["subtitulos"], k["recorte"]) == ("imagen", None, "no", None)
    assert api.info()["modo"] == "imagen"
