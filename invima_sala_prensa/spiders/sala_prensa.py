"""Spider para blogs de Sala de Prensa (Odoo) del INVIMA; del 12 de marzo de 2026 hasta hoy."""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

import scrapy

from invima_sala_prensa.items import NoticiaItem
from invima_sala_prensa.pharma_filters import es_relevante_farmaceutica

FECHA_DESDE = date(2026, 5, 15)
FECHA_HASTA = date(2026, 5, 28)
BASE_URL = "https://www.invima.gov.co"


def _en_ventana(pub: date) -> bool:
    return FECHA_DESDE <= pub <= FECHA_HASTA


def _es_campaña(categoria: str | None, url: str = "") -> bool:
    """Excluye blog y etiquetas de campaña institucional."""
    cat = (categoria or "").lower()
    if "campaña" in cat or "campana" in cat:
        return True
    u = (url or "").lower()
    if "/blog/campanas" in u:
        return True
    return False


# Blogs bajo Sala de Prensa (sin campañas).
BLOG_PATHS_TODAS = (
    "/blog/sala-de-prensa-13",
    "/blog/eventos-invima-53",
    "/blog/listados-invimagil-68",
    "/blog/sala-69",
)
# Solo el blog de noticias (enlace «Ver Noticias» desde /sala-de-prensa).
BLOG_PATHS_SOLO_NOTICIAS = ("/blog/sala-de-prensa-13",)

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


def _parse_listing_date(raw: str) -> date | None:
    """Formato en listado: '12/05/2026' o '8/05/2026'."""
    raw = (raw or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _parse_detail_date(raw: str) -> date | None:
    """Formato en ficha: '12 de mayo de 2026'."""
    raw = (raw or "").strip().lower()
    m = re.fullmatch(r"(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})", raw)
    if not m:
        return None
    d, month_name, y = int(m.group(1)), m.group(2), int(m.group(3))
    mo = _MONTHS_ES.get(month_name)
    if not mo:
        return None
    try:
        return date(y, mo, d)
    except ValueError:
        return None


class SalaPrensaSpider(scrapy.Spider):
    name = "sala_prensa"
    allowed_domains = ["www.invima.gov.co", "invima.gov.co"]

    @staticmethod
    def _arg_bool(val: str | None, default: bool = True) -> bool:
        if val is None or not str(val).strip():
            return default
        return str(val).strip().lower() in ("1", "true", "si", "sí", "yes", "on")

    def __init__(
        self,
        secciones: str = "noticias",
        filtrar_farmaceutica: str | None = None,
        *args,
        **kwargs,
    ):
        """
        secciones:
          - noticias (defecto): solo /blog/sala-de-prensa-13
          - todas: eventos, listados InvimÁgil, etc. (sin campañas)

        filtrar_farmaceutica (defecto: activado):
          - 1 / si / true: solo notas cuyo título+cuerpo coinciden con palabras clave
            de interés farmacéutico / regulatorio (ver pharma_filters.py).
          - 0 / no / false: desactiva ese filtro (sigue fecha, campaña, blogs).
        """
        super().__init__(*args, **kwargs)
        s = (secciones or "noticias").strip().lower()
        if s in ("todas", "all", "completo"):
            self._blog_paths = BLOG_PATHS_TODAS
        else:
            self._blog_paths = BLOG_PATHS_SOLO_NOTICIAS
        self._filtrar_farma = self._arg_bool(filtrar_farmaceutica, default=True)

    _SKIP_TEXT = frozenset({"Anterior", "Siguiente"})

    def _extract_cuerpo(self, response) -> str:
        """Texto del cuerpo; ignora controles de carrusel típicos de galerías Odoo."""
        parts: list[str] = []
        for t in response.css("#o_wblog_post_content *::text").getall():
            s = (t or "").strip()
            if not s or s in self._SKIP_TEXT:
                continue
            parts.append(s)
        for alt in response.css("#o_wblog_post_content img::attr(alt)").getall():
            s = (alt or "").strip()
            if s and s not in self._SKIP_TEXT:
                parts.append(s)
        cuerpo = "\n".join(parts)
        if len(cuerpo.strip()) < 30:
            imgs = [
                urljoin(response.url, u)
                for u in response.css("#o_wblog_post_content img::attr(src)").getall()
                if u
            ]
            if imgs:
                cuerpo = "[Contenido principalmente visual — imágenes]\n" + "\n".join(imgs[:30])
        return cuerpo

    def start_requests(self):
        for path in self._blog_paths:
            url = urljoin(BASE_URL, path)
            yield scrapy.Request(url, callback=self.parse_blog_listing, dont_filter=True)

    def parse_blog_listing(self, response):
        reached_before_window = False

        for article in response.css('article[name="blog_post"]'):
            rel = article.css("a.o_blog_post_title::attr(href)").get()
            if not rel:
                continue
            if "/blog/campanas" in rel.lower():
                continue
            time_raw = article.css("div.card-footer time::text").get()
            pub = _parse_listing_date(time_raw or "")
            if pub is None:
                self.logger.warning("Fecha de listado no reconocida en %s: %r", response.url, time_raw)
                continue
            if pub < FECHA_DESDE:
                reached_before_window = True
                break
            if not _en_ventana(pub):
                continue
            yield response.follow(
                rel,
                callback=self.parse_post,
                meta={"listing_iso": pub.isoformat()},
            )

        if reached_before_window:
            return

        next_href = response.xpath(
            '//a[contains(@class, "page-link")][.//span[@aria-label="Siguiente"]]/@href'
        ).get()
        if next_href:
            yield response.follow(next_href, callback=self.parse_blog_listing)

    def parse_post(self, response):
        detail_raw = response.css("div.text-muted.mb-2 > span.text-muted::text").get()
        pub = _parse_detail_date(detail_raw or "")
        if pub is None:
            listing = response.meta.get("listing_iso")
            if listing:
                try:
                    pub = date.fromisoformat(listing)
                except ValueError:
                    pub = None
        if pub is None or not _en_ventana(pub):
            return

        titulo = (response.css("h1#o_wblog_post_name::text").get() or "").strip()
        autor = (response.css("div.text-muted.mb-2 div.o_not_editable span::text").get() or "").strip() or None
        categoria = (response.css("div.css_editable_mode_hidden.text-muted div a b::text").get() or "").strip()
        if not categoria:
            categoria = (response.css('nav.breadcrumb a[href^="/blog/"]::text').getall() or [""])[-1].strip()

        if _es_campaña(categoria, response.url):
            return

        cuerpo = self._extract_cuerpo(response)

        if self._filtrar_farma and not es_relevante_farmaceutica(titulo, cuerpo, categoria):
            return

        yield NoticiaItem(
            titulo=titulo,
            fecha_publicacion=pub.isoformat(),
            cuerpo=cuerpo,
            autor=autor,
            categoria=categoria or None,
            url=response.url,
        )
