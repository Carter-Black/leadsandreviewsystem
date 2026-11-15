from flask import Flask, render_template, request, redirect, url_for, session
from flask_wtf.csrf import CSRFProtect, CSRFError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import check_password_hash, generate_password_hash
from markupsafe import escape
from functools import wraps
import hmac
import os
import secrets
from dotenv import load_dotenv
import db
from datetime import datetime, timedelta
from emailer import (send_test_email, send_weekly_recap, send_daily_appointments, is_dry_run,
                     send_new_lead_alert, send_bad_review_alert, is_bad_review)

# loads RESEND_API_KEY, REPORT_EMAIL and EMAIL_DRY_RUN from the .env file if it has them
load_dotenv()

app = Flask(__name__)

# signs the session cookie so it can't be forged, and is the key behind the CSRF tokens.
# without SECRET_KEY in .env we make a random one, which is still safe but logs everyone
# out whenever the app restarts
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
if not os.environ.get("SECRET_KEY"):
    print("WARNING: SECRET_KEY is not set, using a temporary one (logins reset on restart)")

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,     # page javascript can't read the cookie
    SESSION_COOKIE_SAMESITE="Lax",    # browser won't send it on cross-site form posts
    # only set this to 1 once the site runs on https, or the cookie is never sent locally
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)

# every POST form now needs a hidden csrf_token field or the request is rejected
csrf = CSRFProtect(app)

# counts requests per visitor ip address. memory:// keeps the counts in this process,
# so they reset when the app restarts, which is fine for a single small server
limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")

# compared against when the username is wrong, so a bad username takes the same time
# as a bad password and can't be used to guess which usernames exist
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def login_required(view):
    # wrap any admin-only route with @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def check_login(username, password):
    expected_user = os.environ.get("ADMIN_USERNAME", "")
    password_hash = os.environ.get("ADMIN_PASSWORD_HASH", "")
    # no admin set up yet means nobody can log in, never a default password
    if not expected_user or not password_hash:
        return False
    user_ok = hmac.compare_digest(username.encode(), expected_user.encode())
    try:
        password_ok = check_password_hash(password_hash if user_ok else DUMMY_HASH, password)
    except ValueError:
        # hash in .env is broken (usually a bad copy-paste), fail closed instead of crashing
        print("WARNING: ADMIN_PASSWORD_HASH is not a valid hash, run make_admin.py again")
        return False
    return user_ok and password_ok


def report_email():
    return os.environ.get("REPORT_EMAIL", "")


def try_send(send, *args):
    # alerts go out after the data is saved, so a failed email never loses a review or lead
    try:
        send(*args)
    except Exception as e:
        print("Email failed:", e)

# creates the tables if they don't exist yet, safe to call every time the app starts
db.init_db()


@app.route("/login", methods=["GET", "POST"])
# only the POST counts, so just viewing the page is never limited.
# slows down anyone trying to guess the password
@limiter.limit("5 per minute", methods=["POST"])
def login():
    error = None
    if request.method == "POST":
        if check_login(request.form.get("username", ""), request.form.get("password", "")):
            # start a fresh session on login so nothing from before carries over
            session.clear()
            session["admin"] = True
            session.permanent = True
            # always the dashboard, never a ?next= url, so the login page can't be
            # used to bounce someone to another site
            return redirect(url_for("dashboard"))
        # same message either way so it doesn't reveal whether the username exists
        error = "Incorrect username or password."
    if not os.environ.get("ADMIN_USERNAME") or not os.environ.get("ADMIN_PASSWORD_HASH"):
        error = "No admin account is set up yet. See make_admin.py."
    return render_template("login.html", error=error)


# POST (with the csrf token) instead of a link, so another site can't log you out
@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.errorhandler(429)
def too_many_requests(e):
    return render_template("too_many_requests.html"), 429


@app.errorhandler(CSRFError)
def csrf_error(e):
    return render_template("csrf_error.html"), 400


@app.route("/")
@app.route("/dashboard")
@login_required
def dashboard():
    reviews = db.get_new_reviews()
    reviewed_reviews = db.get_reviewed_reviews()
    appointments = db.get_appointments_this_week()
    return render_template("dashboard.html", reviews=reviews, reviewed_reviews=reviewed_reviews, appointments=appointments)


@app.route("/add-review", methods=["GET", "POST"], endpoint="add_review")
@login_required
def add_review():
    if request.method == "POST":
        author = request.form["author"]
        rating = int(request.form["rating"])
        source = request.form["source"]
        text = request.form["text"]
        db.add_review(author, rating, source, text, request.form["date"])
        if is_bad_review(rating):
            try_send(send_bad_review_alert, report_email(), author, rating, source, text)
        return redirect(url_for("dashboard"))
    return render_template("add_review.html")


# marks a review as handled so it drops off the dashboard's "new" list
@app.route("/reviews/<int:review_id>/reviewed", methods=["POST"])
@login_required
def mark_reviewed(review_id):
    db.mark_review_reviewed(review_id)
    return redirect(url_for("dashboard"))


@app.route("/add-appointment", methods=["GET", "POST"], endpoint="add_appointment")
# public form that sends a lead alert email each time, so cap it to stop spam
@limiter.limit("10 per hour", methods=["POST"])
def add_appointment():
    if request.method == "POST":
        db.add_appointment(
            request.form["customer_name"],
            request.form["phone"],
            request.form["email"],
            request.form["service"],
            request.form["date"],
            request.form["time"],
            request.form.get("notes", "")
        )
        try_send(send_new_lead_alert, report_email(), request.form)
        if session.get("admin"):
            return redirect(url_for("dashboard"))
        # customers aren't logged in, so show them a thank-you instead of the dashboard
        return render_template("add_appointment.html", submitted=True)
    return render_template("add_appointment.html")


@app.route("/test-email", methods=["POST"])
@login_required
def test_email():
    try:
        send_test_email(report_email())
    except Exception as e:
        return f"Email failed: {escape(str(e))}", 500
    if is_dry_run():
        return "Dry run, no email sent. The message was printed in the terminal."
    return "Test email sent"


@app.route("/send-weekly-recap", methods=["POST"])
@login_required
def weekly_recap():
    try:
        send_weekly_recap(report_email())
    except Exception as e:
        return f"Email failed: {escape(str(e))}", 500
    if is_dry_run():
        return "Dry run, no email sent. The weekly recap was printed in the terminal."
    return "Weekly recap sent"


@app.route("/send-daily-appointments", methods=["POST"])
@login_required
def daily_appointments():
    # same YYYY-MM-DD format the appointment form's date picker saves
    today = datetime.now().date().isoformat()
    try:
        send_daily_appointments(report_email(), today)
    except Exception as e:
        return f"Email failed: {escape(str(e))}", 500
    if is_dry_run():
        return "Dry run, no email sent. Today's appointments were printed in the terminal."
    return "Today's appointments sent"


if __name__ == "__main__":
    # debug mode shows an interactive debugger that can run code on this machine,
    # so it stays off unless FLASK_DEBUG=1 is in your .env (only on your own computer)
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
