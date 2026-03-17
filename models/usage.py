from datetime import datetime, timezone
from pydantic import BaseModel, Field
from enum import Enum
from typing import Dict, Any, List, Optional

class UsageType(str, Enum):
    MINUTE = "minute"
    SMS = "sms"
    EMAIL = "email"

class EmailUsage(BaseModel):
    from_email: str
    to_email: str
    subject: str
    body: str
    cc_emails: Optional[List[str]] = None
    bcc_emails: Optional[List[str]] = None

class SMSUsage(BaseModel):
    from_number: str
    to_number: str
    body: str

class PhoneNumberUsage(BaseModel):
    called_from: str
    called_to: str
    duration: float

class Usage(BaseModel):
    id: str
    company_id: str
    subscription_id: str
    unit_used: float
    type: UsageType
    usage_details: Optional[Dict[str, Any]] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
