from flask import render_template

from app import app


# Sign in and sign up: one page, two addresses. The proxy sends both here only where the website runs.
@app.route('/sign-in', defaults={"mode": "sign-in"})
@app.route('/sign-up', defaults={"mode": "sign-up"})
def auth_page(mode):
    return render_template("auth.html", is_auth=True, mode=mode)
