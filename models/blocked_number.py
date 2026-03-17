from pydantic import BaseModel

class BlockedNumber(BaseModel):
    id: str = ""
    company_id: str 
    phone_number: str