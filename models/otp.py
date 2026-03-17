from typing import Optional
from pydantic import BaseModel
from datetime import datetime


class OTP(BaseModel):
    id: str
    email: str
    code: str
    created_at: datetime
    retry_count: int
    banned: bool

class SignUpOTP(BaseModel):
    id: str
    email: str
    code: str
    password: str
    company_name: str
    first_name: str
    phone_number: Optional[str] = None
    last_name: str
    type: str
    created_at: datetime
    retry_count: int
    banned: bool
    sent_notification: bool = False 

class ResetPasswordOTP(BaseModel):
    id: str
    email: str
    code: str
    created_at: datetime
    retry_count: int
    banned: bool
    type: str = "reset-password"