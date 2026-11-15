import os
import re
from datetime import datetime
from werkzeug.security import generate_password_hash

# test admin account and settings, set before app is imported so it picks them up
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD_HASH"] = generate_password_hash("correct-horse-battery")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["EMAIL_DRY_RUN"] = "1"

import db

# using a throwaway test db so you don't pollute real data
db.DB_PATH = "data/test_auth.db"
if os.path.exists(db.DB_PATH):
    os.remove(db.DB_PATH)

import app

app.app.config["TESTING"] = True
# this file logs in many times in a row, rate limits are tested in test_rate_limit.py
app.limiter.enabled = False


def token(client, path):
    # pulls the hidden csrf_token out of a page, the same way a browser would submit it
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def login(client, username, password):
    return client.post("/login", data={
        "csrf_token": token(client, "/login"),
        "username": username,
        "password": password,
    })


today = datetime.now().date().isoformat()
appointment = {"customer_name": "Ann", "phone": "555", "email": "ann@example.com",
               "service": "Cut", "date": today, "time": "10:00", "notes": ""}

# ---- logged out: admin pages send you to the login page ----
guest = app.app.test_client()
for path in ["/", "/dashboard", "/add-review"]:
    r = guest.get(path)
    assert r.status_code == 302 and r.location.endswith("/login"), path

# admin actions are blocked too, even with a valid csrf token
db.add_review("Jane", 5, "Google", "Great", today)
review_id = db.get_new_reviews()[0]["id"]
guest_token = token(guest, "/login")
for path in [f"/reviews/{review_id}/reviewed", "/test-email", "/send-weekly-recap",
             "/send-daily-appointments", "/add-review"]:
    r = guest.post(path, data={"csrf_token": guest_token})
    assert r.status_code == 302 and r.location.endswith("/login"), path
assert len(db.get_new_reviews()) == 1

# ---- public appointment form still works without logging in ----
assert guest.get("/add-appointment").status_code == 200
r = guest.post("/add-appointment", data={**appointment, "csrf_token": token(guest, "/add-appointment")})
assert r.status_code == 200 and "Thanks!" in r.get_data(as_text=True)
assert len(db.get_appointments_for_date(today)) == 1

# ---- csrf: forms without a valid token are rejected ----
r = guest.post("/add-appointment", data=appointment)
assert r.status_code == 400 and "Request Blocked" in r.get_data(as_text=True)
r = guest.post("/add-appointment", data={**appointment, "csrf_token": "made-up"})
assert r.status_code == 400
# a token from someone else's session doesn't work either
other = app.app.test_client()
r = guest.post("/add-appointment", data={**appointment, "csrf_token": token(other, "/add-appointment")})
assert r.status_code == 400
assert len(db.get_appointments_for_date(today)) == 1

# ---- wrong logins fail with the same message ----
for username, password in [("admin", "wrong-password"), ("nobody", "correct-horse-battery"), ("", "")]:
    client = app.app.test_client()
    r = login(client, username, password)
    assert r.status_code == 200 and "Incorrect username or password." in r.get_data(as_text=True)
    assert client.get("/dashboard").status_code == 302
# login form needs the csrf token too
r = app.app.test_client().post("/login", data={"username": "admin", "password": "correct-horse-battery"})
assert r.status_code == 400

# ---- correct login gets into the dashboard ----
admin = app.app.test_client()
r = login(admin, "admin", "correct-horse-battery")
assert r.status_code == 302 and r.location.endswith("/dashboard")
page = admin.get("/dashboard")
assert page.status_code == 200 and "Log out" in page.get_data(as_text=True)

# ---- logged in, csrf still required for actions ----
r = admin.post(f"/reviews/{review_id}/reviewed")
assert r.status_code == 400
assert len(db.get_new_reviews()) == 1
r = admin.post(f"/reviews/{review_id}/reviewed", data={"csrf_token": token(admin, "/dashboard")})
assert r.status_code == 302
assert len(db.get_new_reviews()) == 0

# ---- logout ends the session ----
r = admin.post("/logout", data={"csrf_token": token(admin, "/dashboard")})
assert r.status_code == 302
assert admin.get("/dashboard").status_code == 302

# ---- no admin set up means nobody can log in ----
os.environ["ADMIN_PASSWORD_HASH"] = ""
client = app.app.test_client()
r = login(client, "admin", "correct-horse-battery")
assert "No admin account is set up yet" in r.get_data(as_text=True)
assert client.get("/dashboard").status_code == 302

print("All auth tests passed.")
