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
db.DB_PATH = "data/test_rate_limit.db"
if os.path.exists(db.DB_PATH):
    os.remove(db.DB_PATH)

import app

app.app.config["TESTING"] = True


def token(client, path):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def login(client, password, ip):
    # environ_base fakes the visitor's ip address so we can test different visitors
    return client.post("/login", environ_base={"REMOTE_ADDR": ip}, data={
        "csrf_token": token(client, "/login"),
        "username": "admin",
        "password": password,
    })


# ---- login: 5 tries per minute, the 6th is blocked ----
attacker = app.app.test_client()
for i in range(5):
    r = login(attacker, "wrong-password", "10.0.0.1")
    assert r.status_code == 200, f"attempt {i + 1} should be allowed"
r = login(attacker, "wrong-password", "10.0.0.1")
assert r.status_code == 429 and "Too Many Requests" in r.get_data(as_text=True)
# even the right password is blocked now, so guessing can't continue
r = login(attacker, "correct-horse-battery", "10.0.0.1")
assert r.status_code == 429
# just viewing the login page isn't limited
assert attacker.get("/login", environ_base={"REMOTE_ADDR": "10.0.0.1"}).status_code == 200

# a different visitor isn't affected and can still log in
admin = app.app.test_client()
r = login(admin, "correct-horse-battery", "10.0.0.2")
assert r.status_code == 302 and r.location.endswith("/dashboard")

# ---- appointment form: 10 bookings per hour, the 11th is blocked ----
today = datetime.now().date().isoformat()
appointment = {"customer_name": "Ann", "phone": "555", "email": "ann@example.com",
               "service": "Cut", "date": today, "time": "10:00", "notes": ""}
spammer = app.app.test_client()
for i in range(10):
    r = spammer.post("/add-appointment", environ_base={"REMOTE_ADDR": "10.0.0.3"},
                     data={**appointment, "csrf_token": token(spammer, "/add-appointment")})
    assert r.status_code == 200, f"booking {i + 1} should be allowed"
r = spammer.post("/add-appointment", environ_base={"REMOTE_ADDR": "10.0.0.3"},
                 data={**appointment, "csrf_token": token(spammer, "/add-appointment")})
assert r.status_code == 429
# only the 10 allowed bookings were saved
assert len(db.get_appointments_for_date(today)) == 10

# ---- debug mode is off unless FLASK_DEBUG=1 ----
source = open("app.py", encoding="utf-8").read()
assert "debug=True" not in source
assert 'os.environ.get("FLASK_DEBUG") == "1"' in source

print("All rate limit tests passed.")
