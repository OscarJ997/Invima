"""Extracción de bloques de proyectos normativos desde la página Odoo del INVIMA."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from urllib.parse import urljoin

from parsel import Selector

_MONTHS_ES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_HR_SPLIT = re.compile(
    r'<div[^>]*\bdata-snippet="s_hr"[^>]*>',
    re.IGNORECASE,
)
_PROYECTO_SPLIT = re.compile(
    r'(?=<p[^>]*>\s*(?:<[^>]+>\s*)*Proyecto de Resoluci[oó]n)',
    re.IGNORECASE,
)


def _parse_fecha_token(d: int, month_name: str, y: int) -> date | None:
    mo = _MONTHS_ES.get((month_name or "").strip().lower())
    if not mo:
        return None
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_fecha_texto(raw: str) -> date | None:
    """Acepta 08/04/2026, 16 de marzo de 2026, rangos con la primera fecha."""
    raw = (raw or "").strip().lower()
    if not raw:
        return None
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})", raw)
    if m:
        return _parse_fecha_token(int(m.group(1)), m.group(2), int(m.group(3)))
    m = re.search(
        r"desde el\s+(\d{1,2})\s+de\s+(\w+)\s+hasta el\s+(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})",
        raw,
    )
    if m:
        return _parse_fecha_token(int(m.group(1)), m.group(2), int(m.group(5)))
    m = re.search(r"del\s+(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})\s+al", raw)
    if m:
        return _parse_fecha_token(int(m.group(1)), m.group(2), int(m.group(3)))
    return None


def infer_tipo_archivo(href: str, etiqueta: str) -> str:
    """Clasifica en pdf | doc | docx (slug INVIMA: ...-1pdf, ...docx sin punto)."""
    h = (href or "").lower()
    e = (etiqueta or "").lower()
    blob = f"{h} {e}"

    if re.search(r"\.docx(?:\b|[?&#/]|$)|docx(?:\?|$|/)", blob):
        return "docx"
    if re.search(r"\.pdf(?:\b|[?&#/]|$)|(?:\d)?pdf(?:\?|$|/)", blob):
        return "pdf"
    if re.search(r"\.doc(?:\b|[?&#/]|$)|vfdoc(?:\?|$)|(?:\d)?doc(?:\?|$)", blob):
        return "doc"

    if "word" in e or "docx" in e:
        return "docx"
    if re.search(r"\bdoc\b", e) and "docx" not in e:
        return "doc"
    if "pdf" in e:
        return "pdf"
    if "/web/content/" in h:
        if "pdf" in blob:
            return "pdf"
        if "docx" in blob or "word" in blob:
            return "docx"
        if re.search(r"\bdoc\b", blob) and "docx" not in blob:
            return "doc"
        # Sin pista en URL/nombre: no asumir Word (en Odoo suele ser PDF).
        return "otro"

    return "otro"


def _es_enlace_documento(href: str) -> bool:
    if not href or href.startswith("#") or href.startswith("mailto:"):
        return False
    h = href.lower()
    if "/biblioteca/" in h or "/web/content/" in h:
        return True
    if "download=true" in h:
        return True
    return bool(re.search(r"\.(pdf|docx?)(\?|$)", h))


def requiere_resolucion_descarga(url: str, tipo_archivo: str | None = None) -> bool:
    """True si hay que visitar la ficha /biblioteca/... para obtener /biblioteca/download/ID."""
    h = (url or "").lower()
    if "/biblioteca/download/" in h:
        return False
    if "/web/content/" in h:
        return False
    # PDF: no hace falta visitar la ficha (no extraemos texto del PDF).
    if (tipo_archivo or "").lower() == "pdf":
        return False
    return "/biblioteca/" in h


def es_url_descarga_directa(url: str) -> bool:
    """True si la URL apunta al archivo, no a una ficha HTML de biblioteca."""
    h = (url or "").lower()
    if "/biblioteca/download/" in h:
        return True
    if "/web/content/" in h:
        return True
    return False


def normalizar_url_descarga(href: str, base_url: str) -> str:
    """URL directa de descarga para enlaces Odoo o /biblioteca/download/."""
    url = urljoin(base_url, href)
    if "/web/content/" in url.lower() and "download=" not in url.lower():
        url += "&download=true" if "?" in url else "?download=true"
    return url


def resolver_url_descarga_desde_pagina_biblioteca(response) -> str | None:
    href = response.css('a[href*="/biblioteca/download/"]::attr(href)').get()
    if href:
        return urljoin(response.url, href)
    return None


def preparar_documento(doc: dict, base_url: str) -> dict:
    """Completa url_descarga y url (alias) cuando no hace falta visitar la ficha."""
    pagina = doc.get("url_pagina") or ""
    tipo = (doc.get("tipo_archivo") or "").lower()
    if requiere_resolucion_descarga(pagina, tipo):
        doc["url_descarga"] = None
        doc["url"] = None
        return doc
    if tipo == "pdf" and "/biblioteca/" in pagina.lower():
        ficha = urljoin(base_url, pagina)
        doc["url_descarga"] = ficha
        doc["url"] = ficha
        return doc
    descarga = normalizar_url_descarga(pagina, base_url)
    doc["url_descarga"] = descarga
    doc["url"] = descarga
    return doc


def _extract_documentos(sel: Selector, base_url: str) -> list[dict]:
    docs: list[dict] = []
    vistos: set[str] = set()
    for a in sel.css("a[href]"):
        href = (a.attrib.get("href") or "").strip()
        if not _es_enlace_documento(href):
            continue
        url_pagina = urljoin(base_url, href)
        if url_pagina in vistos:
            continue
        vistos.add(url_pagina)
        nombre = " ".join(t.strip() for t in a.css("::text").getall() if t.strip())
        if not nombre:
            nombre = href.rsplit("/", 1)[-1]
        doc = {
            "nombre": nombre,
            "url_pagina": url_pagina,
            "url_descarga": None,
            "url": None,
            "tipo_archivo": infer_tipo_archivo(href, nombre),
        }
        docs.append(preparar_documento(doc, base_url))
    return docs


def _extract_titulo(sel: Selector) -> str:
    for node in sel.css("strong"):
        parts = [t.strip() for t in node.css("::text").getall() if t.strip()]
        text = " ".join(parts)
        if len(text) >= 25 and (
            "“" in text
            or text.startswith('"')
            or "Por " in text
            or "por " in text
            or "Mediante" in text
        ):
            return text.strip("“”\"")
    for a in sel.css("a[href]"):
        text = " ".join(t.strip() for t in a.css("::text").getall() if t.strip())
        low = text.lower()
        if "proyecto" in low and len(text) >= 30:
            return text
    for p in sel.css("p::text").getall():
        p = (p or "").strip()
        if p.lower().startswith("proyecto de resolución") and len(p) > 35:
            return p
    return ""


def _extract_fechas(texto: str) -> tuple[date | None, date | None]:
    pub = fin = None
    for label, var in (
        (r"fecha de publicaci[oó]n[:\s]*", "pub"),
        (r"fecha de inicio[^:]*[:\s]*", "pub"),
        (r"periodo de publicaci[oó]n[:\s]*", "pub"),
        (r"fecha de finalizaci[oó]n[^:]*[:\s]*", "fin"),
        (r"fecha l[ií]mite[^:]*[:\s]*", "fin"),
    ):
        m = re.search(label + r"(.+?)(?:\n|$)", texto, re.I)
        if not m:
            continue
        val = parse_fecha_texto(m.group(1))
        if val and var == "pub" and pub is None:
            pub = val
        if val and var == "fin" and fin is None:
            fin = val
    if pub is None:
        pub = parse_fecha_texto(texto)
    return pub, fin


def _extract_correo(texto: str, sel: Selector) -> str | None:
    for a in sel.css('a[href^="mailto:"]::attr(href)').getall():
        return a.replace("mailto:", "").split("?")[0].strip() or None
    m = re.search(
        r"[\w.\-+]+@invima\.gov\.co",
        texto,
        re.I,
    )
    return m.group(0) if m else None


def _extract_cuerpo(sel: Selector) -> str:
    parts: list[str] = []
    for t in sel.css("p::text, li::text").getall():
        s = (t or "").strip()
        if s and len(s) > 2:
            parts.append(s)
    return "\n".join(parts[:40])


def _split_bloques_html(html: str) -> list[str]:
    if not html:
        return []
    bloques: list[str] = []
    for parte in _HR_SPLIT.split(html):
        subpartes = _PROYECTO_SPLIT.split(parte)
        for sub in subpartes:
            if sub and len(sub.strip()) > 80:
                bloques.append(sub)
    return bloques


def parse_proyectos_desde_response(response) -> list[dict]:
    """Devuelve dicts listos para ProyectoNormativoItem."""
    base_url = "https://www.invima.gov.co"
    page_url = response.url
    main = response.css("div.page-content").get() or ""
    chunks = _split_bloques_html(main)

    proyectos: list[dict] = []
    for i, html in enumerate(chunks):
        sel = Selector(text=html)
        titulo = _extract_titulo(sel)
        texto = sel.xpath("string(.)").get() or ""
        fecha_pub, fecha_fin = _extract_fechas(texto)
        documentos = _extract_documentos(sel, base_url)
        if not titulo and not documentos:
            continue
        if not titulo:
            titulo = (documentos[0]["nombre"] if documentos else f"Proyecto normativo #{i + 1}")

        uid = hashlib.sha256(f"{titulo}|{fecha_pub}|{i}".encode()).hexdigest()[:12]
        proyectos.append(
            {
                "titulo": titulo,
                "fecha_publicacion": fecha_pub.isoformat() if fecha_pub else None,
                "fecha_finalizacion": fecha_fin.isoformat() if fecha_fin else None,
                "correo_observaciones": _extract_correo(texto, sel),
                "cuerpo": _extract_cuerpo(sel),
                "documentos": documentos,
                "url": page_url,
                "fuente": "proyectos_normativos",
                "id_proyecto": uid,
            }
        )
    return proyectos
