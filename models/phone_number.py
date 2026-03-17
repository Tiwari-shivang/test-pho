from pydantic import BaseModel
from datetime import datetime

class PhoneNumber(BaseModel):
    id: str = ""
    company_id: str 
    phone_number: str
    assistant_id: str = ""
    vapi_phone_number_id: str = ""
    twilio_phone_sid: str = ""
    twilio_sid: str = ""
    twilio_auth_token: str = ""
    vapi_private_key: str = ""
    is_imported: bool = False
    created_at: datetime
    updated_at: datetime
    product_id: str = ""
    price_id: str = ""