import settings
from app import app


@app.context_processor
def inject_settings():
    # Only what the pages need, by name: never the whole settings module.
    return {
        "site_url": settings.SITE_URL,
        "search_indexing": settings.SEARCH_INDEXING,
    }
