from flask import render_template

from app import app


# Account settings, outside of the app. Only the forms: the logic is the backend's. The proxy sends both
# addresses here, signed in or not. is_about gives the header of a signed-in person and keeps search engines out.
@app.route('/account')
def account_page():
    return render_template("account.html", is_about=True)


# Opened from the mail that confirms a new address, where nobody has to be signed in.
@app.route('/account/confirm-email')
def confirm_email_page():
    return render_template("confirm_email.html", is_about=True)
