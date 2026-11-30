# Leads and Review System

CPSC 362 project, Team 2 (Carter, Zack, Rolando).

Flask site for a small business to keep track of reviews and appointment requests (leads). It can email the owner a weekly review recap, the day's appointments, and alerts when a new lead comes in or someone leaves a bad review. Reviews are typed in by hand since we didn't use a real review API. The appointment page is public so customers don't need to log in, everything else needs the admin login.

## Setup

Only have to do this once.

1. Install the packages:
   ```
   py -m pip install -r requirements.txt
   ```
2. Make a `data` folder in the project if there isn't one (git doesn't save empty folders). The database goes in there.
3. Copy `.env.example` and rename the copy to `.env`.
4. Run this and pick an admin username and password:
   ```
   py make_admin.py
   ```
   It prints 3 lines, paste them over the matching empty lines in `.env`. Keep the quotes around the hash.

Don't commit `.env`, it has your password hash in it.

## Running it

```
py app.py
```

Then go to http://127.0.0.1:5000 and log in. Ctrl+C to stop it. Next time just run `py app.py` again.

## Emails

Emails are in dry run by default so nothing actually sends, it just prints the email in the terminal. To send for real put these in `.env` and restart:

```
RESEND_API_KEY=your key from resend.com
REPORT_EMAIL=the email you signed up to resend with
EMAIL_DRY_RUN=0
```

Resend's free test sender only sends to the email that owns the account, which is fine since the reports only go to the owner anyway. The Report Settings page shows what's set right now.

`send_reports.py` sends the reports without opening the site, you can run it from Task Scheduler:

```
py send_reports.py daily
py send_reports.py weekly
```

## Tests

None of these send real emails and they use their own test databases.

```
py test_db.py
py test_emailer.py
py test_auth.py
py test_rate_limit.py
py test_forms.py
```

## Problems we ran into

- `No module named ...` - run the pip install again
- "No admin account is set up yet" - redo step 4 of setup
- `unable to open database file` - you're missing the `data` folder
- `no such column` - your database is old, delete `data/app.db` and run it again (this deletes what was in it)
- page says request blocked - the page was open too long, just reload it
