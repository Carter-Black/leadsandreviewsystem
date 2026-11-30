import os
import re
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash

# test admin account and settings, set before app is imported so it picks them up
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD_HASH"] = generate_password_hash("correct-horse-battery")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["EMAIL_DRY_RUN"] = "1"

import db

# using a throwaway test db so you don't pollute real data
db.DB_PATH = "data/test_forms.db"
if os.path.exists(db.DB_PATH):
    os.remove(db.DB_PATH)

import app

app.app.config["TESTING"] = True
# this file posts a lot of forms in a row, rate limits are tested in test_rate_limit.py
app.limiter.enabled = False


def token(client, path):
    # pulls the hidden csrf_token out of a page, the same way a browser would submit it
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def post(client, path, data):
    return client.post(path, data={**data, "csrf_token": token(client, path)})


today = datetime.now().date()
yesterday = (today - timedelta(days=1)).isoformat()
tomorrow = (today + timedelta(days=1)).isoformat()
today = today.isoformat()

admin = app.app.test_client()
r = admin.post("/login", data={"csrf_token": token(admin, "/login"),
                               "username": "admin", "password": "correct-horse-battery"})
assert r.status_code == 302

# ---- reviews ----
good_review = {"author": "Jane", "rating": "5", "source": "Google", "text": "Great", "date": today}
r = post(admin, "/add-review", good_review)
assert r.status_code == 302 and len(db.get_new_reviews()) == 1

# each bad value is sent back with a message and nothing gets saved.
# messages are checked without apostrophes since the page escapes them
bad_reviews = [
    ({"rating": "abc"}, "Rating must be a number"),
    ({"rating": "9"}, "Rating must be a number"),
    ({"source": "Facebook"}, "Source must be Google or Yelp"),
    ({"author": "   "}, "Reviewer name is required"),
    ({"text": ""}, "Review text is required"),
    ({"text": "x" * 1001}, "Review text is too long"),
    ({"date": "not-a-date"}, "Date must be a real date"),
    ({"date": tomorrow}, "be in the future"),
]
for change, message in bad_reviews:
    r = post(admin, "/add-review", {**good_review, **change})
    assert r.status_code == 400 and message in r.get_data(as_text=True), change
assert len(db.get_new_reviews()) == 1

# a field missing from the request completely used to crash, now it's a message
missing = {k: v for k, v in good_review.items() if k != "rating"}
r = post(admin, "/add-review", missing)
assert r.status_code == 400 and "Rating must be a number" in r.get_data(as_text=True)

# what they typed is kept so they don't have to retype it
r = post(admin, "/add-review", {**good_review, "rating": "abc", "author": "Kept Name"})
assert 'value="Kept Name"' in r.get_data(as_text=True)

# ---- appointments (public form, no login) ----
guest = app.app.test_client()
good_appt = {"customer_name": "Ann", "phone": "(949) 555-1234", "email": "ann@example.com",
             "service": "Cut", "date": today, "time": "10:00", "notes": ""}

bad_appts = [
    ({"customer_name": ""}, "Customer name is required"),
    ({"phone": "call me maybe"}, "Phone can only have numbers"),
    ({"email": "not-an-email"}, "real email address"),
    ({"date": yesterday}, "be in the past"),
    ({"date": "2026-13-45"}, "Date must be a real date"),
    ({"time": "25:99"}, "Time must be a real time"),
    ({"notes": "x" * 1001}, "Notes are too long"),
]
for change, message in bad_appts:
    r = post(guest, "/add-appointment", {**good_appt, **change})
    assert r.status_code == 400 and message in r.get_data(as_text=True), change
assert len(db.get_appointments_for_date(today)) == 0

# html typed into the form comes back escaped, not run
r = post(guest, "/add-appointment", {**good_appt, "phone": "abc", "customer_name": "<script>x</script>"})
page = r.get_data(as_text=True)
assert "<script>x</script>" not in page and "&lt;script&gt;" in page

r = post(guest, "/add-appointment", good_appt)
assert r.status_code == 200 and "Thanks!" in r.get_data(as_text=True)
assert len(db.get_appointments_for_date(today)) == 1

# ---- email buttons go back to the dashboard with a message ----
for path, what in [("/test-email", "test report"), ("/send-weekly-recap", "weekly recap"),
                   ("/send-daily-appointments", "daily appointments email")]:
    r = admin.post(path, data={"csrf_token": token(admin, "/dashboard")})
    assert r.status_code == 302 and r.location.endswith("/dashboard"), path
    page = admin.get("/dashboard").get_data(as_text=True)
    assert f"Dry run, no email sent. The {what} was printed" in page, path

# the message only shows once
assert "Dry run, no email sent" not in admin.get("/dashboard").get_data(as_text=True)

# a failed send shows the error instead of crashing. REPORT_EMAIL and the key are removed
# first so turning dry run off here can never send a real email
os.environ.pop("REPORT_EMAIL", None)
os.environ.pop("RESEND_API_KEY", None)
os.environ["EMAIL_DRY_RUN"] = "0"
r = admin.post("/send-weekly-recap", data={"csrf_token": token(admin, "/dashboard")})
os.environ["EMAIL_DRY_RUN"] = "1"
assert r.status_code == 302
page = admin.get("/dashboard").get_data(as_text=True)
assert "Email failed: REPORT_EMAIL is not set" in page

# ---- settings page ----
page = admin.get("/settings").get_data(as_text=True)
assert "Report Settings" in page and "Not set (add REPORT_EMAIL to .env)" in page
assert "Ratings of 2 or lower" in page
r = guest.get("/settings")
assert r.status_code == 302 and r.location.endswith("/login")

print("All form and settings tests passed. No email was sent.")
