"""Email over SMTP: Mailpit locally (http://localhost:8025), any SMTP relay or
Azure Communication Services SMTP later. Moves to the background worker in Phase 2."""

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
        username=settings.smtp_username,
        password=settings.smtp_password,
        start_tls=settings.smtp_starttls,
        timeout=10,
    )
