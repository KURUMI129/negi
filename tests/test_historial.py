from descargador import historial


def _entrada(i, archivo):
    return {"titulo": f"Video {i}", "archivo": str(archivo), "miniatura": "", "modo": "max", "calidad": ""}


def test_historial_vacio(datos):
    assert historial.cargar() == []


def test_historial_corrupto(datos):
    datos.mkdir(parents=True)
    (datos / "historial.json").write_text("[{roto", encoding="utf-8")
    assert historial.cargar() == []


def test_historial_agrega_al_principio_con_id_y_fecha(datos, tmp_path):
    a = tmp_path / "a.mkv"
    a.write_bytes(b"x")
    e = historial.agregar(_entrada(1, a))
    assert e["id"] and e["fecha"]
    historial.agregar(_entrada(2, a))
    assert [x["titulo"] for x in historial.cargar()] == ["Video 2", "Video 1"]


def test_historial_limite_100(datos, tmp_path):
    for i in range(105):
        historial.agregar(_entrada(i, tmp_path / "x.mkv"))
    lista = historial.cargar()
    assert len(lista) == historial.MAXIMO == 100
    assert lista[0]["titulo"] == "Video 104"


def test_historial_quitar_no_borra_archivo(datos, tmp_path):
    a = tmp_path / "mi video.mkv"
    a.write_bytes(b"x")
    e = historial.agregar(_entrada(1, a))
    historial.quitar(e["id"])
    assert historial.cargar() == []
    assert a.exists()


def test_historial_marca_archivo_inexistente(datos, tmp_path):
    a = tmp_path / "existe.mkv"
    a.write_bytes(b"x")
    historial.agregar(_entrada(1, tmp_path / "borrado.mkv"))
    historial.agregar(_entrada(2, a))
    assert [x["existe"] for x in historial.cargar()] == [True, False]


def test_historial_contiene_ruta(datos, tmp_path):
    a = tmp_path / "a.mkv"
    historial.agregar(_entrada(1, a))
    assert historial.contiene(str(a))
    assert not historial.contiene(str(tmp_path / "otro.mkv"))


def test_historial_corrupto_se_guarda_aparte_y_no_se_pierde(datos, tmp_path):
    datos.mkdir(parents=True)
    (datos / "historial.json").write_text("[{roto", encoding="utf-8")
    historial.agregar(_entrada(1, tmp_path / "a.mkv"))
    copias = list(datos.glob("historial.corrupto-*.json"))
    assert len(copias) == 1 and copias[0].read_text(encoding="utf-8") == "[{roto"
    assert [e["titulo"] for e in historial.cargar()] == ["Video 1"]


def test_leer_un_historial_danado_no_lo_mueve(datos):
    datos.mkdir(parents=True)
    (datos / "historial.json").write_text("{}", encoding="utf-8")
    assert historial.cargar() == []
    assert historial.contiene("C:/x.mkv") is False
    assert (datos / "historial.json").read_text(encoding="utf-8") == "{}"


def test_historial_bloqueado_no_se_sobrescribe(datos, tmp_path, monkeypatch):
    import pathlib

    import pytest
    historial.agregar(_entrada(1, tmp_path / "a.mkv"))
    antes = (datos / "historial.json").read_text(encoding="utf-8")
    leer_original = pathlib.Path.read_text

    def bloqueado(self, *a, **k):
        if self.name == "historial.json":
            raise PermissionError("OneDrive lo tiene abierto")
        return leer_original(self, *a, **k)
    monkeypatch.setattr(pathlib.Path, "read_text", bloqueado)
    with pytest.raises(OSError):
        historial.agregar(_entrada(2, tmp_path / "b.mkv"))
    monkeypatch.undo()
    assert (datos / "historial.json").read_text(encoding="utf-8") == antes
