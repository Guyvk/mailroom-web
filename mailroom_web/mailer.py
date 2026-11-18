"""Outgoing mail for sign-in links. A tiny interface, two backends."""

import logging
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger("mailroom_web.mail")


class Mailer:
    def send(self, to: str, subject: str, body: str, headers: dict | None = None) -> None:
        raise NotImplementedError


class ConsoleMailer(Mailer):
    """Dev: print the message to the server log instead of sending it."""

    def send(self, to, subject, body, headers=None):
        log.warning("DEV MAIL (not sent) to=%s subject=%s\n%s", to, subject, body)


class MemoryMailer(Mailer):
    """Tests: keep what would have been sent."""

    def __init__(self):
        self.outbox = []

    def send(self, to, subject, body, headers=None):
        self.outbox.append({"to": to, "subject": subject, "body": body,
                            "headers": dict(headers or {})})


class SmtpMailer(Mailer):
    """Production backend: STARTTLS on 587 (or SSL on 465), then login and send."""

    def __init__(self, settings):
        self.s = settings

    def send(self, to, subject, body, headers=None):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.s.mail_from, to, subject
        for k, v in (headers or {}).items():
            msg[k] = v
        msg.set_content(body)
        if not self.s.mail_smtp_host:
            raise RuntimeError("MAIL_SMTP_HOST is not set: no mail server to send through")
        ctx = ssl.create_default_context()
        if self.s.mail_smtp_port == 465:
            smtp = smtplib.SMTP_SSL(self.s.mail_smtp_host, 465, context=ctx, timeout=30)
        else:
            smtp = smtplib.SMTP(self.s.mail_smtp_host, self.s.mail_smtp_port, timeout=30)
        with smtp:
            if self.s.mail_smtp_port != 465:
                smtp.starttls(context=ctx)
            if self.s.mail_smtp_user:
                smtp.login(self.s.mail_smtp_user, self.s.mail_smtp_password)
            smtp.send_message(msg)


def make_mailer(settings) -> Mailer:
    if settings.mail_backend == "smtp":
        return SmtpMailer(settings)
    return ConsoleMailer()
