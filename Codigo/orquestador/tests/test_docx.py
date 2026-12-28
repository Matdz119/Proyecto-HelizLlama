import sys, zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "indexador"))
from docx_texto import extraer  # noqa: E402

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
P = "<w:p><w:r>{}<w:t>{}</w:t></w:r></w:p>"
SALTO = "<w:lastRenderedPageBreak/>"


def crear(ruta, cuerpo, paginas=None, cab=""):
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("word/document.xml", f"{cab}<w:document {NS}><w:body>{cuerpo}</w:body></w:document>")
        if paginas:
            z.writestr("docProps/app.xml", f"<Properties><Pages>{paginas}</Pages></Properties>")
    return str(ruta)


def test_parrafos_y_tablas(tmp_path):
    fila = "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>ñ</w:t></w:r></w:p></w:tc></w:tr>"
    t, n = extraer(crear(tmp_path / "a.docx", P.format("", "Hola") + f"<w:tbl>{fila}</w:tbl>", 1), 4)
    assert t == "Hola\n\na | ñ" and n == 1


def test_limite_de_paginas(tmp_path):
    c = P.format("", "p1") + "".join(P.format(SALTO, f"p{i}") for i in range(2, 8))
    t, n = extraer(crear(tmp_path / "a.docx", c), 4)
    assert n == 7 and "p4" in t and "p6" not in t


def test_sin_saltos_recorta_en_proporcion(tmp_path):
    t, n = extraer(crear(tmp_path / "a.docx", P.format("", "palabra " * 1000), 8), 4)
    assert n == 8 and 3500 < len(t) <= 4000


def test_rechaza_entidades(tmp_path):
    with pytest.raises(ValueError):
        extraer(crear(tmp_path / "a.docx", "", cab="<!DOCTYPE x [<!ENTITY a 'b'>]>"), 4)
