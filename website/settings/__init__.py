import os
import sys

# Public address of the site, for canonical, sitemap and link previews. Never taken from the request.
# Without it the pages leave these addresses out.
SITE_URL = os.getenv("SITE_URL", "").rstrip("/")
# Search engines are kept out unless this is "true".
SEARCH_INDEXING = os.getenv("SEARCH_INDEXING", "false").lower() == "true"

if SEARCH_INDEXING and not SITE_URL:
    sys.exit("SEARCH_INDEXING is true but SITE_URL is not set: set SITE_URL to the public address of the site.")
