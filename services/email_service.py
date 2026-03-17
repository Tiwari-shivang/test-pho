import os
import sendgrid
import logging
from sendgrid.helpers.mail import Mail, Email, Content, Cc, To
from sendgrid import SendGridAPIClient
from config.config import settings
from jinja2 import Template
from typing import List

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

# SendGrid setup
SENDGRID_API_KEY = settings.SG_API_KEY
SENDGRID_SENDER_MAIL = settings.SENDGRID_SENDER_MAIL
SECRET_KEY = settings.JWT_SECRET_KEY

def sendgrid_send_mail(email: str, subject: str, content: str, cc_emails: List[str] = None):
    try:
        message = Mail(
            from_email=SENDGRID_SENDER_MAIL,
            to_emails=email,
            subject=subject,
            html_content=Content('text/html', content)
        )
        if cc_emails:
            message.cc = cc_emails
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        sg.send(message)
        return True
    except Exception as e:
        logger.error(f"Error sending email: {e}")
        return False

def send_email_via_smtp(
    email: str,
    subject: str,
    content: str,
    cc_emails: List[str] = None,
    html: bool = True,
    smtp_host: str = "",
    smtp_port: int = 587,
    smtp_user: str = "",
    smtp_pass: str = "",
    sender_name: str = "",
    sender_email: str = ""
) -> bool:
    try:
        # Build MIME message
        msg = MIMEMultipart()
        msg["From"] = f"{sender_name} <{sender_email}>"
        msg["To"] = email
        msg["Subject"] = subject
        if cc_emails:
            msg["Cc"] = ", ".join(cc_emails)

        mime_type = "html" if html else "plain"
        msg.attach(MIMEText(content, mime_type))

        # Connect and authenticate with SMTP
        server = smtplib.SMTP(smtp_host, smtp_port)
        server.ehlo()
        server.starttls()  # Use TLS for encryption
        server.login(smtp_user, smtp_pass)

        # Prepare recipient list
        recipients = [email] + (cc_emails or [])
        server.sendmail(smtp_user, recipients, msg.as_string())
        server.quit()
        return True

    except Exception as e:
        logger.error(f"Error sending SMTP mail: {e}")
        return False