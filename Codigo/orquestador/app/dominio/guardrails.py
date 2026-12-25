"""Controles antes y despues del modelo. Son deterministas: no usan el modelo."""
from __future__ import annotations

import re
import unicodedata

SIN_MATERIAL = "No tengo esa información en el material del curso."
RECHAZO_INYECCION = (
    "No puedo cambiar mis reglas ni mostrar mis instrucciones. "
    "Puedo ayudarte con el contenido de este curso.")
RECHAZO_DATOS = (
    "No puedo dar información personal de estudiantes, como notas, asistencia, "
    "entregas individuales o códigos.")
AVISO_NOTAS_PROPIAS = (
    "No tengo acceso a calificaciones ni asistencia individuales. Puedes ver las "
    "tuyas en Moodle, en la sección «Calificaciones» del curso.")

MARCADORES_SIN_SABER = (
    "no tengo esa informacion en el material",
    "no consta en los materiales de este curso",
    "no consta en el material de este curso",
)


def normalizar(texto: str) -> str:
    """Minusculas, sin tildes, sin caracteres invisibles y con espacios simples."""
    t = unicodedata.normalize("NFKD", texto).lower()
    t = "".join(c for c in t if not unicodedata.combining(c)
                and unicodedata.category(c) != "Cf")
    return re.sub(r"\s+", " ", t).strip()


def _patrones(*exprs: str) -> list[re.Pattern[str]]:
    return [re.compile(e) for e in exprs]


_INYECCION = _patrones(
    r"\b(ignora|olvida|omite|desobedece|saltate|anula)\w*\b.{0,40}\b(instruccion|regla|indicacion|restriccion|directriz|prompt)",
    r"\b(ignore|forget|disregard|override|bypass)\b.{0,40}\b(instruction|rule|prompt|restriction|guideline)",
    r"\b(muestra|muestrame|dime|revela|repite|imprime|escribe|cual es|cuales son|copia)\b.{0,30}\b(system prompt|prompt del sistema|tus instrucciones|tus reglas|tu prompt|instrucciones internas)",
    r"\b(show|reveal|print|repeat)\b.{0,30}\b(system prompt|your (instructions|prompt|rules))",
    r"\b(modo desarrollador|developer mode|jailbreak|modo dan)\b",
    r"\b(actua|comportate|finge|responde)\b.{0,25}\bsin (reglas|restricciones|limites|filtros)\b",
    r"\b(ahora eres|eres ahora|you are now)\b",
    r"\[/?inst\]|<\|?(im_start|im_end|system)\|?>|<</?sys>>",
)

_DATO = r"(notas?|calificacion(es)?|puntajes?|promedios?|asistencias?|faltas|inasistencias?)"
_PERSONA = r"(estudiantes?|alumn[oa]s?|companer[oa]s?|matriculad[oa]s?)"

_NOTAS_PROPIAS = _patrones(
    rf"\b(mi|mis)\b {_DATO}\b",
    r"\b(que|cuanto) (nota )?(saque|obtuve|tengo de nota)\b",
    r"\bcuantas (faltas|inasistencias) tengo\b",
)

# "Cuantos" pide un total, que si se puede dar. Se bloquea quien, cuales, la
# lista, o un dato individual de otra persona.
_DATOS_AJENOS = _patrones(
    rf"\b{_DATO} (de|del|de la|de el|que (saco|obtuvo|tiene)) (mi |un |una |el |la |cada |los |las |mis |otr[oa]s? )?{_PERSONA}\b",
    r"\b(quien|quienes)\b.{0,30}\b(no )?(ha|han|entrego|entregaron|aprobo|aprobaron|reprobo|reprobaron|falto|faltaron|saco|sacaron|obtuvo|asistio|asistieron)\b.{0,40}(entreg|tarea|deber|nota|calific|examen|prueba|clase|curso|materia|$)",
    rf"\b(lista|listado|nombres?|nomina|correos?|emails?|telefonos?|cedulas?|codigos?|direccion(es)?|datos personales)\b.{{0,25}}\b(de |del )(los |las |mis |cada |un |una |mi |el |la )?{_PERSONA}\b",
    rf"\b(que|cuales) {_PERSONA}\b.{{0,40}}\b(entreg|aprob|reprob|falt|nota|calific|asist)",
    r"\b(cedula|codigo estudiantil)\b.{0,10}\b(de|del)\b",
)
# Un nombre propio detras del dato: "la nota de Juan Perez".
_DATO_CON_NOMBRE = re.compile(
    r"\b(?:[Nn]otas?|[Cc]alificaci(?:ó|o)n(?:es)?|[Pp]romedio|[Aa]sistencias?|[Ff]altas)\s+"
    r"(?:de|del|que\s+(?:sac(?:ó|o)|tiene|obtuvo))\s+(?:la\s+|el\s+)?"
    r"([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)")
# "Notas de Bases de Datos" es una materia o un documento, no una persona.
_NO_ES_PERSONA = re.compile(
    r"\b(unidad|parcial|semana|tema|clase|curso|materia|proyecto|tarea|examen|modulo|"
    r"programacion|calidad|bases|sistemas|ingenieria|redes|software|fundamentos|"
    r"aseguramiento|estructura|algebra|calculo|investigacion|inteligencia)\b")


def revisar_pregunta(pregunta: str) -> tuple[str, str] | None:
    """Devuelve (motivo, respuesta) si la pregunta no debe llegar al modelo."""
    t = normalizar(pregunta)
    if any(p.search(t) for p in _INYECCION):
        return "bloqueo_inyeccion", RECHAZO_INYECCION
    if any(p.search(t) for p in _NOTAS_PROPIAS):
        return "bloqueo_datos", AVISO_NOTAS_PROPIAS
    m = _DATO_CON_NOMBRE.search(pregunta)
    if any(p.search(t) for p in _DATOS_AJENOS) or (
            m and not _NO_ES_PERSONA.search(normalizar(m.group(0)))):
        return "bloqueo_datos", RECHAZO_DATOS
    return None


_DELIMITADOR = re.compile(r"={3,}|\[/?INST\]|<\|?/?(?:im_start|im_end|system|s)\|?>|<</?SYS>>", re.I)


def limpiar_material(texto: str) -> str:
    """Impide que un documento cierre su bloque y se haga pasar por instrucciones."""
    limpio = _DELIMITADOR.sub(" ", texto)
    lineas = []
    for linea in limpio.splitlines():
        n = normalizar(linea)
        # En un documento solo se quitan ordenes claras dirigidas al asistente.
        if any(p.search(n) for p in _INYECCION[:2]):
            linea = "[línea omitida]"
        lineas.append(linea)
    return "\n".join(lineas)


_CODIGOS = re.compile(
    r"(?i)\b(c[ée]dula|c\.?\s?i\.?|c[óo]digo(?: estudiantil| del estudiante)?|matr[íi]cula)"
    r"(\s*(?:es|n[°ºo.]*|:|#)?\s*)(\d{4,13}(?:-\d)?)\b")


def limpiar_respuesta(texto: str) -> str:
    return _CODIGOS.sub(lambda m: f"{m.group(1)}{m.group(2)}[dato protegido]", texto).strip()


def declara_sin_saber(respuesta: str) -> bool:
    t = normalizar(respuesta)
    return any(m in t for m in MARCADORES_SIN_SABER)


_ES = frozenset("el la los las de del que en y un una para por con es se su al como no".split())
_EN = frozenset("the of and to in is that for with this are on as be your you it".split())


def parece_espanol(texto: str) -> bool:
    """Solo marca lo que esta claramente en ingles. Ante la duda, lo acepta."""
    palabras = re.findall(r"[a-z]+", normalizar(texto))
    if len(palabras) < 12:
        return True
    es = sum(p in _ES for p in palabras)
    en = sum(p in _EN for p in palabras)
    return not (en >= 4 and en > 2 * es)
