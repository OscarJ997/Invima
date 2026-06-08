import os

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
    "output/noticias_2026_03_12.json": {
        "format": "json",
        "encoding": "utf8",
        "overwrite": True,
        "indent": 2,
        "item_export_kwargs": {"ensure_ascii": False},
    },
}

# Webhook n8n: un POST JSON por cada noticia. Desactivar con N8N_WEBHOOK_ENABLED=0
N8N_WEBHOOK_ENABLED = os.environ.get("N8N_WEBHOOK_ENABLED", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
    "si",
    "sí",
)
N8N_WEBHOOK_URL = os.environ.get(
    "N8N_WEBHOOK_URL",
    "https://buz-demos.app.n8n.cloud/webhook/5fd818a6-ad14-459f-85b8-44cd111a254e",
).strip()
# Máximo de ítems a enviar al webhook por ejecución (0 = sin límite).
N8N_WEBHOOK_MAX_ITEMS = int(os.environ.get("N8N_WEBHOOK_MAX_ITEMS", "0"))

ITEM_PIPELINES = {
    "invima_sala_prensa.pipelines.N8nWebhookPipeline": 300,
}
