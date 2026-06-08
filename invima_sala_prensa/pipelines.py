"""Pipelines: transformación de proyectos normativos y envío a n8n."""

from __future__ import annotations

import json
import logging
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from scrapy.exceptions import NotConfigured
from twisted.internet import threads

from invima_sala_prensa.items import ProyectoNormativoItem
from invima_sala_prensa.proyectos_parser import es_url_descarga_directa, infer_tipo_archivo
from invima_sala_prensa.word_extract import extraer_texto_word, normalizar_texto_plano

logger = logging.getLogger(__name__)

def _post_json(url: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(req, timeout=90) as resp:
        resp.read()


def _clasificar_tipo_documento(doc: dict) -> str:
    tipo = (doc.get("tipo_archivo") or "").lower()
    if tipo in ("pdf", "doc", "docx"):
        return tipo
    return infer_tipo_archivo(
        doc.get("url_descarga") or doc.get("url_pagina") or "",
        doc.get("nombre") or "",
    )


def _documento_salida(doc: dict, tipo: str) -> dict:
    salida = {
        "nombre": doc.get("nombre") or "",
        "url_pagina": doc.get("url_pagina"),
        "url_descarga": doc.get("url_descarga"),
        "url": doc.get("url") or doc.get("url_descarga"),
        "tipo_archivo": tipo,
    }
    return salida


def _transformar_proyecto(item: ProyectoNormativoItem) -> dict:
    documentos = list(item.get("documentos") or [])
    pdfs: list[dict] = []
    words: list[dict] = []
    titulo_proyecto = (item.get("titulo") or "")[:60]

    for doc in documentos:
        tipo = _clasificar_tipo_documento(doc)
        if tipo == "pdf":
            pdfs.append(_documento_salida(doc, "pdf"))
            continue

        if tipo in ("doc", "docx", "otro"):
            salida = _documento_salida(doc, tipo if tipo != "otro" else "doc")
            url = salida.get("url_descarga") or ""
            nombre_doc = doc.get("nombre") or url
            if not url:
                salida["texto_extraido"] = "ERROR_CONVERSION: sin url_descarga"
                words.append(salida)
                continue
            if not es_url_descarga_directa(url):
                salida["texto_extraido"] = (
                    "ERROR_CONVERSION: ficha biblioteca sin enlace /download/ resuelto"
                )
                logger.warning("Word sin URL directa: %s", nombre_doc)
                words.append(salida)
                continue

            logger.info(
                "Extrayendo Word [%s]: %s",
                titulo_proyecto,
                nombre_doc,
            )
            tipo_real, texto = extraer_texto_word(url, tipo if tipo != "otro" else "doc")
            logger.info(
                "Word listo (%s, %s chars): %s",
                tipo_real,
                len(texto) if texto else 0,
                nombre_doc,
            )
            if tipo_real == "pdf":
                doc_pdf = _documento_salida(doc, "pdf")
                logger.info(
                    "Reclasificado a PDF (era %s): %s",
                    tipo,
                    doc.get("nombre"),
                )
                pdfs.append(doc_pdf)
                continue

            salida["tipo_archivo"] = tipo_real if tipo_real in ("doc", "docx") else tipo
            salida["texto_extraido"] = normalizar_texto_plano(texto)
            if salida["texto_extraido"].startswith("ERROR_CONVERSION:"):
                logger.warning(
                    "Word sin texto útil: %s — %s",
                    doc.get("nombre"),
                    salida["texto_extraido"][:120],
                )
            words.append(salida)
            continue

        logger.debug(
            "Documento omitido (tipo=%s): %s",
            tipo,
            doc.get("nombre"),
        )

    return {
        "id_proyecto": item.get("id_proyecto"),
        "titulo": item.get("titulo"),
        "fecha_publicacion": item.get("fecha_publicacion"),
        "fecha_finalizacion": item.get("fecha_finalizacion"),
        "correo_observaciones": item.get("correo_observaciones"),
        "cuerpo": item.get("cuerpo"),
        "documentos_pdf": pdfs,
        "documentos_word": words,
        "url": item.get("url"),
        "fuente": item.get("fuente"),
        "relevante": item.get("relevante"),
    }


class ProyectosNormativosPipeline:
    """Separa PDF/Word, extrae texto de Word y arma el ítem final para n8n/JSON."""

    def process_item(self, item, spider):
        if spider.name != "proyectos_normativos":
            return item
        if not isinstance(item, ProyectoNormativoItem):
            return item

        titulo = (item.get("titulo") or "")[:50]
        logger.info("Procesando proyecto en segundo plano: %s…", titulo)
        d = threads.deferToThread(_transformar_proyecto, item)
        d.addCallback(self._aplicar_payload, item)
        return d

    @staticmethod
    def _aplicar_payload(payload: dict, item: ProyectoNormativoItem):
        item.clear()
        item.update(payload)
        return item


class N8nWebhookPipeline:
    """POST por cada ítem al webhook de n8n (cuerpo JSON), con límite opcional."""

    def __init__(self, webhook_url: str, max_items: int = 1):
        self.webhook_url = webhook_url
        self.max_items = max(0, max_items)
        self._sent = 0

    @classmethod
    def from_crawler(cls, crawler):
        if not crawler.settings.getbool("N8N_WEBHOOK_ENABLED", True):
            raise NotConfigured("N8N_WEBHOOK_ENABLED=false")
        url = (crawler.settings.get("N8N_WEBHOOK_URL") or "").strip()
        if not url:
            raise NotConfigured("N8N_WEBHOOK_URL vacía")
        max_items = int(crawler.settings.get("N8N_WEBHOOK_MAX_ITEMS", 1))
        return cls(url, max_items=max_items)

    def process_item(self, item):
        if self.max_items and self._sent >= self.max_items:
            return item

        self._sent += 1
        payload = dict(item)
        item_url = payload.get("url")

        def _send():
            _post_json(self.webhook_url, payload)

        d = threads.deferToThread(_send)
        d.addErrback(self._on_error, item_url, item)
        d.addCallback(lambda _: item)
        logger.info(
            "n8n webhook encolado (%s/%s): %s",
            self._sent,
            self.max_items or "∞",
            item_url,
        )
        return d

    def _on_error(self, failure, item_url, item):
        err = failure.value
        if isinstance(err, HTTPError):
            logger.error(
                "n8n webhook HTTP %s para %s: %s",
                err.code,
                item_url,
                getattr(err, "reason", err),
            )
        elif isinstance(err, URLError):
            logger.error("n8n webhook URL error para %s: %s", item_url, err.reason)
        else:
            logger.exception("n8n webhook error para %s", item_url)
        return item
