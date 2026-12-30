from flask import abort, render_template, make_response

import settings
from app import app


@app.route('/sitemap.xml')
def sitemap_page():
    if not settings.SITE_URL:
        abort(404)
    response = make_response(render_template("sitemap.xml"), 200)
    response.mimetype = "application/xml"
    return response
