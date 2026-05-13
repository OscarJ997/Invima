BOT_NAME = "invima_sala_prensa"
SPIDER_MODULES = ["invima_sala_prensa.spiders"]
NEWSPIDER_MODULE = "invima_sala_prensa.spiders"

ROBOTSTXT_OBEY = True
USER_AGENT = "InvimaSalaPrensaBot/1.0 (+educational; contact local compliance)"

CONCURRENT_REQUESTS = 4
DOWNLOAD_DELAY = 1.0
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1.0
AUTOTHROTTLE_MAX_DELAY = 8.0

REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"

FEEDS = {
    "output/noticias_2026_abril_mayo.json": {
        "format": "json",
        "encoding": "utf8",
        "overwrite": True,
        "indent": 2,
        "item_export_kwargs": {"ensure_ascii": False},
    },
}
