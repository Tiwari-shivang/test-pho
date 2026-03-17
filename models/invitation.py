from pydantic import BaseModel
from typing import Optional, Literal
from datetime import datetime

class CompanyInvitation(BaseModel):
    id: str
    first_name: str
    last_name: str
    phone_number: str
    email: str
    password: str
    company_id: str
    invited_by: str  # user_id of who sent the invitation
    role: Literal["owner", "admin", "staff"]
    token: str
    expires_at: datetime
    accepted: bool = False
    accepted_at: Optional[datetime] = None
    created_at: datetime = datetime.now()
    updated_at: datetime = datetime.now()

class CreateInvitationRequest(BaseModel):
    first_name: str
    last_name: str
    phone_number: str
    email: str
    role: Literal["owner", "admin", "staff"] = "staff"

class AcceptInvitationRequest(BaseModel):
    token: str

class InvitationResponse(BaseModel):
    id: str
    email: str
    role: str
    invited_by: str
    accepted: bool
    created_at: datetime
    expires_at: datetime 