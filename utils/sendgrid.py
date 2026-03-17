import os
import sendgrid
import logging
from sendgrid.helpers.mail import Mail, Email, Content
from sendgrid import SendGridAPIClient
from config.config import settings
from jinja2 import Template

logger = logging.getLogger(__name__)

# SendGrid setup
SENDGRID_API_KEY = settings.SG_API_KEY
SENDGRID_SENDER_MAIL = settings.SENDGRID_SENDER_MAIL
SECRET_KEY = settings.JWT_SECRET_KEY

def send_mail(email: str, subject: str, content: str, otp=None, button_text=None, button_url=None, otp_expires=None):
    with open('utils/mailTemplate.html', 'r') as file:
        html_content = file.read()
    
    template = Template(html_content)
    rendered_html = template.render(
        subject=subject,
        message=content,
        otp=otp,
        button_text=button_text,
        button_url=button_url,
        otp_expires=otp_expires
    )
    try:
        message = Mail(
            from_email=SENDGRID_SENDER_MAIL,
            to_emails=email,
            subject=subject,
            html_content=Content('text/html', rendered_html)
        )
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        sg.send(message)
        return True
    except Exception as e:
        logger.error(f"Error sending email: {e}")
        return False