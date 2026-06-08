"""Spider para proyectos normativos del INVIMA (página única con DOC/PDF/DOCX)."""

from __future__ import annotations

from datetime import date
import scrapy

from invima_sala_prensa.items import ProyectoNormativoItem
from invima_sala_prensa.pharma_filters import es_relevante_farmaceutica
from invima_sala_prensa.proyectos_parser import (
    parse_proyectos_desde_response,
    requiere_resolucion_descarga,
    resolver_url_descarga_desde_pagina_biblioteca,
)

LISTING_URL = "https://www.invima.gov.co/normatividad/proyectos-normativos"
BASE_URL = "https://www.invima.gov.co"


def _parse_fecha_arg(raw: str | None) -> date | None:
    if not raw or not str(raw).strip():
        return None
    try:
        y, m, d = str(raw).strip().split("-")
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


class ProyectosNormativosSpider(scrapy.Spider):
    name = "proyectos_normativos"
    allowed_domains = ["www.invima.gov.co", "invima.gov.co"]

    custom_settings = {
        "FEEDS": {
            "output/proyectos_normativos.json": {
                "format": "json",
                "encoding": "utf8",
                "overwrite": True,
                "indent": 2,
                "item_export_kwargs": {"ensure_ascii": False},
            },
        },
        "ITEM_PIPELINES": {
            "invima_sala_prensa.pipelines.ProyectosNormativosPipeline": 200,
            "invima_sala_prensa.pipelines.N8nWebhookPipeline": 300,
        },
        "DOWNLOAD_TIMEOUT": 90,
    }

    @staticmethod
    def _arg_bool(val: str | None, default: bool = True) -> bool:
        if val is None or not str(val).strip():
            return default
        return str(val).strip().lower() in ("1", "true", "si", "sí", "yes", "on")

    def __init__(
        self,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        filtrar_farmaceutica: str | None = None,
        *args,
        **kwargs,
    ):
        """
        fecha_desde / fecha_hasta (ISO YYYY-MM-DD): ventana de fecha de publicación.
          Sin argumentos: no filtra por fecha (todos los proyectos de la página).

        filtrar_farmaceutica (defecto: activado): filtra por palabras clave en título+cuerpo.
        """
        super().__init__(*args, **kwargs)
        self._fecha_desde = _parse_fecha_arg(fecha_desde)
        self._fecha_hasta = _parse_fecha_arg(fecha_hasta)
        self._filtrar_farma = self._arg_bool(filtrar_farmaceutica, default=True)
        self._proyectos_pendientes: list[dict] = []
        self._fichas_biblioteca_pendientes = 0
        self._proyectos_emitidos = False

    def start_requests(self):
        yield scrapy.Request(LISTING_URL, callback=self.parse_listing, dont_filter=True)

    def _proyecto_pasa_filtros(self, data: dict) -> bool:
        pub_raw = data.get("fecha_publicacion")
        pub = _parse_fecha_arg(pub_raw) if pub_raw else None

        if self._fecha_desde or self._fecha_hasta:
            if pub is None:
                return False
            if self._fecha_desde and pub < self._fecha_desde:
                return False
            if self._fecha_hasta and pub > self._fecha_hasta:
                return False

        titulo = data.get("titulo") or ""
        cuerpo = data.get("cuerpo") or ""
        documentos = data.get("documentos") or []

        if self._filtrar_farma and not es_relevante_farmaceutica(titulo, cuerpo, None):
            blob_docs = " ".join(
                f"{d.get('nombre', '')} {d.get('url_pagina', '')}" for d in documentos
            )
            if not es_relevante_farmaceutica(titulo, blob_docs, None):
                return False
        return True

    def _calcular_relevante(self, titulo: str, cuerpo: str, documentos: list) -> bool:
        if not self._filtrar_farma:
            return True
        return es_relevante_farmaceutica(
            titulo,
            f"{cuerpo}\n" + " ".join(d.get("nombre", "") for d in documentos),
            None,
        )

    def parse_listing(self, response):
        proyectos = parse_proyectos_desde_response(response)
        self.logger.info("Proyectos detectados en listado: %s", len(proyectos))

        self._proyectos_pendientes = [p for p in proyectos if self._proyecto_pasa_filtros(p)]
        self._fichas_biblioteca_pendientes = 0
        self._proyectos_emitidos = False

        for proyecto in self._proyectos_pendientes:
            for idx, doc in enumerate(proyecto.get("documentos") or []):
                if doc.get("url_descarga"):
                    continue
                pagina = doc.get("url_pagina") or ""
                if requiere_resolucion_descarga(pagina, doc.get("tipo_archivo")):
                    self._fichas_biblioteca_pendientes += 1
                    yield response.follow(
                        pagina,
                        callback=self.parse_resuelve_documento,
                        meta={
                            "id_proyecto": proyecto.get("id_proyecto"),
                            "doc_idx": idx,
                        },
                        dont_filter=True,
                        errback=self._errback_resuelve_documento,
                    )

        self.logger.info(
            "Fichas biblioteca a resolver (Word/DOC): %s",
            self._fichas_biblioteca_pendientes,
        )
        if self._fichas_biblioteca_pendientes == 0:
            yield from self._emitir_todos_proyectos(response)

    def _errback_resuelve_documento(self, failure):
        request = failure.request
        meta = request.meta
        self.logger.warning(
            "Error al resolver ficha biblioteca %s: %s",
            request.url,
            failure.getErrorMessage(),
        )
        proyecto = next(
            (
                p
                for p in self._proyectos_pendientes
                if p.get("id_proyecto") == meta.get("id_proyecto")
            ),
            None,
        )
        if proyecto is not None:
            doc = proyecto["documentos"][meta["doc_idx"]]
            doc["url_descarga"] = doc.get("url_pagina")
            doc["url"] = doc["url_descarga"]
        yield from self._tras_resolver_ficha(request.url)

    def parse_resuelve_documento(self, response):
        id_proyecto = response.meta["id_proyecto"]
        doc_idx = response.meta["doc_idx"]
        proyecto = next(
            (p for p in self._proyectos_pendientes if p.get("id_proyecto") == id_proyecto),
            None,
        )
        if proyecto is None:
            yield from self._tras_resolver_ficha(response.url)
            return

        doc = proyecto["documentos"][doc_idx]
        descarga = resolver_url_descarga_desde_pagina_biblioteca(response)
        if descarga:
            doc["url_descarga"] = descarga
            doc["url"] = descarga
            self.logger.debug("Descarga resuelta: %s -> %s", response.url, descarga)
        else:
            self.logger.warning(
                "Sin URL de descarga en ficha biblioteca %s (proyecto %s)",
                response.url,
                id_proyecto,
            )
            doc["url_descarga"] = doc.get("url_pagina")
            doc["url"] = doc["url_descarga"]

        yield from self._tras_resolver_ficha(response.url)

    def _tras_resolver_ficha(self, referer_url: str):
        self._fichas_biblioteca_pendientes -= 1
        if self._fichas_biblioteca_pendientes > 0:
            return
        if self._proyectos_emitidos:
            return
        self._proyectos_emitidos = True
        self.logger.info("Fichas biblioteca resueltas; emitiendo proyectos…")
        yield scrapy.Request(
            LISTING_URL,
            callback=self._emitir_todos_proyectos,
            dont_filter=True,
            meta={"referer_emit": referer_url},
        )

    def _emitir_todos_proyectos(self, response):
        for proyecto in self._proyectos_pendientes:
            yield from self._yield_proyecto(proyecto, response.url)

    def _yield_proyecto(self, data: dict, page_url: str):
        documentos = data.get("documentos") or []
        titulo = data.get("titulo") or ""
        cuerpo = data.get("cuerpo") or ""

        yield ProyectoNormativoItem(
            id_proyecto=data.get("id_proyecto"),
            titulo=titulo,
            fecha_publicacion=data.get("fecha_publicacion"),
            fecha_finalizacion=data.get("fecha_finalizacion"),
            correo_observaciones=data.get("correo_observaciones"),
            cuerpo=cuerpo,
            documentos=documentos,
            url=data.get("url") or page_url,
            fuente=data.get("fuente"),
            relevante=self._calcular_relevante(titulo, cuerpo, documentos),
        )
