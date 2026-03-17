from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum
import uuid

class CalendarType(str, Enum):
    GOOGLE = "google"
    OUTLOOK = "outlook"
    APPLE = "apple"
    OTHER = "other"

class CalendarStatus(str, Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    PENDING = "pending"
    ERROR = "error"

class Calendar(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    company_id: str
    email: str
    type: CalendarType
    status: CalendarStatus = CalendarStatus.PENDING
    calendar_account_id: str
    provider_id: Optional[str] = None  # Calendar ID from the provider (e.g., Google Calendar ID)
    name: Optional[str] = None
    description: Optional[str] = None
    timezone: str = "America/Toronto"
    is_primary: bool = False
    is_active: bool = True
    last_sync: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }

class CalendarList(BaseModel):
    id: str
    name: str
    type: CalendarType
    status: CalendarStatus
    provider_id: str
    email: str
    company_id: str
    created_at: datetime
    updated_at: datetime

class UpdateCalendar(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class ConnectedCalendarAccount(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: str
    access_token: str
    refresh_token: str
    expiry: Optional[datetime] = None
    provider: CalendarType
    company_id: str

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat() if v else None
        }
