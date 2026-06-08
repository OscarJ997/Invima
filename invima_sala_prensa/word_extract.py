"""Descarga y extracción de texto desde archivos Word del INVIMA."""

from __future__ import annotations

import logging
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "InvimaSalaPrensaBot/1.0 (+educational; contact local compliance)"
MAX_TEXTO_EXTRAIDO = 150_000

# Separadores y espacios Unicode que textutil/.doc suelen insertar y que rompen JSON/editores.
_REEMPLAZOS_LINEA = (
    ("\u2028", "\n"),  # Line Separator (LS)
    ("\u2029", "\n"),  # Paragraph Separator (PS)
    ("\u0085", "\n"),  # Next Line (NEL)
)
_REEMPLAZOS_ESPACIO = (
    ("\u00a0", " "),  # no-break space
    ("\u202f", " "),  # narrow no-break space
    ("\u2007", " "),  # figure space
    ("\u2009", " "),  # thin space
    ("\u200a", " "),  # hair space
)
_ELIMINAR = "\u00ad\u200b\u200c\u200d\ufeff"  # soft hyphen, ZW*, BOM
_OLE_DOC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_RE_FILENAME = re.compile(
    r'filename\*?=(?:UTF-8\'\')?"?([^";\n]+)"?',
    re.IGNORECASE,
)


def normalizar_texto_plano(texto: str) -> str:
    """Convierte separadores/espacios Unicode problemáticos a ASCII seguro."""
    if not texto or texto.startswith("ERROR_CONVERSION:"):
        return texto
    for viejo, nuevo in _REEMPLAZOS_LINEA:
        texto = texto.replace(viejo, nuevo)
    for viejo, nuevo in _REEMPLAZOS_ESPACIO:
        texto = texto.replace(viejo, nuevo)
    for ch in _ELIMINAR:
        texto = texto.replace(ch, "")
    if len(texto) > MAX_TEXTO_EXTRAIDO:
        texto = texto[:MAX_TEXTO_EXTRAIDO] + "\n...[texto truncado]"
    return texto


def _nombre_desde_content_disposition(header: str | None) -> str | None:
    if not header:
        return None
    m = _RE_FILENAME.search(header)
    if not m:
        return None
    return m.group(1).strip().strip("'")


def detectar_tipo_contenido(
    data: bytes,
    content_type: str | None = None,
    nombre_archivo: str | None = None,
) -> str:
    """Detecta pdf | doc | docx | otro a partir de magic bytes y metadatos HTTP."""
    if len(data) >= 4 and data[:4] == b"%PDF":
        return "pdf"
    if len(data) >= 4 and data[:2] == b"PK":
        cabecera = data[:8192]
        if b"word/" in cabecera or b"word/document" in cabecera:
            return "docx"
        return "otro"
    if len(data) >= len(_OLE_DOC) and data[:8] == _OLE_DOC:
        return "doc"

    if content_type:
        ct = content_type.lower().split(";")[0].strip()
        if "pdf" in ct:
            return "pdf"
        if "wordprocessingml" in ct or "officedocument.wordprocessingml" in ct:
            return "docx"
        if "msword" in ct:
            return "doc"

    if nombre_archivo:
        low = nombre_archivo.lower()
        if low.endswith(".pdf") or low.endswith(".pdf/"):
            return "pdf"
        if low.endswith(".docx"):
            return "docx"
        if low.endswith(".doc"):
            return "doc"

    return "otro"


def es_texto_extraccion_invalida(texto: str) -> bool:
    """True si el texto parece basura de PDF (p. ej. tabla xref)."""
    if not texto or texto.startswith("ERROR_CONVERSION:"):
        return False
    muestra = texto[:12000]
    if "%PDF" in muestra:
        return True
    if muestra.count("65535 f") >= 5:
        return True
    if "startxref" in muestra and "xref" in muestra and "trailer" in muestra:
        return True
    return False


def download_archivo(url: str, suffix: str, timeout: int = 60) -> tuple[Path, bytes, str | None, str | None]:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        content_type = resp.headers.get("Content-Type")
        disposition = resp.headers.get("Content-Disposition")
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    tmp.write(data)
    tmp.close()
    nombre = _nombre_desde_content_disposition(disposition)
    return Path(tmp.name), data, content_type, nombre


def _extraer_docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    partes: list[str] = []
    for parrafo in doc.paragraphs:
        texto = (parrafo.text or "").strip()
        if texto:
            partes.append(texto)
    for tabla in doc.tables:
        for fila in tabla.rows:
            for celda in fila.cells:
                texto = (celda.text or "").strip()
                if texto:
                    partes.append(texto)
    return normalizar_texto_plano("\n".join(partes))


def _extraer_doc_binario(path: Path) -> str:
    if platform.system() == "Darwin":
        resultado = subprocess.run(
            ["textutil", "-convert", "txt", "-stdout", str(path)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if resultado.returncode == 0 and (resultado.stdout or "").strip():
            return normalizar_texto_plano(resultado.stdout.strip())
        raise RuntimeError(resultado.stderr.strip() or f"textutil código {resultado.returncode}")

    antiword = shutil.which("antiword")
    if antiword:
        resultado = subprocess.run(
            [antiword, str(path)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if resultado.returncode == 0 and (resultado.stdout or "").strip():
            return normalizar_texto_plano(resultado.stdout.strip())
        raise RuntimeError(resultado.stderr.strip() or f"antiword código {resultado.returncode}")

    raise RuntimeError(
        "Formato .doc no soportado en este sistema (use macOS textutil o instale antiword)",
    )


def extraer_texto_word(url_descarga: str, tipo_archivo: str) -> tuple[str, str]:
    """
    Descarga el archivo y devuelve (tipo_real, texto).

    tipo_real: pdf | doc | docx | otro
    texto: texto plano o ERROR_CONVERSION: ...
    """
    if "/biblioteca/" in (url_descarga or "").lower() and "/biblioteca/download/" not in (
        url_descarga or ""
    ).lower():
        return "otro", "ERROR_CONVERSION: URL es ficha biblioteca, no archivo descargable"

    tipo = (tipo_archivo or "").lower()
    if tipo not in ("doc", "docx", "otro"):
        return tipo, f"ERROR_CONVERSION: tipo no soportado ({tipo_archivo})"

    path: Path | None = None
    try:
        suffix = ".docx" if tipo == "docx" else ".doc"
        path, data, content_type, nombre = download_archivo(url_descarga, suffix=suffix)
        tipo_real = detectar_tipo_contenido(data, content_type, nombre)

        if tipo_real == "pdf":
            logger.info("Archivo es PDF, no Word: %s", url_descarga)
            return "pdf", "ERROR_CONVERSION: el archivo descargado es PDF"

        if tipo_real == "otro" and tipo == "otro":
            return "otro", "ERROR_CONVERSION: formato desconocido"

        if tipo_real == "docx" or (tipo == "docx" and tipo_real in ("otro", "docx")):
            return "docx", _extraer_docx(path)

        if tipo_real in ("doc", "otro") or tipo == "doc":
            texto = _extraer_doc_binario(path)
            if es_texto_extraccion_invalida(texto):
                logger.warning("Extracción parece PDF/binario: %s", url_descarga)
                return "pdf", "ERROR_CONVERSION: el contenido extraído no es texto Word válido"
            return "doc", texto

        return tipo_real, f"ERROR_CONVERSION: formato no soportado ({tipo_real})"
    except Exception as exc:
        logger.warning("Error extrayendo %s: %s", url_descarga, exc)
        return "otro", f"ERROR_CONVERSION: {exc}"
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
