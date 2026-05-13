import scrapy


class NoticiaItem(scrapy.Item):
    titulo = scrapy.Field()
    fecha_publicacion = scrapy.Field()
    cuerpo = scrapy.Field()
    autor = scrapy.Field()
    categoria = scrapy.Field()
    url = scrapy.Field()
