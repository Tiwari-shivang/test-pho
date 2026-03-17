from pydantic import BaseModel, Field
from datetime import datetime

class SMTPSettings(BaseModel):
    id: str
    company_id: str
    is_enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_pass: str
    sender_name: str
    sender_email: str
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)