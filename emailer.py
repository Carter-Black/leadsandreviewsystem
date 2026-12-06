import os
import html
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
import resend
import db


def is_dry_run():
    # dry run is the default so nothing sends by accident, set EMAIL_DRY_RUN=0 to really send
    return os.environ.get("EMAIL_DRY_RUN", "1") != "0"


def gmail_address():
    return os.environ.get("GMAIL_ADDRESS", "").strip()


def gmail_password():
    # google shows app passwords in groups like "abcd efgh ijkl mnop", the spaces don't matter
    return os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")


def using_gmail():
    # gmail is used whenever both gmail lines are filled in, otherwise it falls back to resend
    return bool(gmail_address() and gmail_password())


def sender():
    if using_gmail():
        # gmail always sends from the account you log in with, only the name shown can change
        name = os.environ.get("EMAIL_FROM_NAME") or "Leads and Reviews"
        return formataddr((name, gmail_address()))
    # onboarding@resend.dev only works for sending to your own Resend account,
    # set EMAIL_FROM to an address on a verified domain to send anywhere else
    # "or" instead of a default so an empty EMAIL_FROM= line in .env still falls back
    return os.environ.get("EMAIL_FROM") or "onboarding@resend.dev"


def recipients(value):
    # REPORT_EMAIL can be one address or a few separated by commas,
    # e.g. REPORT_EMAIL=owner@shop.com, manager@shop.com
    if isinstance(value, (list, tuple)):
        parts = value
    else:
        parts = (value or "").split(",")
    return [p.strip() for p in parts if p and p.strip()]


def clean(value):
    # escapes anything typed into the forms so it can't inject html into the email
    return html.escape("" if value is None else str(value))


def one_line(value, limit=120):
    # subjects are plain text, but a newline typed into a form could still mess up the
    # email header, so squash all whitespace to single spaces and keep it short
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def format_time(value):
    # "16:30" -> "4:30 PM", anything that isn't HH:MM is shown as is
    try:
        return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0")
    except (TypeError, ValueError):
        return value or ""


def stars(rating):
    rating = max(0, min(5, int(rating)))
    return "★" * rating + "☆" * (5 - rating)


# ---- shared layout ----

TABLE = "border='1' cellpadding='6' style='border-collapse:collapse;font-size:14px'"


def layout(title, body):
    # title must already be escaped, every email gets the same simple look
    return ("<div style='font-family:Arial,Helvetica,sans-serif;max-width:680px;color:#222'>"
            f"<h1 style='font-size:22px;margin-bottom:12px'>{title}</h1>"
            f"{body}"
            "<p style='color:#888;font-size:12px;margin-top:28px'>"
            "Sent automatically by your Leads and Review System.</p>"
            "</div>")


def make_message(recipient, subject, html_body, text_body, reply_to=None):
    # every email has an html version and a plain text version, some mail apps
    # only show the text one and spam filters like seeing both
    message = {
        "from": sender(),
        "to": recipients(recipient),
        "subject": one_line(subject),
        "html": html_body,
        "text": text_body + "\n\n-- Sent automatically by your Leads and Review System.",
    }
    if reply_to:
        message["reply_to"] = reply_to
    return message


# ---- test email ----

def build_test_email(recipient):
    sent_at = datetime.now().strftime("%Y-%m-%d %I:%M %p")
    return make_message(
        recipient,
        "Test business report",
        layout("Email is working",
               f"<p>Your report system is connected.</p><p>Sent at {sent_at}.</p>"),
        f"Email is working\n\nYour report system is connected.\nSent at {sent_at}.",
    )


# ---- weekly recap ----

def _review_section(reviews, days):
    if not reviews:
        text = f"No new reviews in the last {days} days."
        return f"<p>{text}</p>", text

    average = sum(r["rating"] for r in reviews) / len(reviews)
    word = "review" if len(reviews) == 1 else "reviews"
    summary = f"{len(reviews)} {word} in the last {days} days, average rating {average:.1f} out of 5."

    # how many of each star rating, highest first
    counts = {n: 0 for n in range(5, 0, -1)}
    for r in reviews:
        counts[r["rating"]] = counts.get(r["rating"], 0) + 1
    breakdown = ", ".join(f"{n} star: {c}" for n, c in counts.items())

    bad = [r for r in reviews if is_bad_review(r["rating"])]
    bad_line = ""
    if bad:
        bad_word = "review" if len(bad) == 1 else "reviews"
        bad_line = f"{len(bad)} bad {bad_word} (marked below) may need a reply."

    items = ""
    text_items = ""
    for r in reviews:
        flag = " <b style='color:#c0392b'>[needs attention]</b>" if is_bad_review(r["rating"]) else ""
        items += (f"<li style='margin-bottom:8px'><b>{clean(r['author'])}</b> "
                  f"{r['rating']}/5 {stars(r['rating'])} via {clean(r['source'])}{flag}<br>"
                  f"{clean(r['text'])}</li>")
        text_flag = " [needs attention]" if is_bad_review(r["rating"]) else ""
        text_items += f"- {r['author']} {r['rating']}/5 via {r['source']}{text_flag}: {r['text']}\n"

    html_part = (f"<p>{summary}</p><p style='color:#555'>{breakdown}</p>"
                 + (f"<p style='color:#c0392b'>{bad_line}</p>" if bad_line else "")
                 + f"<ul>{items}</ul>")
    text_part = f"{summary}\n{breakdown}\n" + (f"{bad_line}\n" if bad_line else "") + "\n" + text_items
    return html_part, text_part.rstrip()


def _leads_section(leads, days):
    if not leads:
        text = f"No new leads in the last {days} days."
        return f"<p>{text}</p>", text
    word = "lead" if len(leads) == 1 else "leads"
    summary = f"{len(leads)} new {word} in the last {days} days."
    rows = ""
    text_rows = ""
    for a in leads:
        rows += (f"<tr><td>{clean(a['customer_name'])}</td><td>{clean(a['service'])}</td>"
                 f"<td>{clean(a['date'])} {clean(format_time(a['time']))}</td>"
                 f"<td>{clean(a['phone'])}</td><td>{clean(a['email'])}</td></tr>")
        text_rows += (f"- {a['customer_name']}, {a['service']}, {a['date']} {format_time(a['time'])}, "
                      f"{a['phone']}, {a['email']}\n")
    html_part = (f"<p>{summary}</p><table {TABLE}>"
                 "<tr><th>Customer</th><th>Service</th><th>When</th><th>Phone</th><th>Email</th></tr>"
                 f"{rows}</table>")
    return html_part, (summary + "\n" + text_rows).rstrip()


def _upcoming_section(appointments):
    if not appointments:
        text = "No appointments coming up this week."
        return f"<p>{text}</p>", text
    rows = ""
    text_rows = ""
    for a in appointments:
        rows += (f"<tr><td>{clean(a['date'])}</td><td>{clean(format_time(a['time']))}</td>"
                 f"<td>{clean(a['customer_name'])}</td><td>{clean(a['service'])}</td></tr>")
        text_rows += f"- {a['date']} {format_time(a['time'])}: {a['customer_name']} ({a['service']})\n"
    html_part = (f"<table {TABLE}><tr><th>Date</th><th>Time</th><th>Customer</th><th>Service</th></tr>"
                 f"{rows}</table>")
    return html_part, text_rows.rstrip()


def build_weekly_recap_email(recipient, days=7):
    # uses created_at (when the review / lead was added), same as db.get_recent_reviews
    reviews = db.get_recent_reviews(days)
    leads = db.get_recent_appointments(days)
    upcoming = db.get_appointments_this_week()
    still_new = len(db.get_new_reviews())

    review_html, review_text = _review_section(reviews, days)
    leads_html, leads_text = _leads_section(leads, days)
    upcoming_html, upcoming_text = _upcoming_section(upcoming)

    pending = ""
    if still_new:
        word = "review is" if still_new == 1 else "reviews are"
        pending = f"{still_new} {word} still marked new on the dashboard."

    h2 = "style='font-size:17px;margin-top:24px'"
    body = (f"<h2 {h2}>Reviews</h2>{review_html}"
            + (f"<p><i>{pending}</i></p>" if pending else "")
            + f"<h2 {h2}>New leads</h2>{leads_html}"
            + f"<h2 {h2}>Coming up this week</h2>{upcoming_html}")

    text = ("Weekly review recap\n\nREVIEWS\n" + review_text
            + (f"\n{pending}" if pending else "")
            + "\n\nNEW LEADS\n" + leads_text
            + "\n\nCOMING UP THIS WEEK\n" + upcoming_text)

    return make_message(recipient, "Weekly review recap", layout("Weekly review recap", body), text)


# ---- daily appointments ----

def build_daily_appointments_email(recipient, target_date):
    appointments = db.get_appointments_for_date(target_date)

    if appointments:
        word = "appointment" if len(appointments) == 1 else "appointments"
        rows = ""
        text_rows = ""
        for a in appointments:
            rows += (f"<tr><td>{clean(format_time(a['time']))}</td><td>{clean(a['customer_name'])}</td>"
                     f"<td>{clean(a['service'])}</td><td>{clean(a['phone'])}</td>"
                     f"<td>{clean(a['email'])}</td><td>{clean(a['notes'])}</td></tr>")
            notes = f" Notes: {a['notes']}" if a["notes"] else ""
            text_rows += (f"- {format_time(a['time'])}: {a['customer_name']}, {a['service']}, "
                          f"{a['phone']}, {a['email']}.{notes}\n")
        body = (f"<p>{len(appointments)} {word} today.</p>"
                f"<table {TABLE}>"
                "<tr><th>Time</th><th>Customer</th><th>Service</th><th>Phone</th><th>Email</th><th>Notes</th></tr>"
                f"{rows}</table>")
        text = f"{len(appointments)} {word}.\n\n{text_rows.rstrip()}"
    else:
        body = "<p>No appointments for this day.</p>"
        text = "No appointments for this day."

    title = f"Appointments for {target_date}"
    return make_message(recipient, title, layout(clean(title), body), f"{title}\n\n{text}")


# ---- new lead alert ----

def build_new_lead_email(recipient, appointment):
    # appointment can be the submitted form or a dict with the same keys
    fields = [("Name", "customer_name"), ("Phone", "phone"), ("Email", "email"),
              ("Service", "service"), ("Date", "date"), ("Time", "time"), ("Notes", "notes")]
    rows = ""
    text_rows = ""
    for label, key in fields:
        value = appointment.get(key)
        if key == "time":
            value = format_time(value)
        rows += f"<tr><th align='left'>{label}</th><td>{clean(value)}</td></tr>"
        text_rows += f"{label}: {value or ''}\n"

    name = appointment.get("customer_name") or "unknown"
    email = (appointment.get("email") or "").strip()
    hint = "<p>Hit reply to answer the customer directly.</p>" if email else ""
    body = f"<table {TABLE}>{rows}</table>{hint}"

    return make_message(
        recipient,
        f"New lead: {name}",
        layout(f"New lead: {clean(name)}", body),
        f"New lead: {name}\n\n{text_rows.rstrip()}",
        # replying to the alert goes straight to the customer instead of back to ourselves
        reply_to=email or None,
    )


# ---- bad review alert ----

# ratings at or below this count as bad and get an alert right away
BAD_REVIEW_RATING = 2


def is_bad_review(rating):
    return rating <= BAD_REVIEW_RATING


def build_bad_review_email(recipient, author, rating, source, text):
    body = (f"<p><b>{clean(author)}</b> left a {rating}/5 {stars(rating)} review via {clean(source)}:</p>"
            f"<blockquote style='border-left:4px solid #c0392b;margin:0;padding:8px 12px;background:#fdf2f2'>"
            f"{clean(text)}</blockquote>"
            "<p>You may want to reply soon.</p>")
    plain = (f"Bad review alert\n\n{author} left a {rating}/5 review via {source}:\n\n"
             f"\"{text}\"\n\nYou may want to reply soon.")
    return make_message(recipient, f"Bad review alert: {rating}/5 from {author}",
                        layout("Bad review alert", body), plain)


# ---- sending ----

def send_email(message):
    if is_dry_run():
        # print the readable text version instead of a wall of html
        print("DRY RUN, email not sent")
        print("  from:   ", message["from"])
        print("  to:     ", ", ".join(message["to"]) or "(REPORT_EMAIL is not set)")
        if message.get("reply_to"):
            print("  reply to:", message["reply_to"])
        print("  subject:", message["subject"])
        print("  " + message["text"].replace("\n", "\n  "))
        print()
        return message

    if not message["to"]:
        raise ValueError("REPORT_EMAIL is not set")

    if using_gmail():
        return send_with_gmail(message)

    # key is read here instead of at import so the app can start without it
    if not os.environ.get("RESEND_API_KEY"):
        raise ValueError("No email account is set up, add GMAIL_ADDRESS and GMAIL_APP_PASSWORD "
                         "(or RESEND_API_KEY) to .env")
    resend.api_key = os.environ["RESEND_API_KEY"]
    return resend.Emails.send(message)


def send_with_gmail(message):
    # turns our message dict into a real email with both the text and html versions
    email = EmailMessage()
    email["From"] = message["from"]
    email["To"] = ", ".join(message["to"])
    email["Subject"] = message["subject"]
    if message.get("reply_to"):
        email["Reply-To"] = message["reply_to"]
    email.set_content(message["text"])
    email.add_alternative(message["html"], subtype="html")

    try:
        try:
            # port 465 is gmail's encrypted connection, the timeout stops a page hanging forever
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(),
                                  timeout=20) as server:
                server.login(gmail_address(), gmail_password())
                server.send_message(email)
        except smtplib.SMTPAuthenticationError:
            raise
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError) as first_error:
            # some networks and antivirus programs block 465, so try gmail's other port.
            # 587 starts plain and switches to encryption before logging in
            print(f"Gmail port 465 failed ({first_error}), trying port 587")
            with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(gmail_address(), gmail_password())
                server.send_message(email)
    except smtplib.SMTPAuthenticationError:
        # most common setup mistake, so say exactly what to fix
        raise ValueError("Gmail rejected the login. GMAIL_APP_PASSWORD has to be an app password "
                         "from myaccount.google.com/apppasswords, not the normal Gmail password")
    except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError) as e:
        raise ValueError(f"Couldn't connect to Gmail on port 465 or 587 ({e}). Something on this "
                         "network or computer is blocking email, like antivirus email scanning, "
                         "a firewall, or school wifi")
    return {"provider": "gmail", "to": message["to"], "subject": message["subject"]}


def send_test_email(recipient):
    return send_email(build_test_email(recipient))


def send_weekly_recap(recipient, days=7):
    return send_email(build_weekly_recap_email(recipient, days))


def send_daily_appointments(recipient, target_date):
    return send_email(build_daily_appointments_email(recipient, target_date))


def send_new_lead_alert(recipient, appointment):
    return send_email(build_new_lead_email(recipient, appointment))


def send_bad_review_alert(recipient, author, rating, source, text):
    return send_email(build_bad_review_email(recipient, author, rating, source, text))