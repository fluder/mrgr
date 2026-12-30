from flask import render_template

from app import app


@app.route('/')
def index_page():
    return render_template("index.html")
