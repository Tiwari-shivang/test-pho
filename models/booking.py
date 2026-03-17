from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from utils.helper import generate_booking_id

class Booking(BaseModel):
    id: str = Field(default_factory=generate_booking_id)
    event_id: str
    calendar_id: str
    company_id: Optional[str] = None
    assistant_id: Optional[str] = None
    email: Optional[str] = None
    name: Optional[str] = None
    phone_number: Optional[str] = None
    start_time: datetime
    end_time: datetime
    summary: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    status: Optional[str] = "booked"  # e.g., booked, rescheduled, cancelled
    metadata: Optional[dict] = None
    reschedule_history: Optional[list] = None