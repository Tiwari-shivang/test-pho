from pydantic import BaseModel
from datetime import datetime

class Department(BaseModel):
    id: str
    name: str
    company_id: str
    created_at: datetime
    updated_at: datetime

class AddUpdateDepartment(BaseModel):
    name: str