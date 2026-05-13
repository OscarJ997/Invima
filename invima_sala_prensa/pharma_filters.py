"""
Filtro de relevancia para vigilancia regulatoria / industria farmacéutica.

Se combina título + cuerpo (+ categoría) en un solo texto normalizado (sin tildes)
y se comprueba si aparece al menos una palabra o frase de interés.

Amplía o acota PALABRAS_CLAVE_FARMACEUTICAS según el portafolio (p. ej. vacunas,
oncología, dispositivos, cosméticos RX, etc.).
"""

from __future__ import annotations

import re
import unicodedata

# Frases o términos típicos de notas con impacto en medicamentos, biológicos,
# dispositivos, reactivos, vigilancias y trámites sanitarios.
PALABRAS_CLAVE_FARMACEUTICAS: tuple[str, ...] = (
    "medicamento",
    "medicamentos",
    "producto farmacéutico",
    "productos farmacéuticos",
    "farmacovigilancia",
    "registro sanitario",
    "registros sanitarios",
    "alerta sanitaria",
    "alertas sanitarias",
    "producto biológico",
    "productos biológicos",
    "biológico",
    "biológicos",
    "biosimilar",
    "biosimilares",
    "bioequivalencia",
    "vacuna",
    "vacunas",
    "inmunización",
    "inmunizacion",
    "ensayo clínico",
    "ensayos clínicos",
    "investigación clínica",
    "investigacion clinica",
    "cannabis medicinal",
    "medicamento vital no disponible",
    "medicamentos vitales no disponibles",
    "titular de registro",
    "titulares de registro",
    "comercialización fraudulenta",
    "comercializacion fraudulenta",
    "falsificación",
    "falsificacion",
    "farmacéutico",
    "farmacéutica",
    "farmaceutico",
    "farmaceutica",
    "evaluación farmacológica",
    "evaluacion farmacologica",
    "seguridad del medicamento",
    "evento adverso",
    "eventos adversos",
    "reacción adversa",
    "reacciones adversas",
    "RAM",
    "FOREAM",
    "plan de gestión de riesgo",
    "planes de gestión de riesgo",
    "PGR",
    "permiso sanitario",
    "permisos sanitarios",
    "notificación sanitaria",
    "notificaciones sanitarias",
    "notificacion sanitaria",
    "notificaciones sanitarias",
    "autorización sanitaria",
    "autorizaciones sanitarias",
    "autorizacion sanitaria",
    "autorizaciones sanitarias",
    "normatividad sanitaria",
    "reglamentación sanitaria",
    "reglamentacion sanitaria",
    "vigilancia sanitaria",
    "inspección vigilancia y control",
    "inspeccion vigilancia y control",
    "IVC",
    "Invima",
    "INVIMA",
    "InvimÁgil",
    "InvimAgil",
    "Invimagil",
)


def normalizar_texto(s: str) -> str:
    """Minúsculas y sin marcas diacríticas para comparar de forma estable."""
    if not s:
        return ""
    nk = unicodedata.normalize("NFKD", s)
    sin_tildes = "".join(c for c in nk if unicodedata.category(c) != "Mn")
    sin_tildes = sin_tildes.lower()
    sin_tildes = re.sub(r"\s+", " ", sin_tildes)
    return sin_tildes.strip()


def es_relevante_farmaceutica(
    titulo: str,
    cuerpo: str,
    categoria: str | None = None,
) -> bool:
    """
    True si el texto agregado contiene al menos una palabra clave de interés.

    Pensado para reducir ruido (eventos territoriales genéricos, comunicación
    institucional sin sustancia regulatoria, etc.) sin sustituir el criterio legal
    o de negocio de la empresa.
    """
    blob = normalizar_texto(
        f"{titulo or ''}\n{cuerpo or ''}\n{categoria or ''}",
    )
    if not blob:
        return False
    return any(kw in blob for kw in PALABRAS_CLAVE_FARMACEUTICAS)
