"""
tools/email_tool.py — Agno Toolkit that sends email via Gmail SMTP.

Uses STARTTLS on port 587. Credentials must be provided via environment
variables. An App Password (not the account password) is required.
tenacity retries up to 3 times with a fixed 5-second wait.
"""
from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from tenacity import retry, stop_after_attempt, wait_fixed

from agno.tools import Toolkit

logger = logging.getLogger(__name__)

_SMTP_HOST = "smtp.gmail.com"
_SMTP_PORT = 587


class EmailTool(Toolkit):
    """Sends plain-text email via Gmail SMTP using STARTTLS."""

    name: str = "email_sender"
    description: str = "Sends an email with the provided subject and body"

    def __init__(self) -> None:
        super().__init__(name=self.name)
        self.register(self.run)

    def run(self, subject: str, body: str) -> str:
        """Send an email to the configured Gmail address.

        Args:
            subject: Email subject line.
            body: Plain-text email body.

        Returns:
            'sent' on success.

        Raises:
            EnvironmentError: If GMAIL_USER or GMAIL_APP_PASSWORD are not set.
            smtplib.SMTPException: If delivery fails after all retries.
        """
        sender = os.environ.get("GMAIL_USER", "")
        app_password = os.environ.get("GMAIL_APP_PASSWORD", "")
        if not sender or not app_password:
            raise EnvironmentError(
                "GMAIL_USER and GMAIL_APP_PASSWORD must be set in your .env file."
            )

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = sender
        msg.attach(MIMEText(body, "plain", "utf-8"))

        self._send(sender, app_password, msg)
        logger.info("Email sent successfully: %s", subject)
        return "sent"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(5),
        reraise=True,
    )
    def _send(self, sender: str, app_password: str, msg: MIMEMultipart) -> None:
        with smtplib.SMTP(_SMTP_HOST, _SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender, app_password)
            server.sendmail(sender, sender, msg.as_string())
