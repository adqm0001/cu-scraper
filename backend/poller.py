import smtplib
from dotenv import load_dotenv
import os
from email_templates import build_grade_email_html, create_email_message
from db import get_users, check_changes, update_grades, update_last_checked, get_due_emails, mark_email_sent, mark_email_retry, mark_email_failed
from cu_scraper import GradesOnHold, info
from tokens import FRONTEND_URL, unsubscribe_url
import asyncio
import httpx
load_dotenv()

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
SMTP_TIMEOUT_SECONDS = 20
EMAIL_RETRY_DELAYS = [60, 300, 900, 3600, 10800]
OUTBOX_INTERVAL_SECONDS = 60


def build_welcome_email(username: str) -> tuple[str, str]:
    subject = "CU Scraper - Welcome Message"
    body = f"""Dear {username},

Thank you for subscribing to automatic grade updates on the CU Scraper Website.
You will now be notified whenever one of your grades update on the Carleton Central Website."""
    return subject, body


def build_grade_change_email(changes: dict, unsubscribe_link: str | None = None) -> tuple[str, str]:
    subject = "CU Scraper - Grade Update"
    header = "The following grades have been updated:\n"
    lines = []
    for term in changes:
        lines.append(f"Term: {term}")
        for course in changes[term]:
            lines.append(f"- {course['subject']} {course['course']}: {course['finalgrade']}")
    body = header + "\n".join(lines)
    if unsubscribe_link:
        body += f"\n\nDon't want these emails anymore? Unsubscribe from grade updates:\n{unsubscribe_link}"
    return subject, body


def build_grade_change_notification(changes: dict, unsubscribe_link: str | None = None, username: str | None = None) -> tuple[str, str, str]:
    subject, text = build_grade_change_email(changes, unsubscribe_link)
    text += f"\n\nOpen your dashboard: {FRONTEND_URL}/app/dashboard\nChange notification email: {FRONTEND_URL}/app/profile"
    html = build_grade_email_html(changes, FRONTEND_URL, unsubscribe_link, username)
    return subject, text, html


def build_email_changed_old_email(username: str) -> tuple[str, str]:
    subject = "CU Scraper - Notification Email Changed"
    body = f"""Dear {username},

Your grade notification email has been updated. You will no longer receive grade updates at this address.

If you did not make this change, please contact us immediately."""
    return subject, body


def build_email_changed_new_email(username: str) -> tuple[str, str]:
    subject = "CU Scraper - You're now subscribed"
    body = f"""Dear {username},

This email has been set as the new destination for your CU Scraper grade notifications.

You will now receive an email at this address whenever one of your grades updates on the Carleton Central Website."""
    return subject, body


def build_goodbye_email(username: str) -> tuple[str, str]:
    subject = "CU Scraper - Account Deleted"
    body = f"""Dear {username},

Your CU Scraper account has been successfully deleted. You will no longer receive grade update notifications."""
    return subject, body


def send_email(to: str, subject: str, body: str, html: str | None = None) -> None:
    sender = os.getenv("GOOGLE_EMAIL")
    password = os.getenv("GOOGLE_PASSWORD")
    assert sender and password, "email credentials not found in .env"

    msg = create_email_message(to, sender, subject, body, html)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=SMTP_TIMEOUT_SECONDS) as smtp_server:
        smtp_server.login(sender, password)
        smtp_server.sendmail(sender, to, msg.as_string())


def send_welcome_email(email, username):
    subject, body = build_welcome_email(username)
    send_email(email, subject, body)
    print("Welcome message sent!")



def send_email_changed_old(old_email, username):
    subject, body = build_email_changed_old_email(username)
    send_email(old_email, subject, body)
    print("Email changed notification sent to old email!")


def send_email_changed_new(new_email, username):
    subject, body = build_email_changed_new_email(username)
    send_email(new_email, subject, body)
    print("Subscription email sent to new email!")


def send_goodbye_email(email, username):
    subject, body = build_goodbye_email(username)
    send_email(email, subject, body)
    print("Goodbye email sent!")


async def scrape_user(user, sem):
    user_id = user["user_id"]
    username = user["username"]
    password = user["password"]
    email = user["email"]
    async with sem:
        try:
            result = await info(username, password)
        except GradesOnHold:
            print(f"skipping {username}: grades hidden by a hold on their carleton record", flush=True)
            return
        if result is None:
            raise RuntimeError("login failed")
        _,_,_,_, fresh_courses,_ = result
    changes = await check_changes(user_id, fresh_courses)
    if changes:
        await update_grades(user_id, changes, notification=(email, *build_grade_change_notification(changes, unsubscribe_url(user_id), username)))
    await update_last_checked(user_id)

def retry_delay(attempts_before_failure: int) -> int | None:
    if attempts_before_failure < len(EMAIL_RETRY_DELAYS):
        return EMAIL_RETRY_DELAYS[attempts_before_failure]
    return None

async def alert_discord(text: str) -> None:
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        async with httpx.AsyncClient() as client:
            await client.post(DISCORD_WEBHOOK_URL, json={"content": text})
    except Exception as e:
        print(f"failed to send discord alert: {e!r}")

async def deliver_pending_emails() -> None:
    for email in await get_due_emails():
        try:
            await asyncio.to_thread(send_email, email["recipient"], email["subject"], email["body"], email["html"])
        except Exception as e:
            error = type(e).__name__
            delay = retry_delay(email["attempts"])
            if delay is None:
                await mark_email_failed(email["id"], error)
                await alert_discord(f"email {email['id']} for user {email['user_id']} gave up after {email['attempts'] + 1} attempts: {error}")
            else:
                await mark_email_retry(email["id"], delay, error)
        else:
            await mark_email_sent(email["id"])

async def outbox_loop() -> None:
    while True:
        try:
            await deliver_pending_emails()
        except Exception as e:
            print(f"outbox delivery failed: {e!r}")
        await asyncio.sleep(OUTBOX_INTERVAL_SECONDS)

sem = asyncio.Semaphore(3)
async def poll():
    while True:
        failed = []
        users = await get_users()
        results = await asyncio.gather(*[scrape_user(user, sem) for user in users], return_exceptions=True)
        for user, result in zip(users, results):
            if isinstance(result, Exception):
                failed.append(user)
        if failed:
            results = await asyncio.gather(*[scrape_user(user, sem) for user in failed], return_exceptions=True)
            for user, r in zip(failed, results):
                if isinstance(r, Exception):
                    await alert_discord(f"{user['username']}: {type(r).__name__}")
                    print(f"scrape failed for {user['username']}: {r!r}")


        await asyncio.sleep(1800)

async def main():
    await asyncio.gather(poll(), outbox_loop())

if __name__ == "__main__":
    asyncio.run(main())
