import scrapy


class NoticiaItem(scrapy.Item):
    titulo = scrapy.Field()
    fecha_publicacion = scrapy.Field()
    cuerpo = scrapy.Field()
    autor = scrapy.Field()
    categoria = scrapy.Field()
    url = scrapy.Field()


class ProyectoNormativoItem(scrapy.Item):
    id_proyecto = scrapy.Field()
    titulo = scrapy.Field()
    fecha_publicacion = scrapy.Field()
    fecha_finalizacion = scrapy.Field()
    correo_observaciones = scrapy.Field()
    cuerpo = scrapy.Field()
    documentos_pdf = scrapy.Field()
    documentos_word = scrapy.Field()
    url = scrapy.Field()
    fuente = scrapy.Field()
    relevante = scrapy.Field()
    # Campo interno: el pipeline lo consume y no exporta
    documentos = scrapy.Field()
