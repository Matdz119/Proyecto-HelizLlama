"""Texto de un DOCX con la biblioteca estandar: parrafos y tablas, en orden."""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
XML_MAX = 40 * 1024 * 1024   # un documento normal no llega; evita bombas zip


def _leer(z: zipfile.ZipFile, nombre: str) -> bytes:
    if z.getinfo(nombre).file_size > XML_MAX:
        raise ValueError("documento demasiado grande")
    datos = z.read(nombre)
    if b"<!DOCTYPE" in datos[:2000] or b"<!ENTITY" in datos[:2000]:
        raise ValueError("XML con entidades")
    return datos


def extraer(ruta: str, paginas_max: int) -> tuple[str, int]:
    """Devuelve (texto de las primeras paginas_max paginas, paginas totales).

    Un DOCX no guarda paginas fijas. Se usan los saltos que Word deja al
    guardar y el total de sus propiedades; si no hay saltos, se recorta en
    proporcion. Es aproximado.
    """
    with zipfile.ZipFile(ruta) as z:
        cuerpo = ET.fromstring(_leer(z, "word/document.xml")).find(f"{W}body")
        declaradas = 0
        if "docProps/app.xml" in z.namelist():
            m = re.search(rb"<Pages>(\d+)</Pages>", _leer(z, "docProps/app.xml"))
            declaradas = int(m.group(1)) if m else 0
    if cuerpo is None:
        return "", 0

    pagina = 1
    trozos: list[tuple[int, str]] = []

    def parrafo(p: ET.Element) -> str:
        nonlocal pagina
        partes = []
        for n in p.iter():
            if n.tag == f"{W}t":
                partes.append(n.text or "")
            elif n.tag == f"{W}tab":
                partes.append(" ")
            elif n.tag == f"{W}lastRenderedPageBreak":
                pagina += 1
            elif n.tag == f"{W}br":
                partes.append("\n")
        return "".join(partes).strip()

    def recorrer(nodo: ET.Element) -> None:
        for h in nodo:
            if h.tag == f"{W}p":
                antes = pagina
                t = parrafo(h)
                if t:
                    trozos.append((antes, t))
            elif h.tag == f"{W}tbl":
                for fila in h.iter(f"{W}tr"):
                    antes = pagina
                    celdas = [" ".join(filter(None, (parrafo(p) for p in c.iter(f"{W}p"))))
                              for c in fila.findall(f"{W}tc")]
                    if any(celdas):
                        trozos.append((antes, " | ".join(celdas)))
            elif h.tag == f"{W}sdt":
                contenido = h.find(f"{W}sdtContent")
                if contenido is not None:
                    recorrer(contenido)

    recorrer(cuerpo)
    total = max(declaradas, pagina)
    if pagina > 1:
        texto = "\n\n".join(t for n, t in trozos if n <= paginas_max)
    else:
        texto = "\n\n".join(t for _, t in trozos)
        if total > paginas_max:
            texto = texto[: len(texto) * paginas_max // total].rsplit(" ", 1)[0]
    return texto.strip(), total if texto.strip() else 0
