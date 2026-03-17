from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class Contact(BaseModel):
    id: str
    company_id: str
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)