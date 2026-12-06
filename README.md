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

Emails are in dry run by default so nothing actually sends, it just prints the email in the terminal.

Real emails are sent from the project Gmail, leadsandreviewssite@gmail.com. Teammates: ask Zack for your own app password (sent privately, never put it in the repo), then skip to the `.env` part below. You don't need it for coding or running the tests, dry run works without it.

Gmail won't let apps log in with the normal password, so it needs an app password (only has to be made once):

1. Log in to leadsandreviewssite@gmail.com
2. Turn on 2-Step Verification at https://myaccount.google.com/security (app passwords don't show up until this is on)
3. Go to https://myaccount.google.com/apppasswords, name it something like "leads site" and create it
4. Copy the 16 letter password it shows, it's only shown once

Then put these in `.env` and restart:

```
GMAIL_ADDRESS=leadsandreviewssite@gmail.com
GMAIL_APP_PASSWORD=the 16 letter app password
REPORT_EMAIL=where the reports should go
EMAIL_DRY_RUN=0
```

`REPORT_EMAIL` can be any address, or a few separated by commas. `EMAIL_FROM_NAME` changes the name the email shows as coming from. Never commit the app password, it's a full login to the Gmail. If it ever leaks, delete it on the app passwords page and make a new one.

If the Gmail lines are empty the app falls back to Resend (`RESEND_API_KEY`), which only sends to the email that owns the Resend account.

What gets sent:

- **Weekly recap** - reviews from the last 7 days (average, star breakdown, bad ones flagged), new leads from the last 7 days, and the appointments coming up this week
- **Daily appointments** - today's appointments with contact info and notes
- **New lead alert** - sent when someone books on the public form. Replying to it emails the customer
- **Bad review alert** - sent when a review of 2 stars or less is added

Every email has an html and a plain text version. In dry run the text version is what gets printed.

`send_reports.py` sends the reports without opening the site, you can run it from Task Scheduler:

```
py send_reports.py daily
py send_reports.py weekly
py send_reports.py test
```

If a send fails it prints why and exits with code 1, so Task Scheduler shows the run as failed.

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
- "Gmail rejected the login" - `GMAIL_APP_PASSWORD` has to be the app password from setup, not the normal Gmail password