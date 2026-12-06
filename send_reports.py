import os
import sys
from datetime import datetime
from dotenv import load_dotenv
import db
from emailer import send_weekly_recap, send_daily_appointments, send_test_email, is_dry_run

# run this from Windows Task Scheduler (or cron) so the reports go out on their own:
#   python send_reports.py daily    -> today's appointments
#   python send_reports.py weekly   -> reviews and leads from the last 7 days
#   python send_reports.py test     -> a short test email to check the setup

# the scheduler may start us from another folder, so work from this file's folder
# so .env and data/app.db are found
os.chdir(os.path.dirname(os.path.abspath(__file__)))
load_dotenv()
db.init_db()


def main():
    report = sys.argv[1] if len(sys.argv) > 1 else ""
    recipient = os.environ.get("REPORT_EMAIL", "")

    reports = {
        "daily": lambda: send_daily_appointments(recipient, datetime.now().date().isoformat()),
        "weekly": lambda: send_weekly_recap(recipient),
        "test": lambda: send_test_email(recipient),
    }
    if report not in reports:
        print("usage: python send_reports.py daily|weekly|test")
        sys.exit(1)

    try:
        reports[report]()
    except Exception as e:
        # non-zero exit code so Task Scheduler shows the run as failed
        print(f"{report} report failed: {e}")
        sys.exit(1)

    if is_dry_run():
        print(f"{report} report done (dry run, nothing was sent)")
    else:
        print(f"{report} report sent to {recipient}")


if __name__ == "__main__":
    main()