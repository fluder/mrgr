from flask import render_template

from app import app


# The first page for people who are signed in: no sign-in form and no links to it, kept out of search engines.
@app.route('/about')
def about_page():
    return render_template("index.html", is_about=True)
