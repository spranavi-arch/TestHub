"""Email over SMTP: Mailpit locally (http://localhost:8025), any SMTP relay or
SendGrid SMTP when deployed. Moves to the background worker in Phase 2."""

from email.message import EmailMessage

import aiosmtplib

from app.config import settings


async def send_email(to: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype="html")

    await aiosmtplib.send(
        message,
        hostname=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_username or None,  # blank in .env = no login (Mailpit)
        password=settings.smtp_password or None,
        start_tls=settings.smtp_starttls,
        timeout=10,
    )
