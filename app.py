from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_wtf.csrf import CSRFProtect, CSRFError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import check_password_hash, generate_password_hash
from functools import wraps
import hmac
import os
import re
import secrets
from dotenv import load_dotenv
import db
from datetime import datetime, timedelta
from emailer import (send_test_email, send_weekly_recap, send_daily_appointments, is_dry_run,
                     send_new_lead_alert, send_bad_review_alert, is_bad_review, sender,
                     using_gmail, BAD_REVIEW_RATING)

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


def email_button(send, what, *args):
    # shared by the dashboard email buttons, the result shows up as a message on the dashboard
    try:
        send(*args)
    except Exception as e:
        flash(f"Email failed: {e}", "error")
        return redirect(url_for("dashboard"))
    if is_dry_run():
        flash(f"Dry run, no email sent. The {what} was printed in the terminal.", "success")
    else:
        flash(f"The {what} was sent.", "success")
    return redirect(url_for("dashboard"))


# the browser already checks the forms, but anyone can send a request without a browser,
# so the server checks everything again before saving

# longest text we take in any one field, stops someone pasting a wall of text into the public form
MAX_FIELD_LENGTH = 1000
REVIEW_SOURCES = ["Google", "Yelp"]


def parse_date(value):
    # gives back the date, or None if it isn't a real YYYY-MM-DD date
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def is_time(value):
    try:
        datetime.strptime(value, "%H:%M")
        return True
    except ValueError:
        return False


def check_required(form, fields):
    errors = []
    for field, label in fields:
        # .get instead of form[field] so a missing field is a message, not a crash
        value = form.get(field, "").strip()
        if not value:
            errors.append(f"{label} is required.")
        elif len(value) > MAX_FIELD_LENGTH:
            errors.append(f"{label} is too long.")
    return errors


def validate_review(form):
    errors = check_required(form, [("author", "Reviewer name"), ("text", "Review text")])
    if form.get("rating", "") not in ["1", "2", "3", "4", "5"]:
        errors.append("Rating must be a number from 1 to 5.")
    if form.get("source", "") not in REVIEW_SOURCES:
        errors.append("Source must be Google or Yelp.")
    review_date = parse_date(form.get("date", ""))
    if not review_date:
        errors.append("Date must be a real date.")
    elif review_date > datetime.now().date():
        errors.append("Review date can't be in the future.")
    return errors


def validate_appointment(form):
    errors = check_required(form, [("customer_name", "Customer name"), ("phone", "Phone"),
                                   ("email", "Email"), ("service", "Service")])
    phone = form.get("phone", "").strip()
    if phone and not all(c.isdigit() or c in " +-()." for c in phone):
        errors.append("Phone can only have numbers, spaces and + - ( ) .")
    email = form.get("email", "").strip()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        errors.append("Email doesn't look like a real email address.")
    appt_date = parse_date(form.get("date", ""))
    if not appt_date:
        errors.append("Date must be a real date.")
    elif appt_date < datetime.now().date():
        errors.append("Date can't be in the past.")
    if not is_time(form.get("time", "")):
        errors.append("Time must be a real time.")
    if len(form.get("notes", "")) > MAX_FIELD_LENGTH:
        errors.append("Notes are too long.")
    return errors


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
        errors = validate_review(request.form)
        if errors:
            # show the form again with what they typed, so nothing has to be retyped
            return render_template("add_review.html", errors=errors, form=request.form), 400
        author = request.form["author"].strip()
        rating = int(request.form["rating"])
        source = request.form["source"]
        text = request.form["text"].strip()
        # saved as YYYY-MM-DD so it always matches how the rest of the app compares dates
        review_date = parse_date(request.form["date"]).isoformat()
        db.add_review(author, rating, source, text, review_date)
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
        errors = validate_appointment(request.form)
        if errors:
            return render_template("add_appointment.html", errors=errors, form=request.form), 400
        appointment = {
            "customer_name": request.form["customer_name"].strip(),
            "phone": request.form["phone"].strip(),
            "email": request.form["email"].strip(),
            "service": request.form["service"].strip(),
            # saved as YYYY-MM-DD so the daily and weekly lookups always find it
            "date": parse_date(request.form["date"]).isoformat(),
            "time": request.form["time"],
            "notes": request.form.get("notes", "").strip(),
        }
        db.add_appointment(
            appointment["customer_name"],
            appointment["phone"],
            appointment["email"],
            appointment["service"],
            appointment["date"],
            appointment["time"],
            appointment["notes"]
        )
        try_send(send_new_lead_alert, report_email(), appointment)
        if session.get("admin"):
            return redirect(url_for("dashboard"))
        # customers aren't logged in, so show them a thank-you instead of the dashboard
        return render_template("add_appointment.html", submitted=True)
    return render_template("add_appointment.html")


@app.route("/test-email", methods=["POST"])
@login_required
def test_email():
    return email_button(send_test_email, "test report", report_email())


@app.route("/send-weekly-recap", methods=["POST"])
@login_required
def weekly_recap():
    return email_button(send_weekly_recap, "weekly recap", report_email())


@app.route("/send-daily-appointments", methods=["POST"])
@login_required
def daily_appointments():
    # same YYYY-MM-DD format the appointment form's date picker saves
    today = datetime.now().date().isoformat()
    return email_button(send_daily_appointments, "daily appointments email", report_email(), today)


# read only for now, everything here comes from .env so it's changed there
@app.route("/settings")
@login_required
def settings():
    return render_template(
        "settings.html",
        report_email=report_email(),
        sender=sender(),
        dry_run=is_dry_run(),
        # only which account is set up, the password or key itself is never shown on a page
        sending_with="Gmail" if using_gmail() else ("Resend" if os.environ.get("RESEND_API_KEY") else ""),
        bad_review_rating=BAD_REVIEW_RATING,
    )


if __name__ == "__main__":
    # debug mode shows an interactive debugger that can run code on this machine,
    # so it stays off unless FLASK_DEBUG=1 is in your .env (only on your own computer)
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
