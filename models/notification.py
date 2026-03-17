from pydantic import BaseModel, field_validator
from typing import List, Optional, Literal
from enum import Enum


# class EmailProviderType(str, Enum):
#     SMTP = "smtp"
#     SENDGRID = "sendgrid"

# class EmailSMTPSettings(BaseModel):
#     provider: Literal[EmailProviderType.SMTP]
#     host: str
#     port: int
#     username: str
#     password: str
#     from_email: str

# class EmailSendGridSettings(BaseModel):
#     provider: Literal[EmailProviderType.SENDGRID]
#     api_key: str
#     sender_email: str

# class EmailSettings(BaseModel):
#     settings: EmailSMTPSettings | EmailSendGridSettings

#     @field_validator('settings')
#     def validate_one_provider(cls, v, values):
#         settings = values.get('settings')
#         if isinstance(settings, EmailSMTPSettings) == isinstance(settings, EmailSendGridSettings):  # If both are None or both have values
#             raise ValueError('Exactly one email provider (SMTP or SendGrid) must be configured')
#         return v

class Notification(BaseModel):
    id: Optional[str] = None
    name: str
    is_user_group: bool
    email_notification: bool
    email_subject: Optional[str] = ""
    email_cc: Optional[List[str]] = None
    sms_notification: bool
    email_template: Optional[str] = ""
    sms_template: Optional[str] = ""
    email: Optional[str] = None
    phone_number: Optional[str] = None

class NotificationGroup(BaseModel):
    id: Optional[str] = None
    notification_groups: List[Notification]