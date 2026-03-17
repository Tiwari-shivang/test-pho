from datetime import datetime
from pydantic import BaseModel

class CompanyMembership(BaseModel):
    id: str
    company_id: str
    role: str
    user_id: str
    created_at: datetime
    updated_at: datetime