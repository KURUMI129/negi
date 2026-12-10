import threading
import time
from pathlib import Path

import pytest

from descargador import motor, rutas

URL_CORTO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", 19 s, 240p


# ---------- unitarias (sin red) ----------

def test_argumentos_max_mkv(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO)
    assert a[a.index("-f") + 1] == "bv*+ba/b"
    assert a[a.index("--merge-output-format") + 1] == "mkv"
    assert "--no-playlist" in a
    assert a[-1] == URL_CORTO
    assert "--ffmpeg-location" in a
    # Carpeta aparte (-P) para que un "%" en su nombre no rompa la plantilla; título recortado a 150 bytes.
    assert a[a.index("-P") + 1] == str(tmp_path)
    assert a[a.index("-o") + 1] == "%(title).150B [%(id)s].%(ext)s"
    assert a[a.index("--socket-timeout") + 1] == "15"


def test_argumentos_calidad_1080_max(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, calidad=1080)
    assert a[a.index("-f") + 1] == "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"


def test_argumentos_calidad_720_mp4(tmp_path):
    a = motor.argumentos("mp4", str(tmp_path), URL_CORTO, calidad=720)
    assert a[a.index("-f") + 1] == ("bv*[height<=720][vcodec^=avc1]+ba[acodec^=mp4a]/"
                                    "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b")


def test_argumentos_calidad_de_video_no_afecta_mp3(tmp_path):
    a = motor.argumentos("mp3", str(tmp_path), URL_CORTO, calidad=720)
    assert a[a.index("-f") + 1] == "bestaudio/best"
    assert a[a.index("--audio-quality") + 1] == "0"


@pytest.mark.parametrize("kbps", [320, 192, 128])
def test_argumentos_mp3_con_kbps(tmp_path, kbps):
    a = motor.argumentos("mp3", str(tmp_path), URL_CORTO, calidad=kbps)
    assert a[a.index("-f") + 1] == "bestaudio/best"
    assert a[a.index("--audio-quality") + 1] == f"{kbps}K"


def test_argumentos_calidad_none_igual_que_antes(tmp_path):
    assert motor.argumentos("max", str(tmp_path), URL_CORTO, calidad=None) == \
        motor.argumentos("max", str(tmp_path), URL_CORTO)


def test_subtitulos_dentro(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, subtitulos="dentro")
    assert "--write-subs" in a and "--write-auto-subs" in a and "--embed-subs" in a
    idiomas = a[a.index("--sub-langs") + 1]
    assert "es.*" not in idiomas  # evita las traducciones automáticas (es-en…), que YouTube limita con error 429
    assert idiomas.startswith("es,es-419")
    assert a[a.index("--convert-subs") + 1] == "srt"


def test_subtitulos_aparte(tmp_path):
    a = motor.argumentos("mp4", str(tmp_path), URL_CORTO, subtitulos="aparte")
    assert "--write-subs" in a and "--embed-subs" not in a


def test_subtitulos_no_en_mp3(tmp_path):
    a = motor.argumentos("mp3", str(tmp_path), URL_CORTO, subtitulos="dentro")
    assert "--write-subs" not in a


def test_subtitulos_por_defecto_no(tmp_path):
    assert "--write-subs" not in motor.argumentos("max", str(tmp_path), URL_CORTO)


def test_recorte_secciones(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, recorte=(80.0, 125.5))
    assert a[a.index("--download-sections") + 1] == "*80-125.5"
    assert "--force-keyframes-at-cuts" in a
    assert a[-2:] == ["--", URL_CORTO]


def test_si_fallan_los_subtitulos_descarga_igual_y_avisa(monkeypatch, tmp_path):
    import sys
    falso = ("import sys\n"
             "if '--write-subs' in sys.argv: print('ERROR: Unable to download video subtitles for es: HTTP Error 429'); sys.exit(1)\n"
             "print('FIN ' + sys.argv[sys.argv.index('-P') + 1] + '/x.mp4')\n")  # dentro de la carpeta
    monkeypatch.setattr(motor, "_comando", lambda args: [sys.executable, "-c", falso, *args])
    eventos, fin = [], threading.Event()

    def al(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            fin.set()

    motor.Descarga(URL_CORTO, "mp4", str(tmp_path), al, subtitulos="dentro").iniciar()
    assert fin.wait(20)
    assert eventos[-1]["tipo"] == "listo" and eventos[-1]["sin_subtitulos"] is True


@pytest.mark.parametrize("error,reintenta", [
    ("ERROR: Unable to download video subtitles for 'es': HTTP Error 429", True),
    ("ERROR: [download] C:/v/My subtitles tutorial [x].mp4: timed out", False),  # "subtitle" solo en el título
    ("ERROR: unable to download video data: HTTP Error 403", False),
])
def test_solo_reintenta_si_fallaron_los_subtitulos(error, reintenta):
    assert motor.fallo_de_subtitulos(error) is reintenta


def test_recorte_y_subtitulos_nunca_juntos_en_el_motor(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, subtitulos="dentro", recorte=(3.0, 13.0))
    assert "--write-subs" not in a and "--download-sections" in a


def test_resumen_tamano_suma_video_y_audio():
    info = {"title": "x", "formats": [{"height": 1080, "vcodec": "avc1"}],
            "requested_formats": [{"filesize": 900_000_000}, {"filesize_approx": 100_000_000}]}
    assert motor.resumen_info(info)["tamano"] == 1_000_000_000


def test_resumen_tamano_aproximado_o_desconocido():
    assert motor.resumen_info({"title": "x", "filesize_approx": 5_000})["tamano"] == 5_000
    assert motor.resumen_info({"title": "x"})["tamano"] is None
    assert motor.resumen_info({"_type": "playlist", "title": "l", "entries": [{}, {}]})["tamano"] is None


def test_argumentos_mp4_prefiere_h264(tmp_path):
    a = motor.argumentos("mp4", str(tmp_path), URL_CORTO)
    assert a[a.index("-f") + 1] == "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/bv*+ba/b"
    assert a[a.index("--merge-output-format") + 1] == "mp4"


def test_argumentos_mp3_extrae_audio(tmp_path):
    a = motor.argumentos("mp3", str(tmp_path), URL_CORTO)
    assert "-x" in a
    assert a[a.index("--audio-format") + 1] == "mp3"
    assert a[a.index("--audio-quality") + 1] == "0"


def test_argumentos_lista_no_pone_no_playlist(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, lista=True)
    assert "--no-playlist" not in a
    assert "--yes-playlist" in a


def test_argumentos_url_que_empieza_con_guion_no_es_opcion(tmp_path):
    a = motor.argumentos("max", str(tmp_path), "--exec calc")
    assert a[-2:] == ["--", "--exec calc"]


def test_leer_linea_progreso():
    e = motor.leer_linea("PROG  45.3%|  8.40MiB/s|00:12|avc1.640028|jNQXAC9IVRw")
    assert e == {"tipo": "progreso", "pct": 45.3, "vel": "8.40MiB/s", "eta": "00:12", "parte": "video",
                 "id": "jNQXAC9IVRw"}


def test_leer_linea_audio():
    e = motor.leer_linea("PROG 100.0%|1.2MiB/s|00:00|none|abc")
    assert e["parte"] == "audio" and e["pct"] == 100.0


def test_leer_linea_porcentaje_desconocido():
    e = motor.leer_linea("PROG N/A|Unknown|Unknown|vp9|abc")
    assert e["pct"] is None


def test_leer_linea_procesando():
    assert motor.leer_linea("POST Merger") == {"tipo": "procesando", "paso": "Merger"}


def test_leer_linea_fin_con_emoji_en_ruta():
    ruta = r"C:\Users\x\Downloads\Canción 🎵 ＂rara＂ [abc].mkv"
    assert motor.leer_linea("FIN " + ruta) == {"tipo": "fin", "archivo": ruta}


def test_leer_linea_error():
    e = motor.leer_linea("ERROR: [youtube] xxxxxxxxxxx: This video is unavailable")
    assert e == {"tipo": "error", "texto": "ERROR: [youtube] xxxxxxxxxxx: This video is unavailable"}


def test_leer_linea_ruido_se_ignora():
    assert motor.leer_linea("[youtube] Extracting URL: x") is None
    assert motor.leer_linea("") is None


def test_argumentos_carpeta_temporal_propia(tmp_path):
    tmp = str(tmp_path / ".negi-temporal-ab12")
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, subtitulos="aparte", temporal=tmp)
    assert a[a.index("-P") + 1] == str(tmp_path)  # la carpeta final sigue siendo la primera
    assert f"temp:{tmp}" in a and f"subtitle:{tmp}" in a
    assert not any(x.startswith("temp:") for x in motor.argumentos("max", str(tmp_path), URL_CORTO))


def _comando_colgado(_args):
    # Igual que yt-dlp.exe (PyInstaller onefile): un proceso lanzador con un hijo que hereda las tuberías.
    import sys
    hijo = "import time; time.sleep(60)"
    padre = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {hijo!r}]); time.sleep(60)"
    return [sys.executable, "-c", padre]


def test_ejecutar_timeout_mata_todo_el_arbol(monkeypatch):
    import subprocess
    import time
    monkeypatch.setattr(motor, "_comando", _comando_colgado)
    inicio = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        motor._ejecutar(["--version"], timeout=2)
    assert time.monotonic() - inicio < 15


def test_actualizar_no_se_superpone(monkeypatch, datos, tmp_path):
    import subprocess
    import time
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)

    def lento(_args, timeout):
        time.sleep(1.5)
        return subprocess.CompletedProcess([], 0, b"yt-dlp is up to date", b"")

    monkeypatch.setattr(motor, "_ejecutar", lento)
    resultados = []
    hilos = [threading.Thread(target=lambda: resultados.append(motor.actualizar_ytdlp())) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(resultados) == ["Ya se está buscando una actualización.", "Ya tienes la versión más reciente."]
    assert falso.read_bytes() == b"x" * 100


def test_actualizar_no_lanza_si_falla_la_copia(monkeypatch, tmp_path):
    def roto():
        raise OSError("disco lleno")
    monkeypatch.setattr(rutas, "ytdlp_activo", roto)
    assert motor.actualizar_ytdlp().startswith("No se pudo")


def test_limpiar_tolera_carpeta_borrada(tmp_path):
    d = motor.Descarga("x", "max", str(tmp_path / "usb_quitada"), lambda e: None)
    d._limpiar()  # no debe lanzar


def test_descarga_esperar_termina_el_hilo(monkeypatch, tmp_path):
    eventos = []
    monkeypatch.setattr(motor, "_comando", lambda args: ["cmd", "/c", "exit 1"])
    d = motor.Descarga("x", "max", str(tmp_path), eventos.append)
    d.iniciar()
    d.esperar(10)
    assert eventos and eventos[-1]["tipo"] == "error"


# ---------- integración (necesitan internet y las herramientas) ----------

hay_herramientas = (rutas.dir_herramientas() / "yt-dlp.exe").is_file() and \
    (rutas.dir_herramientas() / "ffmpeg.exe").is_file()
red = pytest.mark.skipif(not hay_herramientas, reason="faltan herramientas: ejecuta empaquetado/binarios.ps1")


def _descargar(url, modo, carpeta, cancelar_al=None, timeout=180):
    eventos = []
    hecho = threading.Event()

    def al_evento(e):
        eventos.append(e)
        if e["tipo"] in ("listo", "error", "cancelado"):
            hecho.set()
        if cancelar_al and cancelar_al(e):
            d.cancelar()

    d = motor.Descarga(url, modo, str(carpeta), al_evento)
    d.iniciar()
    assert hecho.wait(timeout), f"no terminó; eventos: {eventos[-5:]}"
    return eventos


@pytest.mark.red
@red
def test_vista_previa_me_at_the_zoo(datos):
    v = motor.vista_previa(URL_CORTO)
    assert v["titulo"] == "Me at the zoo"
    assert v["alto_max"] == 240
    assert v["duracion"] == 19
    assert v["es_lista"] is False
    assert v["miniatura"].startswith("https://")


@pytest.mark.red
@red
def test_vista_previa_enlace_roto_mensaje_amigable(datos):
    with pytest.raises(motor.ErrorDescarga) as e:
        motor.vista_previa("https://www.youtube.com/watch?v=xxxxxxxxxxx")
    assert str(e.value).startswith("El video no está disponible")


@pytest.mark.red
@red
@pytest.mark.parametrize("modo,ext", [("max", ".mkv"), ("mp4", ".mp4"), ("mp3", ".mp3")])
def test_descarga_tres_modos(datos, tmp_path, modo, ext):
    tmp_path = tmp_path / "videos 🎬"
    eventos = _descargar(URL_CORTO, modo, tmp_path)
    final = eventos[-1]
    assert final["tipo"] == "listo", eventos[-3:]
    assert final["archivo"].endswith(ext)
    assert (tmp_path / final["archivo"].split("\\")[-1]).stat().st_size > 100_000
    assert any(e["tipo"] == "progreso" for e in eventos)
    assert [p.name for p in tmp_path.iterdir()] == [final["archivo"].split("\\")[-1]]


@pytest.mark.red
@red
def test_cancelar_borra_part(datos, tmp_path):
    # Video largo (más de 1 hora) para que dé tiempo de cancelar a media descarga.
    largo = "https://www.youtube.com/watch?v=LXb3EKWsInQ"
    tmp_path = tmp_path / "videos"
    eventos = _descargar(largo, "max", tmp_path,
                         cancelar_al=lambda e: e["tipo"] == "progreso" and (e["pct"] or 0) > 0.5)
    assert eventos[-1]["tipo"] == "cancelado"
    assert list(tmp_path.iterdir()) == []


# ---- Tanda 2.3.1 (revisión): la carpeta temporal nunca queda huérfana ----

def test_limpiar_corre_aunque_falle_recoger_subtitulos(monkeypatch, tmp_path):
    d = motor.Descarga("x", "max", str(tmp_path), lambda e: None, subtitulos="aparte")
    d._temporal.mkdir()
    (d._temporal / "a.part").write_bytes(b"x")

    def roto(_archivos):
        raise RuntimeError("inesperado")
    monkeypatch.setattr(d, "_recoger_subtitulos", roto)
    d._final([], "", 1, False)
    assert not d._temporal.exists()


def test_barre_carpetas_temporales_viejas_de_un_cierre_inesperado(tmp_path):
    import os
    import time
    vieja = tmp_path / ".negi-temporal-0123456789abcdef"
    reciente = tmp_path / ".negi-temporal-fedcba9876543210"
    ajena = tmp_path / ".negi-temporal-no-es-mia"
    for c in (vieja, reciente, ajena):
        c.mkdir()
        (c / "x.part").write_bytes(b"x")
    hace_dos_dias = time.time() - 2 * 24 * 3600
    os.utime(vieja, (hace_dos_dias, hace_dos_dias))
    os.utime(ajena, (hace_dos_dias, hace_dos_dias))
    motor.barrer_temporales_viejas(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([ajena.name, reciente.name])


def test_carpeta_temporal_con_nombre_largo():
    import re
    d = motor.Descarga("x", "max", "C:/d", lambda e: None)
    assert re.fullmatch(r"\.negi-temporal-[0-9a-f]{16}", d._temporal.name)


def test_subtitulo_solo_va_con_su_video_exacto(tmp_path):
    d = motor.Descarga("x", "max", str(tmp_path), lambda e: None, subtitulos="aparte")
    d._temporal.mkdir()
    for n in ("V [a].es.srt", "V [a].extra [b].es.srt"):
        (d._temporal / n).write_text(n, encoding="utf-8")
    d._recoger_subtitulos([str(tmp_path / "V [a].mp4")])
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["V [a].es.srt"]


def test_avisa_si_un_subtitulo_no_se_pudo_guardar(monkeypatch, tmp_path):
    from pathlib import Path
    d = motor.Descarga("x", "max", str(tmp_path), lambda e: None, subtitulos="aparte")
    d._temporal.mkdir()
    (d._temporal / "V [a].es.srt").write_text("s", encoding="utf-8")

    def sin_permiso(self, destino):
        raise PermissionError("OneDrive lo tiene bloqueado")
    monkeypatch.setattr(Path, "rename", sin_permiso)
    assert d._recoger_subtitulos([str(tmp_path / "V [a].mp4")]) is False


def test_recorte_largo_sin_redondear(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, recorte=(12345.678, 86399.999))
    assert a[a.index("--download-sections") + 1] == "*12345.678-86399.999"


def test_recorte_hasta_el_final(tmp_path):
    a = motor.argumentos("max", str(tmp_path), URL_CORTO, recorte=(90.0, float("inf")))
    assert a[a.index("--download-sections") + 1] == "*90-inf"


def test_matar_arbol_tiene_tiempo_limite(monkeypatch):
    import subprocess
    vistos = []

    def colgado(args, **k):
        vistos.append(k.get("timeout"))
        raise subprocess.TimeoutExpired(args, k.get("timeout") or 0)
    monkeypatch.setattr(motor.subprocess, "run", colgado)
    motor._matar_arbol(1234)  # no debe lanzar
    assert vistos and vistos[0] is not None and vistos[0] <= 30


def test_actualizar_restaura_si_el_nuevo_yt_dlp_no_arranca(monkeypatch, datos, tmp_path):
    import subprocess
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)

    def ejecutar(args, timeout):
        if args == ["-U"]:
            falso.write_bytes(b"roto")  # la descarga de la actualización quedó truncada
            return subprocess.CompletedProcess([], 0, b"Updated yt-dlp to stable@2026.12.01", b"")
        return subprocess.CompletedProcess([], 1, b"", b"no es un programa valido")

    monkeypatch.setattr(motor, "_ejecutar", ejecutar)
    assert motor.actualizar_ytdlp().startswith("No se pudo")
    assert falso.read_bytes() == b"x" * 100


def _bin_con_respaldo(datos, monkeypatch, activo_arranca, respaldo=b"version buena anterior", edad=3600):
    import os
    import subprocess
    import time
    (datos / "bin").mkdir(parents=True)
    activo = datos / "bin" / "yt-dlp.exe"
    activo.write_bytes(b"actual")
    r = datos / "bin" / "yt-dlp.respaldo"
    r.write_bytes(respaldo)
    os.utime(r, (time.time() - edad, time.time() - edad))
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: activo)
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: subprocess.CompletedProcess(a, 0 if activo_arranca else 1))
    return activo, r


def test_reparar_restaura_tras_actualizacion_interrumpida(datos, monkeypatch):
    activo, respaldo = _bin_con_respaldo(datos, monkeypatch, activo_arranca=False)
    motor.reparar_ytdlp()
    assert activo.read_bytes() == b"version buena anterior" and not respaldo.exists()


def test_reparar_no_pisa_un_yt_dlp_que_funciona_con_un_respaldo_a_medias(datos, monkeypatch):
    # El disco se llenó mientras se copiaba el respaldo: el respaldo está truncado y el actual está sano.
    activo, respaldo = _bin_con_respaldo(datos, monkeypatch, activo_arranca=True, respaldo=b"trunc")
    motor.reparar_ytdlp()
    assert activo.read_bytes() == b"actual" and not respaldo.exists()


def test_reparar_no_toca_la_actualizacion_de_otra_ventana_de_negi(datos, monkeypatch):
    activo, respaldo = _bin_con_respaldo(datos, monkeypatch, activo_arranca=False, edad=5)
    motor.reparar_ytdlp()  # el respaldo es de hace segundos: otra ventana está actualizando ahora mismo
    assert activo.read_bytes() == b"actual" and respaldo.exists()


def test_respaldo_a_medias_no_queda_con_el_nombre_bueno(monkeypatch, datos, tmp_path):
    import shutil
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)

    def copia_cortada(origen, destino):
        Path(destino).write_bytes(b"x" * 10)
        raise OSError("disco lleno")

    monkeypatch.setattr(shutil, "copy2", copia_cortada)
    assert motor.actualizar_ytdlp().startswith("No se pudo")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["yt-dlp.exe"]


def test_actualizacion_buena_cuenta_aunque_no_se_pueda_borrar_el_respaldo(monkeypatch, datos, tmp_path):
    import subprocess
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: subprocess.CompletedProcess(
        a, 0, b"yt-dlp is up to date", b""))
    original = Path.unlink

    def bloqueado(self, missing_ok=False):
        if self.suffix == ".respaldo":
            raise PermissionError("el antivirus lo tiene abierto")
        return original(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", bloqueado)
    assert motor.actualizar_ytdlp() == motor.AL_DIA


# --- Tanda 2.3.4: errores que antes se tragaban, cierre con -U en marcha y un solo candado -------------------------
def test_carpeta_temporal_que_no_se_puede_borrar_queda_en_el_registro(monkeypatch, tmp_path, caplog):
    d = motor.Descarga("x", "max", str(tmp_path), lambda e: None)
    d._temporal.mkdir()
    monkeypatch.setattr(motor.shutil, "rmtree", lambda *a, **k: None)  # OneDrive o el antivirus la tienen abierta
    monkeypatch.setattr(motor.time, "sleep", lambda s: None)
    with caplog.at_level("WARNING", logger="descargador"):
        d._limpiar()
    assert any(d._temporal.name in r.getMessage() for r in caplog.records)


def test_taskkill_que_falla_queda_en_el_registro(monkeypatch, caplog):
    def ausente(*a, **k):
        raise OSError("taskkill no existe")

    monkeypatch.setattr(motor.subprocess, "run", ausente)
    with caplog.at_level("WARNING", logger="descargador"):
        motor._matar_arbol(1234)
    assert any("taskkill" in r.getMessage() for r in caplog.records)


def test_reparar_bloqueado_queda_en_el_registro(datos, monkeypatch, caplog):
    activo, respaldo = _bin_con_respaldo(datos, monkeypatch, activo_arranca=False)

    def bloqueado(*a):
        raise PermissionError("el antivirus lo tiene abierto")

    monkeypatch.setattr(motor.os, "replace", bloqueado)
    with caplog.at_level("WARNING", logger="descargador"):
        motor.reparar_ytdlp()
    assert caplog.records


def test_no_se_actualiza_yt_dlp_mientras_una_descarga_lo_usa(monkeypatch, datos, tmp_path):
    # Antes: la interfaz revisaba ocupada() y luego corría -U; en medio podía arrancar una descarga.
    import subprocess
    import time
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)
    monkeypatch.setattr(motor, "_comando", lambda args: [sys_exe(), "-c", "import time; time.sleep(3)"])
    actualizo = []
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: actualizo.append(a) or subprocess.CompletedProcess(
        a, 0, b"yt-dlp is up to date", b""))
    d = motor.Descarga("https://x.com/v", "max", str(tmp_path / "descargas"), lambda e: None)
    d.iniciar()
    for _ in range(50):
        if d.proceso:
            break
        time.sleep(0.1)
    assert motor.actualizar_ytdlp() == motor.OCUPADO_DESCARGANDO and actualizo == []
    d.cancelar()
    d.esperar(10)
    assert motor.actualizar_ytdlp() == motor.AL_DIA  # al terminar la descarga ya se puede


def sys_exe():
    import sys
    return sys.executable


def test_al_cerrar_negi_no_queda_un_yt_dlp_U_vivo(monkeypatch, datos, tmp_path):
    import time
    monkeypatch.setattr(motor, "_cerrando", False)  # detener_al_cerrar lo deja activo
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)
    monkeypatch.setattr(motor, "_comando", _comando_colgado)  # -U sin red que no termina
    resultado = []
    hilo = threading.Thread(target=lambda: resultado.append(motor.actualizar_ytdlp()), daemon=True)
    hilo.start()
    for _ in range(50):
        if motor._procesos_vivos():
            break
        time.sleep(0.1)
    vivos = motor._procesos_vivos()
    assert vivos
    inicio = time.monotonic()
    motor.detener_al_cerrar(espera=0.5)
    hilo.join(20)
    assert not hilo.is_alive() and time.monotonic() - inicio < 20
    assert all(p.poll() is not None for p in vivos)
    assert resultado and resultado[0].startswith("No se pudo")


def test_tras_cerrar_negi_no_arranca_otro_yt_dlp_U(monkeypatch, datos, tmp_path):
    # El hilo de reintentos pasó su revisión de «cerrando» justo antes de que la ventana se cerrara.
    monkeypatch.setattr(motor, "_cerrando", False)
    falso = tmp_path / "yt-dlp.exe"
    falso.write_bytes(b"x" * 100)
    monkeypatch.setattr(rutas, "ytdlp_activo", lambda: falso)
    lanzados = []
    monkeypatch.setattr(motor, "_ejecutar", lambda a, timeout: lanzados.append(a))
    motor.detener_al_cerrar(espera=0)
    resultado = motor.actualizar_ytdlp()
    assert lanzados == [] and not motor.revision_hecha(resultado)


import subprocess  # noqa: E402 - solo para las pruebas de la tanda 2.5


# --- Tanda 2.5: la vista previa y --version también apartan yt-dlp.exe (que -U no lo cambie a medias) ---

def _ejecutar_que_intenta_actualizar(vistos, salida=b'{"title": "t", "formats": [{"height": 720}]}'):
    def ejecutar(args, timeout):
        if not vistos:  # solo la primera llamada (la de la vista o --version); -U volvería a entrar aquí
            vistos.append(None)
            vistos[0] = motor.actualizar_ytdlp()
        return subprocess.CompletedProcess(args, 0, salida, b"")
    return ejecutar


def test_vista_previa_ocupa_ytdlp(monkeypatch):
    vistos = []
    monkeypatch.setattr(motor, "_ejecutar", _ejecutar_que_intenta_actualizar(vistos))
    motor.vista_previa("https://www.youtube.com/watch?v=x")
    assert vistos == [motor.OCUPADO_DESCARGANDO]
    assert motor._en_uso == 0


def test_version_ocupa_ytdlp(monkeypatch):
    vistos = []
    monkeypatch.setattr(motor, "_ejecutar", _ejecutar_que_intenta_actualizar(vistos, b"2026.12.06\n"))
    assert motor.version_ytdlp() == "2026.12.06"
    assert vistos == [motor.OCUPADO_DESCARGANDO]
    assert motor._en_uso == 0


def test_vista_previa_suelta_ytdlp_aunque_falle(monkeypatch):
    def lento(args, timeout):
        assert motor._en_uso == 1  # mientras corre, yt-dlp está apartado
        raise subprocess.TimeoutExpired(args, timeout)
    monkeypatch.setattr(motor, "_ejecutar", lento)
    with pytest.raises(motor.ErrorDescarga):
        motor.vista_previa("https://www.youtube.com/watch?v=x")
    assert motor._en_uso == 0


def test_vista_previa_no_espera_sin_fin_a_la_actualizacion(monkeypatch):
    """Revisión final 2.5: si -U tiene yt-dlp, la vista avisa en segundos en vez de quedarse cargando minutos."""
    monkeypatch.setattr(motor, "ESPERA_APARTAR", 0.3)
    monkeypatch.setattr(motor, "_ejecutar", lambda args, timeout: pytest.fail("no debía abrir yt-dlp"))
    motor._candado_actualizar.acquire()
    try:
        inicio = time.monotonic()
        with pytest.raises(motor.ErrorDescarga, match="actualizando"):
            motor.vista_previa("https://www.youtube.com/watch?v=x")
        assert motor.version_ytdlp() == motor.VERSION_ACTUALIZANDO
        assert time.monotonic() - inicio < 2
    finally:
        motor._candado_actualizar.release()
    assert motor._en_uso == 0
