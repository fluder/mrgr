from flask import make_response

import settings
from app import app


def generate_robots():
    if not settings.SEARCH_INDEXING:
        return (
            "User-agent: *\n"
            "Disallow: /\n"
        )
    return (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {settings.SITE_URL}/sitemap.xml\n"
    )


@app.route('/robots.txt')
def robots_page():
    response = make_response(generate_robots(), 200)
    response.mimetype = "text/plain"
    return response
