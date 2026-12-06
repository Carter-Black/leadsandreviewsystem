import os
from datetime import datetime, timedelta

# dry run mode so this test never sends a real email or needs an API key
os.environ["EMAIL_DRY_RUN"] = "1"
# start with no gmail account so the resend defaults below are what get tested
os.environ.pop("GMAIL_ADDRESS", None)
os.environ.pop("GMAIL_APP_PASSWORD", None)

import db
import emailer

assert emailer.is_dry_run()

# test email
message = emailer.send_test_email("someone@example.com")
assert message["to"] == ["someone@example.com"]
assert message["subject"] == "Test business report"
assert "Email is working" in message["html"]

# using a throwaway test db so you don't pollute real data
db.DB_PATH = "data/test_emailer.db"
if os.path.exists(db.DB_PATH):
    os.remove(db.DB_PATH)
db.init_db()

today = datetime.now().date()
today_str = today.isoformat()
tomorrow_str = (today + timedelta(days=1)).isoformat()

# weekly recap with no reviews yet
recap = emailer.build_weekly_recap_email("owner@example.com")
assert "No new reviews" in recap["html"]

# weekly recap with reviews, one has html in it to check it gets escaped
db.add_review("Jane Doe", 5, "Google", "Great service!", today_str)
db.add_review("Sam Lee", 3, "Yelp", "<script>alert(1)</script>", today_str)
recap = emailer.build_weekly_recap_email("owner@example.com")
assert recap["to"] == ["owner@example.com"]
assert recap["subject"] == "Weekly review recap"
assert "2 reviews" in recap["html"]
assert "average rating 4.0" in recap["html"]
assert "Jane Doe" in recap["html"]
assert "<script>" not in recap["html"]
assert "&lt;script&gt;" in recap["html"]

# daily appointments, one today and one tomorrow
assert "No appointments" in emailer.build_daily_appointments_email("owner@example.com", today_str)["html"]
db.add_appointment("John Smith", "949-555-1234", "john@example.com",
                    "Haircut", today_str, "4:00", "Wants a quote")
db.add_appointment("Mary Jones", "949-555-9999", "mary@example.com",
                    "Color", tomorrow_str, "10:00", "")
daily = emailer.build_daily_appointments_email("owner@example.com", today_str)
assert daily["subject"] == "Appointments for " + today_str
assert "John Smith" in daily["html"]
assert "949-555-1234" in daily["html"]
assert "Mary Jones" not in daily["html"]

# the send functions should hand back the message without sending in dry run
assert emailer.send_weekly_recap("owner@example.com")["subject"] == "Weekly review recap"
assert emailer.send_daily_appointments("owner@example.com", today_str)["to"] == ["owner@example.com"]

# sender defaults to the resend test address, EMAIL_FROM overrides it
os.environ.pop("EMAIL_FROM", None)
assert emailer.build_test_email("a@example.com")["from"] == "onboarding@resend.dev"
os.environ["EMAIL_FROM"] = "reports@mybusiness.com"
assert emailer.build_test_email("a@example.com")["from"] == "reports@mybusiness.com"
del os.environ["EMAIL_FROM"]

# new lead alert, built from the same keys the appointment form sends
lead = {"customer_name": "John Smith", "phone": "949-555-1234", "email": "john@example.com",
        "service": "Haircut", "date": today_str, "time": "4:00", "notes": "<b>call me</b>"}
alert = emailer.send_new_lead_alert("owner@example.com", lead)
assert alert["to"] == ["owner@example.com"]
assert alert["subject"] == "New lead: John Smith"
assert "949-555-1234" in alert["html"]
assert "Haircut" in alert["html"]
assert "<b>call me</b>" not in alert["html"]
assert "&lt;b&gt;call me&lt;/b&gt;" in alert["html"]

# notes is optional on the form, a missing one shouldn't break the email
del lead["notes"]
assert "John Smith" in emailer.build_new_lead_email("owner@example.com", lead)["html"]

# bad review alert only for ratings of 2 or less
assert emailer.is_bad_review(1)
assert emailer.is_bad_review(2)
assert not emailer.is_bad_review(3)
bad = emailer.send_bad_review_alert("owner@example.com", "Sam Lee", 1, "Yelp", "<i>awful</i>")
assert bad["to"] == ["owner@example.com"]
assert bad["subject"] == "Bad review alert: 1/5 from Sam Lee"
assert "Yelp" in bad["html"]
assert "<i>awful</i>" not in bad["html"]

assert "Sam Lee" in bad["text"] and "1/5" in bad["text"]

# every email has a plain text version too
for message in [emailer.build_test_email("a@example.com"),
                emailer.build_weekly_recap_email("a@example.com"),
                emailer.build_daily_appointments_email("a@example.com", today_str),
                emailer.build_new_lead_email("a@example.com", lead), bad]:
    assert message["text"].strip(), message["subject"]

# REPORT_EMAIL can hold several addresses separated by commas
assert emailer.build_test_email("a@example.com, b@example.com")["to"] == ["a@example.com", "b@example.com"]
assert emailer.build_test_email("")["to"] == []

# replying to a lead alert goes to the customer
assert emailer.build_new_lead_email("owner@example.com", lead)["reply_to"] == "john@example.com"
assert "reply_to" not in emailer.build_new_lead_email("owner@example.com", {**lead, "email": ""})

# a newline typed into a name can't break the subject line
alert = emailer.build_bad_review_email("owner@example.com", "Sam\nBcc: x@evil.com", 1, "Yelp", "bad")
assert "\n" not in alert["subject"] and "\r" not in alert["subject"]

# times are shown the friendly way
assert emailer.format_time("16:30") == "4:30 PM"
assert emailer.format_time("09:05") == "9:05 AM"
assert emailer.format_time("whenever") == "whenever"

# weekly recap now covers bad reviews, new leads and the week ahead
db.add_review("Pat Kim", 1, "Google", "Waited an hour", today_str)
recap = emailer.build_weekly_recap_email("owner@example.com")
assert "3 reviews" in recap["html"]
assert "1 bad review" in recap["html"] and "needs attention" in recap["html"]
assert "2 new leads" in recap["html"]
assert "Mary Jones" in recap["html"]
assert "still marked new" in recap["html"]
assert "NEW LEADS" in recap["text"] and "Pat Kim" in recap["text"]

# with dry run off, a missing REPORT_EMAIL is an error, checked before any key is used
saved_key = os.environ.pop("RESEND_API_KEY", None)
os.environ["EMAIL_DRY_RUN"] = "0"
try:
    emailer.send_test_email("")
    assert False, "should have raised"
except ValueError as e:
    assert "REPORT_EMAIL" in str(e)
try:
    emailer.send_test_email("owner@example.com")
    assert False, "should have raised"
except ValueError as e:
    assert "RESEND_API_KEY" in str(e)
os.environ["EMAIL_DRY_RUN"] = "1"
if saved_key:
    os.environ["RESEND_API_KEY"] = saved_key

# ---- gmail ----
os.environ["GMAIL_ADDRESS"] = "leadsandreviewssite@gmail.com"
os.environ["GMAIL_APP_PASSWORD"] = "abcd efgh ijkl mnop"
assert emailer.using_gmail()
assert emailer.sender() == "Leads and Reviews <leadsandreviewssite@gmail.com>"
os.environ["EMAIL_FROM_NAME"] = "Sunset Barbershop"
assert emailer.sender() == "Sunset Barbershop <leadsandreviewssite@gmail.com>"
del os.environ["EMAIL_FROM_NAME"]

# a fake gmail server records what would have been sent, so nothing leaves this computer
sent = {}


class FakeGmail:
    def __init__(self, host, port, context=None, timeout=None):
        sent["server"] = (host, port)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        sent["login"] = (user, password)

    def send_message(self, email):
        sent["email"] = email


real_smtp = emailer.smtplib.SMTP_SSL
emailer.smtplib.SMTP_SSL = FakeGmail
os.environ["EMAIL_DRY_RUN"] = "0"
try:
    emailer.send_new_lead_alert("owner@example.com, boss@example.com", lead)
finally:
    os.environ["EMAIL_DRY_RUN"] = "1"
    emailer.smtplib.SMTP_SSL = real_smtp
assert sent["server"] == ("smtp.gmail.com", 465)
# spaces from the way google shows the password are removed
assert sent["login"] == ("leadsandreviewssite@gmail.com", "abcdefghijklmnop")
email = sent["email"]
assert email["To"] == "owner@example.com, boss@example.com"
assert email["Subject"] == "New lead: John Smith"
assert email["Reply-To"] == "john@example.com"
assert "leadsandreviewssite@gmail.com" in email["From"]
# both the plain text and html versions are in the email
assert email.get_body(("plain",)) is not None and email.get_body(("html",)) is not None

# a wrong password gives a message that says how to fix it
class BadLogin(FakeGmail):
    def login(self, user, password):
        raise emailer.smtplib.SMTPAuthenticationError(535, b"bad")


emailer.smtplib.SMTP_SSL = BadLogin
os.environ["EMAIL_DRY_RUN"] = "0"
try:
    emailer.send_test_email("owner@example.com")
    assert False, "should have raised"
except ValueError as e:
    assert "app password" in str(e)
finally:
    os.environ["EMAIL_DRY_RUN"] = "1"
    emailer.smtplib.SMTP_SSL = real_smtp
# if port 465 is blocked it tries 587 instead
class Blocked465(FakeGmail):
    def __init__(self, *args, **kwargs):
        raise emailer.smtplib.SMTPServerDisconnected("Connection unexpectedly closed")


class Fake587(FakeGmail):
    def starttls(self, context=None):
        sent["starttls"] = True


real_smtp_plain = emailer.smtplib.SMTP
emailer.smtplib.SMTP_SSL = Blocked465
emailer.smtplib.SMTP = Fake587
sent.clear()
os.environ["EMAIL_DRY_RUN"] = "0"
try:
    emailer.send_test_email("owner@example.com")
finally:
    os.environ["EMAIL_DRY_RUN"] = "1"
assert sent["server"] == ("smtp.gmail.com", 587) and sent["starttls"]
assert sent["email"]["Subject"] == "Test business report"

# both ports blocked gives a message that explains it
class Blocked587(Fake587):
    def __init__(self, *args, **kwargs):
        raise ConnectionRefusedError("refused")


emailer.smtplib.SMTP = Blocked587
os.environ["EMAIL_DRY_RUN"] = "0"
try:
    emailer.send_test_email("owner@example.com")
    assert False, "should have raised"
except ValueError as e:
    assert "port 465 or 587" in str(e)
finally:
    os.environ["EMAIL_DRY_RUN"] = "1"
    emailer.smtplib.SMTP_SSL = real_smtp
    emailer.smtplib.SMTP = real_smtp_plain

del os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"]

print("All emailer.py tests passed. No email was sent.")